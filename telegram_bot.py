"""Uzaktan kumanda botu: devasa dosyalari Telegram'a yuklemeden yerinde isler.

Kullanim (botun sohbetinde):
    /youtube C:\\videolar\\vlog.mp4     -> tam video, sessizlik kesimi + fellik altyazi
    /insta   C:\\videolar\\uzun.mp4     -> AI highlight (<=60 sn) + dikey 9:16 + altyazi
    /insta   C:\\Desktop\\YOUTUBE        -> KLASOR: icindeki tum medya (mp4/mov/jpg/png)
                                       isme gore dikey birlestirilir, sonra AI kurgu
    /durum                             -> kuyruk ve sistem durumu
    /son                               -> son isin raporu

Dosya botla ALINMAZ, gonderilmez: 1 GB / 30 dk videolar diskte okunur,
cikti output_videos klasorune yazilir. Calistirmak icin: python telegram_bot.py
"""
import json
import os
import queue
import threading
import time
import traceback
from argparse import Namespace
from pathlib import Path

import telebot
from telebot import apihelper

from main import MODES, VIDEO_EXT, build_parser, process
from src import ai_analyzer, config
from src.merger import collect

ROOT = Path(__file__).resolve().parent


def load_env(path=ROOT / ".env"):
    """Basit .env okuyucu (ek bagimlilik yok)."""
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
    except OSError:
        pass


load_env()
TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
OWNER_ID = int(os.environ.get("OWNER_ID") or 0)

if not TOKEN:
    raise SystemExit(f"TELEGRAM_TOKEN yok. {ROOT / '.env'} dosyasina ekle:\n"
                     "TELEGRAM_TOKEN=123456:ABC...\nOWNER_ID=123456789")

apihelper.CONNECT_TIMEOUT = 60
apihelper.READ_TIMEOUT = 180
bot = telebot.TeleBot(TOKEN, threaded=True)

IMG_SEC = 3.0          # klasor modunda resim basina ekran suresi

jobs = queue.Queue()
state = {"current": None, "started": 0.0, "last": None, "done": 0, "failed": 0,
         "step": ""}


# ---------------------------------------------------------------- yardimcilar
def is_owner(msg):
    return not OWNER_ID or msg.from_user.id == OWNER_ID


def clean_path(raw):
    raw = (raw or "").strip().strip('"').strip("'")
    return Path(os.path.expandvars(raw)).expanduser() if raw else None


def job_args(path, mode):
    """main.py'nin kendi varsayilanlarini kullan, sadece gerekeni ez."""
    args = build_parser().parse_args([])
    args.input, args.mode = str(path), mode
    args.img_sec = IMG_SEC
    return args


def human(sec):
    return f"{sec / 60:.1f} dk" if sec >= 60 else f"{sec:.0f} sn"


HEARTBEAT = 60         # bu kadar sn sessiz kalirsa mesaj kendini tazeler


class Status:
    """Tek mesaji guncelleyerek ilerleme gosterir (sohbeti kirletmez).

    Ayrica kalp atisi thread'i var: Whisper/Llama gibi progress vermeyen asamalarda
    bile en fazla HEARTBEAT sn sessiz kalir, "kac dk gecti" bilgisi dusmeye devam eder.
    """

    def __init__(self, chat_id, text):
        self.chat_id, self.text = chat_id, text
        self.last_edit, self.t0, self.done = 0.0, time.time(), False
        self.lock = threading.Lock()
        try:
            self.msg_id = bot.send_message(chat_id, text).message_id
        except Exception:
            self.msg_id = None
        threading.Thread(target=self._beat, daemon=True).start()

    def _beat(self):
        while not self.done:
            time.sleep(10)
            if not self.done and time.time() - self.last_edit >= HEARTBEAT:
                self._push(self.text)

    def _push(self, text):
        with self.lock:
            if not self.msg_id:
                return
            self.last_edit = time.time()
            try:
                bot.edit_message_text(f"{text}\n⏱ {human(time.time() - self.t0)} gecti",
                                      self.chat_id, self.msg_id)
            except Exception:
                pass

    def set(self, text, force=False):
        self.text = text
        if force or time.time() - self.last_edit >= 3:
            self._push(text)

    def stop(self):
        self.done = True


# ---------------------------------------------------------------- isci thread
def worker():
    """Kuyrugu isler. Hicbir hata thread'i oldurmez, is her durumda kuyruktan dusar."""
    while True:
        job = jobs.get()
        try:
            run_job(*job)
        except Exception:
            traceback.print_exc()
            try:
                bot.send_message(job[0], f"❌ Beklenmeyen hata, is iptal edildi:\n"
                                         f"{traceback.format_exc()[-800:]}")
            except Exception:
                pass
        finally:
            state["current"], state["step"] = None, ""
            jobs.task_done()


def run_job(chat_id, path, mode):
    state["current"], state["started"] = (path, mode), time.time()
    status = Status(chat_id, f"🎬 {path.name} alindi, {mode} kurgusu basliyor...")

    def progress(msg):
        state["step"] = msg
        status.set(f"{'⏳' if msg.startswith('Adim') else '⚙️'} {msg}")

    try:
        try:
            report = process(job_args(path, mode), on_progress=progress)
            state["last"], state["done"] = report, state["done"] + 1
            status.set(f"✅ Render bitti: {Path(report['output']).name}", force=True)

            if report.get("merged"):
                folder = Path(report["merged"]["folder"])
                skipped = report["merged"].get("skipped") or []
                bot.send_message(chat_id,
                    f"✅ Klasördeki tüm dosyalar kurgulandı! Çıktı 'output_videos' klasörüne "
                    f"kaydedildi. Artık o klasörün ({folder.name}) içini silip yeni medyalar "
                    f"atabilirsin."
                    + (f"\n\n⚠️ Okunamadigi icin atlanan {len(skipped)} dosya: "
                       f"{', '.join(skipped[:5])}" if skipped else ""))

            extra = ""
            if report.get("merged"):
                m = report["merged"]
                extra = f"\n📂 Klasor: {len(m['files'])} dosya birlestirildi ({m['duration']:.0f} sn)"
            if report.get("highlight"):
                h = report["highlight"]
                extra += f"\n🤖 AI yonetmen: {h['source']} — {h['note']}"
            bot.send_message(chat_id,
                f"✅ {report['original_duration'] / 60:.0f} dakikalik videon kurgulandi ve "
                f"bilgisayarina kaydedildi. Sure: {report['elapsed_min']} dk\n\n"
                f"📁 {report['output']}\n"
                f"⏱ {human(report['original_duration'])} → {human(report['final_duration'])} "
                f"({report['segments_kept']} parca, {report['removed_silence']} sn sessizlik atildi)\n"
                f"🔤 {report['words']} kelime altyazi ({report['language']}, "
                f"whisper:{report['whisper_model']})\n"
                f"🖥 {report['encoder']}{' · dikey 9:16' if report['vertical'] else ''}{extra}")
        except Exception as exc:
            # Sessiz cokme yok: Traceback'in son satirlari aninda Telegram'a dusuyor,
            # is kuyruktan temizleniyor (zombi islem askida kalmiyor).
            state["failed"] += 1
            traceback.print_exc()
            tb = traceback.format_exc().strip().splitlines()
            tail = "\n".join(tb[-6:])[-1200:]
            status.set(f"❌ Hata oluştu: {type(exc).__name__}: {str(exc)[:200]}", force=True)
            bot.send_message(chat_id,
                f"❌ Hata oluştu: {path.name} islenemedi.\n"
                f"Asama: {state.get('step') or 'baslangic'}\n"
                f"{type(exc).__name__}: {str(exc)[:500]}\n\n"
                f"```\n{tail}\n```", parse_mode="Markdown")
    finally:
        status.stop()


# ---------------------------------------------------------------- komutlar
@bot.message_handler(commands=["start", "help", "yardim"])
def hello(msg):
    if not is_owner(msg):
        return
    bot.reply_to(msg,
        "Patron, sistem hazir. Dosya atma — yolunu yaz, gerisini ben hallederim:\n\n"
        "/youtube C:\\videolar\\vlog.mp4 — tam video, sessizlik kesimi + fellik altyazi\n"
        "/insta C:\\videolar\\uzun.mp4 — AI highlight (max "
        f"{config.HIGHLIGHT_MAX_SEC:.0f} sn) + dikey 9:16\n"
        f"/insta C:\\videos — KLASOR: icindeki tum "
        f"video/resimleri isme gore dikey birlestirir (resim {IMG_SEC:.0f} sn), sonra AI kurgu\n"
        "/durum — kuyruk ve sistem durumu\n/son — son isin raporu\n\n"
        f"Cikti klasoru: {config.OUTPUT_DIR}\nDosya boyutu siniri yok (1 GB+ sorun degil).")


@bot.message_handler(commands=["durum", "status"])
def status_cmd(msg):
    if not is_owner(msg):
        return
    if state["current"]:
        path, mode = state["current"]
        line = (f"⚙️ Isleniyor: {path.name} ({mode}), {human(time.time() - state['started'])}"
                f"\n   └ {state.get('step') or 'baslangic'}")
    else:
        line = "😴 Bos duruyorum, video yolu bekliyorum."
    bot.reply_to(msg, f"{line}\n📥 Kuyruk: {jobs.qsize()}\n"
                      f"✅ Biten: {state['done']} · ❌ Hata: {state['failed']}\n"
                      f"🧠 Ollama ({config.OLLAMA_MODEL}): "
                      f"{'acik' if ai_analyzer.is_available() else 'kapali (heuristik yedek)'}")


@bot.message_handler(commands=["son", "rapor"])
def last_cmd(msg):
    if not is_owner(msg):
        return
    if not state["last"]:
        return bot.reply_to(msg, "Henuz tamamlanmis is yok.")
    bot.reply_to(msg, json.dumps(state["last"], ensure_ascii=False, indent=2)[:3900])


@bot.message_handler(commands=list(MODES))
def enqueue(msg):
    if not is_owner(msg):
        return bot.reply_to(msg, "Bu bot kisiye ozel.")
    cmd, _, rest = msg.text.partition(" ")
    mode = cmd.lstrip("/").split("@")[0].lower()
    path = clean_path(rest)

    if not path:
        return bot.reply_to(msg, f"Yol ver patron: /{mode} C:\\videolar\\video.mp4 "
                                 f"ya da klasor: /{mode} C:\\Desktop\\YOUTUBE")
    try:
        if path.is_dir():
            files = collect(path)
            if not files:
                return bot.reply_to(msg, f"❌ Klasorde mp4/mov/jpg/png yok:\n{path}")
            size_gb = sum(f.stat().st_size for f in files) / 1073741824
            detail = f"{len(files)} dosya birlesecek, {size_gb:.2f} GB"
        elif path.is_file():
            if path.suffix.lower() not in VIDEO_EXT:
                return bot.reply_to(msg, f"❌ Video uzantisi degil: {path.suffix}")
            detail = f"{path.stat().st_size / 1073741824:.2f} GB"
        else:
            return bot.reply_to(msg, f"❌ Dosya ya da klasor bulunamadi:\n{path}")
    except OSError as exc:
        return bot.reply_to(msg, f"❌ Yola erisilemedi: {exc}")

    jobs.put((msg.chat.id, path, mode))
    ahead = jobs.qsize() - 1
    queued = f"\nOnunde {ahead} is var." if ahead > 0 else ""
    if path.is_dir():
        return bot.reply_to(msg, f"📁 Klasör algılandı. İçindeki {len(files)} adet medya "
                                 f"birleştirilip kurguya başlanıyor... ({mode}, {size_gb:.2f} GB)"
                                 + queued)
    bot.reply_to(msg, f"📥 Kuyruga alindi: {path.name} ({detail}, {mode})" + queued)


@bot.message_handler(content_types=["video", "document", "video_note"])
def no_upload(msg):
    if not is_owner(msg):
        return
    bot.reply_to(msg, "Dosya yuklemeye gerek yok (Telegram 20 MB'da bogulur).\n"
                      "Bilgisayardaki yolu ya da klasoru yaz: /youtube C:\\videolar\\video.mp4")


@bot.message_handler(func=lambda m: True)
def fallback(msg):
    if not is_owner(msg):
        return
    bot.reply_to(msg, "Anlamadim. /youtube veya /insta + dosya ya da klasor yolu. Detay: /yardim")


if __name__ == "__main__":
    config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    threading.Thread(target=worker, daemon=True).start()
    print(f"Bot ayakta. Cikti: {config.OUTPUT_DIR} | Ollama: "
          f"{'acik' if ai_analyzer.is_available() else 'kapali'} | Owner: {OWNER_ID or 'herkes'}")
    while True:
        try:
            bot.infinity_polling(timeout=60, long_polling_timeout=60, skip_pending=True)
        except Exception as exc:
            print(f"Polling hatasi, 5 sn sonra tekrar: {exc}")
            time.sleep(5)
