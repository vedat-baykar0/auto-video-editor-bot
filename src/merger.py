"""Klasordeki resim ve videolari isim sirasiyla dikey (9:16) tek mp4'e birlestirir.

Tek ffmpeg gecisi: her girdi siyah zemine sigdirilir (scale+pad), sesi olmayana
sessiz ses eklenir, concat filtresi uc uca ekler.
"""
import gc
import os
from pathlib import Path

from . import config
from .ffmpeg_utils import (FFmpegError, encoder_args, filter_script_args, hwaccel_args,
                           probe, run_progress, version)

IMG_EXT = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
VID_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".mts"}


def collect(folder):
    """Klasordeki gecerli medya dosyalarini isme gore sirali dondurur."""
    folder = Path(folder)
    if not folder.is_dir():
        raise FFmpegError(f"Klasor bulunamadi: {folder}")
    return sorted(p for p in folder.iterdir()
                  if p.is_file() and p.suffix.lower() in IMG_EXT | VID_EXT)


def merge(folder, output, img_sec=3.0, fps=30, size=None, on_progress=None, on_stage=None):
    w, h = size or config.VERTICAL_SIZE
    files, skipped = [], []
    def stage(msg):
        if on_stage:
            try:
                on_stage(msg)
            except Exception:
                pass

    candidates = collect(folder)
    stage(f"{len(candidates)} dosya taraniyor (ffprobe)")
    for n, f in enumerate(candidates, 1):
        img = f.suffix.lower() in IMG_EXT
        stage(f"Dosya {n}/{len(candidates)} okunuyor: {f.name}")
        try:
            info = probe(f)
        except FFmpegError:
            skipped.append(f.name)          # bozuk/okunamayan dosya isi kirmasin
            continue
        # Goruntu akisinin suresi (yoksa kapsayici): ses goruntuden uzunsa fazlasi
        # kirpilir, boylece ne siyah kare ne de donmus kare olusur.
        dur = img_sec if img else (info.get("vduration") or info["duration"])
        if dur <= 0.05:
            skipped.append(f.name)
            continue
        files.append((f, img, dur, bool(info["has_audio"]) and not img))
        if n % 4 == 0:
            gc.collect()                 # 12 dosyalik taramada probe ciktilari birikmesin
    if not files:
        raise FFmpegError(f"{folder} icinde islenebilir resim/video yok.")

    # -hwaccel girdi BASINA bir secenek: her video girdisinin onune konur.
    # Girdi sayisi esigi gecerse hwaccel_args bos doner -> CPU decode (VRAM korumasi).
    hw = hwaccel_args(len(files))
    inputs, graph, segments, total, idx = [], [], [], 0.0, 0
    for f, img, dur, has_audio in files:
        if img:
            inputs += ["-loop", "1", "-t", f"{dur:.3f}", "-i", str(f)]
        else:
            inputs += [*hw, "-i", str(f)]
        v = idx
        idx += 1
        # SIYAH KARE KORUMASI — concat filtresi bir segmentin ses ve goruntu
        # uzunluklari farkliysa KISA olani doldurur: videoyu SIYAH kareyle, sesi
        # sessizlikle. Gecislerdeki siyah patlamalarin asil kaynagi buydu (telefon
        # videolarinda ses genelde goruntuden 20-80 ms uzun olur).
        # Cozum: her segmentin iki akisini da tam ayni sureye (dur) sabitlemek.
        #   video: tpad=stop_mode=clone -> eksik kalirsa SON KAREYI kopyalar (siyah degil),
        #          sonra trim ile tam dur'a kirpilir,
        #   ses  : apad -> eksigi sessizlikle tamamlar, atrim ile tam dur'a kirpilir.
        # Boylece concat'in dolgu yapmasina hic gerek kalmaz.
        graph.append(f"[{v}:v]scale={w}:{h}:force_original_aspect_ratio=decrease,"
                     f"pad={w}:{h}:-1:-1:color=black,setsar=1,fps={fps},format=yuv420p,"
                     f"tpad=stop_mode=clone:stop_duration=0.5,"
                     f"trim=duration={dur:.3f},setpts=PTS-STARTPTS[v{v}]")
        if has_audio:
            graph.append(f"[{v}:a]aresample=48000:async=1:first_pts=0,"
                         f"aformat=sample_fmts=fltp:channel_layouts=stereo,"
                         f"apad,atrim=duration={dur:.3f},asetpts=PTS-STARTPTS[a{v}]")
            audio = f"[a{v}]"
        else:
            inputs += ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
            graph.append(f"[{idx}:a]apad,atrim=duration={dur:.3f},asetpts=PTS-STARTPTS[a{v}]")
            audio = f"[a{v}]"
            idx += 1
        segments.append(f"[v{v}]{audio}")
        total += dur
    graph.append("".join(segments) + f"concat=n={len(files)}:v=1:a=1[vo][ao]")

    config.TEMP_DIR.mkdir(parents=True, exist_ok=True)
    script = config.TEMP_DIR / "merge_filter.txt"
    script.write_text(";\n".join(graph), encoding="utf-8")

    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    # Cok girdili concat'te donma onlemleri: filtre thread'i sinirli, mux kuyrugu buyuk,
    # ara dosya oldugu icin hizli encoder ayari (nvenc p1 / x264 ultrafast).
    threads = max(2, min(8, (os.cpu_count() or 4) // 2))
    stage(f"FFmpeg concat basliyor: {len(files)} parca / {total:.0f} sn"
          f" ({'GPU decode' if hw else 'CPU decode (VRAM korumasi)'}, {threads} thread)")
    run_progress(["ffmpeg", "-y", "-fflags", "+genpts", *inputs,
                  *filter_script_args(script),
                  "-map", "[vo]", "-map", "[ao]",
                  "-threads", str(threads), "-filter_complex_threads", str(threads),
                  "-max_muxing_queue_size", "4096",
                  *(["-fps_mode", "cfr"] if version()[0] >= 5 else ["-vsync", "cfr"]),
                  *encoder_args(fast=True),
                  "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(output)],
                 total_sec=total, on_progress=on_progress, stall_sec=420)
    script.unlink(missing_ok=True)
    del inputs, graph, segments
    gc.collect()
    return {"status": "ok", "output": str(output), "files": len(files),
            "skipped": skipped, "duration": round(total, 2)}
