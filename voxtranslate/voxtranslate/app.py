"""FastAPI server for VoxLingo — Audio & YouTube Translation Studio."""

from __future__ import annotations

import os
import re
import tempfile
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from database import (
    clear_history,
    delete_history_item,
    get_history_item,
    init_db,
    list_history,
    save_history_item,
    update_history_item,
)
from languages import LANGUAGES, get_language_name, normalize_translator_code
from services import (
    ServiceError,
    extract_youtube_id,
    fetch_youtube_metadata,
    fetch_youtube_transcript,
    format_export,
    get_capabilities,
    merge_short_segments,
    transcribe_audio_file,
    translate_segments,
    translate_text,
)

BASE_DIR = Path(__file__).parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title="VoxLingo API", version="1.0.0")
init_db()


class YouTubeRequest(BaseModel):
    url: str = Field(..., min_length=5)
    target_lang: str = Field(default="es")
    source_lang: str = Field(default="auto")
    transcript_text: str | None = None


class TextTranslateRequest(BaseModel):
    text: str = Field(..., min_length=1)
    source_lang: str = Field(default="auto")
    target_lang: str = Field(default="es")
    title: str = Field(default="")
    source_type: str = Field(default="text")
    duration_sec: float = Field(default=0.0)


class RetranslateRequest(BaseModel):
    target_lang: str = Field(..., min_length=2)


class UpdateHistoryRequest(BaseModel):
    title: str | None = None
    is_favorite: bool | None = None


@app.exception_handler(ServiceError)
async def service_error_handler(_request, exc: ServiceError):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})


@app.get("/api/health")
def api_health() -> dict[str, Any]:
    return {"status": "ok", "capabilities": get_capabilities()}


@app.get("/api/languages")
def api_languages() -> dict[str, Any]:
    return {"languages": LANGUAGES}


@app.get("/api/youtube/preview")
def api_youtube_preview(url: str = Query(..., min_length=5)) -> dict[str, Any]:
    video_id = extract_youtube_id(url)
    if not video_id:
        raise HTTPException(status_code=400, detail="Please paste a valid YouTube video URL.")
    return fetch_youtube_metadata(video_id)


@app.post("/api/youtube/transcript")
def api_youtube_transcript(payload: YouTubeRequest) -> dict[str, Any]:
    video_id = extract_youtube_id(payload.url)
    if not video_id:
        raise ServiceError("Please enter a valid YouTube URL (watch, shorts, embed, or youtu.be link).", 400)

    meta = fetch_youtube_metadata(video_id)
    target_lang = normalize_translator_code(payload.target_lang)

    manual_text = (payload.transcript_text or "").strip()
    if manual_text:
        lines = [ln.strip() for ln in manual_text.splitlines() if ln.strip()]
        raw_segments = [
            {"start": round(idx * 5.0, 2), "duration": 5.0, "text": line}
            for idx, line in enumerate(lines)
        ]
        detected_lang = normalize_translator_code(payload.source_lang)
        duration_sec = round(len(lines) * 5.0, 2)
        cap_engine = "YouTube pasted transcript"
        readable_segments = raw_segments
    else:
        raw_segments, detected_lang, duration_sec, cap_engine = fetch_youtube_transcript(
            video_id, preferred_source_lang=payload.source_lang
        )
        readable_segments = merge_short_segments(raw_segments)

    tr_segments, full_orig, full_tr, tr_engine = translate_segments(
        readable_segments, detected_lang, target_lang
    )

    saved = save_history_item(
        source_type="youtube",
        title=meta["title"],
        source_ref=meta["watch_url"],
        youtube_id=video_id,
        thumbnail_url=meta["thumbnail_url"],
        source_lang=detected_lang,
        target_lang=target_lang,
        original_text=full_orig,
        translated_text=full_tr,
        segments=tr_segments,
        duration_sec=duration_sec,
        engine_used=f"{cap_engine} · {tr_engine}",
    )
    return saved


@app.post("/api/audio/translate")
async def api_audio_translate(
    file: UploadFile = File(...),
    source_lang: str = Form("en"),
    target_lang: str = Form("es"),
    title: str = Form(""),
    source_type: str = Form("audio_upload"),
) -> dict[str, Any]:
    filename = file.filename or "recording.webm"
    suffix = Path(filename).suffix.lower() or ".wav"
    allowed_types = {"audio_upload", "live_mic"}
    clean_source_type = source_type if source_type in allowed_types else "audio_upload"

    contents = await file.read()
    if not contents:
        raise ServiceError("The uploaded audio file is empty.", 400)
    if len(contents) > 50 * 1024 * 1024:
        raise ServiceError("Audio file exceeds the 50 MB size limit.", 413)

    with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as tmp:
        tmp.write(contents)
        tmp_path = Path(tmp.name)

    try:
        src_lang = normalize_translator_code(source_lang)
        if src_lang == "auto":
            src_lang = "en"
        segments, duration_sec, stt_engine = transcribe_audio_file(tmp_path, src_lang)
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass

    tgt_lang = normalize_translator_code(target_lang)
    tr_segments, full_orig, full_tr, tr_engine = translate_segments(segments, src_lang, tgt_lang)

    display_title = title.strip() or Path(filename).stem.replace("_", " ").replace("-", " ").strip() or "Audio Recording"

    saved = save_history_item(
        source_type=clean_source_type,
        title=display_title,
        source_ref=filename,
        source_lang=src_lang,
        target_lang=tgt_lang,
        original_text=full_orig,
        translated_text=full_tr,
        segments=tr_segments,
        duration_sec=duration_sec,
        engine_used=f"{stt_engine} · {tr_engine}",
    )
    return saved


@app.post("/api/text/translate")
def api_text_translate(payload: TextTranslateRequest) -> dict[str, Any]:
    src = normalize_translator_code(payload.source_lang)
    tgt = normalize_translator_code(payload.target_lang)
    text = payload.text.strip()
    if not text:
        raise ServiceError("Please enter or record some text to translate.", 400)

    clean_type = payload.source_type if payload.source_type in ("text", "live_mic") else "text"
    translated, tr_engine = translate_text(text, src, tgt)

    snippet_title = payload.title.strip()
    if not snippet_title:
        words = text.split()
        snippet_title = " ".join(words[:7]) + ("…" if len(words) > 7 else "")

    segments = [
        {
            "start": 0.0,
            "duration": max(1.0, float(payload.duration_sec or 0.0)),
            "text": text,
            "translated": translated,
        }
    ]
    engine_label = f"Web Speech · {tr_engine}" if clean_type == "live_mic" else tr_engine

    saved = save_history_item(
        source_type=clean_type,
        title=snippet_title,
        source_ref="Live microphone" if clean_type == "live_mic" else "Direct text input",
        source_lang=src,
        target_lang=tgt,
        original_text=text,
        translated_text=translated,
        segments=segments,
        duration_sec=payload.duration_sec,
        engine_used=engine_label,
    )
    return saved


@app.get("/api/history")
def api_list_history(
    q: str = Query(default=""),
    source_type: str = Query(default="all"),
    target_lang: str = Query(default="all"),
    favorites_only: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    return list_history(
        q=q,
        source_type=source_type,
        target_lang=target_lang,
        favorites_only=favorites_only,
        limit=limit,
        offset=offset,
    )


@app.get("/api/history/{item_id}")
def api_get_history(item_id: int) -> dict[str, Any]:
    item = get_history_item(item_id)
    if not item:
        raise HTTPException(status_code=404, detail="History item not found.")
    return item


@app.post("/api/history/{item_id}/retranslate")
def api_retranslate_history(item_id: int, payload: RetranslateRequest) -> dict[str, Any]:
    item = get_history_item(item_id)
    if not item:
        raise HTTPException(status_code=404, detail="History item not found.")

    tgt = normalize_translator_code(payload.target_lang)
    src = normalize_translator_code(item.get("source_lang", "auto"))
    segments = item.get("segments") or []

    if segments:
        base_segs = [
            {
                "start": s.get("start", 0.0),
                "duration": s.get("duration", 0.0),
                "text": s.get("text", ""),
            }
            for s in segments
            if s.get("text")
        ]
        tr_segments, full_orig, full_tr, tr_engine = translate_segments(base_segs, src, tgt)
    else:
        full_orig = item["original_text"]
        full_tr, tr_engine = translate_text(full_orig, src, tgt)
        tr_segments = []

    saved = save_history_item(
        source_type=item["source_type"],
        title=item["title"],
        source_ref=item.get("source_ref", ""),
        youtube_id=item.get("youtube_id", ""),
        thumbnail_url=item.get("thumbnail_url", ""),
        source_lang=src,
        target_lang=tgt,
        original_text=full_orig,
        translated_text=full_tr,
        segments=tr_segments,
        duration_sec=item.get("duration_sec", 0.0),
        engine_used=f"Re-translated ({get_language_name(tgt)}) · {tr_engine}",
    )
    return saved


@app.patch("/api/history/{item_id}")
def api_update_history(item_id: int, payload: UpdateHistoryRequest) -> dict[str, Any]:
    updated = update_history_item(
        item_id, title=payload.title, is_favorite=payload.is_favorite
    )
    if not updated:
        raise HTTPException(status_code=404, detail="History item not found.")
    return updated


@app.delete("/api/history/{item_id}")
def api_delete_history(item_id: int) -> dict[str, Any]:
    ok = delete_history_item(item_id)
    if not ok:
        raise HTTPException(status_code=404, detail="History item not found.")
    return {"deleted": True, "id": item_id}


@app.delete("/api/history")
def api_clear_history() -> dict[str, Any]:
    count = clear_history()
    return {"deleted_count": count}


@app.get("/api/history/{item_id}/export")
def api_export_history(item_id: int, format: str = Query(default="txt")) -> Response:
    item = get_history_item(item_id)
    if not item:
        raise HTTPException(status_code=404, detail="History item not found.")
    content, media_type, ext = format_export(item, format)
    slug = re.sub(r"[^A-Za-z0-9_-]+", "_", item.get("title", "transcript")).strip("_")[:50] or "transcript"
    filename = f"{slug}_{item.get('target_lang', 'en')}.{ext}"
    return Response(
        content=content.encode("utf-8"),
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


@app.get("/")
def serve_index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")
