"""FellikFellik / CapCut tarzi altyazi: 1-2 kelime, parlak sari, kalin stroke,
pop-in animasyonu. Ciktisi ASS dosyasidir (render'da ass filtresi ile gomulur)."""
import re
from difflib import SequenceMatcher
from pathlib import Path

from . import config, editor_rules
from .ffmpeg_utils import probe

_HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: {w}
PlayResY: {h}
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Fellik,{font},{size},{color},{color},{outline_color},&H64000000,-1,0,0,0,100,100,1,0,1,{outline},{shadow},{align},{margin},{margin},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


_FILLER_RE = re.compile(r"(?:e{2,}h?|ı{2,}|i{3,}|hı+m?|m{2,}|ö{2,}|a{3,}|ş{2,})")

_TR_UP = str.maketrans({"i": "İ", "ı": "I"})


def _upper(text):
    return (text.translate(_TR_UP) if config.TR_UPPER else text).upper()


def _ts(t):
    t = max(0.0, t)
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:05.2f}"


_PUNCT = ".,!?:;\"'()[]…-–—"


def _key(word):
    """Karşılaştırma anahtarı: noktalama atılmış, küçük harf."""
    return word.strip(_PUNCT).casefold()


def _is_filler(key):
    """'eee', 'ııı', 'mm', 'şey' gibi takılmalar."""
    return bool(key) and (_FILLER_RE.fullmatch(key) or key in config.FILLER_WORDS)


def _stutter(a, b):
    """Kekeleme mi: biri otekinin basi ('köfteci' / 'köftecisine') ya da ikisi ayni."""
    if a == b:
        return True
    short, long_ = (a, b) if len(a) < len(b) else (b, a)
    return len(short) >= 4 and long_.startswith(short)


def _repeat_runs(keys, n_max=4):
    """Arka arkaya tekrarlanan 1-4 kelimelik obeklerin ILK kopyasini (index, uzunluk) verir.

    Whisper uzun konusmada kelimeyi/obegi iki kez basiyor ("üsküp üsküp köftecisine",
    "ben gerçekten ben gerçekten"). Ilk kopyayi atip ikincisini tutuyoruz: ikinci
    gecisin zaman damgasi sesle daha iyi ortusuyor.
    """
    runs, i, n = [], 0, len(keys)
    while i < n:
        for size in range(min(n_max, (n - i) // 2), 0, -1):
            if all(_stutter(x, y) for x, y in
                   zip(keys[i:i + size], keys[i + size:i + 2 * size])):
                runs.append((i, size))
                i += size                    # ilk kopyanin uzerinden atla
                break
        else:
            i += 1
    return runs


def _drop_repeat_phrases(items, n_max=4):
    """Tekrarlanan obeklerin ilk kopyasini altyazi metninden atar."""
    drop = {j for i, size in _repeat_runs([_key(w["word"]) for w in items], n_max)
            for j in range(i, i + size)}
    return [w for j, w in enumerate(items) if j not in drop]


def _norm_text(text):
    """Cumle karsilastirmasi icin: kucuk harf, noktalama ve dolgu sesleri atilmis."""
    text = re.sub(r"[^\w\sçğıöşüÇĞİÖŞÜ]+", " ", str(text).casefold())
    return " ".join(_FILLER_RE.sub(" ", text).split())


def _contained(na, nb):
    """Kisa cumlenin ne kadari uzun cumlenin icinde: 1.0 = tamamen tekrar.

    Duz benzerlik orani yetmiyor: "Ben gerçekten tam profiterol hastasıyım." ile
    "Ben gerçekten tam bir profiterol hastasıyım, o yüzden tatlıya geçiyoruz."
    orani 0.71'de kaliyor (ikinci cumle uzun oldugu icin), ama birincisi ikincisinin
    TAMAMEN icinde. O yuzden kisa cumlenin eslesen karakter orani olculur; 4+
    karakterlik bloklar sayilir ki rastgele harf eslesmeleri sismesin.
    """
    sm = SequenceMatcher(None, na, nb)
    hit = sum(b.size for b in sm.get_matching_blocks() if b.size >= 4)
    return hit / max(1, min(len(na), len(nb)))


# Anlam karsilastirmasinda sayilmayan islev kelimeleri. Bunlar her cumlede gectigi
# icin benzerlik oranini sisirip gercek tekrari gizliyor.
FUNCTION_WORDS = frozenset((
    "ve", "ile", "de", "da", "ki", "mi", "mu", "bir", "bu", "su", "şu", "o", "cok",
    "çok", "daha", "ama", "fakat", "ancak", "veya", "ya", "yada", "icin", "için",
    "gibi", "kadar", "sonra", "once", "önce", "simdi", "şimdi", "burada", "orada",
    "boyle", "böyle", "oyle", "öyle", "diye", "kendi", "kendine", "kendim", "kendimiz",
    "bende", "bence", "zaten", "tabii", "tabi", "yani", "iste", "işte", "hani",
    "falan", "sey", "şey", "olan", "olarak", "oldu", "olmus", "olmuş", "olmak",
    "var", "yok", "bize", "bana", "sana", "size", "biz", "siz", "ben", "sen",
    "hem", "hep", "her", "butun", "bütün", "tum", "tüm", "bazi", "bazı", "hic", "hiç",
))


def _stems(text, n=5):
    """Cumledeki ICERIK kelimelerinin kokleri (ilk n harf).

    Turkce'de ayni kok farkli eklerle gelir: "formuluyle" / "formulunu" / "formulu".
    Ilk 5 harf koke yakin bir imza verir ve eklerden bagimsiz esleme saglar.
    """
    out = set()
    for w in _norm_text(text).split():
        if len(w) < 4 or w in FUNCTION_WORDS:
            continue
        out.add(w[:n])
    return out


def same_meaning(a, b, ratio=None, min_shared=None):
    """Iki cumle kelime kelime ayni olmasa da AYNI SEYI mi anlatiyor.

    SequenceMatcher bunu yakalamiyor: "Burada da ustam kendi ozel formuluyle..." ile
    "...ustam kendine hazirlamis oldugu formuluyle..." karakter bazinda %50'lerde
    kaliyor ama izleyici ayni cumleyi iki kez duyuyor. Burada islev kelimeleri atilip
    ICERIK koklerinin kapsanma orani olculur: kisa cumlenin kokleri uzun cumlede ne
    kadar geciyorsa o kadar tekrardir (min_shared kadar ortak kok sarti rastgele
    eslesmeleri engeller).
    """
    ratio = getattr(config, "MEANING_RATIO", 0.6) if ratio is None else ratio
    min_shared = getattr(config, "MEANING_MIN", 2) if min_shared is None else min_shared
    sa, sb = _stems(a), _stems(b)
    if len(sa) < min_shared or len(sb) < min_shared:
        return False
    shared = sa & sb
    return len(shared) >= min_shared and len(shared) / min(len(sa), len(sb)) >= ratio


def _dup_sentences(segments, ratio, gap, window=None, ahead=None):
    """Ayni seyi soyleyen cumlelerden eksik olanini atar, aralgini dondurur.

    Eski surum SADECE ardisik iki segmenti kiyasliyordu; araya tek bir segment girince
    ("...hastasıyım." / "Neyse." / "...hastasıyım.") tekrar kaciyordu. Artik her cumle,
    kendinden sonraki DUP_WINDOW saniye icindeki DUP_LOOKAHEAD segmentin hepsiyle
    kiyaslanir. Kazanan daima daha tam/uzun soylenis olur; atilan aralik segment
    sinirinda oldugu icin seste tiklama birakmaz.
    """
    window = getattr(config, "DUP_WINDOW", 30.0) if window is None else window
    ahead = getattr(config, "DUP_LOOKAHEAD", 5) if ahead is None else ahead

    norms = [_norm_text(g["text"]) for g in segments]
    out, dead = [], set()
    for i, a in enumerate(segments):
        if i in dead or len(norms[i]) < 10 or len(norms[i].split()) < 3:
            continue
        for j in range(i + 1, min(i + 1 + ahead, len(segments))):
            if j in dead or segments[j]["start"] - a["end"] > window:
                break
            if len(norms[j]) < 10 or len(norms[j].split()) < 3:
                continue
            if segments[j]["start"] - segments[j - 1]["end"] > gap and j > i + 1:
                continue
            # (1) karakter bazli kapsanma, (2) anlam bazli kok kapsanmasi
            if (_contained(norms[i], norms[j]) < ratio
                    and not same_meaning(norms[i], norms[j])):
                continue
            loser = i if len(norms[i]) <= len(norms[j]) else j
            dead.add(loser)
            out.append((segments[loser]["start"], segments[loser]["end"]))
            if loser == i:
                break
    return out


def _phrase_repeats(words, pad):
    """CUMLE ICI tekrari yakalar: ayni obek bir segmentin icinde iki kez soylenmisse.

    Asil kacis yolu buydu. Whisper iki soylenisi TEK segmentte birlestirince cumle
    bazli kiyaslama hic devreye girmiyor, _repeat_runs ise en fazla 4 kelimelik ve
    birebir ayni obekleri yakaliyor. Araya kelime girmis tekrarlar
    ("Ben gerçekten profiterol hastasıyım. Ben gerçekten TAM BIR profiterol hastasıyım.")
    bu yuzden kurguda kaliyordu.

    Burada 3-8 kelimelik obekler, kendilerinden hemen sonra gelen (araya birkac kelime
    girmesine izin verilen) ayni uzunluktaki obekle SequenceMatcher ile kiyaslanir;
    PHRASE_RATIO ustu benzerlikte ILK kopyanin zaman araligi kesilir. Ekleme/cikarmaya
    toleransli oldugu icin "tam bir" gibi araya giren kelimeler tekrari gizleyemez.
    """
    keys = [_key(w["word"]) for w in words]
    n_min = getattr(config, "PHRASE_MIN", 3)
    n_max = getattr(config, "PHRASE_MAX", 8)
    ratio = getattr(config, "PHRASE_RATIO", 0.75)
    gap = getattr(config, "PHRASE_GAP", 4.0)

    spans, i, total = [], 0, len(keys)
    while i < total:
        hit = None
        for n in range(min(n_max, (total - i) // 2), n_min - 1, -1):
            first = keys[i:i + n]
            if sum(len(k) for k in first) < 9:          # "bir de ki" gibi cok kisa obek
                continue
            for off in range(n, n + 4):                 # ikinci kopya biraz gecikebilir
                second = keys[i + off:i + off + n + 2]
                if len(second) < n:
                    break
                if words[i + off]["start"] - words[i + n - 1]["end"] > gap:
                    break
                if SequenceMatcher(None, first, second).ratio() >= ratio:
                    hit = (i, i + off)
                    break
            if hit:
                break
        if hit:
            a, b = hit
            spans.append((words[a]["start"], max(words[b - 1]["end"],
                                                 words[b]["start"] - pad)))
            i = b                                       # ikinci kopyadan devam et
        else:
            i += 1
    return spans


def _merge_spans(spans, gap=0.05):
    out = []
    for s, e in sorted(spans):
        if out and s - out[-1][1] <= gap:
            out[-1] = (out[-1][0], max(out[-1][1], e))
        else:
            out.append((s, e))
    return [(round(s, 3), round(e, 3)) for s, e in out if e - s > 0.01]


# Ayni ANI iki kez anlatan cumlelerin imzasi: eylem ve ovgu kokleri. "Simdi deneyelim"
# dedikten sonra "Baharatlarini dagittigina gore simdi deneyelim" demek yeni bilgi degil,
# ayni eylemin ikinci cekimidir; insan kurgucu birini atar.
ACTION_ROOTS = (
    "deney", "denem", "deniy", "tadiy", "tadıy", "tadin", "tadın", "tatti", "tattı",
    "isiri", "ısırı", "yiyel", "yiyor", "yedim", "basla", "başla", "geciy",
    "geçiy", "bakin", "bakın", "bakal", "goste", "göste", "acali", "açalı",
    "kesel", "keseli", "dagit", "dağıt",
    # ovgu / tepki
    "guzel", "güzel", "nefis", "harik", "muthi", "müthi", "lezze", "efsan", "bayil",
    "bayıl", "inani", "inanı", "mukem", "mükem", "tadin", "super", "süper",
)


def _actions(text):
    """Metindeki eylem/ovgu koklerinin kumesi."""
    found = set()
    for w in _norm_text(text).split():
        for root in ACTION_ROOTS:
            if w.startswith(root):
                found.add(root[:4])
                break
    return found


def _dish_keys(text):
    """Metinde gecen yemek/mekan kokleri (config.KEY_WORDS) — konu cakismasi denetimi icin."""
    found = set()
    for w in _norm_text(text).split():
        for root in config.KEY_WORDS:
            if w.startswith(editor_rules.stem(root)) and len(root) >= 4:
                found.add(root[:4])
                break
    return found


def same_moment(a, b):
    """Iki cumle AYNI ANI/EYLEMI mi anlatiyor (ikinci cekim / tekrar).

    Uc testten biri yeterli:
      (1) ayni eylem ya da ayni ovgu koku geciyor ("deneyelim" ... "deneyelim"),
      (2) kisa cumlenin TUM icerik kokleri uzun cumlede var ("Simdi deneyelim" ->
          "Baharatlarini dagittigina gore simdi deneyelim"),
      (3) same_meaning: icerik koklerinin kapsanma orani esigi asiyor.
    Ama KONULAR CAKISIYORSA tekrar sayilmaz: "Kofteyi deniyorum" ile "Pilavi da
    deniyorum" ayni eylemi anlatir, farkli yemegi — ikisi de kurguda kalmali.
    """
    da, db = _dish_keys(a), _dish_keys(b)
    if da and db and da != db:
        return False
    sa, sb = _stems(a), _stems(b)
    small = min(len(sa), len(sb)) if sa and sb else 0
    overlap = len(sa & sb) / small if small else 0.0
    if _actions(a) & _actions(b):
        # Ayni eylem koku TEK BASINA yetmez: "Ilk isirigi aliyorum, nefis" ile "Ana
        # yemek tam puan aliyor benden" ayni fiili tasir ama ayni ani anlatmaz. Tekrar
        # sayilmasi icin ya biri KISA bir yeniden soyleyis olmali, ya da iki cumlenin
        # icerigi buyuk olcude ortusmeli.
        if small <= 3 or overlap >= 0.5:
            return True
    if small and small <= 2 and (sa <= sb or sb <= sa):  # kisa cumle tamamen iceride
        return True
    return same_meaning(a, b)


def _clauses(words, gap=None):
    """Kelimeleri konusma molalarina gore IBARELERE boler (noktalama yok, mola var).

    Segment siniri beklemek yetmiyor: Whisper iki soylenisi tek segmente koydugunda
    cumle bazli kiyas hic devreye girmiyordu. Ibare birimi hem segment icini hem
    segmentler arasini ayni mantikla tarar.
    """
    gap = getattr(config, "CLAUSE_GAP", 0.35) if gap is None else gap
    out, cur = [], []
    for i, w in enumerate(words):
        if cur and w["start"] - words[i - 1]["end"] > gap:
            out.append(cur)
            cur = []
        cur.append(i)
    if cur:
        out.append(cur)
    return out


def _action_repeats(words, pad):
    """Ayni eylemi/ovguyu iki kez anlatan ibarelerden ZAYIF olani keser.

    Kazanan, daha cok icerik koku tasiyan (yani daha tam soylenen) ibaredir; esitlikte
    sonraki tutulur, cunku konusmaci genelde ikinci denemede cumleyi tamamlar.
    Kesilen aralik ibare sinirinda oldugu icin seste tiklama birakmaz.
    """
    if len(words) < 4:
        return []
    gap = getattr(config, "ACTION_GAP", 10.0)
    info = []
    for idx in _clauses(words):
        text = " ".join(words[i]["word"] for i in idx)
        info.append({"start": words[idx[0]]["start"], "end": words[idx[-1]]["end"],
                     "text": text, "n": len(_stems(text))})

    spans, dead = [], set()
    for a in range(len(info)):
        if a in dead or not info[a]["text"].strip():
            continue
        for b in range(a + 1, len(info)):
            if b in dead:
                continue
            if info[b]["start"] - info[a]["end"] > gap:
                break
            if not same_moment(info[a]["text"], info[b]["text"]):
                continue
            loser = a if info[a]["n"] <= info[b]["n"] else b
            keeper = b if loser == a else a
            if info[keeper]["n"] < 1:                   # ikisi de bos/dolgu: dokunma
                continue
            dead.add(loser)
            nxt = info[loser + 1]["start"] if loser + 1 < len(info) else None
            end = info[loser]["end"] + pad
            spans.append((info[loser]["start"], min(end, nxt - 0.02) if nxt else end))
            if loser == a:
                break
    return spans


def _inner_action_repeats(words, pad):
    """TEK IBARE ICINDE ayni eylem iki kez geciyorsa ilk soylenisi keser.

    Asil kacis yolu buydu: Whisper iki soylenisi tek segmente ve tek ibareye koydugunda
    ("Simdi deneyelim baharatlarini dagittigina gore simdi deneyelim") ne cumle bazli
    kiyas ne de ibare bazli kiyas devreye giriyordu, cunku karsilastirilacak ikinci bir
    birim yoktu. Burada ibarenin ICINDE ayni eylem koku ikinci kez aranir; bulunursa
    ibarenin basindan ILK soylenisin sonuna kadarki kisim atilir, ikinci (tam) soylenis
    kalir. Kalan kisim icerik tasimiyorsa dokunulmaz.
    """
    spans = []
    for idx in _clauses(words):
        acts = {}
        for pos, i in enumerate(idx):
            key = _key(words[i]["word"])
            for root in ACTION_ROOTS:
                if key.startswith(root):
                    acts.setdefault(root[:4], []).append(pos)
                    break
        for hits in acts.values():
            if len(hits) < 2 or hits[1] - hits[0] < 2:
                continue                                  # bitisik tekrari _repeat_runs atar
            p1 = hits[0]
            head = " ".join(words[i]["word"] for i in idx[:p1 + 1])
            tail = " ".join(words[i]["word"] for i in idx[p1 + 1:])
            sh, st = _stems(head), _stems(tail)
            if len(st) < 2:                               # ikinci soylenis bos: elleme
                continue
            # ayni fiilin iki ayri cumlede gecmesi tekrar degil: ya bas kisim kisa bir
            # yeniden soyleyis olmali ya da iki kisim buyuk olcude ayni seyi soylemeli
            if len(sh) > 3 and len(sh & st) / max(1, min(len(sh), len(st))) < 0.5:
                continue
            dh, dt = _dish_keys(head), _dish_keys(tail)
            if dh and dt and dh != dt:                    # konu degisiyor: tekrar degil
                continue
            a, b = words[idx[0]]["start"], words[idx[p1]]["end"]
            nxt = words[idx[p1 + 1]]["start"]
            spans.append((a, min(b + pad, nxt - 0.02)))
            break                                         # ibare basina bir kesim yeter
    return spans


VOCAL_FILLERS = ("ee", "eee", "eeee", "ii", "iii", "ıı", "ııı", "hmm", "mmm", "ehm",
                 "ımm", "aa", "aaa", "öö", "ööö", "uu", "hıı", "hı")


def _vocal_filler_spans(words, pad=0.02):
    """Sesli duraklamalari ("ııı", "eee") kurgudan atar — CapCut'ta ilk yapilan is.

    Sadece yalin dolgu sesleri kesilir; "yani / iste / sey" gibi kelimeler cumlenin
    icinde akisi tasidigi icin sesten cikarilmaz (altyazidan clean_words atiyor).
    Dolgu sesi ibarenin basinda/sonunda ya da iki yani bosluklu ise kesilir.
    """
    if not getattr(config, "FILLER_CUT", True):
        return []
    spans = []
    for i, w in enumerate(words):
        key = _key(w["word"])
        if key not in VOCAL_FILLERS:
            continue
        before = w["start"] - words[i - 1]["end"] if i else 1.0
        after = words[i + 1]["start"] - w["end"] if i + 1 < len(words) else 1.0
        if before > 0.12 or after > 0.12:
            spans.append((max(0.0, w["start"] - pad), w["end"] + pad))
    return spans


def _outtake_spans(words, pad):
    """KURAL 1 — FIRE REDDI: kamera arkasi / baston alma ibarelerini SESTEN keser.

    Kameramanla konusma ("Yok devam et.", "Calisiyoruz."), cekim hazirligi ve
    baston almalar ("Bir daha alalim.", "Neyse.") videoya girecek bir SUNUM degil,
    coptur; AI'a gitmeden once sesten de atilir.

    Koruma: ibare deger tasiyorsa dokunulmaz — "Pardon, koftesi cok guzel olmus."
    cumlesinde "pardon" dil surcmesidir ama cumle gercek bir yorum tasir, kesilmez.
    """
    if not getattr(config, "OUTTAKE_CUT", True):
        return []
    keep = getattr(config, "OUTTAKE_KEEP", 3)
    spans = []
    for idx in _clauses(words):
        text = " ".join(words[i]["word"] for i in idx)
        kind = editor_rules.is_outtake(text)
        if not kind:
            continue
        # kamera arkasi lafi uzun bir cumlenin icine karismissa (mola yoksa tek ibare
        # olur) kesmek icerik goturur; esigi iki kat tutuyoruz.
        if len(_stems(text)) > (keep if kind == "retake" else keep * 2):
            continue
        spans.append((max(0.0, words[idx[0]]["start"] - pad), words[idx[-1]]["end"] + pad))
    return spans


def repeat_spans(words, segments=None):
    """Tekrarlari SESTEN de atmak icin kesilecek zaman araliklarini dondurur.

    Altyazidan tekrari silmek yetmiyordu: ses hala "üsküp üsküp" diyordu. Burada
    tekrarin ilk/eksik kopyasinin GERCEK zaman araligini cikariyoruz; main.py bu
    araliklari secimden dusurunce tekrar hem goruntuden hem sesten gider.

    Iki katman:
      (1) kelime/obek kekelemesi: bitisik (DEDUPE_GAP icinde) ayni obegin ilk kopyasi,
      (2) cumle tekrari: art arda DUP_RATIO ustu benzer iki segmentten eksik olani.
    """
    if not getattr(config, "DEDUPE_AUDIO", True) or not words:
        return []
    gap, pad = config.DEDUPE_GAP, getattr(config, "DUP_PAD", 0.03)

    spans, keys = [], [_key(w["word"]) for w in words]
    for i, size in _repeat_runs(keys):                     # (1) 1-4 kelimelik kekeleme
        first, nxt = words[i], words[i + size]
        last = words[i + size - 1]
        if nxt["start"] - last["end"] > gap:               # uzak tekrar = gercek vurgu
            continue
        spans.append((first["start"], max(last["end"], nxt["start"] - pad)))

    spans += _phrase_repeats(words, pad)                   # (2) cumle ici obek tekrari
    spans += _action_repeats(words, pad)                   # (3) ayni eylem/ovgu ikinci kez
    spans += _inner_action_repeats(words, pad)             # (3b) AYNI IBARE icinde tekrar
    spans += _vocal_filler_spans(words)                    # (4) "ııı / eee" duraklamalari
    spans += _outtake_spans(words, pad)                    # (4b) KURAL 1: kamera arkasi
    if segments:                                           # (5) cumle bazli tekrar
        spans += _dup_sentences(segments, getattr(config, "DUP_RATIO", 0.72),
                                getattr(config, "DUP_GAP", 6.0))
    return _merge_spans(spans)


def clean_words(words, max_gap=None):
    """Altyaziya basmadan once tekrarlari, kekelemeleri ve dolgu seslerini temizler.

    Uc katman: (1) dolgu sesi / guvenilmez kelime at, (2) bitisik ayni veya kekeleme
    kelimeyi tekile indir, (3) arka arkaya tekrarlanan obekleri at. Ses degismez,
    sadece ekrana basilan metin duzelir.
    """
    if not getattr(config, "CLEAN_WORDS", True):
        return words
    gap = config.DEDUPE_GAP if max_gap is None else max_gap
    min_prob = getattr(config, "MIN_WORD_PROB", 0.0)

    kept = []
    for w in words:
        key = _key(w["word"])
        if not key or _is_filler(key):
            continue
        # Whisper'in cok dusuk guvenle urettigi tek harfli/anlamsiz tokenlar
        if len(key) < 2 and not key.isdigit():
            continue
        if min_prob and w.get("prob", 1.0) < min_prob and not _is_key(key):
            continue
        if kept and w["start"] - kept[-1]["end"] <= gap and _stutter(_key(kept[-1]["word"]), key):
            # kekeleme: daha uzun/tam olan yazimi tut, sureyi birlestir
            better = w if len(key) > len(_key(kept[-1]["word"])) else kept[-1]
            kept[-1] = {**better, "start": kept[-1]["start"],
                        "end": max(kept[-1]["end"], w["end"])}
            continue
        kept.append(w)

    cleaned = _drop_repeat_phrases(kept)
    clean_words.removed = len(words) - len(cleaned)
    return cleaned


def hot_clips(words, keeps):
    """Vurgulu/kilit kelime gecen klip indekslerini dondurur (zoom secimi icin).

    Kelime zamanlari ORIJINAL zaman cizgisinde, keeps ile ayni uzayda olmali.
    """
    hot = set()
    for i, (s, e) in enumerate(keeps):
        for w in words:
            if w["start"] >= e:
                break
            if w["end"] > s and _weight(w["word"]) == 2:
                hot.add(i)
                break
    return hot


def chunk_words(words, per_chunk=None, max_gap=None):
    """Kelimeleri 1-2 kelimelik gorsel bloklara boler; duraksamada blogu kapatir."""
    per_chunk = per_chunk or config.WORDS_PER_CHUNK
    max_gap = config.CHUNK_GAP if max_gap is None else max_gap

    chunks, current = [], []
    for w in words:
        if current and (len(current) >= per_chunk or w["start"] - current[-1]["end"] > max_gap):
            chunks.append(current)
            current = []
        current.append(w)
    if current:
        chunks.append(current)

    return [{"start": c[0]["start"], "end": c[-1]["end"],
             "words": [x["word"] for x in c],
             "text": " ".join(x["word"] for x in c)} for c in chunks]


def _pop(i):
    """Yumusak bounce pop-in: 78% -> 105% -> 100%, ease'li ve donmesiz.

    Eski surum 40%'ten 118%'e sicrayip 94%'e dusuyordu; bu sicrama ekranda sert ve
    amator duruyor. Simdi kelime kucuk bir olcekten cikip hafifce tasiyor ve
    yerine oturuyor. \t'nin ucuncu parametresi accel: 0.6 = hizli baslayip
    yavaslayan (ease-out) buyume, 1.6 = yumusak oturma. Donme (\frz) kaldirildi,
    elle yapilmis CapCut altyazilarinda kelime egilmez.
    """
    if not config.POP_IN:
        return r"{\fad(50,60)}"
    return (r"{\fad(50,70)\fscx78\fscy78"
            r"\t(0,120,0.6,\fscx105\fscy105)"
            r"\t(120,240,1.6,\fscx100\fscy100)}")


def _base_color():
    """Stil renginden (&HAABBGGRR) inline \\c formatini (&HBBGGRR&) uretir."""
    hexpart = config.SUB_COLOR.lstrip("&H").lstrip("&h")
    return f"&H{hexpart[-6:]}&"


def _is_key(clean):
    """Anlam tasiyan kilit kelime mi: yemek/mekan adi ya da urun/marka kokü."""
    low = clean.casefold()
    return any(root in low for root in config.KEY_WORDS)


def _is_emphasis(raw):
    """Vurgulu mu: BUYUK HARF, unlem, fiyat/sayi ya da abartma/yargi kelimesi."""
    clean = raw.strip(_PUNCT)
    if not clean:
        return False
    if len(clean) > 1 and clean.isupper():
        return True
    if raw.endswith("!") or any(ch.isdigit() for ch in clean):
        return True
    return clean.casefold() in config.EMPHASIS_WORDS


def _weight(raw):
    """Kelimenin cumledeki vurgu agirligi: 2 = kesin boyanir, 1 = aday, 0 = boyanmaz.

    Rastgele renk atmak yerine anlama bakiyoruz: yemek/mekan adlari, fiyatlar,
    abartma kelimeleri ve bagirilan kelimeler 2; onlar yoksa cumlenin en uzun
    icerik kelimesi (dolgu/baglac olmayan) 1 puanla aday olur.
    """
    clean = raw.strip(_PUNCT)
    if not clean:
        return 0
    if _is_key(clean) or _is_emphasis(raw):
        return 2
    low = clean.casefold()
    if len(clean) >= 6 and low not in config.STOPWORDS:
        return 1
    return 0


def _colorize(words, i, base, weights):
    """Agirligi 2 olan kelimeleri vurgu rengine boyar; yoksa blokta bir aday secer.

    Tek vurgu rengi var (kirmizi) ve taban sari: CapCut'ta profesyonel duran ikili.
    Bir blokta en fazla ACCENT_MAX kelime boyanir — hepsi renkli olunca vurgu
    anlamini yitiriyor. Secim blok indeksine bagli, yani her render ayni cikiyor.
    """
    strong = [n for n, wt in enumerate(weights) if wt == 2]
    if strong:
        hits = strong[:config.ACCENT_MAX]
    elif config.ACCENT_EVERY and i % config.ACCENT_EVERY == 0:
        cand = [n for n, wt in enumerate(weights) if wt == 1]
        hits = cand[-1:]                      # blogun son/uzun icerik kelimesi
    else:
        hits = []

    accent = config.ACCENT_COLOR
    return " ".join(f"{{\\c{accent}}}{w}{{\\c{base}}}" if n in hits else w
                    for n, w in enumerate(words))


def write_ass(words, video=None, out_ass=None, per_chunk=None, dims=None):
    """dims=(w,h) verilirse (dikey render) ASS cozunurlugu ona gore kurulur."""
    if dims:
        width, height = dims
    else:
        info = probe(video)
        width, height = info["width"] or 1080, info["height"] or 1920

    stem = Path(video).stem if video else "subs"
    out_ass = Path(out_ass or config.TEMP_DIR / f"{stem}.ass")
    out_ass.parent.mkdir(parents=True, exist_ok=True)

    chunks = chunk_words(clean_words(words), per_chunk)
    if not chunks:
        raise ValueError("Altyazi icin kelime yok.")

    lines = [_HEADER.format(
        w=width, h=height, font=config.FONT, size=int(height * config.FONT_SCALE),
        color=config.SUB_COLOR, outline_color=config.SUB_OUTLINE_COLOR,
        outline=config.OUTLINE, shadow=config.SHADOW, align=config.ALIGNMENT,
        margin=int(width * 0.07),
        margin_v=int(height * config.MARGIN_V_SCALE) if config.ALIGNMENT in (1, 2, 3) else 0)]

    base, accented = _base_color(), 0
    for i, c in enumerate(chunks):
        end = c["end"]
        if i + 1 < len(chunks):
            end = min(chunks[i + 1]["start"], end + 0.25)
        end = max(end, c["start"] + 0.22)
        safe = [w for w in (x.replace("{", "(").replace("}", ")").strip()
                            for x in (c.get("words") or c["text"].split())) if w]
        if not safe:
            continue
        weights = [_weight(w) for w in safe]         # BUYUK HARF tespiti upper'dan ONCE
        if config.UPPERCASE:
            safe = [_upper(w) for w in safe]
        text = _colorize(safe, i, base, weights)
        accented += text.count("\\c" + config.ACCENT_COLOR)
        lines.append(f"Dialogue: 0,{_ts(c['start'])},{_ts(end)},Fellik,,0,0,0,,{_pop(i)}{text}")
    write_ass.last_accents = accented

    out_ass.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
    return out_ass
