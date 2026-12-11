"""PROFESYONEL KURGUCU MANTIGI — uc kural setinin TEK kaynagi.

Buradaki metin Llama 3'un sistem promptuna, buradaki fonksiyonlar da kod tarafindaki
denetimlere gider. Boylece "prompt bir sey der, kod baska sey yapar" sapmasi olmaz:
  KURAL 1  is_outtake()      -> kamera arkasi / fire reddi      (ses + klip seviyesi)
  KURAL 2  same_moment()     -> anlamsal cifte kayit            (subtitles.py'de)
  KURAL 3  course_phase()    -> dort fazli akis (golden template)
"""
import re

RULE_SET = """=== KURGUCU KURAL SETI (DEGISMEZ — HER SECIMDE UYGULANIR) ===
Bir metne baktiginda once sunu karara bagla: bu "videoya girecek bir SUNUM" mu, yoksa
"kamera arkasi / COP" mu? Cop ise hicbir gerekceyle kurguya alinmaz.

KURAL 1 — FIRE (OUTTAKE) REDDI. Sunlar KESINLIKLE REDDEDILIR:
  - kameramanla / yanindakiyle konusma: "Yok devam et.", "Calisiyoruz.", "Cekiyor mu?",
    "Ses geliyor mu?", "Kayit basladi mi?", "Bunu montajda kesersin."
  - cekim hazirligi ve baston almalar: "Bir daha alalim.", "Dur dur.", "Bastan.",
    "Olmadi, tekrar.", "Nerede kalmistim?", "Neyse."
  - dil surcmeleri ve kendini duzeltmeler: "Burasi Uskup... yok, Uskup Koftecisi."
    (yalnizca DUZELTILMIS hali alinir, yanlis deneme atilir)
  - tereddutler: "ııı", "eee", "hmm", bogaz temizleme, yarim kalmis giris denemeleri.
  Bu cumleler izleyiciye bir sey anlatmaz, kurgunun amator gorunmesine yol acar.

KURAL 2 — ANLAMSAL CIFTE KAYIT (SEMANTIC DEDUPLICATION). Farkli kelimelerle AYNI seyi
anlatan cumleler arka arkaya geldiginde bu bir TEKRARDIR, yeni bilgi degildir:
  - "Ustam kendi ozel formuluyle hazirlamis." + "Ustam kendine hazirlamis oldugu
    formuluyle yapiyor." -> AYNI CUMLE.
  - "Simdi deneyelim." + "Baharatlarini dagittigina gore simdi deneyelim." -> AYNI AN.
  - "Cok guzel." + "Gercekten cok guzel olmus." -> AYNI OVGU.
  Bu ciftlerden SADECE en akici ve hatasiz olani secilir; diger "GEREKSIZ TEKRAR"
  etiketlenip kurgudan TAMAMEN ATILIR. Kelimeleri ayni olmasi gerekmez, ANLAMI ayni
  olmasi yeter. Istisna: FARKLI yemegin tatma cumlesi tekrar degildir (kofte icin bir,
  pilav icin bir) — ikisi de alinir.

KURAL 3 — DORT FAZLI AKIS (GOLDEN TEMPLATE). Kurgu her zaman anlamli bir HIKAYE
anlatir. Faz sirasi degismez:
  KANCA    -> mekana gelis, dikkat cekici iddia ("Bahcesehir'de hem kasap hem izgara.")
  BASLANGIC-> secim/siparis/mekan ve ilk gelenler (corba, meze, salata, ara sicak)
  ANA YEMEK-> videonun kalbi: izgara/kofte/tavuk/pirzola — ilk isirik, tat, mimik
  KAPANIS  -> tatli, hesap, degerlendirme, tavsiye ("Buralardaysaniz kacirmayin.")
Sectigin her cumle icin sor: bu cumle hangi faza oturuyor? Fazin ICERIGIYLE uyumsuz
cumle secilmez: EKRANDA CORBA VARKEN TAVUKTAN BAHSEDEN BIR CUMLE SECILMEZ. Bir yemek
hakkinda konusulan an, o yemegin ekranda oldugu an olmalidir. Fazlar YEMEK ADIYLA degil
anlatinin ISLEVIYLE dolar: mekanda corba yoksa baslangic fazini siparis/menu/mekan
cumlesi doldurur — faz BOS KALMAZ, ama zorlama yemek de uydurulmaz.

"""

# ---------------------------------------------------------------- KURAL 1: fire filtresi
# Kameramanla konusma ve cekim mutfagi: bunlar her kosulda kurgu disidir.
_CREW = re.compile(
    r"\b(?:yok,?\s*)?devam\s+et\b|\bcalisiyor(?:uz|um|\s*mu)\b|\bcekiyor(?:uz|um|\s*mu)\b"
    r"|\bcekim(?:e|i|de)?\b|\bkayit(?:ta|i|a)?\s*(?:basla|aliyor|ediyor|mi|var)"
    r"|\bses\s+(?:geliyor|aliyor|var)\s*mu\b|\bmikrofon\b|\bmontaj(?:da|a|i)?\b"
    r"|\bkurgu(?:da|ya)\b|\bkamera(?:yi|ya|yla|da)?\s*(?:bak|cevir|tut|al|gor|calis)"
    r"|\bhazir\s*mi(?:yiz|sin)\b|\bbasliyor\s*muyuz\b")
# Baston alma / kendini duzeltme / kurgu disi ara soz: deger tasimiyorsa atilir.
_RETAKE = re.compile(
    r"\bbastan\s+(?:al|basla)|\bbir\s+daha\s+(?:al|soyl|basla)|\bdur\s+dur\b"
    r"|\btekrar\s+al(?:alim|iyoruz)?\b|\bolmadi\b|\bnerede\s+kalmistim\b|\bneyse\b"
    r"|\byanlis\s+(?:soyledim|oldu)\b|\bpardon\b|\byok\s+yok\b|\bkestim\b"
    r"|\bsoyleyecektim\b|\bne\s+diyecektim\b")
_TR = str.maketrans("ıİşŞğĞüÜöÖçÇâî", "iishhgguuoocci")


def norm(text):
    """Kucuk harf + Turkce harfleri sadelestirip noktalamayi bosluga cevirir."""
    return re.sub(r"[^\w\s]", " ", text.translate(_TR).lower())


def is_outtake(text):
    """'crew' (kamera arkasi), 'retake' (baston alma/duzeltme) ya da None dondurur.

    'crew' her kosulda kurgu disidir. 'retake' ise cumle deger tasiyorsa korunur
    ("Pardon, koftesi cok guzel olmus." atilmaz) — karari cagiran kod verir.
    """
    n = norm(text)
    if _CREW.search(n):
        return "crew"
    if _RETAKE.search(n):
        return "retake"
    return None


# ---------------------------------------------------------------- KURAL 3: golden template
# Yemek -> faz. Sadece IPUCU: mekanda o yemek yoksa faz baska cumleyle dolar.
COURSE = {
    "intro": ("corba", "çorba", "meze", "salata", "tursu", "turşu", "ayran", "limonata",
              "cay", "çay", "menu", "menü", "siparis", "sipariş", "arasicak", "ara sicak",
              "zeytinyagli", "zeytinyağlı", "ickin", "soguk meze"),
    "main": ("kofte", "köfte", "izgara", "ızgara", "kebap", "kebab", "pirzola", "sis",
             "şiş", "tavuk", "mangal", "pilav", "doner", "döner", "ciger", "ciğer",
             "iskender", "pide", "lahmacun", "durum", "dürüm", "bonfile", "antrikot",
             "kanat", "balik", "balık", "sucuk", "kuzu", "kavurma", "burger", "makarna",
             "pizza", "borek", "börek", "menemen"),
    "close": ("tatli", "tatlı", "profiterol", "baklava", "sutlac", "sütlaç", "kunefe",
              "künefe", "dondurma", "kazandibi", "kadayif", "kadayıf", "lokma", "sufle",
              "kahve", "hesap"),
}
def stem(root):
    """Son sessizi atar: "tavuk" -> "tavu" ("tavugu" da eslesir), "kofte" -> "koft"."""
    r = norm(root)
    return r[:-1] if len(r) >= 5 else r


_COURSE_OF = {stem(r): phase for phase, roots in COURSE.items() for r in roots}


def course_phase(text):
    """Cumlenin yemegine gore faz; birden fazla fazin yemegi varsa None.

    Birden fazla yemek anan cumleler (karsilastirma/kapanis yorumu) zorlanmaz: onlarin
    fazi anlatidaki ISLEVINDEN okunur.
    """
    found = {phase for w in norm(text).split()
             for root, phase in _COURSE_OF.items() if w.startswith(root)}
    return found.pop() if len(found) == 1 else None
