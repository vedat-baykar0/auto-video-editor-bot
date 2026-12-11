import collections
import json
import re
import shutil
import subprocess
import threading
import time


class FFmpegError(RuntimeError):
    pass


def _bin(name):
    path = shutil.which(name)
    if not path:
        raise FFmpegError(f"{name} PATH'te bulunamadi. FFmpeg kurulu olmali.")
    return path


def run(args, cwd=None, timeout=None):
    """ffmpeg/ffprobe calistirir, stderr'i dondurur. timeout = donma koruması."""
    cmd = [_bin(args[0]), *args[1:]]
    if args[0] == "ffmpeg":
        cmd.insert(1, "-nostdin")
    try:
        proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                              errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise FFmpegError(f"{args[0]} {timeout} sn icinde bitmedi (donma), surec olduruldu.")
    if proc.returncode != 0:
        raise FFmpegError(f"{args[0]} hata verdi (kod {proc.returncode}):\n{proc.stderr[-2000:]}")
    return proc.stdout, proc.stderr


def probe(video):
    """Video icin {duration, width, height, fps, has_audio} dondurur."""
    out, _ = run(["ffprobe", "-v", "error", "-show_entries",
                  "format=duration:stream=codec_type,width,height,r_frame_rate,duration",
                  "-of", "json", str(video)])
    data = json.loads(out)
    streams = data.get("streams", [])
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not video_stream:
        raise FFmpegError(f"Video akisi yok: {video}")
    num, _, den = video_stream.get("r_frame_rate", "30/1").partition("/")
    den = float(den or 1) or 1.0
    # vduration = GORUNTU akisinin suresi. Kapsayici suresi ses ve goruntunun uzun
    # olanini verir; telefon videolarinda ses 0.3-0.6 sn daha uzun olabiliyor ve bu
    # fark birlestirmede donmus/siyah kareye donusuyordu. Kurgu "goruntuye gore" kesilir.
    try:
        vdur = float(video_stream.get("duration"))
    except (TypeError, ValueError):
        vdur = 0.0
    return {
        "duration": float(data.get("format", {}).get("duration", 0.0)),
        "vduration": vdur,
        "width": int(video_stream.get("width", 0)),
        "height": int(video_stream.get("height", 0)),
        "fps": float(num) / den,
        "has_audio": any(s.get("codec_type") == "audio" for s in streams),
    }


_encoder_cache = None


def pick_encoder():
    """GPU (nvenc/qsv) varsa onu, yoksa libx264'u dondurur. 1 GB+ dosyalarda fark buyuk."""
    global _encoder_cache
    from . import config
    if config.VIDEO_ENCODER:
        return config.VIDEO_ENCODER
    if _encoder_cache:
        return _encoder_cache
    try:
        out, _ = run(["ffmpeg", "-hide_banner", "-encoders"])
    except FFmpegError:
        out = ""
    for cand in ("h264_nvenc", "h264_qsv", "h264_amf"):
        if cand in out:
            _encoder_cache = cand
            break
    else:
        _encoder_cache = "libx264"
    return _encoder_cache


_hwaccel_cache = None


def hwaccel_args(inputs=1):
    """Decode icin GPU hizlandirma argumanlari (-i'den ONCE gelmeli).

    Cok girdili islerde (12 dosyalik klasor) her girdi ayri decode oturumu acar;
    RTX 4060'in VRAM'i sismesin diye HWACCEL_MAX_INPUTS ustunde CPU decode'a doner.
    Frame'ler sistem RAM'ine indirilir (-hwaccel_output_format verilmez), boylece
    zoompan/ass/scale gibi CPU filtreleri sorunsuz calisir.
    """
    global _hwaccel_cache
    from . import config
    want = getattr(config, "HWACCEL", "") or ""
    if not want or inputs > getattr(config, "HWACCEL_MAX_INPUTS", 4):
        return []
    if _hwaccel_cache is None:
        try:
            out, _ = run(["ffmpeg", "-hide_banner", "-hwaccels"])
        except FFmpegError:
            out = ""
        avail = {ln.strip() for ln in out.splitlines() if ln.strip()}
        if want == "auto":
            _hwaccel_cache = next((h for h in ("cuda", "d3d11va", "qsv") if h in avail), "")
        else:
            _hwaccel_cache = want if want in avail else ""
    return ["-hwaccel", _hwaccel_cache] if _hwaccel_cache else []


def encoder_args(encoder=None, fast=False):
    """fast=True: ara (temp) dosyalar icin hiz odakli ayar — donma/yavaslama riskini keser."""
    enc = encoder or pick_encoder()
    from . import config
    crf = config.CRF + 3 if fast else config.CRF
    if enc == "libx264":
        preset = "ultrafast" if fast else config.PRESET
        return ["-c:v", "libx264", "-preset", preset, "-crf", str(crf)]
    if enc == "h264_nvenc":
        return ["-c:v", "h264_nvenc", "-preset", "p1" if fast else "p4",
                "-rc", "vbr", "-cq", str(crf), "-b:v", "0"]
    return ["-c:v", enc, "-global_quality", str(crf)]


def run_progress(args, total_sec=None, on_progress=None, cwd=None, stall_sec=900):
    """ffmpeg'i -progress ile calistirir; on_progress(yuzde, saniye) cagirir.

    stderr AYRI THREAD'de bosaltilir: tek thread'de okunursa boru tamponu (64 KB)
    dolar, ffmpeg yazamaz, surec sessizce sonsuza kadar kilitlenir.
    stall_sec boyunca hic ilerleme gelmezse surec oldurulur (zombi is kalmaz).
    """
    cmd = [_bin(args[0]), "-nostdin", "-hide_banner", "-nostats",
           "-progress", "pipe:1", *args[1:]]
    proc = subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, errors="replace", bufsize=1)
    tail = collections.deque(maxlen=80)
    drainer = threading.Thread(target=lambda: tail.extend(proc.stderr), daemon=True)
    drainer.start()

    beat, stalled = [time.time()], []

    def watchdog():
        while proc.poll() is None:
            if time.time() - beat[0] > stall_sec:
                stalled.append(True)
                proc.kill()
                return
            time.sleep(5)

    threading.Thread(target=watchdog, daemon=True).start()

    last = -10.0
    try:
        for line in proc.stdout:
            beat[0] = time.time()
            if not line.startswith("out_time_ms="):
                continue
            try:
                sec = int(line.split("=", 1)[1]) / 1_000_000
            except ValueError:
                continue
            pct = min(99.0, sec / total_sec * 100) if total_sec else 0.0
            if on_progress and (pct - last >= 5 or (not total_sec and sec - last >= 30)):
                last = pct if total_sec else sec
                try:
                    on_progress(round(pct), round(sec, 1))
                except Exception:
                    pass
    finally:
        try:
            proc.stdout.close()
        except OSError:
            pass
        code = proc.wait()
        drainer.join(timeout=5)
        try:
            proc.stderr.close()
        except OSError:
            pass

    stderr = "".join(tail)
    if stalled:
        raise FFmpegError(f"ffmpeg {stall_sec} sn boyunca hic ilerlemedi, donma kabul edilip "
                          f"oldurudu. Son ffmpeg cikisi:\n{stderr[-1500:]}")
    if code != 0:
        raise FFmpegError(f"ffmpeg hata verdi (kod {code}):\n{stderr[-2000:]}")
    return "", stderr


_version_cache = None


def version():
    """(major, minor) ffmpeg surumu; okunamazsa (0, 0)."""
    global _version_cache
    if _version_cache is None:
        try:
            out, _ = run(["ffmpeg", "-version"])
            m = re.search(r"ffmpeg version n?(\d+)\.(\d+)", out)
            _version_cache = (int(m.group(1)), int(m.group(2))) if m else (0, 0)
        except (FFmpegError, ValueError):
            _version_cache = (0, 0)
    return _version_cache


def filter_script_args(path):
    """Filtre grafigini dosyadan okutur. ffmpeg 7+: -/filter_complex, oncesi: -filter_complex_script."""
    flag = "-/filter_complex" if version()[0] >= 7 else "-filter_complex_script"
    return [flag, str(path)]


def align_frames(ranges, fps, duration=None):
    """Kesim sinirlarini kare izgarasina oturtur — milisaniyelik jump-cut hassasiyeti.

    select='between(t,s,e)' her karenin zaman damgasini s/e ile karsilastirir. s veya e
    tam bir kare damgasina denk gelirse ffmpeg kayan nokta yuvarlamasina gore o kareyi
    bazen alir bazen almaz: kesim yerinde yarim kare titreme ya da tekrar eden kare
    olusur. Sinirlari iki kare ARASINA (yarim kare offset) tasiyinca her klip tam sayida
    kare alir, kesim tam istenen karede olur ve ses-goruntu kaymaz.
    """
    from . import config
    if not fps or fps <= 0 or not getattr(config, "FRAME_ALIGN", True):
        return ranges
    step = 1.0 / fps
    out = []
    for s, e in ranges:
        a = max(0.0, (round(s * fps) - 0.5) * step)
        b = (round(e * fps) + 0.5) * step
        if duration:
            b = min(b, duration)
        if b - a >= step:
            out.append((round(a, 5), round(b, 5)))
    return out


def splice_guard_expr(keeps, fade=None):
    """Jump-cut noktalarinda sesi ~20 ms kisip geri acan volume ifadesi (cikti zamani).

    aselect iki parcayi uc uca eklerken dalga formu sicrar: kulakta 'tik/klik' sesi
    olusur ve kurgu amator duyulur. Kesimler nefes bosluguna oturtuldugu icin bu kisa
    duck duyulmaz ama splice tikini tamamen temizler. Goruntuye dokunmaz — sahne
    gecislerinde karartma yapilmaz, bu yalnizca SES tarafidir.

    Donen ifade ucgen cukurlarin toplami: her kesim sinirinda 1 -> 0 -> 1. Sinirlar
    birbirinden uzak oldugu icin cukurlar ortusmez. Kliplerin kesim SONRASI zaman
    cizgisindeki konumu kullanilir (select+setpts sonrasi klipler uc uca gelir).
    """
    from . import config
    fade = getattr(config, "SPLICE_FADE", 0.02) if fade is None else fade
    if not keeps or fade <= 0:
        return None
    bounds, off = [], 0.0
    for s, e in keeps:
        bounds.append(off)
        off += e - s
    bounds.append(off)                       # dosya sonu da yumusak kapanir
    # virgul ffmpeg filtre ayiracidir, ifade icinde kacirilmali: max(0\,...)
    dips = "+".join(rf"max(0\,1-abs(t-{b:.4f})/{fade})" for b in bounds)
    return rf"max(0\,1-({dips}))"


def detect_black(video, min_sec=None, pix_th=None, pad=None):
    """Kaynaktaki siyah kare/patlama araliklari: [(start, end), ...].

    Siyah kareler uc yerden gelir: (1) telefonun cekim basinda/sonunda urettigi bos
    kareler, (2) kaynak videodaki gecis efektleri, (3) concat/decode hatasi. Nereden
    gelirse gelsin kurguya girmemeleri icin bu araliklar secimden DUSULUR — boylece
    filtre tarafinda ne yapildigindan bagimsiz olarak ciktida siyah kare kalmaz.

    pad: araligin iki yanindan ek olarak atilan pay; tam siyah olmayan ara kareler
    (fade'in son/ilk karesi) de boylece disarda kalir.
    """
    from . import config
    if not getattr(config, "BLACK_GUARD", True):
        return []
    min_sec = getattr(config, "BLACK_MIN", 0.04) if min_sec is None else min_sec
    pix_th = getattr(config, "BLACK_TH", 0.10) if pix_th is None else pix_th
    pad = getattr(config, "BLACK_PAD", 0.04) if pad is None else pad

    _, log = run(["ffmpeg", "-i", str(video), "-vf",
                  f"blackdetect=d={min_sec}:pix_th={pix_th}", "-an", "-f", "null", "-"])
    out = []
    for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", log):
        s, e = max(0.0, float(a) - pad), float(b) + pad
        if out and s - out[-1][1] <= 0.05:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((round(s, 3), round(e, 3)))
    return out
