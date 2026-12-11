"""Tek gecislik ffmpeg render: sec (jump-cut) -> dikey crop -> ASS altyazi gom.

1 GB / 30 dk dosyalarda moviepy yerine saf ffmpeg kullanilir: tek decode,
tek encode, RAM'de video tutmaz.
"""
import gc
import os
from pathlib import Path

from . import config
from .ffmpeg_utils import (encoder_args, filter_script_args, hwaccel_args, probe,
                           run_progress, splice_guard_expr, version)


def _select_expr(keeps):
    return "+".join(f"between(t,{s},{e})" for s, e in keeps)


def pick_zoom_clips(keeps, hot=None):
    """Hangi klip ne kadar push-in alacak: {klip_index: faktor}. Hepsi 1.0 USTU.

    Zoom her klipte YOK. Sadece iki durumda uygulanir:
      - hot: icinde vurgulu/kilit kelime gecen sahneler (altyazi motorundan gelir),
      - ZOOM_LONG_SEC ustu uzun konusmalar (sabit kadrajda kamera olu kalmasin).
    Ust uste iki klibe asla uygulanmaz; toplam oran ZOOM_MAX_RATIO ile sinirlidir.
    Boylece jump-cut hissi profesyonelce verilir, video "surekli zoomlayan" amator
    gorunume girmez. Zoom-out (pull-out) kullanilmaz: gorus alani daralip genisledikce
    kesim yerleri sirityor.
    """
    if not getattr(config, "ZOOM_ENABLED", False) or len(keeps) < 2:
        return {}
    hot = set(hot or ())
    steps = config.ZOOM_STEPS
    long_sec = getattr(config, "ZOOM_LONG_SEC", 4.5)
    limit = max(1, int(len(keeps) * getattr(config, "ZOOM_MAX_RATIO", 0.5)))

    out, prev = {}, -2
    for i, (s, e) in enumerate(keeps):
        dur = e - s
        if dur < config.ZOOM_MIN_CLIP or i - prev < 2 or len(out) >= limit:
            continue
        if i not in hot and dur < long_sec:
            continue
        out[i] = steps[len(out) % len(steps)]
        prev = i
    return out


def _zoom_expr(keeps, zooms):
    """Kesim SONRASI zaman cizgisinde klip basina zoom ifadesi (zoompan z=...).

    select+setpts sonrasi klipler uc uca gelir; her klibin yeni baslangici
    kendinden oncekilerin sureleri toplamidir.
    """
    terms, off = [], 0.0
    for i, (s, e) in enumerate(keeps):
        dur = e - s
        z = zooms.get(i)
        if z and dur > 0.05:
            # klip boyunca 1.0 -> z push-in. Rampa KOSINUS ease-in-out:
            # (1-cos(pi*t))/2 -> hareket durgun baslar, ortada hizlanir, sonda yumusakca
            # durur. sqrt rampasi klibin ilk karesinde aniden firliyordu; lineer rampa
            # ise makine gibi hissettiriyordu. Referans videolardaki kamera hissi bu.
            win = f"between(in_time,{off:.3f},{off + dur:.3f})"
            ramp = f"(1-cos(PI*min(1,(in_time-{off:.3f})/{dur:.3f})))/2"
            terms.append(f"{win}*{z - 1:.4f}*{ramp}")
        off += dur
    return "1+" + "+".join(terms) if terms else None


def build_filter(keeps, ass_name=None, vertical=False, dims=None, fps=30.0, zooms=None):
    expr = _select_expr(keeps)
    # fps SELECT'TEN ONCE: telefon videolari degisken kare hizlidir (VFR). select+setpts
    # VFR akista kare damgalarini kaydiriyor; ses sabit hizda devam ettigi icin kesimde
    # birkac yuz ms'lik ses/goruntu kaymasi ve sinirda siyah/tekrar kare olusuyordu.
    # fps filtresi akisi once sabit kare izgarasina (CFR) oturtur, align_frames ile
    # hesaplanan sinirlar da tam o izgaraya denk gelir.
    vchain = [f"fps=fps={fps:.5f}", f"select='{expr}'", "setpts=N/FRAME_RATE/TB"]
    if vertical:
        w, h = config.VERTICAL_SIZE
        vchain += [f"crop='min(iw,ih*9/16)':ih", f"scale={w}:{h}:flags=lanczos", "setsar=1"]
    else:
        w, h = dims or config.VERTICAL_SIZE

    # Zoom altyazidan ONCE: yazilar buyuyup bulaniklasmasin.
    zexpr = _zoom_expr(keeps, zooms or {})
    if zexpr:
        # Push-in merkezi tam ortada degil, hafif yukarida (ZOOM_ANCHOR_Y): dikey
        # vlogda yuz ust ucte durur, tam ortadan zoomlayinca cene/alin kirpiliyor.
        ay = getattr(config, "ZOOM_ANCHOR_Y", 0.42)
        vchain.append(f"zoompan=z='{zexpr}':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)*{ay}'"
                      f":d=1:s={int(w)}x{int(h)}:fps={fps:.5f}")
    if ass_name:
        vchain.append(f"ass={ass_name}")
    # asetpts=N/SR/TB sesi ornek sayisindan yeniden kurar (bosluk/ustuste binme olmaz),
    # aresample first_pts=0 ile ses tam 0'dan baslar: ses-goruntu jilet gibi ayni anda keser.
    achain = [f"aselect='{expr}'", "asetpts=N/SR/TB", "aresample=async=1:first_pts=0"]
    # Kesim noktasindaki splice 'tik' sesi: ses 20 ms kisilip geri acilir (goruntu sabit).
    if (guard := splice_guard_expr(keeps)):
        # volume ifadesi SES KARESI basina bir kez hesaplanir; varsayilan kare (~23 ms)
        # 20-30 ms'lik duck'tan uzun oldugu icin kisma bazen hic denk gelmiyordu.
        # asetnsamples ile kareyi 256 ornege (~6 ms) indirip rampayi puruzsuz yapiyoruz.
        achain += ["asetnsamples=n=256:p=0", f"volume=volume='{guard}':eval=frame"]
    return ("[0:v]" + ",".join(vchain) + "[vout];\n"
            "[0:a]" + ",".join(achain) + "[aout]")


def render(video, keeps, out_path, ass_file=None, vertical=False, on_progress=None,
           zoom=True, zooms=None):
    """keeps araliklarini birlestirip (varsa altyaziyi gomerek) out_path'e yazar."""
    video, out_path = Path(video).resolve(), Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path = out_path.resolve()
    if not keeps:
        raise ValueError("Render icin aralik yok; esikleri gevsetin.")

    info = probe(video)
    total = sum(e - s for s, e in keeps)
    # ASS yolunu ffmpeg filtresine Windows'ta kacirmak sorunlu: ass dosyasinin
    # klasorunde calisip sadece dosya adini veriyoruz.
    workdir = Path(ass_file).resolve().parent if ass_file else config.TEMP_DIR
    workdir.mkdir(parents=True, exist_ok=True)
    if zooms is None:
        zooms = pick_zoom_clips(keeps) if zoom else {}
    script = workdir / f"{out_path.stem}_filter.txt"
    script.write_text(build_filter(keeps, Path(ass_file).name if ass_file else None, vertical,
                                   dims=(info["width"], info["height"]), fps=info["fps"],
                                   zooms=zooms),
                      encoding="utf-8")

    # Tek girdi: GPU decode VRAM'i sismeden hiz kazandirir. Thread'ler sinirli ki
    # 12 dosyalik is sonrasi RAM/VRAM bir anda tavan yapmasin.
    threads = max(2, min(8, (os.cpu_count() or 4) // 2))
    # -fps_mode cfr + -r: cikti sabit kare hizinda, kare dusurme/ekleme kararini muxer
    # degil filtre verir. -shortest: ses goruntuden milisaniyelerce uzun kalirsa sonda
    # donmus/siyah kare birakmaz. +genpts: bozuk damgali girdide PTS yeniden uretilir.
    args = ["ffmpeg", "-y", "-fflags", "+genpts", *hwaccel_args(1), "-i", str(video),
            *filter_script_args(script),
            "-map", "[vout]", "-map", "[aout]",
            "-threads", str(threads), "-filter_complex_threads", str(threads),
            "-max_muxing_queue_size", "2048",
            *encoder_args(), "-pix_fmt", "yuv420p",
            *(["-fps_mode", "cfr"] if version()[0] >= 5 else ["-vsync", "cfr"]),
            "-r", f"{info['fps']:.5f}", "-shortest",
            "-c:a", "aac", "-b:a", "160k", "-ac", "2",
            "-movflags", "+faststart", str(out_path)]
    try:
        run_progress(args, total_sec=total, on_progress=on_progress, cwd=str(workdir),
                     stall_sec=600)
    finally:
        if not getattr(config, "KEEP_FILTER_SCRIPT", False):
            try:
                script.unlink()
            except OSError:
                pass
    gc.collect()                     # filtre grafigi + ara nesneler hemen birakilsin
    return out_path, total
