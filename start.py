"""Start the app on Windows, Mac or Linux. Needs Python 3.12 or later and Node 22 or later.

Everything lives in this folder: Python packages in .venv, your password, keys and trades in data.
Another port: set PORT=8090 once. It is remembered.
"""
import sys

if sys.version_info < (3, 12):
    sys.exit(f"This needs Python 3.12 or later, and this is {sys.version.split()[0]}. Install it from https://www.python.org/downloads/")

import hashlib, os, re, shutil, subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA, UI, WIN = ROOT / "data", ROOT / "frontend", os.name == "nt"
PY = ROOT / ".venv" / ("Scripts/python.exe" if WIN else "bin/python")


def run(*cmd, cwd=ROOT) -> None:
    if subprocess.run([str(c) for c in cmd], cwd=cwd).returncode:
        sys.exit("\nThat step failed. The lines above say why.")


def port() -> int:
    local = re.match(r"http://localhost:(\d+)", os.getenv("PUBLIC_URL", ""))
    saved = DATA / "port"
    text = os.getenv("PORT") or (local and local[1]) or (saved.read_text().strip() if saved.exists() else "") or "8000"
    if not text.isdigit() or not 1024 <= int(text) <= 65535:
        sys.exit(f"PORT must be a number from 1024 to 65535, not {text!r}")
    return int(text)


def screens() -> None:
    """Build the screens when their source files differ from the ones last built."""
    files = [p for d in ("app", "components", "lib") for p in (UI / d).rglob("*") if p.is_file()]
    files += [p for g in ("*.json", "*.ts", "*.mjs") for p in UI.glob(g) if p.name != "next-env.d.ts"]
    h = hashlib.sha256()
    for name, p in sorted((p.relative_to(UI).as_posix(), p) for p in files):
        h.update(name.encode() + p.read_bytes())
    built = UI / "out" / ".built"
    if built.exists() and built.read_text() == h.hexdigest():
        return
    node, npm = shutil.which("node"), shutil.which("npm")
    if not node or not npm:
        sys.exit("Node was not found. Install version 22 or later from https://nodejs.org, then open a new terminal and start again.")
    v = subprocess.run([node, "--version"], capture_output=True, text=True).stdout.strip()
    if int(re.sub(r"\D.*", "", v.lstrip("v")) or 0) < 22:
        sys.exit(f"This needs Node 22 or later, and this is {v}. Install it from https://nodejs.org")
    print("Building the screens. This takes a minute or two.", flush=True)
    run(npm, "ci", "--no-audit", "--no-fund", cwd=UI)
    run(npm, "run", "build", cwd=UI)
    built.write_text(h.hexdigest())


def main() -> None:
    n = port()
    DATA.mkdir(exist_ok=True)
    if not PY.exists():
        print("Setting up Python packages.", flush=True)
        run(sys.executable, "-m", "venv", ROOT / ".venv")
    run(PY, "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r", ROOT / "backend" / "requirements.txt")
    screens()
    (DATA / "port").write_text(str(n))
    os.environ.update(DATA_DIR=str(DATA), PYTHONUTF8="1")
    os.environ.setdefault("PUBLIC_URL", f"http://localhost:{n}")
    print(f"\nOpen http://localhost:{n} when you see 'Uvicorn running'. Press Ctrl+C here to stop.\n", flush=True)
    cmd = [str(PY), "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(n)]
    os.chdir(ROOT / "backend")
    if not WIN:
        os.execv(cmd[0], cmd)
    p = subprocess.Popen(cmd)
    while True:             # Ctrl+C reaches the app too, so wait for it to close by itself
        try:
            sys.exit(p.wait())
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
