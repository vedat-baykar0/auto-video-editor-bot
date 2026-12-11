# otonom-fellik-kurgu-botu

Telegram'dan komut ver, bilgisayarin videoyu kendisi kurgulasin. **Sifir API maliyeti**:
transkript lokal Whisper, "yonetmen" lokal Ollama, kurgu FFmpeg. Bulut yok, abonelik yok.

```
Telegram komutu  ->  Whisper (transkript)  ->  Ollama (highlight secimi)
                 ->  sessizlik kesimi      ->  FellikFellik altyazi
                 ->  tek gecis FFmpeg render  ->  output_videos/
```

## Kurulum

```bash
pip install -r requirements.txt          # whisper + telebot + requests
winget install Gyan.FFmpeg               # ffmpeg PATH'te olmali
winget install Ollama.Ollama             # lokal AI yonetmen
ollama pull llama3                       # veya: ollama pull mistral
```

`.env` (git'e gitmez):

```
TELEGRAM_TOKEN=123456:ABC...
OWNER_ID=123456789
```

## Kullanim

```bash
python telegram_bot.py                   # botu ac, arkana yaslan
```

Telegram'da:

| Komut | Ne yapar |
|---|---|
| `/youtube C:\videolar\vlog.mp4` | Tam video: sessizlik kesimi + fellik altyazi (yatay) |
| `/insta C:\videolar\uzun.mp4` | AI highlight (max 60 sn) + dikey 9:16 + altyazi |
| `/durum` | Kuyruk, suren is, Ollama durumu |
| `/son` | Son isin JSON raporu |

Dosya **Telegram'a yuklenmez**: bot diskteki yolu okur, 1 GB / 30 dk videolar sorunsuz.
Cikti `output_videos/` klasorune yazilir, bot sadece "bitti" mesaji atar.

Terminalden de calisir:

```bash
python main.py "D:/videolar/vlog.mp4" --mode insta --highlight-sec 45
python main.py --mode youtube --model base --words 2 --no-cut
```

## Klasor modu (otonom)

Dosya adi vermek yok: klasoru ver, icindeki her sey (mp4/mov/jpg/png) isme gore siralanip
dikey 1080x1920 tek videoda birlestirilir, sonra normal AI kurgu + fellik altyazi hattina girer.

```bash
python main.py "./videos" --mode insta
```

Telegram'dan ayni sey:

```
/insta ~\OneDrive\Desktop\YOUTUBE
/youtube ~\OneDrive\Desktop\YOUTUBE
```

Is bitince bot "klasorun icini silip yeni video atabilirsin" mesajini atar. Gecici birlesik
dosya (`temp/<klasor>_merged.mp4`) render sonrasi silinir (`--keep-temp` ile kalir).
Resim suresi: `--img-sec` (varsayilan 3 sn), botta `IMG_SEC`.

## Sadece birlestirme (resim + video -> dikey tek mp4)

```bash
python merge.py "D:/medya"                                  # isim sirasiyla birlestirir
python merge.py "D:/medya" -o output_videos/reels.mp4 --img-sec 2.5
```

Resim/video 1080x1920 siyah zemine sigdirilir, sessiz kliplere sessiz ses eklenir, tek ffmpeg gecisinde render alinir.

## Modüller

| Dosya | Isi |
|---|---|
| `src/merger.py` | Klasordeki resim+videolari dikey tek mp4'e birlestirir |
| `telegram_bot.py` | Uzaktan kumanda: komut kuyrugu, ilerleme mesajlari, sahip kilidi |
| `main.py` | Kurgu hatti: input -> transkript -> highlight -> kesim -> altyazi -> render |
| `src/transcriber.py` | Lokal Whisper, kelime bazli zaman damgasi |
| `src/ai_analyzer.py` | Ollama ile highlight secimi; Ollama kapaliysa yogunluk heuristigi |
| `src/silence.py` | `silencedetect` ile sessizlik -> tutulacak araliklar, zaman remap |
| `src/subtitles.py` | FellikFellik ASS: 1-2 kelime, parlak sari, kalin stroke, pop-in |
| `src/cutter.py` | Tek gecis render: `select` jump-cut + 9:16 crop + `ass` gomme |
| `src/ffmpeg_utils.py` | probe, encoder secimi (nvenc/qsv/x264), ilerleme takibi |
| `github_push.py` | .gitignore + token taramasi + init/commit/push |

Ayarlar tek yerde: `src/config.py` (altyazi rengi, font, sessizlik esigi, highlight suresi,
Ollama modeli, dikey cozunurluk, encoder).

## Yayinlama

```bash
python github_push.py                    # gh varsa repoyu acar ve pushlar
python github_push.py -m "altyazi stili"
```

Push oncesi stage'lenmis dosyalarda bot token / API anahtari taranir; bulunursa islem durur.
