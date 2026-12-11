"""Sessizlik algilama: kesilecek araliklari bulur, tutulacak araliklari ve
kesim sonrasi yeni zaman damgalarini hesaplar."""
import re
from pathlib import Path

from . import config
from .ffmpeg_utils import run, probe

_START = re.compile(r"silence_start:\s*(-?[\d.]+)")
_END = re.compile(r"silence_end:\s*(-?[\d.]+)")


def detect_silences(video, threshold_db=None, min_len=None, duration=None):
    """[(start, end), ...] sessiz araliklar. duration verilirse probe atlanir (wav girdi)."""
    threshold_db = config.SILENCE_DB if threshold_db is None else threshold_db
    min_len = config.SILENCE_MIN if min_len is None else min_len
    duration = probe(video)["duration"] if duration is None else duration

    _, log = run(["ffmpeg", "-i", str(video), "-af",
                  f"silencedetect=noise={threshold_db}dB:d={min_len}",
                  "-f", "null", "-"])

    silences, open_start = [], None
    for line in log.splitlines():
        if (m := _START.search(line)):
            open_start = max(0.0, float(m.group(1)))
        elif (m := _END.search(line)) and open_start is not None:
            silences.append((open_start, min(float(m.group(1)), duration)))
            open_start = None
    if open_start is not None:
        silences.append((open_start, duration))
    return silences


def build_keep_ranges(duration, silences, pad=None, min_keep=0.05):
    """Sessizlikleri (pad kadar nefes payi birakarak) cikarip tutulacak araliklari dondurur."""
    pad = config.SILENCE_PAD if pad is None else pad
    cuts = [(s + pad, e - pad) for s, e in silences if (e - pad) - (s + pad) > 0.05]

    keeps, cursor = [], 0.0
    for s, e in cuts:
        if s - cursor >= min_keep:
            keeps.append((round(cursor, 3), round(s, 3)))
        cursor = max(cursor, e)
    if duration - cursor >= min_keep:
        keeps.append((round(cursor, 3), round(duration, 3)))
    return keeps or [(0.0, round(duration, 3))]


def remap_words(words, keeps):
    """Orijinal kelime zamanlarini kesim sonrasi zaman cizgisine tasir."""
    mapped, offset = [], 0.0
    for s, e in keeps:
        mapped.append((s, e, offset))
        offset += e - s

    out = []
    for w in words:
        for s, e, new_start in mapped:
            if w["end"] > s and w["start"] < e:
                ws, we = max(w["start"], s), min(w["end"], e)
                if we - ws < 0.01:
                    continue
                out.append({**w, "start": round(new_start + ws - s, 3),
                            "end": round(new_start + we - s, 3)})
                break
    return out


def intersect(ranges_a, ranges_b, min_len=0.05):
    """Iki aralik listesinin kesisimi; highlight araliklari ile sessizlik kesimini birlestirir."""
    out = []
    for a0, a1 in ranges_a:
        for b0, b1 in ranges_b:
            s, e = max(a0, b0), min(a1, b1)
            if e - s >= min_len:
                out.append((round(s, 3), round(e, 3)))
    return sorted(out)


def subtract(ranges, cuts, min_len=0.25):
    """ranges'ten cuts araliklarini cikarir; parcalanan araliklar bolunerek doner.

    Tekrarlanan cumleleri hem goruntuden hem sesten atmak icin kullanilir: secim
    araliklarindan tekrarin araligi dusulur, kalan parcalar yine zaman sirasindadir.
    """
    if not cuts:
        return ranges
    out = []
    for s, e in ranges:
        pieces = [(s, e)]
        for c0, c1 in cuts:
            nxt = []
            for p0, p1 in pieces:
                if c1 <= p0 or c0 >= p1:
                    nxt.append((p0, p1))
                    continue
                if p0 < c0:
                    nxt.append((p0, c0))
                if c1 < p1:
                    nxt.append((c1, p1))
            pieces = nxt
        out += [(round(a, 3), round(b, 3)) for a, b in pieces if b - a >= min_len]
    return sorted(out)


def prune_transcript(transcript, cuts):
    """Atilan araliklardaki kelime ve segmentleri transkriptten de siler.

    AI yonetmen tekrari hic gormesin diye secimden ONCE uygulanir; ayrica altyazi
    bu temiz kelime listesinden uretilir, boylece ses-altyazi birebir ortusur.
    """
    if not cuts:
        return transcript

    def dropped(s, e):
        mid = (s + e) / 2
        return any(c0 <= mid <= c1 for c0, c1 in cuts)

    words = [w for w in transcript.get("words") or [] if not dropped(w["start"], w["end"])]
    segments = []
    for g in transcript.get("segments") or []:
        if dropped(g["start"], g["end"]):
            continue
        inner = [w["word"] for w in words if w["end"] > g["start"] and w["start"] < g["end"]]
        segments.append({**g, "text": " ".join(inner).strip() or g["text"]})
    return {**transcript, "words": words, "segments": segments}


def snap_to_gaps(keeps, words, pad=None, tol=None):
    """Kesim noktalarini konusma bosluguna milisaniye hassasiyetiyle tasir.

    Jump-cut kelimenin ortasina denk gelirse hece kopuyor ve amator duruyor.
    Baslangic, icine dustugu kelimenin basindan pad kadar once; bitis, icine
    dustugu kelimenin sonundan pad kadar sonraya cekilir. tol'dan fazla kaydirma
    yapilmaz (secilen cumleden tasmamak icin).
    """
    if not words or not getattr(config, "GAP_SNAP", True):
        return keeps
    pad = getattr(config, "GAP_PAD", 0.06) if pad is None else pad
    tol = getattr(config, "GAP_TOLERANCE", 0.5) if tol is None else tol

    out = []
    for s, e in keeps:
        for w in words:
            if w["start"] < s < w["end"] and s - w["start"] <= tol:
                s = max(0.0, w["start"] - pad)            # kelimenin basina don
            if w["start"] < e < w["end"] and w["end"] - e <= tol:
                e = w["end"] + pad                        # kelimeyi tamamla
            if w["start"] > e:
                break
        if e - s > 0.2:
            out.append((round(s, 3), round(e, 3)))
    return out


def detect_pauses(video, duration, audio=None):
    """Nefes/duraklama bosluklari: [(start, end), ...].

    Sessizlik kesiminden tek farki esikler: PAUSE_DB daha hassas (-38 dB), PAUSE_MIN
    ise 60 ms gibi cok kisa bosluklari da yakalar. Bu araliklar KESILMEZ; jump-cut'in
    uzerine OTURACAGI yerler olarak kullanilir. Profesyonel kurgucu kesimi hicbir zaman
    sesin ortasinda yapmaz, konusmacinin nefes aldigi mikro boslukta yapar.

    Transkript asamasindan kalan 16 kHz mono wav varsa (audio) onun uzerinden okunur:
    videoyu yeniden decode etmeye gerek kalmaz.
    """
    src = Path(audio) if audio and Path(audio).exists() else video
    return detect_silences(src, getattr(config, "PAUSE_DB", -38.0),
                           getattr(config, "PAUSE_MIN", 0.06), duration=duration)


def snap_to_pauses(keeps, pauses, tol=None):
    """Klip sinirlarini en yakin nefes boslugunun ICINE tasir — organik jump-cut.

    Kesim sinirlari cumle/kelime sinirina oturtulsa bile sesin tam uzerine denk
    gelebiliyor: parcanin basinda kelimenin ilk hecesi patliyor, sonunda son hece
    makasliyor; ayrica iki parca birlesince dalga formu sicrayip 'tik' sesi veriyor.
    Burada klip BASI, icine dustugu/en yakin boslugun SONUNA (sesten PAUSE_LEAD kadar
    once), klip SONU ise boslugun BASINA (son kelimeden PAUSE_TAIL kadar sonra)
    cekilir. Sinir en fazla PAUSE_TOL kadar kaydirilir, parcalar kisalmaz/cakismaz.
    """
    if not pauses or not keeps or not getattr(config, "PAUSE_SNAP", True):
        return keeps
    tol = getattr(config, "PAUSE_TOL", 0.35) if tol is None else tol
    lead = getattr(config, "PAUSE_LEAD", 0.05)
    tail = getattr(config, "PAUSE_TAIL", 0.09)

    def near(t, edge):
        """t'ye tol icinde olan bosluklardan en yakininin hedef noktasi (yoksa None)."""
        best, dist = None, tol
        for p0, p1 in pauses:
            if p1 - p0 < 0.02:
                continue
            # klip basi icin boslugun SONU, klip sonu icin boslugun BASI hedeftir
            target = max(p0, p1 - lead) if edge == "in" else min(p1, p0 + tail)
            if p0 - tol <= t <= p1 + tol and abs(target - t) <= dist:
                best, dist = target, abs(target - t)
        return best

    out, prev_end = [], 0.0
    for s, e in keeps:
        ns, ne = near(s, "in"), near(e, "out")
        s = max(prev_end, ns) if ns is not None else s
        e = ne if ne is not None and ne > s + 0.2 else e
        if e - s > 0.2:
            out.append((round(s, 3), round(e, 3)))
            prev_end = e
    return out
