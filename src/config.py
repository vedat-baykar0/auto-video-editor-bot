from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INPUT_DIR = ROOT / "input_videos"
OUTPUT_DIR = ROOT / "output_videos"
TEMP_DIR = ROOT / "temp"

# ---- Whisper (lokal, ucretsiz) ----
WHISPER_MODEL = "small"          # tiny | base | small | medium | large-v3
WHISPER_MODEL_LONG = "base"      # LONG_VIDEO_SEC ustu videolarda otomatik buna duser
LONG_VIDEO_SEC = 600
AUTO_DOWNSHIFT = True
LANGUAGE = None                  # None = otomatik algila, "tr" = zorla

# ---- Sessizlik kesimi ----
SILENCE_DB = -30.0
SILENCE_MIN = 0.5
SILENCE_PAD = 0.08

# ---- Ollama (lokal AI yonetmen, sifir API maliyeti) ----
OLLAMA_URL = "http://localhost:11434"
OLLAMA_MODEL = "llama3"          # ollama pull llama3  (veya mistral)
OLLAMA_TIMEOUT = 180
HIGHLIGHT_MAX_SEC = 60.0         # /insta ciktisinin ust siniri
HIGHLIGHT_MIN_SEC = 40.0         # bundan kisa cikti kabul edilmez (kurgu yarim kalmis olur)
HIGHLIGHT_MIN_CLIP = 1.8         # bundan kisa parcalar atilir
PHASE_MAX = 4                    # ayni kurgu rolunden en fazla kac parca
# Referans reels olcumu (analyze_ref.py): 60 sn'de 29 kesim, sahne ortancasi 1.3 sn,
# acilista 1.2 / ortada 2.0 / kapanista 0.7 sn, olu bosluk %7. Kurgu bu tempoya kurulur:
# cok sayida KISA parca. Eskiden 3 sn alt sinir + 2 parca/rol ile 5-6 uzun blok cikiyordu.
CLIP_TARGET_SEC = 2.5            # hedeflenen ortalama parca suresi (prompt'a da gider)
CLIP_MAX_SEC = 8.0               # bitisik parcalarin birlesme ust siniri
CLIP_SPLIT_SEC = 4.5             # bundan uzun blok cumle sinirindan ayri klibe bolunur
WEAK_SENTENCE = 4                # blok icinde bu degerin altindaki kisa cumle atilir
FLOW_CHECK = True                # hikayeyi bolen / gorsel olarak kopuk parcalari at
ORPHAN_MAX_SEC = 4.0             # tek seferlik yemek anan bu sureden kisa parca atilir
TOPIC_GAP = 8.0                  # bu kadar yakin iki parca ayni yemegi anlatiyorsa biri atilir
PHASE_RESCUE = True              # AI bir katmani atlarsa transkriptten anahtar kelimeyle kurtar
HIGHLIGHT_WINDOW_SEC = 300.0     # transkript bu uzunlukta pencerelere bolunup sorulur
HIGHLIGHT_SNAP = True            # klip sinirlarini cumle sinirina hizala
SNAP_TOLERANCE = 1.8             # hizalama icin izin verilen kayma (sn)

# ---- FellikFellik / CapCut altyazi stili ----
FONT = "Impact"                  # yoksa: "Arial Black"
FONT_SCALE = 0.075               # yazi boyu = kare yuksekligi * bu
WORDS_PER_CHUNK = 2              # 1-2 kelime = fellik ritmi
OUTLINE = 8                      # kalin siyah stroke
SHADOW = 3
SUB_COLOR = "&H0000FFFF"         # ASS formati &HAABBGGRR -> bu PARLAK SARI
SUB_OUTLINE_COLOR = "&H00000000"
ALIGNMENT = 2                    # 2 = alt orta, 5 = tam orta
MARGIN_V_SCALE = 0.18            # alt bosluk = yukseklik * bu (alignment 2 icin)
UPPERCASE = True
CHUNK_GAP = 0.45                 # bu kadar bosluk varsa yeni blok
POP_IN = True                    # \t ile pop-in + overshoot animasyonu

# ---- Renk patlamalari (kelime bazli vurgu) ----
ACCENT_RED = "&H0000FF&"         # inline \c formati &HBBGGRR -> KIRMIZI
ACCENT_COLOR = ACCENT_RED        # tek vurgu rengi: sari taban + kirmizi vurgu
ACCENT_EVERY = 3                 # kesin vurgu cikmazsa her N. blokta bir aday boyanir
ACCENT_MAX = 1                   # bir blokta en fazla kac kelime boyanir
EMPHASIS_WORDS = (               # bu kokler gectigi kelime hep boyanir
    "inanilmaz", "inanılmaz", "muthis", "müthiş", "bomba", "harika", "rezalet", "efsane",
    "cok", "çok", "asla", "kesinlikle", "bedava", "lira", "tl", "resmen", "full",
    "hayatimda", "hayatımda", "sok", "şok", "vay", "oha", "aman", "dikkat", "sakin",
)

# ---- CapCut jump-cut zoom (kesim yerlerinde dinamizm) ----
ZOOM_ENABLED = True
ZOOM_LONG_SEC = 4.5              # bundan uzun klipler (uzun konusma) zoom alir
ZOOM_MAX_RATIO = 0.5             # kliplerin en fazla bu orani zoom alir
ZOOM_STEPS = (1.06, 1.08, 1.10)   # %6 - %10: fark edilen ama dikkat dagitmayan push-in
ZOOM_MIN_CLIP = 1.5               # bundan kisa kliplerde zoom goze carpmadan biter
ZOOM_ANCHOR_Y = 0.42              # push-in merkezi: 0.5 tam orta, <0.5 yuze dogru (bas kesilmez)
# Sahne gecislerinde karartma/fade YOK: siyah kare akisi kirip amator gosteriyor.

# ---- Bellek / donanim (RTX 4060: VRAM sismesin) ----
HWACCEL = "auto"                 # "" = kapat, "auto" | "cuda" | "d3d11va"
HWACCEL_MAX_INPUTS = 4           # bundan fazla girdide GPU decode kapatilir (VRAM korumasi)
GC_EVERY_STEP = True             # her ana asamadan sonra gc.collect()

# ---- Render ----
VERTICAL_SIZE = (1080, 1920)     # /insta dikey cikti
CRF = 20
PRESET = "veryfast"
VIDEO_ENCODER = None             # None = otomatik (nvenc varsa onu kullanir)
TR_UPPER = True                  # i -> İ (Turkce dogru buyuk harf)

# ---- Altyazi temizligi (Whisper tekrar/dolgu hatalari) ----
CLEAN_WORDS = True               # tekrar eden kelime ve dolgu seslerini altyaziya basmaz
DEDUPE_GAP = 1.2                 # bitisik ayni kelime bu araliktan kisaysa tek sefere iner
FILLER_WORDS = ("sey", "şey", "iste", "işte", "falan", "hani", "yani", "ee", "ii",
                "hmm", "ha", "aa", "ehm", "ımm")

# ---- Tekrarlari SESTEN de atma (altyazi temizligi yetmiyor, kulak duyuyor) ----
DEDUPE_AUDIO = True             # art arda tekrarlanan kelime/cumleyi kurgudan tamamen cikar
DUP_RATIO = 0.72                # iki cumle bu oranda benzerse biri atilir (agresif)
DUP_GAP = 6.0                   # iki kopya arasi bu sureden uzunsa tekrar sayilmaz
DUP_PAD = 0.03                  # atilan kopyanin sonunda birakilan guvenlik payi (sn)
DUP_WINDOW = 30.0               # bir cumle sonraki bu sure icindeki TUM cumlelerle kiyaslanir
DUP_LOOKAHEAD = 5               # ...en fazla bu kadar segment ileriye bakilir
PHRASE_MIN = 3                  # cumle ici tekrar: en az bu kadar kelimelik obek aranir
PHRASE_MAX = 8                  # ...en fazla bu kadar kelimelik obek
PHRASE_RATIO = 0.75             # obek benzerligi esigi (araya "tam bir" girse de yakalar)
PHRASE_GAP = 4.0                # iki obek kopyasi arasi en fazla bu kadar saniye

# ---- Anlam bazli tekrar (kelime kelime ayni olmayan ama ayni seyi anlatan cumleler) ----
MEANING_RATIO = 0.6             # icerik koklerinin kapsanma orani bu ustundeyse ayni cumle
MEANING_MIN = 2                 # en az bu kadar ortak icerik koku sarti

# ---- Ayni eylem/ovgu ikinci kez anlatilmis (ikinci cekim) ----
CLAUSE_GAP = 0.35               # kelimeler arasi bu moladan sonrasi yeni ibare
ACTION_GAP = 10.0               # iki ibare arasi en fazla bu sure varsa tekrar sayilir
FILLER_CUT = True               # sesli duraklamalari ("ııı", "eee") sesten de kes

# ---- KURAL 1: fire (outtake) filtresi ----
OUTTAKE_CUT = True              # kamera arkasi / baston alma ibarelerini sesten de kes
OUTTAKE_KEEP = 3                # bu kadar icerik koku tasiyan ibare kesilmez (koruma)

# ---- Kesim noktasi hassasiyeti ----
GAP_SNAP = True                 # kesimleri konusma bosluguna tasi (kelime ortasindan kesmez)
GAP_PAD = 0.06                  # kelime sinirindan birakilan nefes payi (sn)
GAP_TOLERANCE = 0.5             # sinir bu kadar saniyeden fazla kaydirilmaz
FRAME_ALIGN = True              # kesim sinirlarini kare izgarasina oturt (titreme olmaz)

# ---- Organik kesim: nefes bosluklarina oturan jump-cut ----
PAUSE_SNAP = True               # kesimleri mikro sessizliklerin (nefes) icine tasi
PAUSE_DB = -38.0                # nefes boslugu esigi (sessizlik kesiminden daha hassas)
PAUSE_MIN = 0.06                # 60 ms: nefes/duraklama olarak sayilan en kisa bosluk
PAUSE_TOL = 0.35                # sinir en fazla bu kadar kaydirilip bosluga oturtulur
PAUSE_LEAD = 0.05               # klip basinda sesten once birakilan pay (sn)
PAUSE_TAIL = 0.09               # klip sonunda son kelimeden sonra birakilan nefes payi (sn)

SPLICE_FADE = 0.03             # kesim noktasinda ses 30 ms kisilip geri acilir (tik sesi gider)

# ---- Gorsel/ses uyumu (cumlede anlatilan yemek ile sahne ayni olmali) ----
DISH_CHECK = True               # cumlenin anlattigi yemek, o yemegin anlatildigi bolgede mi
DISH_PAD = 10.0                 # yemegin konusuldugu bolgeye eklenen tolerans (sn)
DISH_SPLIT = 25.0               # bir yemegin animlari arasi bu bosluktan fazlaysa ayri kume

# ---- Siyah kare (black frame) korumasi ----
BLACK_GUARD = True              # kaynaktaki siyah kareler/patlamalar secimden dusulur
BLACK_MIN = 0.04                # bu sureden uzun siyahlik aralik sayilir (sn)
BLACK_TH = 0.10                 # pixel esigi: 0.10 = koyu ama tam siyah olmayani da yakalar
BLACK_PAD = 0.04                # siyah araligin iki yanindan ek olarak atilan pay (sn)

# ---- Kilit kelimeler (yemek / mekan) -> her zaman KIRMIZI ----
KEY_WORDS = (                    # kok eslesmesi: "kofte" -> "koftecisine" de boyanir
    "kofte", "köfte", "corba", "çorba", "pide", "lahmacun", "kebap", "kebab", "durum",
    "dürüm", "doner", "döner", "ciger", "ciğer", "iskender", "mant", "pilav", "borek",
    "börek", "menemen", "kahvalt", "tatli", "tatlı", "baklava", "kunefe", "künefe",
    "profiterol", "sutlac", "sütlaç", "kazandibi", "dondurma", "kadayif", "kadayıf",
    "lokma", "cay", "çay", "kahve", "limonata", "ayran", "salata", "mezze", "meze",
    "burger", "pizza", "makarna", "tost", "simit", "poaca", "poğaça", "waffle",
    "restoran", "mekan", "lokanta", "koftecisi", "köftecisi", "firin", "fırın",
    "ocakbas", "ocakbaş", "kafe", "dukkan", "dükkan", "sube", "şube",
)

# ---- Altyazi dogrulugu ----
MIN_WORD_PROB = 0.25             # Whisper bu guvenin altinda urettigi kelimeyi basmaz
STOPWORDS = (                    # bunlar "uzun kelime" diye vurgu adayi olmaz
    "bunlar", "sunlar", "şunlar", "onlar", "bizim", "sizin", "kendi", "burada",
    "orada", "sonra", "once", "önce", "simdi", "şimdi", "boyle", "böyle", "oyle",
    "öyle", "diye", "icin", "için", "gibi", "kadar", "daha", "ama", "fakat",
    "ancak", "veya", "yada", "tabi", "tabii", "bence", "mesela", "aslinda", "aslında",
)
