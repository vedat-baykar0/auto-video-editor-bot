"""Otonom kurgu hatti: transkript -> (AI highlight) -> sessizlik kesimi -> fellik altyazi -> tek gecis render.

Kullanim:
    python main.py                                  # input_videos'taki en yeni video, youtube modu
    python main.py "D:/videolar/vlog.mp4"           # 1 GB+ dosya, yerinde islenir (kopyalanmaz)
    python main.py "D:/YOUTUBE" --mode insta       # KLASOR: tum medya dikey birlestirilip kurgulanir
    python main.py "D:/videolar/vlog.mp4" --mode insta
    python main.py --mode insta --highlight-sec 45 --ollama-model mistral

Cikti: output_videos/<ad>_edited.mp4 (youtube) veya _insta.mp4 (dikey, <=60 sn).
stdout son satiri JSON rapor, basari = cikis kodu 0.
"""
import argparse
import gc
import json
import sys
import time
import traceback
from pathlib import Path

from src import config
from src.ai_analyzer import pick_highlights
from src.cutter import pick_zoom_clips, render
from src.ffmpeg_utils import align_frames, detect_black, pick_encoder, probe
from src.merger import collect, merge
from src.silence import (build_keep_ranges, detect_pauses, detect_silences, intersect,
                         prune_transcript, remap_words, snap_to_gaps, snap_to_pauses,
                         subtract)
from src.subtitles import clean_words, hot_clips, repeat_spans, write_ass
from src.transcriber import transcribe

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".avi", ".webm", ".m4v", ".mts", ".flv"}
MODES = ("youtube", "insta")


def pick_input(given):
    if given:
        path = Path(given).expanduser()
        if not path.is_absolute() and not path.exists():
            path = config.INPUT_DIR / given
        if not path.is_file():
            raise FileNotFoundError(f"Video bulunamadi: {given}")
        if path.suffix.lower() not in VIDEO_EXT:
            raise ValueError(f"Desteklenmeyen uzanti: {path.suffix} ({path.name})")
        return path.resolve()
    candidates = [p for p in config.INPUT_DIR.glob("*") if p.suffix.lower() in VIDEO_EXT]
    if not candidates:
        raise FileNotFoundError(f"{config.INPUT_DIR} bos. Isleyecek video yok.")
    return max(candidates, key=lambda p: p.stat().st_mtime).resolve()


def is_folder_input(args):
    given = Path(args.input).expanduser() if args.input else None
    return bool(given and given.is_dir())


def prepare_input(args, say, detail=None):
    """Girdi klasorse: icindeki tum medyayi dikey tek videoda birlestirir.

    (video_yolu, merged_rapor|None, cikti_adi_koku) dondurur.
    """
    given = Path(args.input).expanduser() if args.input else None
    if not (given and given.is_dir()):
        video = pick_input(args.input)
        return video, None, video.stem

    files = collect(given)
    if not files:
        raise FileNotFoundError(f"{given} icinde resim/video yok.")
    merged_path = config.TEMP_DIR / f"{given.name}_merged.mp4"
    sub = detail or say
    info = merge(given, merged_path, img_sec=args.img_sec,
                 on_progress=lambda pct, sec: sub(f"birlestirme %{pct}"),
                 on_stage=sub)
    say(f"Birlestirildi: {info['files']} dosya / {info['duration']:.0f} sn")
    if info["skipped"]:
        say(f"Atlanan bozuk dosya: {', '.join(info['skipped'])}")
    return merged_path.resolve(), {"folder": str(given), "files": [f.name for f in files],
                                   "skipped": info["skipped"],
                                   "duration": info["duration"]}, given.name


def resolve_model(args, duration):
    if args.model:
        return args.model
    if config.AUTO_DOWNSHIFT and duration > config.LONG_VIDEO_SEC:
        return config.WHISPER_MODEL_LONG
    return config.WHISPER_MODEL


def out_name(stem, mode):
    return config.OUTPUT_DIR / f"{stem}_{'insta' if mode == 'insta' else 'edited'}.mp4"


def cleanup(video):
    """Ara dosyalari siler; kaynak video temp icinde olsa bile ona dokunmaz."""
    for f in config.TEMP_DIR.glob(f"{video.stem}*"):
        if f.resolve() == video:
            continue
        try:
            f.unlink()
        except OSError:
            pass


def process(args, on_progress=None):
    """Tek videoyu uctan uca isler ve rapor sozlugu dondurur."""
    def say(msg):
        if on_progress:
            try:
                on_progress(msg)
            except Exception:
                pass

    t0 = time.time()
    mode = args.mode if args.mode in MODES else "youtube"
    vertical = args.vertical if args.vertical is not None else (mode == "insta")
    folder_mode = is_folder_input(args)
    use_ai = mode == "insta" or args.highlight

    # --- adim plani: her asama Telegram'da "Adim i/N" olarak gorunur ---
    plan = []
    if folder_mode:
        plan.append("dikey formata birlestiriliyor")
    plan.append("Ses metne dokuluyor (Whisper)")
    if use_ai:
        plan.append(f"{(args.ollama_model or config.OLLAMA_MODEL)} en iyi kisimlari seciyor")
    if not args.no_cut:
        plan.append("Sessizlikler taraniyor")
    plan.append("FellikFellik altyazilar basiliyor + render")
    cur = [0]

    def step(label):
        if config.GC_EVERY_STEP:
            gc.collect()        # onceki asamanin ara nesneleri (12 dosyalik iste kritik)
        cur[0] += 1
        say(f"Adim {cur[0]}/{len(plan)}: {label}")

    def detail(msg):
        say(f"Adim {cur[0]}/{len(plan)}: {msg}")

    config.TEMP_DIR.mkdir(parents=True, exist_ok=True)
    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    if folder_mode:
        files = collect(Path(args.input).expanduser())
        step(f"{len(files)} dosya {plan[0]}")
    video, merged, stem = prepare_input(args, say, detail=detail)
    out_path = Path(args.output).expanduser() if args.output else out_name(stem, mode)

    original = probe(video)
    duration = original["duration"]
    size_mb = round(video.stat().st_size / 1048576, 1)
    model = resolve_model(args, duration)

    step(f"Ses metne dokuluyor (Whisper:{model}, {duration / 60:.1f} dk / {size_mb} MB)")
    tr = transcribe(video, model_name=model, language=args.lang)
    words = tr["words"]
    detail(f"Transkript hazir: {len(words)} kelime ({tr['language']})")

    # 0) Tekrar temizligi — AI'dan ONCE. Art arda soylenmis ayni kelime/cumlenin
    # ("üsküp üsküp", iki kez soylenen profiterol cumlesi) fazla kopyasinin zaman
    # araligi cikarilir; bu araliklar hem transkriptten (AI tekrari gormez, altyazi
    # tekrari basmaz) hem de secimden dusulur, yani SESTEN de gider.
    dups = [] if args.no_dedupe else repeat_spans(words, tr.get("segments"))
    if dups:
        tr = prune_transcript(tr, dups)
        words = tr["words"]
        detail(f"Tekrar temizligi: {len(dups)} parca / "
               f"{sum(e - s for s, e in dups):.1f} sn sesten de atiliyor")

    # 1) AI yonetmen (sadece insta/highlight modu)
    highlight = None
    spans = [(0.0, duration)]
    if use_ai:
        step(f"{(args.ollama_model or config.OLLAMA_MODEL)} en iyi kisimlari seciyor")
        highlight = pick_highlights(tr, duration, budget=args.highlight_sec,
                                    model=args.ollama_model, on_progress=detail)
        spans = subtract(highlight["ranges"], dups)
        detail(f"Highlight: {len(spans)} parca, {sum(e - s for s, e in spans):.0f} sn "
               f"({highlight['source']})")

    # 2) Sessizlik kesimi (highlight araliklari ile kesisim)
    removed = 0.0
    if args.no_cut:
        keeps = subtract(spans, dups)
    else:
        step("Sessizlikler taraniyor")
        silences = detect_silences(video, args.db, args.min_silence)
        voiced = build_keep_ranges(duration, silences, args.pad)
        keeps = intersect(spans, voiced) or spans
        removed = sum(e - s for s, e in spans) - sum(e - s for s, e in keeps)
        detail(f"{len(silences)} sessizlik, {removed:.1f} sn atiliyor -> {len(keeps)} parca")

    if not keeps:
        raise ValueError("Kesim sonrasi hic goruntu kalmadi; esikleri gevsetin.")

    # 2a) SIYAH KARE KORUMASI: kaynaktaki siyah/patlama kareleri secimden dusulur.
    # Telefon videosunun bas/son bos kareleri, kaynaktaki gecis efektleri ya da bozuk
    # kare buraya kadar gelmisse kurguda "siyah patlama" olarak goruluyordu.
    blacks = [] if args.no_black_guard else detect_black(video)
    if blacks:
        keeps = subtract(keeps, blacks) or keeps
        detail(f"{len(blacks)} siyah aralik ({sum(e - s for s, e in blacks):.2f} sn) atildi")

    # 2b) Kesim noktasi hassasiyeti, uc katman:
    #   (1) snap_to_gaps  : sinir kelimenin ortasina denk gelmez (hece kopmasi biter),
    #   (2) snap_to_pauses: sinir konusmacinin NEFES boslugunun icine oturur — kurgucu
    #       kesimi hep burada yapar, jump-cut organik hissedilir,
    #   (3) align_frames  : sinirlar kare izgarasina oturur (yarim kare titreme biter).
    keeps = subtract(snap_to_gaps(keeps, words), dups) or keeps
    pauses = []
    if not args.no_pause_snap:
        wav = config.TEMP_DIR / f"{video.stem}.wav"      # transkript asamasindan kalan ses
        pauses = detect_pauses(video, duration, audio=wav)
        snapped = subtract(snap_to_pauses(keeps, pauses), dups)
        if snapped:
            detail(f"{len(pauses)} nefes boslugu; kesimler bosluga oturtuldu")
            keeps = snapped
    keeps = align_frames(keeps, original["fps"], duration) or keeps

    # 3) Altyazi (kesim sonrasi zaman cizgisine tasinmis kelimeler)
    step("FellikFellik altyazilar basiliyor")
    ass_file = None
    if not args.no_subs:
        mapped = remap_words(words, keeps)
        if not mapped:
            raise ValueError("Secilen araliklarda konusma yok; altyazi uretilemedi.")
        dims = config.VERTICAL_SIZE if vertical else (original["width"], original["height"])
        ass_file = write_ass(mapped, video, per_chunk=args.words, dims=dims)
        words = mapped

    # 4) Tek gecis render: jump-cut + (dikey crop) + altyazi gomme
    enc = pick_encoder()
    # zoom sadece vurgulu sahnelerde ve uzun konusmalarda. keeps ORIJINAL zaman
    # cizgisinde oldugu icin kesim sonrasina tasinmis "words" degil tr["words"] veriliyor.
    zooms = {} if args.no_zoom else pick_zoom_clips(keeps, hot_clips(tr["words"], keeps))
    detail(f"Render basliyor ({enc}{', dikey 9:16' if vertical else ''}"
           f"{f', {len(zooms)}/{len(keeps)} klipte zoom' if zooms else ''})")
    final, cut_total = render(video, keeps, out_path, ass_file=ass_file, vertical=vertical,
                              on_progress=lambda pct, sec: detail(f"render %{pct}"),
                              zoom=not args.no_zoom, zooms=zooms)
    gc.collect()

    if not args.keep_temp:
        cleanup(video)
        if merged:
            video.unlink(missing_ok=True)

    final_info = probe(final)
    elapsed = time.time() - t0
    report = {
        "status": "ok",
        "mode": mode,
        "input": str(video),
        "input_size_mb": size_mb,
        "output": str(final),
        "language": tr["language"],
        "whisper_model": model,
        "encoder": enc,
        "vertical": vertical,
        "words": len(words),
        "original_duration": round(duration, 2),
        "final_duration": round(final_info["duration"], 2),
        "removed_silence": round(removed, 2),
        "segments_kept": len(keeps),
        "zoom_clips": len(zooms),
        "pauses": len(pauses),
        "black_cuts": len(blacks),
        "dup_cuts": len(dups),
        "dup_removed_sec": round(sum(e - s for s, e in dups), 2),
        "accent_words": getattr(write_ass, "last_accents", 0) if ass_file else 0,
        "cleaned_words": getattr(clean_words, "removed", 0) if ass_file else 0,
        "elapsed": round(elapsed, 1),
        "elapsed_min": round(elapsed / 60, 1),
    }
    if merged:
        report["merged"] = merged
    if highlight:
        report["highlight"] = {"source": highlight["source"], "note": highlight["note"],
                               "ranges": highlight["ranges"],
                               "flow": highlight.get("phases", []),
                               # modelin dusunce zinciri: hangi parca neden secildi
                               "why": highlight.get("why", []),
                               "clips": len(highlight["ranges"]),
                               "avg_clip": round(sum(e - s for s, e in highlight["ranges"])
                                                 / max(1, len(highlight["ranges"])), 2),
                               "selected": round(cut_total, 2)}
    return report


def build_parser():
    p = argparse.ArgumentParser(description="Otonom fellik kurgu hatti (Whisper + Ollama + FFmpeg)")
    p.add_argument("input", nargs="?", help="video ya da KLASOR yolu (bos = input_videos'taki en yeni)")
    p.add_argument("-o", "--output", help="cikti mp4 yolu")
    p.add_argument("--mode", default="youtube", choices=MODES, help="youtube = tam video, insta = AI highlight + dikey")
    p.add_argument("--model", default=None, help="whisper modeli (bos = otomatik)")
    p.add_argument("--lang", default=config.LANGUAGE, help="dil kodu, or. tr")
    p.add_argument("--db", type=float, default=config.SILENCE_DB, help="sessizlik esigi dB")
    p.add_argument("--min-silence", type=float, default=config.SILENCE_MIN, help="min sessizlik sn")
    p.add_argument("--pad", type=float, default=config.SILENCE_PAD, help="kesim nefes payi sn")
    p.add_argument("--words", type=int, default=config.WORDS_PER_CHUNK, help="altyazida kelime/blok")
    p.add_argument("--highlight", action="store_true", help="youtube modunda da AI highlight uygula")
    p.add_argument("--highlight-sec", type=float, default=config.HIGHLIGHT_MAX_SEC, help="highlight ust siniri sn")
    p.add_argument("--ollama-model", default=None, help="ollama modeli (llama3, mistral...)")
    p.add_argument("--vertical", dest="vertical", action="store_true", default=None, help="9:16 dikey cikti")
    p.add_argument("--no-vertical", dest="vertical", action="store_false", help="dikey crop yapma")
    p.add_argument("--no-cut", action="store_true", help="sessizlik kesimini atla")
    p.add_argument("--no-subs", action="store_true", help="altyaziyi atla")
    p.add_argument("--no-zoom", action="store_true", help="jump-cut zoom efektini kapat")
    p.add_argument("--no-black-guard", action="store_true",
                   help="kaynaktaki siyah kareleri secimden dusurme")
    p.add_argument("--no-pause-snap", action="store_true",
                   help="kesimleri nefes bosluguna oturtma (varsayilan: oturt)")
    p.add_argument("--no-dedupe", action="store_true",
                   help="tekrar eden kelime/cumleleri sesten silme (varsayilan: sil)")
    p.add_argument("--img-sec", type=float, default=3.0, help="klasor modunda resim basina sure sn")
    p.add_argument("--keep-temp", action="store_true", help="ara dosyalari silme")
    return p


def main():
    args = build_parser().parse_args()
    try:
        report = process(args, on_progress=lambda m: print(f"[..] {m}", file=sys.stderr, flush=True))
        print(json.dumps(report, ensure_ascii=False))
    except Exception as exc:
        traceback.print_exc()
        print(json.dumps({"status": "error", "type": type(exc).__name__, "message": str(exc),
                          "traceback": traceback.format_exc()[-1500:]}, ensure_ascii=False))
        sys.exit(1)


if __name__ == "__main__":
    main()
