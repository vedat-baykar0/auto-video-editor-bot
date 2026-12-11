"""Referans vlogun KURGU PARMAK IZINI cikarir: kesim ritmi, sahne uzunluklari,
siyah kare var mi, konusma/bosluk orani ve (istege bagli) transkript akisi.

Cikti JSON'u ai_analyzer'in sistem promptunu beslemek icin kullanilir: "insan kurgucu"
hangi tempoda kesiyor, sahne basina kac saniye veriyor, kac parca kuruyor.

Kullanim:
    python analyze_ref.py "C:/.../test"              # klasordeki tum videolar
    python analyze_ref.py "C:/.../ref.mp4" --transcribe
"""
import argparse
import json
import re
import statistics as st
import sys
from pathlib import Path

from src.ffmpeg_utils import probe, run

VID_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v"}


def scene_cuts(video, threshold=0.12, merge=0.25):
    """Kesim zamanlari: scene skoru esigi asan kareler, komsu tekrarlar birlestirilmis.

    Jump-cut'ta ayni kesim iki ardisik karede birden tetiklenebiliyor (11.67 ve 11.70
    gibi); merge penceresi icindekiler tek kesim sayilir. Esik 0.12: konusan kisinin
    ayni kadrajda devam ettigi vlog kesimlerinde skor 0.3'u asmiyor, 0.28 ile hicbir
    kesim gorulmuyordu.
    """
    # metadata=print:file=- STDOUT'a yazar, ffmpeg loglari stderr'e: ikisi de taranir
    stdout, log = run(["ffmpeg", "-i", str(video), "-vf",
                       f"select='gt(scene,{threshold})',metadata=print:file=-",
                       "-an", "-f", "null", "-"])
    out = []
    for m in re.findall(r"pts_time:([\d.]+)", stdout + log):
        t = round(float(m), 3)
        if not out or t - out[-1] > merge:
            out.append(t)
    return out


def black_frames(video, min_sec=0.02, pix_th=0.10):
    """Siyah kare/patlama araliklari — referans videoda olmamasi gerekir."""
    _, log = run(["ffmpeg", "-i", str(video), "-vf",
                  f"blackdetect=d={min_sec}:pix_th={pix_th}", "-an", "-f", "null", "-"])
    return [(float(a), float(b)) for a, b in
            re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", log)]


def speech_gaps(video, db=-32.0, min_len=0.25):
    """Konusma arasi bosluklar: kurgucunun nefes/kesim payi ne kadar."""
    _, log = run(["ffmpeg", "-i", str(video), "-af",
                  f"silencedetect=noise={db}dB:d={min_len}", "-f", "null", "-"])
    starts = [float(m) for m in re.findall(r"silence_start:\s*(-?[\d.]+)", log)]
    ends = [float(m) for m in re.findall(r"silence_end:\s*(-?[\d.]+)", log)]
    return [(round(max(0.0, s), 2), round(e, 2)) for s, e in zip(starts, ends) if e > s]


def analyze(video, transcribe=False):
    info = probe(video)
    dur = info["duration"]
    cuts = scene_cuts(video)
    edges = [0.0] + cuts + [dur]
    shots = [round(b - a, 2) for a, b in zip(edges, edges[1:]) if b - a > 0.15]
    gaps = speech_gaps(video)
    out = {
        "file": Path(video).name,
        "duration": round(dur, 2),
        "fps": round(info["fps"], 3),
        "size": f"{info['width']}x{info['height']}",
        "cuts": len(cuts),
        "cuts_per_min": round(len(cuts) / (dur / 60), 1) if dur else 0,
        "shot_sec": {
            "n": len(shots),
            "min": min(shots) if shots else 0,
            "median": round(st.median(shots), 2) if shots else 0,
            "mean": round(st.fmean(shots), 2) if shots else 0,
            "max": max(shots) if shots else 0,
            "p80": round(sorted(shots)[int(len(shots) * 0.8)], 2) if shots else 0,
        },
        # kurgu temposu nerede hizlaniyor: acilis / orta / kapanis sahne sureleri
        "tempo": {k: round(st.median(v), 2) if v else 0 for k, v in (
            ("open", [b - a for a, b in zip(edges, edges[1:]) if b <= dur * 0.2]),
            ("mid", [b - a for a, b in zip(edges, edges[1:]) if dur * 0.2 < b <= dur * 0.8]),
            ("close", [b - a for a, b in zip(edges, edges[1:]) if b > dur * 0.8]))},
        "longest_shot": max(shots) if shots else 0,
        "black_frames": [(round(a, 2), round(b, 2)) for a, b in black_frames(video)],
        "speech_gaps": len(gaps),
        "gap_sec_median": round(st.median([b - a for a, b in gaps]), 2) if gaps else 0,
        "silence_ratio": round(sum(b - a for a, b in gaps) / dur, 3) if dur else 0,
    }
    if transcribe:
        from src.transcriber import transcribe as tr
        data = tr(video, model_name="small")
        out["language"] = data["language"]
        out["segments"] = [{"t": round(s["start"], 1), "d": round(s["end"] - s["start"], 1),
                            "text": s["text"]} for s in data["segments"]]
    return out


def main():
    try:                                   # Windows konsolu cp1254: emoji basarken patlamasin
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    p = argparse.ArgumentParser(description="Referans vlogun kurgu ritmini cikarir")
    p.add_argument("path", help="video ya da klasor")
    p.add_argument("--transcribe", action="store_true", help="Whisper ile metni de cikar")
    p.add_argument("-o", "--out", help="JSON raporu yazilacak dosya")
    args = p.parse_args()

    target = Path(args.path).expanduser()
    files = ([f for f in sorted(target.iterdir()) if f.suffix.lower() in VID_EXT]
             if target.is_dir() else [target])
    if not files:
        sys.exit(f"{target} icinde video yok.")

    report = [analyze(f, args.transcribe) for f in files]
    text = json.dumps(report, ensure_ascii=False, indent=2)
    print(text)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")


if __name__ == "__main__":
    main()
