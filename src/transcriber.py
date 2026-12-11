"""Ham videodan sesi ayristirir ve Whisper ile kelime bazli transkript uretir."""
import gc
import json
import sys
from pathlib import Path

from . import config
from .ffmpeg_utils import run, probe


def extract_audio(video, out_wav=None):
    video = Path(video)
    if not video.is_file():
        raise FileNotFoundError(f"Video bulunamadi: {video}")
    if not probe(video)["has_audio"]:
        raise ValueError(f"Videoda ses akisi yok: {video.name}")
    out_wav = Path(out_wav or config.TEMP_DIR / f"{video.stem}.wav")
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    run(["ffmpeg", "-y", "-i", str(video), "-vn", "-ac", "1", "-ar", "16000",
         "-c:a", "pcm_s16le", str(out_wav)])
    return out_wav


def transcribe(video, model_name=None, language=None, out_json=None):
    """{language, text, words[], segments[]} dondurur ve JSON'a yazar."""
    try:
        import whisper
    except ImportError as exc:
        raise ImportError("openai-whisper kurulu degil: pip install -r requirements.txt") from exc

    video = Path(video)
    wav = extract_audio(video)
    model_name = model_name or config.WHISPER_MODEL
    language = language or config.LANGUAGE

    try:
        model = whisper.load_model(model_name)
        result = model.transcribe(str(wav), word_timestamps=True, language=language,
                                  verbose=False, condition_on_previous_text=False)
    except Exception as exc:
        raise RuntimeError(f"Whisper transkript hatasi ({model_name}): {exc}") from exc
    finally:
        # Whisper modeli GB'larca yer tutar; render asamasina girmeden birakiyoruz.
        model = None
        gc.collect()
        try:
            import torch
            if torch.cuda.is_available():
                torch.cuda.empty_cache()
        except Exception:
            pass

    words, segments = [], []
    for seg in result.get("segments", []):
        segments.append({"start": float(seg["start"]), "end": float(seg["end"]),
                         "text": seg["text"].strip()})
        for w in seg.get("words") or []:
            text = (w.get("word") or "").strip()
            if not text:
                continue
            words.append({"word": text, "start": round(float(w["start"]), 3),
                          "end": round(float(w["end"]), 3),
                          "prob": round(float(w.get("probability", 1.0)), 3)})

    if not words:
        raise RuntimeError("Transkriptte kelime bulunamadi (ses sessiz veya cok bozuk olabilir).")

    data = {"source": video.name, "language": result.get("language"),
            "model": model_name, "text": result.get("text", "").strip(),
            "words": words, "segments": segments}

    out_json = Path(out_json or config.TEMP_DIR / f"{video.stem}_transcript.json")
    out_json.parent.mkdir(parents=True, exist_ok=True)
    out_json.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    data["json_path"] = str(out_json)
    return data


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("Kullanim: python -m src.transcriber <video.mp4> [model]")
    out = transcribe(sys.argv[1], model_name=sys.argv[2] if len(sys.argv) > 2 else None)
    print(f"{len(out['words'])} kelime -> {out['json_path']}")
