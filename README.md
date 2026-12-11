# Auto Video Editor Bot

Send a command on Telegram, and your PC edits the video by itself — **zero API cost**: local Whisper for transcription, a local LLM (Ollama) as the "director", FFmpeg for the cut.

```
Telegram command → Whisper transcript → Ollama highlight selection
                 → silence removal → word-by-word animated captions
                 → single-pass FFmpeg render → output_videos/
```

## Features
- `/youtube <path>` — full video: silence cutting + animated captions (16:9)
- `/insta <path>` — AI-picked highlight (≤60 s), vertical 9:16, captions
- Folder mode: merges every clip/photo in a folder into one vertical video, then runs the AI edit
- Reference-rhythm analysis (`analyze_ref.py`) to mimic the pacing of an example edit
- n8n workflow for watch-folder automation

## Setup
```bash
pip install -r requirements.txt
winget install Gyan.FFmpeg Ollama.Ollama && ollama pull llama3
# .env → TELEGRAM_TOKEN=..., OWNER_ID=...
python telegram_bot.py
```
Turkish docs: [README.tr.md](README.tr.md)

**Stack:** Python · OpenAI Whisper · Ollama · FFmpeg · pyTelegramBotAPI · n8n
