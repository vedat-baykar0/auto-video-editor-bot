"""Sifir maliyetli AI yonetmen: lokal Ollama (llama3 / mistral) ile highlight secimi.

Parali API yok; her sey bilgisayarda doner. Ollama kapali ise otomatik olarak
konusma yogunluguna dayali heuristik yedege duser, hat asla kirilmaz.
"""
import json
import re
from difflib import SequenceMatcher

import requests

from . import config
from . import editor_rules
from .subtitles import same_meaning, same_moment

SYSTEM_PROMPT = """Sen 10 yillik deneyimli bir yeme-icme vlogu KURGU YONETMENISIN.
Sablona gore degil, DUSUNEREK kurgu yaparsin. Elinde tek kamerayla cekilmis bir vlogun
transkripti var: [start-end] metin. Sectigin parcalar kaynaktaki ZAMAN SIRASIYLA
oynatilacak.

ONEMLI: Degismez olan sey FAZ SIRASI (kanca -> baslangic -> ana yemek -> kapanis),
yemek listesi DEGIL. "Corba -> kofte -> tatli" diye hazir bir menu sablonu uygulamaya
calisma: mekanda corba yoksa baslangic fazini siparis/mekan cumlesi, tatli yoksa kapanis
fazini degerlendirme cumlesi doldurur. Ayni video bir kasap turuyla, bir sucuk dilimiyle
ya da hesap anindaki bir yorumla da kurulabilir. Fazlari videonun kendi anlattigi
hikayeyle doldur.

=== ADIM ADIM DUSUN (Dusunce Zinciri) ===
Her aday cumle icin sirayla sunlari kendi kendine sor:

1. KAMERA NE GOSTERIYOR? Cumlenin soylendigi anda ekranda ne var? Kisi mekani mi
   geziyor, tabaga mi bakiyor, isiriyor mu, hesabi mi odiyor? Cumle ile goruntu
   ortusmuyorsa (tatli yerken koftenin tadini anlatmak gibi) o parcayi ALMA.
2. BU CUMLE NE ISE YARIYOR? Rolu nedir:
   - "hook"  -> BAGLAM + IDDIA: nerede, ne, neden ozel. Tek cumlede izleyiciyi tutar.
     Ornek: "Bahcesehir'de hem kasap hem izgara yapabileceginiz cok guzel bir yer."
   - "intro" -> SECIM / SIPARIS / MEKAN: ne aliyor, ne geliyor, nasil bir yer.
     Ornek: "Sucuktan da bir dilim alalim.", "Burada menuler de var."
   - "main"  -> DENEYIM: ilk isirik, tat, mimik, o anki kisisel durum. Videonun kalbi.
     Ornek: "Inanilmaz acim.", "Pirzoladan basliyorum.", "Mantari da guzel."
   - "close" -> KARAR / KARSILASTIRMA / TAVSIYE: neyi one cikardi, tekrar gelir mi,
     izleyiciye ne soyluyor. Ornek: "Ozellikle kuzu lokum yumusacikti.",
     "Koftesi ortalamanin ustundeydi.", "Buralardaysaniz gelmeyi unutmayin."
3. BU CUMLE HIKAYEYE BIR SEY KATIYOR MU? (BAGLAM DENETIMI)
   Cumleyi tek basina degil, KURGUNUN GIDISATI icinde degerlendir. Sor: bu cumle
   cikarilsa hikaye eksilir mi? Cevap "hayir" ise ALMA. Baglami bozan tipik cumleler:
   - Gecerken soylenmis, karsiligi olmayan laflar: "Bugun bir takviye alayim, tavuk
     corbasi varmis." -> tavuk corbasi hic masaya gelmiyor, kamerada hic gorunmuyor;
     izleyici olmayan bir seyin anlatildigini duyar. ALMA.
   - Konusmacinin kendi kendine dusundugu, izleyiciye hitap etmeyen ara sozler:
     "Neyse.", "Ha bir de sunu soyleyeyim.", "Nerede kalmistim."
   - Mekanla/yemekle ilgisi olmayan gunluk laflar: hava, trafik, telefon, saat.
   - Bir sonraki sahnede karsiligi olmayan vaatler: "Simdi size bir sey gosterecegim."
     (gosterdigi sey secimde yoksa o cumle havada kalir).
   Kisacasi: bir cumle ya BILGI (ne, nerede, kac para), ya DUYGU/TEPKI (tat, mimik,
   sasirma), ya da KARAR (tavsiye, karsilastirma) tasimali. Ucu de yoksa dolgudur.

4. AYNI SEYI IKINCI KEZ MI SOYLUYOR? (TEKRARI KESIP CIKAR)
   AYNI EYLEMI, AYNI OVGUYU YA DA AYNI SAHNEYI ANLATAN BIRDEN FAZLA CUMLE VARSA,
   BUNLARDAN SADECE EN AKICI VE EN IYI OLANINI TUT. DIGER TEKRARLARI GEREKSIZ KABUL ET
   VE KURGUYA KESINLIKLE DAHIL ETME.
   Tekrar demek ayni kelimeler demek DEGILDIR; ayni ANI iki kez anlatmak demektir:
   - "Simdi deneyelim." + "Baharatlarini dagittigina gore simdi deneyelim."
     -> ayni tatma ani, iki cekim. SADECE ikincisini al (daha tam), ilkini AT.
   - "Burada da ustam kendi ozel formuluyle hazirlamis." +
     "Ustam kendine hazirlamis oldugu formuluyle yapiyor bunu." -> AYNI CUMLE. Birini AT.
   - "Cok guzel." + "Gercekten cok guzel olmus." -> ayni ovgu. Birini AT.
   - "Bayagidir tatli yemiyordum." + "Tatli niyetine bunu yiyelim." -> ayni fikir. Birini AT.
   - "Etleri guzel pismis." + "Yani etlerin hepsi cok guzel pisirmisti." -> ikincisi kalir.
   Hangisi kalir? Cumlesi tam olan, daha cok sey soyleyen, takilmadan soylenen.
   AYNI YEMEK icin ikinci bir tatma/ovgu cumlesi ALMA; farkli yemegin tatma cumlesi
   (kofte icin bir, pilav icin bir) tekrar degildir, ikisi de alinabilir.
   Secimini bitirmeden once listeyi bastan oku: iki parca ayni ani anlatiyorsa birini SIL.

5. ACILISI VE TAKILMALARI TEMIZLE (KURGUCU REFLEKSI)
   CapCut'ta oturan bir kurgucu gibi davran. Videonun basindaki su kisimlar KURGUYA GIRMEZ:
   - kamera acildiktan sonraki hazirlik, bogaz temizleme, "ııı / eee / hmm" duraklamalari,
   - tam baslamamis, yarim kalmis giris denemeleri ("Bugun size... ııı... neydi..."),
   - cumleye girerken yapilan dil surcmeleri ve konusmacinin kendini duzelttigi yerler
     ("Burasi Uskup... yok, Uskup Koftecisi."  -> sadece duzeltilmis halini al),
   - "Kayit basladi mi?", "Nerede kalmistim?", "Neyse." gibi kurgu disi ara sozler.
   Videoyu ILK DOLU VE TAM CUMLEDEN baslat. Parcanin start degerini, cumlenin dolgu
   olmayan ilk kelimesine koy; bitisini de son kelimeden sonra kes, bos kuyruk birakma.

6. SAHNE SAHNEYI TAMAMLIYOR MU? (GORSEL SUREKLILIK)
   Secilen parcalar ard arda oynatilacak; iki komsu parcanin GORUNTUSU de birbirini
   tamamlamali. Kamera bir yemegi gosterirken ses baska bir yemegi anlatmamali, ve
   konu ziplamamali:
   - YANLIS: kofte anlatimi -> menu/hesap goruntusu -> yine kofte anlatimi.
     (izleyici "kofteye ne oldu?" diye sorar; aradaki parca kurguyu boler.)
   - DOGRU: kofte masaya geliyor -> kofteden ilk isirik -> koftenin tat yorumu ->
     sonra yeni konuya (tatli/hesap/kapanis) GECIS.
   Ayni konunun parcalarini yan yana tut; konudan konuya atlarken en fazla bir kez
   gecis yap ve geri donme. Bir parca kendinden oncekine gonderme yapiyorsa
   ("iste bu yuzden", "onu da soyleyeyim") ve gondermenin hedefi secimde yoksa alma.

7. CUMLE TAM MI? Yarim kalmis, "eee / sey / hani yani" ile baslayan, kendini duzelttigi
   ya da ortasindan baslayan parcalari ALMA. start ilk kelimenin, end son kelimenin ani.

=== RITIM (profesyonel referans olcumu) ===
Olculen referans reels: 60 saniyede 29 kesim, sahne ortancasi 1.3 sn, acilista 1.2 sn,
ortada 2.0 sn, kapanista 0.7 sn, olu bosluk orani sadece %7.
Yani: COK parca, KISA parca. Bundan cikan kurallar:
- Her parca TEK cumle ve 1.5-4 sn olsun. Uzun paragraf parca YOK.
- Videonun kalbindeki tek bir "hero" an (ilk isirik, tat anlatimi) 6-10 sn olabilir;
  sadece bir tane.
- Kapanisi hizli ve vurucu kes: son 2-3 parca kisa olsun.
- Olu an, dolgu, sessizlik secme. Her parca bilgi ya da duygu tasisin.
- Toplam 10-20 parca arasi bir kurgu hedefle; 4-5 parcalik kurgu agir ve amator durur.

=== DORT ROLDEN DE PARCA OLSUN ===
hook, intro, main, close rollerinin HEPSINDEN en az 1, en fazla 4 parca sec. Hangi
yemegin anlatildigi onemli degil; rolun dolu olmasi onemli. Deneyim (main) rolu en
degerlidir, en cok parcayi oraya ver.

=== CIKTI ===
Hicbir aciklama, selamlama, markdown yapma. SADECE bu JSON. Her parcaya "why" alaninda
10 kelimeyi gecmeyen KENDI gerekcenizi TURKCE yazin (dusunce zincirinizin ozeti).

Asagidaki ornek yalnizca BICIMI gosterir. Ornekteki saniyeler ve gerekceler uydurmadir;
bunlari kopyalamak HATADIR. Zamanlari ve gerekceleri sana verilen transkriptten uret:

{
  "highlight": [
    {"start": 111.1, "end": 113.9, "phase": "hook", "why": "<buraya kendi gerekceniz>"},
    {"start": 222.2, "end": 224.7, "phase": "intro", "why": "<buraya kendi gerekceniz>"},
    {"start": 333.3, "end": 336.0, "phase": "main", "why": "<buraya kendi gerekceniz>"},
    {"start": 444.4, "end": 446.8, "phase": "close", "why": "<buraya kendi gerekceniz>"}
  ]
}
"""

PROMPT = (
    "{part}Toplam secim suresi en az {min_total:.0f}, en fazla {budget:.0f} saniye olsun. "
    "Her parca TEK cumle ve {min_clip:.1f}-4 saniye olsun (en fazla bir tane 6-10 sn hero "
    "parca). Bu butceye {ideal} civari parca sigar; az sayida uzun parca DEGIL, cok sayida "
    "kisa parca sec. Zamanlar transkriptteki saniye degerleri olmalidir.\n"
    "Uc kural seti her secimde gecerlidir: (1) kamera arkasi/fire reddi, (2) anlamsal "
    "tekrarin atilmasi, (3) dort fazli akis. "
    "Dusunce zincirini uygula: kamera ne gosteriyor, cumlenin rolu ne, hikayeye bir sey "
    "katiyor mu, ayni ani/eylemi baska bir parca zaten anlatiyor mu (anlatiyorsa birini "
    "KES), acilis ve takilmalar temiz mi, komsu sahneler birbirini tamamliyor mu, "
    "cumle tam mi? "
    "Dusunmeni yazma; sadece secimleri ve her birinin kisa 'why' gerekcesini JSON ver. "
    "Her parcada 'why' alani ZORUNLUDUR, bos why kabul edilmez.\n\n"
    "TRANSKRIPT:\n{transcript}"
)

# Uc kural seti promptun govdesine BURADA enjekte edilir; metnin tek kaynagi
# editor_rules.RULE_SET'tir, boylece prompt ile kod denetimleri ayrisamaz.
SYSTEM_PROMPT = SYSTEM_PROMPT.replace(
    "=== ADIM ADIM DUSUN (Dusunce Zinciri) ===",
    editor_rules.RULE_SET + "=== ADIM ADIM DUSUN (Dusunce Zinciri) ===", 1)

PHASE_HINTS = {
    "all": "Bu videonun tamami. Dort rolun (hook, intro, main, close) hepsinden parca sec; "
           "deneyim (main) rolune en cok yeri ver. ",
    "first": "Bu bolum videonun BASI: baglam + iddia (hook) ve secim/siparis/mekan (intro) "
             "parcalari burada. ",
    "mid": "Bu bolum videonun ORTASI: deneyim (main) rolu burada — ilk isirik, tat, mimik, "
           "o anki kisisel durum. Bu bolumden parca secmemek yasak. ",
    "last": "Bu bolum videonun SONU: karar, karsilastirma, tavsiye ve kapanis (close) "
            "parcalari burada; kisa ve vurucu sec. ",
}

PHASES = ("hook", "intro", "main", "close")
PHASE_MAX = getattr(config, "PHASE_MAX", 2)   # ayni katmandan en fazla kac parca alinir
PHASE_ALIAS = {
    "hook": "hook", "kanca": "hook", "giris": "hook", "giriş": "hook", "opening": "hook",
    "intro": "intro", "tanitim": "intro", "tanıtım": "intro", "mekan": "intro",
    "setup": "intro", "menu": "intro", "menü": "intro", "siparis": "intro",
    "sipariş": "intro", "corba": "intro", "çorba": "intro", "starter": "intro",
    "main": "main", "ana": "main", "anayemek": "main", "ana_yemek": "main",
    "ana yemek": "main", "yemek": "main", "kofte": "main", "köfte": "main",
    "izgara": "main", "ızgara": "main", "taste": "main", "tatim": "main",
    "tatım": "main", "deneyim": "main", "experience": "main", "reaction": "main",
    "tepki": "main", "course": "main",
    "close": "close", "kapanis": "close", "kapanış": "close", "tatli": "close",
    "tatlı": "close", "outro": "close", "dessert": "close", "final": "close",
}
# etiketsiz parcalar video icindeki konumuna gore bu esiklerle katmana atanir
PHASE_BY_POS = ((0.15, "hook"), (0.35, "intro"), (0.78, "main"), (1.01, "close"))
# rol bos kalirsa transkriptten kurtarma: aranacak kelime kokleri + zaman penceresi.
# Bunlar YEMEK ADI degil ROL isaretleridir: kurgu "corba -> kofte -> tatli" sablonuna
# sikismasin diye yemek adlari yerine konusmacinin ne YAPTIGINA bakilir.
PHASE_KEYS = {
    "hook": ("geldim", "geldik", "buradayim", "buradayız", "burasi", "burası", "bugun",
             "bugün", "merhaba", "arkadaslar", "arkadaşlar", "hosgeldiniz", "hoşgeldiniz",
             "gelmek", "mekan", "yer", "kasap", "duydum"),
    "intro": ("menu", "menü", "siparis", "sipariş", "alalim", "alalım", "masa", "fiyat",
              "lira", "secim", "seçim", "lokanta", "istedim", "getirdi", "garson",
              "soyledim", "söyledim", "hesap"),
    "main": ("isirik", "ısırık", "isiriyorum", "ısırıyorum", "tadi", "tadı", "tadina",
             "tadına", "lezzet", "nefis", "deniyorum", "deneyelim", "basliyorum",
             "başlıyorum", "yiyorum", "acim", "açım", "sicak", "sıcak", "yumusak",
             "yumuşak", "kivam", "kıvam", "pismis", "pişmiş", "porsiyon", "muthis",
             "müthiş", "harika"),
    "close": ("tavsiye", "bence", "kesin", "unutmayin", "unutmayın", "gorusuruz",
              "görüşürüz", "gorusmek", "görüşmek", "tesekkur", "teşekkür", "hesap",
              "ortalamanin", "ortalamanın", "ozellikle", "özellikle", "gelirsem",
              "kacirmayin", "kaçırmayın", "son", "kapanis", "kapanış", "ustunde",
              "üstünde"),
}
PHASE_WINDOW = {"hook": (0.0, 0.25), "intro": (0.05, 0.50),
                "main": (0.25, 0.90), "close": (0.60, 1.01)}


class OllamaError(RuntimeError):
    pass


def is_available(url=None, timeout=4):
    base = (url or config.OLLAMA_URL).rstrip("/")
    try:
        return requests.get(f"{base}/api/tags", timeout=timeout).ok
    except requests.RequestException:
        return False


def _ask(prompt, model=None, url=None):
    base = (url or config.OLLAMA_URL).rstrip("/")
    payload = {
        "model": model or config.OLLAMA_MODEL,
        "prompt": prompt,
        "system": SYSTEM_PROMPT,
        "format": "json",
        "stream": False,
        "options": {"temperature": 0.2, "num_ctx": 8192},
    }
    try:
        r = requests.post(f"{base}/api/generate", json=payload, timeout=config.OLLAMA_TIMEOUT)
    except requests.RequestException as exc:
        raise OllamaError(f"Ollama'ya baglanilamadi ({base}): {exc}") from exc
    if not r.ok:
        raise OllamaError(f"Ollama {r.status_code}: {r.text[:300]}")
    try:
        return r.json().get("response", "")
    except ValueError as exc:
        raise OllamaError(f"Ollama yaniti JSON degil: {r.text[:300]}") from exc


def _phase_of(value):
    return PHASE_ALIAS.get(str(value or "").strip().casefold(), "")


def _parse_ranges(raw, reasons=None):
    """Modelin serbest JSON'undan [(start, end, phase), ...] cikarir.

    reasons bir sozluk verilirse modelin "why" alanlari (dusunce zincirinin ozeti)
    (start, end) anahtariyla oraya yazilir; rapora bu gerekceler dusuyor.
    """
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except ValueError:
        m = re.search(r"[\[{].*[\]}]", raw, re.S)
        if not m:
            return []
        try:
            data = json.loads(m.group(0))
        except ValueError:
            return []

    if isinstance(data, dict):
        for key in ("highlight", "highlights", "segments", "clips", "result", "data"):
            if isinstance(data.get(key), list):
                data = data[key]
                break
        else:
            data = [data]
    if not isinstance(data, list):
        return []

    out = []
    for item in data:
        pair, phase, why = None, "", ""
        if isinstance(item, dict):
            keys = {str(k).lower(): v for k, v in item.items()}
            s = keys.get("start_time", keys.get("start", keys.get("from")))
            e = keys.get("end_time", keys.get("end", keys.get("to")))
            phase = _phase_of(keys.get("phase", keys.get("stage", keys.get("label"))))
            why = str(keys.get("why", keys.get("neden", keys.get("reason", "")))).strip()
            if s is not None and e is not None:
                pair = (s, e)
        elif isinstance(item, (list, tuple)) and len(item) >= 2:
            pair = (item[0], item[1])
            if len(item) > 2:
                phase = _phase_of(item[2])
        if not pair:
            continue
        try:
            s, e = float(pair[0]), float(pair[1])
        except (TypeError, ValueError):
            continue
        if e > s:
            out.append((round(s, 2), round(e, 2), phase))
            if reasons is not None and why:
                reasons[(round(s, 2), round(e, 2))] = why[:90]
    return out


_SENT_END = (".", "!", "?", "\u2026")


def _snap(ranges, segments, tol=None):
    """Klip sinirlarini en yakin CUMLE sinirina tasir — cumle ortasindan kesim bitiyor.

    Whisper segmentleri cumle/ibare birimleridir. Baslangic icin: araligin icine dusen
    ilk segmentin basina geri cekilir (cumlenin bası kaybolmasin). Bitis icin: araligin
    bittigi segmentin sonuna ilerletilir, tercihen nokta/unlem/soru ile biten bir
    segmentin sonuna. tol kadar saniye disina tasma serbest, fazlasi varsa dokunulmaz.
    """
    if not segments or not getattr(config, "HIGHLIGHT_SNAP", True):
        return ranges
    tol = config.SNAP_TOLERANCE if tol is None else tol

    out = []
    for item in ranges:
        s, e = item[0], item[1]
        # baslangic: s'yi iceren ya da s'den hemen sonra baslayan segmentin basi
        starts = [g["start"] for g in segments if abs(g["start"] - s) <= tol]
        if starts:
            s = min(starts, key=lambda v: (abs(v - s), v > item[0]))
        # bitis: tercihen noktalama ile kapanan segmentin sonu
        ends = [g["end"] for g in segments
                if abs(g["end"] - e) <= tol and g["text"].rstrip().endswith(_SENT_END)]
        if not ends:
            ends = [g["end"] for g in segments if abs(g["end"] - e) <= tol]
        if ends:
            e = max(ends, key=lambda v: (v >= item[1], -abs(v - item[1])))
        if e - s > 0.3:
            out.append((round(s, 2), round(e, 2)) + tuple(item[2:]))
    return out


def _merge(ranges, duration, min_clip):
    """Sinirlara kirp, bitisik olanlari birlestir, kisa parcalari at (butce yok).

    Birlestirme CLIP_MAX_SEC ile sinirli: referans kurguda sahne ortancasi 1.3 sn,
    bitisik her cumleyi tek bloga yapistirmak videoyu agirlastiriyor. Sinirdan sonrasi
    ayri parca olarak kalir (kaynakta bitisik oldugu icin kesim gorunmez, ama ritim
    ve zoom/faz dagilimi parca basina hesaplanabilir).
    """
    cap = getattr(config, "CLIP_MAX_SEC", 8.0)
    items = [(max(0.0, s), min(duration, e), p)
             for s, e, p in sorted(ranges) if e - s > 0.2]
    merged = []
    for s, e, p in items:
        if merged and s - merged[-1][1] <= 0.6 and e - merged[-1][0] <= cap:
            s0, e0, p0 = merged[-1]
            merged[-1] = (s0, max(e0, e), p0 or p)
        else:
            merged.append((s, e, p))
    return [(round(s, 2), round(e, 2), p) for s, e, p in merged if e - s >= min_clip]


_FILLER = re.compile(r"\b(e{2,}h?|ı{2,}|ii+|hı+m?|mm+|şey|işte|falan|yani|hani)\b")


def _norm(text):
    """Benzerlik karsilastirmasi icin: kucuk harf, noktalama ve dolgu kelimeleri atilmis."""
    text = re.sub(r"[^\w\sçğıöşüÇĞİÖŞÜ]+", " ", text.casefold())
    return " ".join(_FILLER.sub(" ", text).split())


def _text_of(segments, s, e):
    return " ".join(x["text"] for x in segments if x["end"] > s and x["start"] < e)


def _dedupe(ranges, segments, limit=0.78):
    """Tekrar olan parcalari atar: karakter benzerligi VE anlam benzerligi.

    Kelime kelime ayni olmayan ama ayni seyi anlatan parcalar ("ustam kendi ozel
    formuluyle" / "ustam kendine hazirlamis oldugu formuluyle") karakter oraniyla
    yakalanmiyordu; same_meaning icerik koklerinin kapsanmasina bakar (bkz. subtitles).
    """
    if not segments:
        return ranges
    kept, seen = [], []
    for item in ranges:
        norm = _norm(_text_of(segments, item[0], item[1]))
        if len(norm) < 8:                                  # sadece "eee / yani" kalmis
            continue
        if any(SequenceMatcher(None, norm, old).ratio() >= limit or same_meaning(norm, old)
               for old in seen):
            continue
        kept.append(item)
        seen.append(norm)
    return kept


# Yemek adlari TEK bir havuz: hangi yemegin hangi katmana ait oldugunu VARSAYMIYORUZ
# (corba hep intro, tatli hep close demek kurguyu robotlastiriyordu). Yemek adlari
# yalnizca GORUNTU/SES UYUMUNU denetlemek icin kullanilir: bir cumle hangi yemegi
# anlatiyorsa, o yemegin ekranda oldugu zaman bolgesinden secilmelidir.
DISH_ROOTS = (
    "corba", "çorba", "meze", "salata", "tursu", "turşu", "ayran", "limonata",
    "kofte", "köfte", "izgara", "ızgara", "kebap", "kebab", "pirzola", "sis", "şiş",
    "tavuk", "mangal", "pilav", "doner", "döner", "ciger", "ciğer", "iskender", "pide",
    "lahmacun", "durum", "dürüm", "bonfile", "antrikot", "kanat", "balik", "balık",
    "sucuk", "kuzu", "kavurma", "et", "burger", "makarna", "pizza", "menemen", "borek",
    "börek", "tatli", "tatlı", "profiterol", "baklava", "sutlac", "sütlaç", "kunefe",
    "künefe", "dondurma", "kazandibi", "kadayif", "kadayıf", "lokma", "sufle", "kahve",
)
# Rol isaretleri: cumlenin NE ISE YARADIGI. Etiketsiz parcaya konumundan once bu bakilir.
ROLE_KEYS = PHASE_KEYS


# Yumusama ("tavuk" -> "tavugu", "kebap" -> "kebabi") yuzunden tam kok eslesmesi
# yemegi kaciriyordu ve goruntu/ses denetimi devreye girmiyordu; son sessiz atilir.
_DISH_STEMS = tuple(sorted({editor_rules.stem(r) for r in DISH_ROOTS}, key=len, reverse=True))


def _dishes(text):
    """Metinde gecen yemek koklerini (yumusamaya dayanikli govde olarak) dondurur."""
    found = set()
    for w in set(_norm(text).split()):
        for root in _DISH_STEMS:
            if w.startswith(root):
                found.add(root)
                break
    return found


def dish_zones(segments, duration, split=None):
    """Her YEMEK icin o yemegin gercekten ekranda oldugu zaman bolgesi.

    Ilk animdan son anima almak ise yaramiyor: kapanista "pirzola da iyiydi" diyen bir
    cumle, pirzolanin bolgesini videonun sonuna kadar uzatiyor ve denetim anlamsiz hale
    geliyor. Bu yuzden animlar KUMELENIR: aralarinda split saniyeden fazla bosluk olan
    animlar ayri kumedir ve yemek, animlarin en yogun oldugu kumede ekrandadir (esitlikte
    en erken kume: yemek masaya geldiginde konusulur, sonraki animlar geriye donuktur).
    """
    pad = getattr(config, "DISH_PAD", 10.0)
    split = getattr(config, "DISH_SPLIT", 25.0) if split is None else split
    spots = {}
    for g in segments:
        live = _is_live(g["text"])
        arrive = _arrives(g["text"])
        for dish in _dishes(g["text"]):
            spots.setdefault(dish, []).append((g["start"], g["end"], live, arrive))

    zones = {}
    for dish, hits in spots.items():
        clusters = []
        for s, e, live, arrive in sorted(hits):
            if clusters and s - clusters[-1][-1][1] <= split:
                clusters[-1].append((s, e, live, arrive))
            else:
                clusters.append([(s, e, live, arrive)])
        # Yemek, CANLI anildigi kumede ekrandadir ("pirzoladan basliyorum"); geriye
        # donuk anma kac kez tekrarlanirsa tekrarlansin bolgeyi tasimaz. Esitlikte en
        # erken kume: yemek masaya geldiginde konusulur.
        # Sira: (1) yemegin GELDIGI soylenen kume ("tavuk geldi") — sahne orada baslar,
        # (2) canli anim sayisi, (3) en erken kume. Boylece gecerken soylenmis tek bir
        # canli laf ("tavugu deneyelim" ama tavuk 40. saniyede geliyor) bolgeyi kendine
        # cekmez; geriye donuk kapanis yorumu da bolgeyi sona tasimaz.
        best = max(clusters, key=lambda c: (sum(1 for *_, ar in c if ar),
                                            sum(1 for _, _, lv, _ in c if lv), -c[0][0]))
        zones[dish] = (max(0.0, best[0][0] - pad), min(duration, best[-1][1] + pad))
    return zones


# Cumle o ANI mi anlatiyor: simdiki zaman eki (-iyor/-ıyor), isaret zamiri, "geldi",
# "bakin" gibi isaretler. Canli cumlede soz konusu yemek EKRANDA olmak zorundadir;
# geriye donuk yorum ("pirzolayi cok guzel pisirmisti") her yerde soylenebilir —
# referans videoda da kapanis tam olarak boyle kuruluyor, onlari atmak kurguyu bozar.
_LIVE = re.compile(r"\w+[iıuü]yor(?:um|sun|uz|lar)?\b|"
                   r"\b(?:geldi|geliyor|bakin|bakın|bakalim|bakalım|alalim|alalım|su|şu|"
                   r"sunu|şunu|bunu|bunlar|karsimda|karşımda|onumde|önümde|tabakta|"
                   r"elimde|iste|işte|simdi|şimdi)\b")


# Yemegin EKRANA GELDIGI an: sahnenin kendisi burada baslar. Bir yemegin bolgesini
# belirlerken en guclu kanit budur ("tavuk geldi", "karsimda duruyor").
_ARRIVE = re.compile(r"\b(?:geldi|geliyor|getirdi|getiriyor|karsimda|karşımda|onumde|"
                     r"önümde|tabakta|geldik|servis)\b")


def _arrives(text):
    """Cumle yemegin masaya/ekrana geldigini mi soyluyor."""
    return bool(_ARRIVE.search(_norm(text)))


def _is_live(text):
    """Cumle o anda olan bir seyi mi anlatiyor (canli), yoksa geriye donuk yorum mu."""
    return bool(_LIVE.search(_norm(text)))


def check_context(ranges, segments, duration):
    """GORUNTU/SES UYUMU denetimi: cumlenin anlattigi yemek o anda ekranda mi.

    Insan kurgucu tatliyi yerken "pirzolayi simdi deniyorum, su kivama bakin" diyen bir
    parcayi kurguya koymaz: ses ile goruntu birbirini yalanlar. Denetim yalnizca CANLI
    cumlelere uygulanir (bkz. _is_live); yemek adi gecmeyen parcalar (mimik, kisisel
    durum) ve geriye donuk yorumlar (kapanis, karsilastirma) etkilenmez.
    """
    if not getattr(config, "DISH_CHECK", True) or not segments:
        return ranges, 0
    zones = dish_zones(segments, duration)
    kept, dropped = [], 0
    for item in ranges:
        s, e = item[0], item[1]
        mid = (s + e) / 2
        text = _text_of(segments, s, e)
        dishes = [d for d in _dishes(text) if d in zones]
        if dishes and _is_live(text) and not any(zones[d][0] <= mid <= zones[d][1]
                                                 for d in dishes):
            dropped += 1                      # anlatilan yemek o anda ekranda yok
            continue
        kept.append(item)
    return kept, dropped


def _role_score(text, role):
    """Metinde o role ait kac rol kelimesi geciyor."""
    words = set(_norm(text).split())
    return sum(1 for k in ROLE_KEYS[role] if any(w.startswith(k) for w in words))


def _role_of(text):
    """Cumlenin ROLUNU kelimelerinden okur (hook/intro/main/close) ya da "" dondurur."""
    words = set(_norm(text).split())
    # esitlikte daha BELIRGIN rol kazanir: deneyim ve karar cumleleri kurgunun degerli
    # parcalaridir, "geldi/var" gibi genel ifadelerle intro'ya kaymamalari gerekir.
    best, score = "", 0
    for role in ("main", "close", "intro", "hook"):
        n = sum(1 for k in ROLE_KEYS[role] if any(w.startswith(k) for w in words))
        if n > score:
            best, score = role, n
    return best


_VERDICT = ("guzel", "güzel", "nefis", "harika", "muthis", "müthiş", "lezzet", "ortalama",
            "ozellikle", "özellikle", "bence", "kesin", "inanilmaz", "inanılmaz", "tavsiye",
            "bayildim", "bayıldım", "efsane", "ustunde", "üstünde", "yumusak", "yumuşak")


_VERDICT_RE = re.compile("|".join(_VERDICT))


def _value(text):
    """Bir cumlenin kurgu degeri: icerik uzunlugu + yorum/karar tasiyorsa bonus."""
    norm = _norm(text)
    return len(norm.split()) + 6 * sum(1 for k in _VERDICT if k in norm)


def prune_topics(ranges, segments, gap=None):
    """AYNI ANI/EYLEMI iki kez anlatan parcalardan EN IYISINI tutar, digerini ATAR.

    Insan kurgucu "Simdi deneyelim." dedikten sonra "Baharatlarini dagittigina gore
    simdi deneyelim." cumlesini kurguya koymaz: ayni eylemin ikinci cekimidir. Ayni sey
    ovgu icin de gecerli ("Cok guzel." + "Gercekten cok guzel olmus.").

    Iki parca birbirine gap saniyeden yakinsa ve:
      - ayni yemegi anlatiyorsa (eski davranis), ya da
      - same_moment: ayni eylem/ovgu kokunu paylasiyor, kisa olani uzun olanin icinde,
        veya anlam olarak ayni seyi soyluyorsa
    kazanan _value'si yuksek olan (icerik + yorum/karar bonusu) parcadir; diger ATILIR.
    Kaynakta bitisik (<0.5 sn) parcalar ayni konusmanin devamidir, tekrar sayilmaz.
    """
    if not segments or len(ranges) < 2:
        return ranges, 0
    gap = getattr(config, "TOPIC_GAP", 8.0) if gap is None else gap
    items = sorted(ranges)
    texts = [_text_of(segments, i[0], i[1]) for i in items]
    drop, dropped = set(), 0
    for a in range(len(items)):
        for b in range(a + 1, len(items)):
            if a in drop or b in drop:
                continue
            if items[b][0] - items[a][1] > gap:
                break
            if items[b][0] - items[a][1] < 0.5:
                continue        # kaynakta bitisik: ayni konusmanin devami, tekrar degil
            if not ((_dishes(texts[a]) & _dishes(texts[b]))
                    or same_moment(texts[a], texts[b])):
                continue
            loser = a if _value(texts[a]) < _value(texts[b]) else b
            drop.add(loser)
            dropped += 1
    return [i for n, i in enumerate(items) if n not in drop], dropped


def trim_opening(ranges, segments, floor=None):
    """Videonun basindaki HATALI/TAM BASLAMAMIS acilisi kirpar (CapCut refleksi).

    Kurgucu ilk is olarak kamera acildiktan sonraki "ııı", bogaz temizleme, yarim
    kalmis giris denemesini atar ve videoyu ilk DOLU cumleden baslatir. Burada en erken
    parcanin ilk ibaresi deger tasimiyorsa (dolgu, tek kelime, yarim cumle) parca bir
    sonraki cumleden baslatilir; parca tek cumleden olusuyorsa dokunulmaz.
    """
    if not ranges or not segments:
        return ranges
    floor = getattr(config, "WEAK_SENTENCE", 4) if floor is None else floor
    items = sorted(ranges)
    s, e, rest = items[0][0], items[0][1], tuple(items[0][2:])
    inner = [g for g in segments if g["end"] > s + 0.05 and g["start"] < e - 0.05]
    while len(inner) > 1 and _value(inner[0]["text"]) < floor:
        s = inner[1]["start"]
        inner = inner[1:]
    if e - s < 0.8:
        return items
    return [(round(s, 2), round(e, 2)) + rest] + items[1:]


def _is_trash(text):
    """KURAL 1 tek karar noktasi: bu metin videoya girecek SUNUM mu, kamera arkasi mi.

    Kamera arkasi her kosulda coptur. Baston alma/duzeltme isareti ("pardon", "neyse")
    tasiyan cumle ise gercek bir bilgi/yorum tasiyorsa korunur.
    """
    kind = editor_rules.is_outtake(text)
    return kind == "crew" or (kind == "retake"
                              and _value(text) < getattr(config, "WEAK_SENTENCE", 4))


def reject_outtakes(ranges, segments):
    """KURAL 1 — FIRE REDDI: kamera arkasi / cop parcalari kurgudan atar.

    Llama 3 bazen kameramanla konusmayi ("Yok devam et.") ya da baston almayi
    ("Bir daha alalim.") icerik sanip secer. Burada her parcanin metni "videoya girecek
    SUNUM mu, kamera arkasi mi" diye siniflanir: kamera arkasi her kosulda atilir,
    baston alma/duzeltme ise parca gercek bir bilgi/yorum tasimiyorsa atilir.
    """
    if not segments or not ranges:
        return ranges, 0
    kept, dropped = [], 0
    for item in sorted(ranges):
        if _is_trash(_text_of(segments, item[0], item[1])):
            dropped += 1
            continue
        kept.append(item)
    return (kept, dropped) if kept else (sorted(ranges), 0)


def golden_flow(ranges, segments):
    """KURAL 3 — GOLDEN TEMPLATE: parcayi anlattigi yemegin fazina oturtur.

    Faz sirasi degismez (kanca -> baslangic -> ana yemek -> kapanis) ama fazi YEMEK
    belirlemez, anlatinin islevi belirler. Burada yalnizca su duzeltme yapilir: parca
    TEK bir fazin yemegini CANLI anlatiyorsa (corba iciliyor, tatli kesiliyor) etiketi
    o faza cekilir — "ekranda corba varken tavuktan bahsetme" kuralinin etiket tarafi.
    Kanca (mekana gelis) ve birden fazla yemegi anan karsilastirma cumleleri zorlanmaz.
    Ikinci is faz sirasini korumak: kanca -> baslangic -> ana yemek -> kapanis sirasi
    GERIYE DONMEZ; ana yemekten sonra gelen parca yeniden "kanca" etiketi alamaz.
    """
    if not segments or not ranges:
        return ranges, 0
    out, fixed, cur = [], 0, 0
    # Bir rolu TEK BASINA tasiyan parca sira onarimi yuzunden etiketini kaybetmez:
    # faz sirasi onemlidir ama bos faz daha kotudur (kurgu 3 fazli kalir).
    held = {}
    for item in ranges:
        held[item[2]] = held.get(item[2], 0) + 1
    for s_, e_, role in sorted(ranges):
        text = _text_of(segments, s_, e_)
        course = editor_rules.course_phase(text)
        if course and role != "hook" and role != course and _is_live(text):
            role, fixed = course, fixed + 1
        # Faz sirasi GERIYE DONMEZ: ana yemekten sonra gelen bir parca yeniden "kanca"
        # olamaz. Parcanin kendi metni o fazi guclu isaret etmiyorsa (rol kelimesi yok,
        # yemek de o faza ait degil) bir onceki faza cekilir.
        i = PHASES.index(role)
        if i < cur and course != role and _role_score(text, role) < 2 and held.get(role, 0) > 1:
            held[role] -= 1
            role, i, fixed = PHASES[cur], cur, fixed + 1
        cur = max(cur, i)
        out.append((s_, e_, role))
    return out, fixed


def _tighten(ranges, segments, floor=None):
    """Secilen blogun ICINDEN deger tasimayan kisa cumleleri atar — gercek jump-cut.

    Llama 3 sik sik tek bir genis aralik donduruyor ("0.0-14.3") ve icinde "Soyle
    soyleyeyim.", "Musaadenizle.", "Peki gel." gibi hicbir sey anlatmayan cumleler
    kaliyor; kurgu agirlasiyor. Referans profesyonel kurguda bu cumleler kesilmis,
    sahne ortancasi 1.3 sn. Burada blogun icindeki 2 sn'den kisa ve _value'si floor
    altinda kalan (yorum/karar kelimesi olmayan, 3 kelimeden az) cumleler atilir;
    blok onlardan bolunur, yani kesim gercekten olusur.
    """
    floor = getattr(config, "WEAK_SENTENCE", 4) if floor is None else floor
    out, dropped = [], 0
    for item in ranges:
        s, e, rest = item[0], item[1], tuple(item[2:])
        inner = [g for g in segments if g["end"] > s + 0.05 and g["start"] < e - 0.05]
        if len(inner) < 3:
            out.append(item)
            continue
        pieces = []
        for g in inner:
            a, b = max(s, g["start"]), min(e, g["end"])
            if b - a < 2.0 and _value(g["text"]) < floor:
                dropped += 1
                continue
            if pieces and a - pieces[-1][1] <= 0.35:
                pieces[-1] = (pieces[-1][0], b)
            else:
                pieces.append((a, b))
        out += [(round(a, 2), round(b, 2)) + rest for a, b in pieces if b - a >= 0.6]
    return out, dropped


def _split_long(ranges, segments, cap=None):
    """cap'ten uzun bloklari CUMLE SINIRINDAN ayri kliplere boler.

    Kaynakta bitisik olduklari icin goruntude kesim gorunmez, ama her parca kendi
    klibi olur: rol etiketi, zoom secimi ve butce dagitimi parca basina yapilabilir,
    rapordaki parca sayisi/ortalama sure gercek ritmi gosterir.
    """
    cap = getattr(config, "CLIP_SPLIT_SEC", 4.5) if cap is None else cap
    out = []
    for item in ranges:
        s, e, rest = item[0], item[1], tuple(item[2:])
        if e - s <= cap:
            out.append(item)
            continue
        cur = s
        for b in [g["end"] for g in segments if s < g["end"] < e]:
            if b - cur >= cap * 0.55 and e - b >= 1.2:
                out.append((round(cur, 2), round(b, 2)) + rest)
                cur = b
        out.append((round(cur, 2), round(e, 2)) + rest)
    return out


def _dish_counts(segments):
    """Her yemegin transkriptte kac cumlede anildigi: tek seferlik animlari ayirmak icin."""
    counts = {}
    for g in segments:
        for dish in _dishes(g["text"]):
            counts[dish] = counts.get(dish, 0) + 1
    return counts


# Yemekle/mekanla ilgisi olmayan gunluk laf isaretleri. Prompt bunlari elemesini
# soyluyor ama 8B model sik sik kaciriyor; bu parcalar kurguyu bolup tempoyu dusuruyor.
OFF_TOPIC = ("saat", "trafik", "telefon", "yagmur", "yağmur", "otopark", "park",
             "mesaj", "sarj", "şarj", "batarya", "kargo", "benzin", "yolda")


def check_flow(ranges, segments, duration):
    """SAHNE BAGLAMI: hikayeyi bolen ve gorsel olarak kopuk parcalari atar.

    Iki tipik kopukluk var:

    (1) GECERKEN SOYLENMIS LAF: cumle bir yemegi aniyor ama o yemek transkriptte
        baska hic gecmiyor ("Bugun bir takviye alayim, tavuk corbasi varmis").
        Boyle bir yemek hic masaya gelmez, kamerada hic gorunmez; kurguya girince
        izleyici olmayan bir seyin anlatildigini duyar. Tek seferlik anim + yorum/karar
        kelimesi yok + kisa parca ise atilir.

    (2) ARAYA GIREN ALAKASIZ SAHNE: komsu iki parca ayni konuyu surdururken
        (ornegin kofte anlatimi) aradaki parca onlarla hicbir konu paylasmiyorsa
        (menu/hesap goruntusu) kurgu "kofte -> hesap -> kofte" diye ziplar. Aradaki
        parca atilir, boylece iki kofte sahnesi birbirini tamamlar.

    Verdict/karar cumleleri (kapanis, karsilastirma) hicbir kosulda atilmaz: onlar
    birden fazla yemegi birden anar ve kurgunun en degerli parcalaridir.
    """
    if not getattr(config, "FLOW_CHECK", True) or not segments or len(ranges) < 2:
        return ranges, 0
    counts = _dish_counts(segments)
    items = sorted(ranges)
    texts = [_text_of(segments, i[0], i[1]) for i in items]
    topics = [_dishes(t) for t in texts]
    strong = [bool(_VERDICT_RE.search(_norm(t))) for t in texts]

    drop = set()
    for n, item in enumerate(items):
        if strong[n]:
            continue
        # (1) gecerken soylenmis laf: andigi TUM yemekler tek seferlik
        if topics[n] and all(counts.get(d, 0) <= 1 for d in topics[n]):
            if item[1] - item[0] <= getattr(config, "ORPHAN_MAX_SEC", 4.0):
                drop.add(n)
                continue
        # (2) konu disi gunluk laf: yemek de yok, yorum/karar da yok
        words = set(_norm(texts[n]).split())
        if not topics[n] and any(w.startswith(k) for k in OFF_TOPIC for w in words):
            drop.add(n)
            continue
        # (3) araya giren alakasiz sahne
        if 0 < n < len(items) - 1 and topics[n - 1] and topics[n + 1]:
            if (topics[n - 1] & topics[n + 1]) and not (topics[n] & topics[n - 1]) \
                    and not (topics[n] & topics[n + 1]):
                drop.add(n)
    kept = [i for n, i in enumerate(items) if n not in drop]
    return (kept, len(drop)) if kept else (items, 0)


def _fill_phase(ranges, duration):
    """Etiketsiz parcalara video icindeki konumuna gore faz atar."""
    out = []
    for s, e, p in ranges:
        if not p:
            pos = s / duration if duration else 0.0
            p = next(name for edge, name in PHASE_BY_POS if pos < edge)
        out.append((s, e, p))
    return out


def label_roles(ranges, segments, duration):
    """Parcanin rolunu ONCE cumlenin kendisinden okur, bulamazsa konumdan atar.

    Modelin verdigi etiket korunur; etiket yoksa "bu cumle ne ise yariyor" sorusunun
    cevabi kelimelerden cikarilir (ilk isirik/tat -> main, tavsiye/karar -> close...).
    Boylece faz, yemegin sirasina degil cumlenin islevine bagli olur.
    """
    out = []
    for s, e, p in ranges:
        if segments:
            text = _text_of(segments, s, e)
            role = _role_of(text)
            # Model etiketi varsa korunur; ama cumle ACIK SECIK baska bir rolu
            # isaretliyorsa (en az 2 rol kelimesi) cumlenin kendisi hakli sayilir.
            if role and (not p or _role_score(text, role) >= 2):
                p = role
        out.append((s, e, p))
    return _fill_phase(out, duration)


def _balance(ranges, budget, min_total, min_clip):
    """Kurgu akisini kurar: DORT katmanin her birinden parca, min_total-budget arasi sure.

    Eski surumde butce zaman sirasiyla harcandigi icin ana yemek katmani "butce bitti"
    gerekcesiyle disarda kalabiliyordu; video corbadan tatliya atliyordu. Artik butce
    once her katmana BIR parca icin ayrilir (kalan katmanlara min_clip kadar yer rezerve
    edilir), dort katman dolduktan sonra kalan butce min_total'a ulasmak icin ikinci
    parcalara dagitilir.
    """
    buckets = {name: sorted(i for i in ranges if i[2] == name) for name in PHASES}
    chosen, total = [], 0.0

    for n, name in enumerate(PHASES):
        # close katmaninda en SON cumle en iyi kapanistir; digerlerinde en erken olan akisi kurar
        pool = buckets[name][::-1] if name == "close" else buckets[name]
        reserve = min_clip * (len(PHASES) - n - 1)
        for item in pool:
            dur = item[1] - item[0]
            if total + dur + reserve <= budget:
                chosen.append(item)
                total += dur
                break

    used = {name: sum(1 for i in chosen if i[2] == name) for name in PHASES}
    # Ikinci parcalar ONEM sirasina gore dagitilir: ana yemek > tanitim > kapanis > kanca.
    # Zaman sirasiyla dagitmak butceyi videonun basinda tuketip ana yemegi tek parcaya
    # mahkum ediyordu; ana yemek ne kadar detayli olursa kurgu o kadar doyurucu.
    priority = {"main": 0, "intro": 1, "close": 2, "hook": 3}
    floor = min_clip - 0.05                   # 1.8 sn'lik parca 1.79999 cikip elenmesin
    for item in sorted(ranges, key=lambda it: (priority.get(it[2], 9), it[0])):
        if total >= min_total:
            break
        dur = item[1] - item[0]
        if item in chosen or used.get(item[2], 0) >= PHASE_MAX or dur < floor:
            continue
        if total + dur > budget:
            continue
        chosen.append(item)
        used[item[2]] = used.get(item[2], 0) + 1
        total += dur

    # Sure hala min_total'in altindaysa rol KOTASI kaldirilir: model parcalarin cogunu
    # ayni role etiketlediginde (8B modelde sik) kurgu 27 sn'de kaliyordu. Kisa kalmak,
    # bir rolden fazla parca almaktan daha buyuk kusur — izleyici rol sayisini saymaz.
    if total < min_total:
        for item in sorted(ranges, key=lambda it: -(it[1] - it[0])):
            if total >= min_total:
                break
            dur = item[1] - item[0]
            if item in chosen or dur < floor or total + dur > budget:
                continue
            chosen.append(item)
            total += dur

    return sorted(chosen)                                  # render zaman sirasiyla yapiliyor


def _rescue(phase, segments, duration, min_clip, taken):
    """Bir katman bos kalirsa transkriptten anahtar kelimeyle parca kurtarir.

    8B model bazen ana yemegi hic etiketlemiyor ve kurgu corba -> tatli atlamasi yapiyor.
    Boyle bir durumda o katmanin kelime havuzuna en cok uyan, katmanin zaman penceresine
    dusen ve zaten secilmis parcalarla cakismayan segment alinir. Segment min_clip'ten
    kisaysa komsu segmentlerle (cumle sinirlarinda) genisletilir.
    """
    lo, hi = PHASE_WINDOW[phase]
    keys = PHASE_KEYS[phase]
    best, best_score = None, 0
    for i, g in enumerate(segments):
        pos = g["start"] / duration if duration else 0.0
        if not lo <= pos < hi:
            continue
        if _is_trash(g["text"]):                           # KURAL 1: cop kurtarilmaz
            continue
        words = set(_norm(g["text"]).split())
        score = sum(1 for k in keys if any(w.startswith(k) for w in words))
        if not score or score <= best_score:
            continue
        s, e, j = g["start"], g["end"], i
        while e - s < min_clip and j + 1 < len(segments) and segments[j + 1]["start"] - e < 1.0:
            j += 1
            e = segments[j]["end"]
        if e - s < min_clip or any(e > ts and s < te for ts, te, *_ in taken):
            continue
        best, best_score = (round(s, 2), round(e, 2), phase), score
    return best


def _fill_budget(ranges, segments, duration, min_clip, min_total):
    """Sure min_total'in altinda kaldiysa EN DEGERLI kullanilmamis cumlelerle tamamlar.

    _rescue yalnizca rol anahtar kelimesi gecen ve dar bir zaman penceresine dusen
    segmentleri bulabiliyor; havuz tukendiginde kurgu 27 sn'de kaliyordu. Insan kurgucu
    bu noktada "en iyi kalan anlar"i alir: burada da kalan segmentler _value (icerik +
    yorum/karar bonusu) sirasina gore, cakismayacak sekilde eklenir. Dolgu cumleler
    (WEAK_SENTENCE altindakiler) alinmaz.
    """
    floor = getattr(config, "WEAK_SENTENCE", 4)
    out = list(ranges)
    total = sum(e - s for s, e, _ in out)
    pool = sorted(segments, key=lambda g: -_value(g["text"]))
    for g in pool:
        if total >= min_total:
            break
        if _value(g["text"]) < floor or _is_trash(g["text"]):
            continue
        s, e = g["start"], g["end"]
        if e - s < min_clip:                               # kisa cumleyi komsusuyla uzat
            e = min(duration, s + min_clip)
        if any(e > ts and s < te for ts, te, *_ in out):
            continue
        role = _role_of(g["text"]) or next(
            name for edge, name in PHASE_BY_POS if (s / duration if duration else 0) < edge)
        if sum(1 for i in out if i[2] == role) >= PHASE_MAX:
            continue
        out.append((round(s, 2), round(e, 2), role))
        total += e - s
    return sorted(out)


def _ensure_flow(ranges, segments, duration, min_clip, min_total):
    """Eksik katmani ve eksik sureyi kurtarilan parcalarla tamamlar (akis hep 4 katmanli)."""
    if not getattr(config, "PHASE_RESCUE", True) or not segments:
        return ranges
    out = list(ranges)
    for name in PHASES:                                    # 1) bos kalan katmanlar
        if not any(i[2] == name for i in out):
            got = _rescue(name, segments, duration, min_clip, out)
            if got:
                out.append(got)
    total = sum(e - s for s, e, _ in out)
    # 2) sure min_total'in altindaysa ikinci parcalar ONEM sirasina gore eklenir:
    # ana yemek > tanitim > kapanis > kanca. Kanca tek guclu cumle olmali, uzatmak
    # videonun basini sarkitiyor; ana yemek ise ne kadar detayli olursa o kadar iyi.
    for name in ("main", "intro", "close", "hook"):
        while total < min_total and sum(1 for i in out if i[2] == name) < PHASE_MAX:
            got = _rescue(name, segments, duration, min_clip, out)
            if not got:
                break
            out.append(got)
            total += got[1] - got[0]
    return _fill_budget(sorted(out), segments, duration, min_clip, min_total)


def _reason_for(s, e, reasons):
    """Parcanin gerekcesi: modelin HANGI araligindan turediyse onun 'why' metni.

    _tighten/_split_long parca sinirlarini degistirdigi icin gerekceler birebir
    anahtarla bulunamiyor; once kapsayan aralik, yoksa kesisen aralik aranir.
    """
    partial = ""
    for (a, b), text in reasons.items():
        if a - 0.6 <= s and e <= b + 0.6:
            return text
        if not partial and b > s and a < e:
            partial = text
    return partial


def _windows(segments, window_sec):
    """Uzun transkripti pencerelere boler (8B modelin baglamini asmamak icin)."""
    groups, current, start = [], [], None
    for seg in segments:
        if start is None:
            start = seg["start"]
        if current and seg["end"] - start > window_sec:
            groups.append(current)
            current, start = [], seg["start"]
        current.append(seg)
    if current:
        groups.append(current)
    return groups


def _hint(index, total):
    """Pencereye videodaki konumuna gore hangi fazi aramasi gerektigini soyler."""
    if total == 1:
        return PHASE_HINTS["all"]
    if index == 1:
        key = "first"
    elif index == total:
        key = "last"
    else:
        key = "mid"
    return f"Bu, videonun {index}/{total}. bölümü. " + PHASE_HINTS[key]


def _as_text(segments):
    return "\n".join(f"[{s['start']:.1f}-{s['end']:.1f}] {s['text']}" for s in segments)


def fallback_highlight(words, duration, budget=None):
    """Ollama yoksa: konusmanin en yogun oldugu pencereyi secer."""
    budget = budget or config.HIGHLIGHT_MAX_SEC
    if not words or duration <= budget:
        return [(0.0, round(duration, 2))]
    best, best_score = (0.0, budget), -1
    step = max(1.0, budget / 10)
    t = 0.0
    while t + budget <= duration:
        score = sum(1 for w in words if t <= w["start"] < t + budget)
        if score > best_score:
            best, best_score = (t, t + budget), score
        t += step
    return [(round(best[0], 2), round(best[1], 2))]


def flow_fallback(segments, duration, budget=None, min_total=None, min_clip=None):
    """Ollama yoksa/yanit vermezse akisi anahtar kelimelerle kurar.

    Eski yedek sadece "konusmanin en yogun oldugu 60 saniye"yi aliyordu; bu tek parca
    oldugu icin hikaye akisi hic olusmuyordu. Simdi yedek de dort katmani (kanca,
    tanitim, ANA YEMEK, kapanis) kelime havuzlariyla doldurur.
    """
    budget = budget or config.HIGHLIGHT_MAX_SEC
    min_clip = min_clip or config.HIGHLIGHT_MIN_CLIP
    min_total = min_total or min(getattr(config, "HIGHLIGHT_MIN_SEC", 40.0), budget * 0.95)
    return _balance(_ensure_flow([], segments, duration, min_clip, min_total),
                    budget, min_total, min_clip)


def pick_highlights(transcript, duration, budget=None, model=None, on_progress=None):
    """{'ranges': [...], 'source': 'ollama'|'fallback', 'note': str} dondurur."""
    budget = budget or config.HIGHLIGHT_MAX_SEC
    min_total = min(getattr(config, "HIGHLIGHT_MIN_SEC", 40.0), budget * 0.95)
    min_clip = config.HIGHLIGHT_MIN_CLIP
    segments = transcript.get("segments") or []
    words = transcript.get("words") or []

    if not segments:
        return {"ranges": fallback_highlight(words, duration, budget), "source": "fallback",
                "note": "Transkriptte segment yok."}
    if not is_available():
        flow = flow_fallback(segments, duration, budget, min_total, min_clip)
        if flow:
            return {"ranges": [(s, e) for s, e, _ in flow], "source": "keywords",
                    "phases": [p for _, _, p in flow],
                    "note": f"Ollama kapali ({config.OLLAMA_URL}); akis anahtar kelimelerle "
                            f"kuruldu ({' > '.join(p for _, _, p in flow)})."}
        return {"ranges": fallback_highlight(words, duration, budget), "source": "fallback",
                "note": f"Ollama kapali ({config.OLLAMA_URL}); yogunluk heuristigi kullanildi."}

    groups = _windows(segments, config.HIGHLIGHT_WINDOW_SEC)
    per_window = max(budget / max(1, len(groups)), min_clip * 2)
    target = getattr(config, "CLIP_TARGET_SEC", 2.5)
    candidates, errors, reasons = [], [], {}
    for i, group in enumerate(groups, 1):
        if on_progress:
            on_progress(f"AI yonetmen {i}/{len(groups)} bolumu okuyor")
        try:
            part = _hint(i, len(groups))
            raw = _ask(PROMPT.format(part=part, budget=per_window,
                                     min_total=max(per_window * 0.6, min_clip * 2),
                                     min_clip=min_clip,
                                     ideal=max(3, round(per_window / target)),
                                     transcript=_as_text(group)), model=model)
            candidates += _parse_ranges(raw, reasons)
        except OllamaError as exc:
            errors.append(str(exc))

    ranges = _merge(_snap(candidates, segments), duration, min_clip)
    # 0) RITIM: blok icindeki dolgu cumleleri atilir, uzun bloklar cumleden bolunur.
    ranges, filler = _tighten(ranges, segments)
    ranges = _split_long(ranges, segments)
    # 1) rol etiketi: modelin verdigi, yoksa cumlenin ISLEVINDEN okunan, yoksa konumdan.
    ranges, outtakes = reject_outtakes(ranges, segments)   # KURAL 1: kamera arkasi/cop
    ranges = label_roles(ranges, segments, duration)
    ranges, seated = golden_flow(ranges, segments)         # KURAL 3: fazina oturt
    # 2) goruntu/ses uyumu: anlattigi yemek o anda ekranda olmayan parca atilir.
    ranges, off_screen = check_context(ranges, segments, duration)
    # 3) metin tekrari (SequenceMatcher) + ayni konuyu iki kez anlatan parca elemesi.
    ranges, same_topic = prune_topics(_dedupe(ranges, segments), segments)
    # 4) sahne baglami: gecerken soylenmis laflar ve araya giren alakasiz sahneler.
    ranges, broken = check_flow(ranges, segments, duration)
    ranges = trim_opening(ranges, segments)                # hatali acilisi kirp
    ranges = _ensure_flow(ranges, segments, duration, min_clip, min_total)
    ranges, reseated = golden_flow(ranges, segments)       # kurtarilanlar da siraya girer
    seated += reseated
    ranges = _balance(_dedupe(ranges, segments), budget, min_total, min_clip)
    if not ranges:
        ranges = flow_fallback(segments, duration, budget, min_total, min_clip)
    if not ranges:
        note = "Ollama kullanilabilir aralik vermedi; yogunluk heuristigi kullanildi."
        if errors:
            note = f"{errors[0]} -> heuristik yedek."
        return {"ranges": fallback_highlight(words, duration, budget), "source": "fallback",
                "note": note}

    flow = " > ".join(p for _, _, p in ranges)
    total = sum(e - s for s, e, _ in ranges)
    extra = []
    if filler:
        extra.append(f"{filler} dolgu cumle blok icinden kesildi")
    if outtakes:
        extra.append(f"{outtakes} parca kamera arkasi/fire oldugu icin reddedildi")
    if seated:
        extra.append(f"{seated} parca fazina oturtuldu")
    if off_screen:
        extra.append(f"{off_screen} parca goruntu/ses uyumsuzlugundan atildi")
    if same_topic:
        extra.append(f"{same_topic} parca GEREKSIZ TEKRAR olarak atildi")
    if broken:
        extra.append(f"{broken} parca sahne baglamini bozdugu icin atildi")
    if errors:
        extra.append(f"{len(errors)} pencere hatali")
    return {"ranges": [(s, e) for s, e, _ in ranges], "source": "ollama",
            "phases": [p for _, _, p in ranges],
            # modelin dusunce zinciri ozeti: hangi parcayi neden sectigi
            "why": [_reason_for(s, e, reasons) for s, e, _ in ranges],
            "note": f"{config.OLLAMA_MODEL} ile {len(ranges)} parca / {total:.0f} sn "
                    f"(ortalama {total / len(ranges):.1f} sn, akis: {flow})"
                    + (" — " + ", ".join(extra) if extra else "")}
