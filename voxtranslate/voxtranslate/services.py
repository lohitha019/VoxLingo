"""Core transcription, YouTube caption extraction, translation, and export services."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import urllib.parse
import wave
from pathlib import Path
from typing import Any

import imageio_ffmpeg
import requests
import speech_recognition as sr
from deep_translator import GoogleTranslator, MyMemoryTranslator
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import (
    CouldNotRetrieveTranscript,
    NoTranscriptFound,
    RequestBlocked,
    TranscriptsDisabled,
    VideoUnavailable,
)

from languages import (
    get_language_name,
    get_mymemory_code,
    get_speech_code,
    normalize_translator_code,
)

YT_ID_PATTERNS = [
    re.compile(r"(?:youtube\.com/watch\?.*?v=)([A-Za-z0-9_-]{11})"),
    re.compile(r"(?:youtu\.be/)([A-Za-z0-9_-]{11})"),
    re.compile(r"(?:youtube\.com/shorts/)([A-Za-z0-9_-]{11})"),
    re.compile(r"(?:youtube\.com/embed/)([A-Za-z0-9_-]{11})"),
    re.compile(r"(?:youtube\.com/live/)([A-Za-z0-9_-]{11})"),
    re.compile(r"^([A-Za-z0-9_-]{11})$"),
]

# Delimiter chosen to survive machine translation cleanly across languages.
SEG_DELIMITER = " ||| "
MAX_TRANSLATE_CHARS = 3600


class ServiceError(Exception):
    """User-facing error raised by transcription or translation pipelines."""

    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def extract_youtube_id(url: str) -> str | None:
    cleaned = (url or "").strip()
    if not cleaned:
        return None
    for pattern in YT_ID_PATTERNS:
        match = pattern.search(cleaned)
        if match:
            return match.group(1)
    # Fallback via URL query parsing for unusual ordering
    try:
        parsed = urllib.parse.urlparse(cleaned)
        qs = urllib.parse.parse_qs(parsed.query)
        if "v" in qs and qs["v"] and re.fullmatch(r"[A-Za-z0-9_-]{11}", qs["v"][0]):
            return qs["v"][0]
    except ValueError:
        pass
    return None


def fetch_youtube_metadata(video_id: str) -> dict[str, str]:
    watch_url = f"https://www.youtube.com/watch?v={video_id}"
    thumbnail = f"https://i.ytimg.com/vi/{video_id}/hqdefault.jpg"
    title = f"YouTube Video ({video_id})"
    author = ""
    try:
        resp = requests.get(
            "https://www.youtube.com/oembed",
            params={"url": watch_url, "format": "json"},
            timeout=8,
        )
        if resp.ok:
            data = resp.json()
            title = data.get("title") or title
            author = data.get("author_name") or ""
            thumbnail = data.get("thumbnail_url") or thumbnail
    except Exception:
        pass
    return {
        "video_id": video_id,
        "watch_url": watch_url,
        "title": title,
        "author": author,
        "thumbnail_url": thumbnail,
    }


def _normalize_raw_snippet(item: Any) -> dict[str, Any]:
    if isinstance(item, dict):
        return {
            "start": round(float(item.get("start", 0.0)), 2),
            "duration": round(float(item.get("duration", 0.0)), 2),
            "text": re.sub(r"\s+", " ", str(item.get("text", ""))).strip(),
        }
    return {
        "start": round(float(getattr(item, "start", 0.0)), 2),
        "duration": round(float(getattr(item, "duration", 0.0)), 2),
        "text": re.sub(r"\s+", " ", str(getattr(item, "text", ""))).strip(),
    }


def fetch_youtube_transcript(
    video_id: str,
    preferred_source_lang: str = "auto",
) -> tuple[list[dict[str, Any]], str, float, str]:
    """Fetch transcript snippets from YouTube captions.

    Returns (segments, detected_lang_code, duration_sec, engine_label).
    """
    api = YouTubeTranscriptApi()
    try:
        transcript_list = api.list(video_id)
    except TranscriptsDisabled as exc:
        raise ServiceError(
            "Captions are disabled for this YouTube video. Try uploading its audio file instead.",
            status_code=422,
        ) from exc
    except VideoUnavailable as exc:
        raise ServiceError(
            "This YouTube video is unavailable, private, or removed.",
            status_code=404,
        ) from exc
    except RequestBlocked as exc:
        raise ServiceError(
            "YouTube temporarily blocked automated caption requests from this server IP. "
            "Try again later, or download/upload the audio file directly.",
            status_code=503,
        ) from exc
    except Exception as exc:
        raise ServiceError(
            f"Could not fetch transcript list for this YouTube video: {exc}",
            status_code=502,
        ) from exc

    available = list(transcript_list)
    if not available:
        raise ServiceError(
            "No captions or transcripts were found for this video.",
            status_code=422,
        )

    preferred_codes: list[str] = []
    if preferred_source_lang and preferred_source_lang != "auto":
        norm = normalize_translator_code(preferred_source_lang)
        preferred_codes.append(norm)
        short = norm.split("-")[0]
        if short not in preferred_codes:
            preferred_codes.append(short)
    preferred_codes.extend(["en", "en-US", "en-GB"])

    selected = None
    # Prefer manually created transcript matching preferred languages
    for code in preferred_codes:
        for tr in available:
            if not tr.is_generated and (tr.language_code == code or tr.language_code.startswith(f"{code}-")):
                selected = tr
                break
        if selected:
            break

    # Next prefer auto-generated transcript matching preferred languages
    if not selected:
        for code in preferred_codes:
            for tr in available:
                if tr.language_code == code or tr.language_code.startswith(f"{code}-"):
                    selected = tr
                    break
            if selected:
                break

    # Otherwise pick the first available transcript (manual preferred)
    if not selected:
        manuals = [tr for tr in available if not tr.is_generated]
        selected = manuals[0] if manuals else available[0]

    try:
        fetched = selected.fetch()
    except (NoTranscriptFound, CouldNotRetrieveTranscript) as exc:
        raise ServiceError(
            "Could not retrieve captions for this video.",
            status_code=422,
        ) from exc
    except Exception as exc:
        raise ServiceError(
            f"Error downloading YouTube captions: {exc}",
            status_code=502,
        ) from exc

    raw_items = list(fetched)
    segments: list[dict[str, Any]] = []
    for item in raw_items:
        norm = _normalize_raw_snippet(item)
        if norm["text"]:
            segments.append(norm)

    if not segments:
        raise ServiceError("This video's caption track appears to be empty.", status_code=422)

    detected_lang = normalize_translator_code(getattr(selected, "language_code", "en"))
    last = segments[-1]
    duration = round(last["start"] + last["duration"], 2)
    kind = "auto-captions" if getattr(selected, "is_generated", False) else "manual captions"
    return segments, detected_lang, duration, f"YouTube {kind}"


def _chunk_text(text: str, max_len: int = MAX_TRANSLATE_CHARS) -> list[str]:
    text = text.strip()
    if len(text) <= max_len:
        return [text] if text else []

    chunks: list[str] = []
    remaining = text
    while remaining:
        if len(remaining) <= max_len:
            chunks.append(remaining)
            break
        # Prefer splitting at sentence or newline boundaries
        split_at = remaining.rfind("\n", 0, max_len)
        if split_at < max_len // 2:
            split_at = remaining.rfind(". ", 0, max_len)
            if split_at != -1:
                split_at += 1
        if split_at < max_len // 2:
            split_at = remaining.rfind(" ", 0, max_len)
        if split_at <= 0:
            split_at = max_len
        chunks.append(remaining[:split_at].strip())
        remaining = remaining[split_at:].strip()
    return [c for c in chunks if c]


def _translate_single_chunk(text: str, source_lang: str, target_lang: str) -> tuple[str, str]:
    src = normalize_translator_code(source_lang)
    tgt = normalize_translator_code(target_lang)

    if not text.strip():
        return "", "none"
    if src != "auto" and src.lower() == tgt.lower():
        return text, "passthrough"

    # Primary: Google Translate GTX JSON endpoint (fast, preserves newlines)
    try:
        resp = requests.get(
            "https://translate.googleapis.com/translate_a/single",
            params={
                "client": "gtx",
                "sl": src,
                "tl": tgt,
                "dt": "t",
                "q": text,
            },
            timeout=12,
        )
        if resp.ok:
            data = resp.json()
            if isinstance(data, list) and data and isinstance(data[0], list):
                translated = "".join(
                    str(part[0]) for part in data[0] if isinstance(part, list) and part and part[0]
                )
                if translated.strip():
                    return translated, "Google Translate"
    except Exception:
        pass

    # Fallback 1: GoogleTranslator (via deep-translator)
    try:
        translated = GoogleTranslator(source=src, target=tgt).translate(text)
        if translated is not None:
            return translated, "Google Translate"
    except Exception:
        pass

    # Fallback 2: MyMemoryTranslator (chunked to respect ~500 char query limit)
    try:
        mm_src = "autodetect" if src == "auto" else get_mymemory_code(src)
        mm_tgt = get_mymemory_code(tgt)
        sub_chunks = _chunk_text(text, max_len=450)
        parts = [
            MyMemoryTranslator(source=mm_src, target=mm_tgt).translate(part)
            for part in sub_chunks
        ]
        return " ".join(p for p in parts if p), "MyMemory Translate"
    except Exception as exc:
        raise ServiceError(
            f"Translation failed ({get_language_name(src)} → {get_language_name(tgt)}): {exc}",
            status_code=502,
        ) from exc


def translate_text(text: str, source_lang: str, target_lang: str) -> tuple[str, str]:
    cleaned = (text or "").strip()
    if not cleaned:
        return "", "none"
    src = normalize_translator_code(source_lang)
    tgt = normalize_translator_code(target_lang)
    if src != "auto" and src.lower() == tgt.lower():
        return cleaned, "passthrough"

    chunks = _chunk_text(cleaned, max_len=MAX_TRANSLATE_CHARS)
    translated_parts: list[str] = []
    engine = "Google Translate"
    for chunk in chunks:
        out, engine_used = _translate_single_chunk(chunk, src, tgt)
        translated_parts.append(out)
        engine = engine_used
    return " ".join(part.strip() for part in translated_parts if part.strip()), engine


def merge_short_segments(segments: list[dict[str, Any]], max_words: int = 18) -> list[dict[str, Any]]:
    """Group rapid YouTube caption snippets into readable phrase-level segments."""
    if not segments:
        return []
    merged: list[dict[str, Any]] = []
    cur_start = float(segments[0]["start"])
    cur_end = cur_start + float(segments[0].get("duration", 0))
    cur_texts: list[str] = [segments[0]["text"]]
    word_count = len(segments[0]["text"].split())

    for seg in segments[1:]:
        s_start = float(seg["start"])
        s_dur = float(seg.get("duration", 0))
        s_text = seg["text"].strip()
        if not s_text:
            continue
        gap = s_start - cur_end
        ends_sentence = cur_texts[-1].endswith((".", "?", "!", "।", "。"))
        s_words = len(s_text.split())

        if (word_count >= 6 and ends_sentence) or (word_count + s_words > max_words) or gap > 1.8:
            merged.append(
                {
                    "start": round(cur_start, 2),
                    "duration": round(max(0.5, cur_end - cur_start), 2),
                    "text": " ".join(cur_texts),
                }
            )
            cur_start = s_start
            cur_end = s_start + s_dur
            cur_texts = [s_text]
            word_count = s_words
        else:
            cur_texts.append(s_text)
            cur_end = max(cur_end, s_start + s_dur)
            word_count += s_words

    merged.append(
        {
            "start": round(cur_start, 2),
            "duration": round(max(0.5, cur_end - cur_start), 2),
            "text": " ".join(cur_texts),
        }
    )
    return merged


def translate_segments(
    segments: list[dict[str, Any]],
    source_lang: str,
    target_lang: str,
) -> tuple[list[dict[str, Any]], str, str, str]:
    """Translate timestamped segments in efficient batches.

    Returns (translated_segments, full_original, full_translated, engine_label).
    """
    src = normalize_translator_code(source_lang)
    tgt = normalize_translator_code(target_lang)

    if not segments:
        return [], "", "", "none"

    full_original = " ".join(seg["text"].strip() for seg in segments if seg.get("text"))
    if src != "auto" and src.lower() == tgt.lower():
        out_segs = [{**seg, "translated": seg["text"]} for seg in segments]
        return out_segs, full_original, full_original, "Same language (no translation needed)"

    # Group segments into batches below MAX_TRANSLATE_CHARS using newline separator
    # Newlines are preserved very reliably by Google Translate across languages.
    batches: list[list[dict[str, Any]]] = []
    current_batch: list[dict[str, Any]] = []
    current_len = 0

    for seg in segments:
        txt = seg["text"].strip().replace("\n", " ")
        addition = len(txt) + 1
        if current_batch and (current_len + addition > MAX_TRANSLATE_CHARS or len(current_batch) >= 35):
            batches.append(current_batch)
            current_batch = []
            current_len = 0
        current_batch.append({**seg, "text": txt})
        current_len += addition
    if current_batch:
        batches.append(current_batch)

    out_segments: list[dict[str, Any]] = []
    engine_used = "Google Translate"

    for batch in batches:
        joined = "\n".join(seg["text"] for seg in batch)
        translated_block, eng = _translate_single_chunk(joined, src, tgt)
        engine_used = eng
        lines = [ln.strip() for ln in translated_block.split("\n")]

        if len(lines) == len(batch):
            for seg, tr_line in zip(batch, lines):
                out_segments.append({**seg, "translated": tr_line or seg["text"]})
        else:
            # Fallback: translate individually or proportionally if line count drifted
            for seg in batch:
                try:
                    tr_line, _ = _translate_single_chunk(seg["text"], src, tgt)
                except ServiceError:
                    tr_line = seg["text"]
                out_segments.append({**seg, "translated": tr_line or seg["text"]})

    full_translated = " ".join(s.get("translated", "").strip() for s in out_segments if s.get("translated"))
    return out_segments, full_original, full_translated, engine_used


def _convert_to_wav_16k(input_path: Path, output_path: Path) -> None:
    ffmpeg_exe = imageio_ffmpeg.get_ffmpeg_exe()
    cmd = [
        ffmpeg_exe,
        "-y",
        "-i",
        str(input_path),
        "-ac",
        "1",
        "-ar",
        "16000",
        "-sample_fmt",
        "s16",
        "-f",
        "wav",
        str(output_path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    if proc.returncode != 0 or not output_path.exists():
        stderr_tail = (proc.stderr or "").strip()[-300:]
        raise ServiceError(
            f"Could not decode this audio file. Make sure it is a valid audio/video format. ({stderr_tail})",
            status_code=422,
        )


def _transcribe_with_whisper_api(file_path: Path, source_lang: str) -> tuple[list[dict[str, Any]], float, str] | None:
    """Optional cloud Whisper path if user provides GROQ_API_KEY or OPENAI_API_KEY."""
    groq_key = os.getenv("GROQ_API_KEY")
    openai_key = os.getenv("OPENAI_API_KEY")
    if not groq_key and not openai_key:
        return None

    url = (
        "https://api.groq.com/openai/v1/audio/transcriptions"
        if groq_key
        else "https://api.openai.com/v1/audio/transcriptions"
    )
    key = groq_key or openai_key
    model = "whisper-large-v3-turbo" if groq_key else "whisper-1"
    label = "Groq Whisper" if groq_key else "OpenAI Whisper"

    data: dict[str, Any] = {"model": model, "response_format": "verbose_json"}
    if source_lang and source_lang != "auto":
        data["language"] = source_lang.split("-")[0]

    with open(file_path, "rb") as fh:
        resp = requests.post(
            url,
            headers={"Authorization": f"Bearer {key}"},
            files={"file": (file_path.name, fh, "application/octet-stream")},
            data=data,
            timeout=120,
        )
    if not resp.ok:
        return None
    payload = resp.json()
    raw_segs = payload.get("segments") or []
    segments = [
        {
            "start": round(float(s.get("start", 0.0)), 2),
            "duration": round(max(0.2, float(s.get("end", 0.0)) - float(s.get("start", 0.0))), 2),
            "text": str(s.get("text", "")).strip(),
        }
        for s in raw_segs
        if str(s.get("text", "")).strip()
    ]
    if not segments and payload.get("text"):
        segments = [{"start": 0.0, "duration": float(payload.get("duration") or 0.0), "text": payload["text"].strip()}]
    duration = float(payload.get("duration") or (segments[-1]["start"] + segments[-1]["duration"] if segments else 0.0))
    return segments, round(duration, 2), label


def transcribe_audio_file(
    upload_path: Path,
    source_lang: str = "en",
) -> tuple[list[dict[str, Any]], float, str]:
    """Convert any audio file to 16kHz WAV and transcribe in timestamped chunks."""
    # Try optional Whisper cloud API if env key is present
    whisper_result = _transcribe_with_whisper_api(upload_path, source_lang)
    if whisper_result is not None:
        return whisper_result

    recognizer = sr.Recognizer()
    speech_lang = get_speech_code(source_lang)

    with tempfile.TemporaryDirectory() as tmpdir:
        wav_path = Path(tmpdir) / "converted.wav"
        _convert_to_wav_16k(upload_path, wav_path)

        with wave.open(str(wav_path), "rb") as wf:
            n_channels = wf.getnchannels()
            sample_width = wf.getsampwidth()
            frame_rate = wf.getframerate()
            n_frames = wf.getnframes()
            duration_sec = round(n_frames / float(frame_rate or 16000), 2)

            if duration_sec < 0.2:
                raise ServiceError("The audio file appears to be empty or too short.", status_code=422)

            chunk_seconds = 30
            frames_per_chunk = int(frame_rate * chunk_seconds)
            segments: list[dict[str, Any]] = []
            offset_frames = 0

            while offset_frames < n_frames:
                wf.setpos(offset_frames)
                raw_data = wf.readframes(frames_per_chunk)
                if not raw_data:
                    break
                start_sec = round(offset_frames / float(frame_rate), 2)
                actual_frames = len(raw_data) / float(n_channels * sample_width)
                dur_sec = round(actual_frames / float(frame_rate), 2)

                chunk_path = Path(tmpdir) / f"chunk_{offset_frames}.wav"
                with wave.open(str(chunk_path), "wb") as cwf:
                    cwf.setnchannels(n_channels)
                    cwf.setsampwidth(sample_width)
                    cwf.setframerate(frame_rate)
                    cwf.writeframes(raw_data)

                try:
                    with sr.AudioFile(str(chunk_path)) as source:
                        audio_data = recognizer.record(source)
                    chunk_text = recognizer.recognize_google(audio_data, language=speech_lang)
                    if chunk_text and chunk_text.strip():
                        segments.append(
                            {
                                "start": start_sec,
                                "duration": dur_sec,
                                "text": chunk_text.strip(),
                            }
                        )
                except sr.UnknownValueError:
                    # Silent or unrecognizable chunk; skip cleanly
                    pass
                except sr.RequestError as exc:
                    raise ServiceError(
                        f"Speech recognition service unavailable: {exc}",
                        status_code=503,
                    ) from exc

                offset_frames += frames_per_chunk

    if not segments:
        raise ServiceError(
            "No recognizable speech was detected in this audio file. "
            "Check the source language setting or try a clearer recording.",
            status_code=422,
        )

    return segments, duration_sec, "Google Speech Recognition"


def _fmt_srt_time(seconds: float) -> str:
    ms = int(round(max(0.0, seconds) * 1000))
    hours, ms = divmod(ms, 3_600_000)
    minutes, ms = divmod(ms, 60_000)
    secs, ms = divmod(ms, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def _fmt_vtt_time(seconds: float) -> str:
    return _fmt_srt_time(seconds).replace(",", ".")


def format_export(item: dict[str, Any], fmt: str = "txt") -> tuple[str, str, str]:
    """Return (content, media_type, extension) for downloading a transcript."""
    fmt = fmt.lower().strip()
    segments = item.get("segments") or []

    if fmt == "json":
        return json.dumps(item, ensure_ascii=False, indent=2), "application/json; charset=utf-8", "json"

    if fmt == "srt":
        lines: list[str] = []
        if segments:
            for idx, seg in enumerate(segments, start=1):
                start = float(seg.get("start", 0.0))
                end = start + max(0.5, float(seg.get("duration", 2.0)))
                text = seg.get("translated") or seg.get("text") or ""
                lines.append(f"{idx}\n{_fmt_srt_time(start)} --> {_fmt_srt_time(end)}\n{text}\n")
        else:
            dur = max(5.0, float(item.get("duration_sec") or 5.0))
            lines.append(f"1\n00:00:00,000 --> {_fmt_srt_time(dur)}\n{item.get('translated_text', '')}\n")
        return "\n".join(lines), "text/plain; charset=utf-8", "srt"

    if fmt == "vtt":
        lines = ["WEBVTT\n"]
        if segments:
            for seg in segments:
                start = float(seg.get("start", 0.0))
                end = start + max(0.5, float(seg.get("duration", 2.0)))
                text = seg.get("translated") or seg.get("text") or ""
                lines.append(f"{_fmt_vtt_time(start)} --> {_fmt_vtt_time(end)}\n{text}\n")
        else:
            dur = max(5.0, float(item.get("duration_sec") or 5.0))
            lines.append(f"00:00:00.000 --> {_fmt_vtt_time(dur)}\n{item.get('translated_text', '')}\n")
        return "\n".join(lines), "text/vtt; charset=utf-8", "vtt"

    # Default: clean readable TXT
    src_name = get_language_name(item.get("source_lang"))
    tgt_name = get_language_name(item.get("target_lang"))
    header = [
        f"Title: {item.get('title', 'Untitled')}",
        f"Source: {item.get('source_type', '').replace('_', ' ').title()}"
        + (f" ({item['source_ref']})" if item.get("source_ref") else ""),
        f"Languages: {src_name} -> {tgt_name}",
        f"Date: {item.get('created_at', '')}",
        "=" * 60,
        "",
        f"TRANSLATED TRANSCRIPT ({tgt_name})",
        "-" * 60,
        item.get("translated_text", ""),
        "",
        f"ORIGINAL TRANSCRIPT ({src_name})",
        "-" * 60,
        item.get("original_text", ""),
    ]
    if segments:
        header.extend(["", "TIMESTAMPED SEGMENTS", "-" * 60])
        for seg in segments:
            ts = _fmt_vtt_time(float(seg.get("start", 0.0))).split(".")[0]
            orig = seg.get("text", "")
            tr = seg.get("translated", "")
            header.append(f"[{ts}] {tr}" + (f"\n           ({orig})" if tr and tr != orig else ""))
    return "\n".join(header), "text/plain; charset=utf-8", "txt"


def get_capabilities() -> dict[str, Any]:
    has_ffmpeg = False
    try:
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        has_ffmpeg = bool(exe and Path(exe).exists())
    except Exception:
        pass
    return {
        "ffmpeg": has_ffmpeg,
        "youtube_captions": True,
        "audio_transcription": True,
        "whisper_cloud": bool(os.getenv("GROQ_API_KEY") or os.getenv("OPENAI_API_KEY")),
        "whisper_provider": "Groq" if os.getenv("GROQ_API_KEY") else ("OpenAI" if os.getenv("OPENAI_API_KEY") else None),
        "translation_engine": "Google Translate (with MyMemory fallback)",
    }
