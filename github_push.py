"""Projeyi GitHub'a tek komutla yayinlar: guvenlik taramasi -> init -> commit -> push.

Kullanim:
    python github_push.py                        # repo: otonom-fellik-kurgu-botu (gh varsa otomatik acar)
    python github_push.py -m "altyazi stili"     # sadece commit + push
    python github_push.py --remote https://github.com/kullanici/otonom-fellik-kurgu-botu.git
    python github_push.py --public

Not: .env (bot token) .gitignore'da; betik push oncesi sizdirilmis token arar ve bulursa durur.
"""
import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO_NAME = "otonom-fellik-kurgu-botu"
SECRET_PATTERNS = [
    (re.compile(r"\b\d{8,12}:[A-Za-z0-9_-]{30,}\b"), "Telegram bot token"),
    (re.compile(r"\bsk-[A-Za-z0-9]{20,}\b"), "OpenAI/Anthropic API anahtari"),
    (re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"), "GitHub token"),
]
GITIGNORE = """# gizli bilgiler
.env
*.token

# medya ve ara dosyalar
input_videos/
output_videos/
temp/
*.mp4
*.mov
*.mkv
*.webm
*.wav
*.ass
*_transcript.json

# python
__pycache__/
*.py[cod]
venv/
.venv/
env/
*.egg-info/
.pytest_cache/

# editor / os
.vscode/
.idea/
.DS_Store
Thumbs.db
"""


def git(*args, check=True, capture=True):
    proc = subprocess.run(["git", *args], cwd=ROOT, text=True, errors="replace",
                          capture_output=capture)
    if check and proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} basarisiz:\n"
                           f"{(proc.stderr or proc.stdout or '').strip()[-1500:]}")
    return (proc.stdout or "").strip()


def ensure_gitignore():
    path = ROOT / ".gitignore"
    if not path.exists():
        path.write_text(GITIGNORE, encoding="utf-8")
        print("[+] .gitignore olusturuldu")
    elif ".env" not in path.read_text(encoding="utf-8"):
        path.write_text(path.read_text(encoding="utf-8").rstrip() + "\n.env\n", encoding="utf-8")
        print("[+] .gitignore'a .env eklendi")


def staged_files():
    return [f for f in git("diff", "--cached", "--name-only").splitlines() if f.strip()]


def scan_secrets(files):
    """Stage'lenmis dosyalarda token arar; (dosya, tur, satir) listesi dondurur."""
    hits = []
    for rel in files:
        path = ROOT / rel
        if not path.is_file() or path.stat().st_size > 2_000_000:
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            for pattern, label in SECRET_PATTERNS:
                if pattern.search(line):
                    hits.append((rel, label, i))
    return hits


def init_repo(branch):
    if not (ROOT / ".git").is_dir():
        git("init")
        print("[+] git init")
    git("symbolic-ref", "HEAD", f"refs/heads/{branch}", check=False)
    for key, val in (("user.name", "Kurgu Botu"), ("user.email", "bot@localhost")):
        if not git("config", "--get", key, check=False):
            git("config", key, val)


def set_remote(remote, repo, public):
    current = git("remote", "get-url", "origin", check=False)
    if remote:
        git("remote", "set-url" if current else "add", "origin", remote)
        print(f"[+] origin -> {remote}")
        return True
    if current:
        print(f"[=] origin zaten tanimli: {current}")
        return True
    if shutil.which("gh"):
        vis = "--public" if public else "--private"
        proc = subprocess.run(["gh", "repo", "create", repo, vis, "--source", ".",
                               "--remote", "origin"], cwd=ROOT, text=True,
                              errors="replace", capture_output=True)
        if proc.returncode == 0:
            print(f"[+] GitHub'da repo acildi: {repo} ({vis})")
            return True
        print(f"[!] gh repo create basarisiz: {(proc.stderr or '').strip()[:400]}")
    print("[!] origin yok. Ya 'gh auth login' yap ya da:\n"
          f"    python github_push.py --remote https://github.com/<kullanici>/{repo}.git")
    return False


def main():
    p = argparse.ArgumentParser(description="Projeyi GitHub'a pushla")
    p.add_argument("-m", "--message", default="Otonom fellik kurgu botu: Ollama + Whisper + FFmpeg hatti")
    p.add_argument("--repo", default=REPO_NAME, help="GitHub repo adi")
    p.add_argument("--remote", help="hazir remote URL (gh yoksa)")
    p.add_argument("--branch", default="main")
    p.add_argument("--public", action="store_true", help="gh ile acarken public yap")
    p.add_argument("--force-secrets", action="store_true", help="token uyarisina ragmen devam et")
    args = p.parse_args()

    if not shutil.which("git"):
        sys.exit("git PATH'te yok. https://git-scm.com/download/win")

    try:
        ensure_gitignore()
        init_repo(args.branch)
        git("add", "-A")
        files = staged_files()
        if not files:
            print("[=] Commit edilecek degisiklik yok.")
        else:
            hits = scan_secrets(files)
            if hits and not args.force_secrets:
                for rel, label, line in hits:
                    print(f"[X] {rel}:{line} -> {label}")
                sys.exit("\nPush iptal: gizli bilgi stage'lenmis. Token'i .env'e tasi "
                         "(.gitignore'da) veya --force-secrets ile zorla.")
            git("commit", "-m", args.message)
            print(f"[+] commit: {len(files)} dosya")

        if not set_remote(args.remote, args.repo, args.public):
            sys.exit(1)
        git("branch", "-M", args.branch, check=False)
        git("push", "-u", "origin", args.branch, capture=False)
        url = git("remote", "get-url", "origin", check=False)
        print(f"\n[OK] Yayinda: {url}")
    except RuntimeError as exc:
        sys.exit(f"[X] {exc}")


if __name__ == "__main__":
    main()
