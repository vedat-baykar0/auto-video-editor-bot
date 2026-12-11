"""Klasordeki resim ve videolari dikey (1080x1920) tek mp4'e birlestirir.

Kullanim:
    python merge.py "D:/medya"
    python merge.py "D:/medya" -o output_videos/birlesik.mp4 --img-sec 2.5
"""
import argparse
import json
import sys
from pathlib import Path

from src import config
from src.merger import merge


def main():
    p = argparse.ArgumentParser(description="Resim + videolari dikey tek mp4'e birlestirir")
    p.add_argument("folder", nargs="?", default=str(config.INPUT_DIR), help="medya klasoru")
    p.add_argument("-o", "--output", help="cikti mp4 (bos = output_videos/birlesik_dikey.mp4)")
    p.add_argument("--img-sec", type=float, default=3.0, help="resimlerin ekranda kalma suresi")
    p.add_argument("--fps", type=int, default=30)
    args = p.parse_args()

    out = Path(args.output) if args.output else config.OUTPUT_DIR / "birlesik_dikey.mp4"
    try:
        report = merge(args.folder, out, img_sec=args.img_sec, fps=args.fps,
                       on_progress=lambda pct, sec: print(f"[%{pct}] {sec} sn", file=sys.stderr, flush=True))
        print(json.dumps(report, ensure_ascii=False))
    except Exception as exc:
        print(json.dumps({"status": "error", "message": str(exc)}, ensure_ascii=False))
        sys.exit(1)


if __name__ == "__main__":
    main()
