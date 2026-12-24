# VoxLingo — Audio & YouTube Translation Studio

A full-stack web app for transcribing and translating **YouTube video links**, **uploaded audio files**, **live microphone recordings**, and **direct text** into 36+ languages — with a persistent, searchable history stored locally in SQLite.

## Features

- **YouTube URL Transcription & Translation**: Paste any `youtube.com/watch`, `youtu.be`, `shorts`, `embed`, or `live` link. Shows an instant thumbnail/title preview, fetches captions with timestamps, translates into your target language, and links every timestamp directly back to that second on YouTube. Also includes an optional manual transcript box if a video has disabled captions.
- **Audio File Translation**: Drag and drop `.mp3`, `.wav`, `.m4a`, `.ogg`, `.flac`, `.webm`, or `.aac` files (up to 50 MB). Uses bundled `ffmpeg` (`imageio-ffmpeg`) to normalize audio to 16 kHz mono WAV and transcribes in 30-second timestamped chunks.
- **Live Microphone Capture**: Real-time waveform visualizer with Web Speech API live transcription (plus automatic `MediaRecorder` upload fallback on browsers without Web Speech).
- **Searchable Persistent History**: Every translation is saved in `voxlingo_history.db` (SQLite) with full-text search across titles, URLs, original transcripts, and translations, source-type/language filters, favorites, one-click reopen, and instant re-translation into any other language (`Ctrl+K` / `Cmd+K` jumps to history search).
- **Listen & Export**: Read-aloud playback in the target language via Web Speech Synthesis, copy buttons, in-transcript search highlighting, and downloads in `.TXT`, `.SRT`, `.VTT`, and `.JSON`.
- **Optional Cloud Whisper Support**: Works with zero API keys out of the box. To use Whisper accuracy for uploaded audio, set `GROQ_API_KEY` (uses `whisper-large-v3-turbo`) or `OPENAI_API_KEY` (uses `whisper-1`) before starting the server.

## Quick Start

```bash
cd voxtranslate
./start.sh
```

Or run manually:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/uvicorn app:app --host 127.0.0.1 --port 8000
```

Then open `http://localhost:8000`.

## Project Structure

- `app.py` — FastAPI REST API and static frontend server
- `services.py` — YouTube oEmbed + transcript extraction, batch translation (Google Translate GTX with `deep-translator` & MyMemory fallbacks), audio conversion/transcription, and subtitle export formatters
- `database.py` — SQLite persistence layer (`voxlingo_history.db`)
- `languages.py` — 36 supported languages with speech/translation code mappings
- `static/` — Vanilla HTML, CSS, and JavaScript studio UI (light & dark themes)

> **Note on YouTube captions from cloud VMs**: YouTube occasionally blocks automated caption fetches from datacenter IP addresses. Running the app locally on your own machine resolves this directly, and the YouTube tab also offers a manual transcript fallback field and audio upload option so you can still translate and save videos with full metadata.
