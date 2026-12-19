"""Start everything with one command:  python scripts/start.py [--track] [--port 8000]

Builds the React dashboard if it is missing or out of date, then serves dashboard + API
on one port. --track also runs the tracking pipeline in the background.
"""
import argparse
import shutil
import subprocess
import sys
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FE = ROOT / "frontend"


def newest(p: Path) -> float:
    return max((f.stat().st_mtime for f in p.rglob("*") if f.is_file()), default=0)


def build_frontend():
    npm = shutil.which("npm")
    if not npm:
        sys.exit("npm not found: install Node.js")
    if not (FE / "node_modules").exists():
        subprocess.run([npm, "install"], cwd=FE, check=True)
    dist = FE / "dist"
    src_time = max(newest(FE / "src"), (FE / "index.html").stat().st_mtime)
    if not dist.exists() or newest(dist) < src_time:
        print("building dashboard...")
        subprocess.run([npm, "run", "build"], cwd=FE, check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--track", action="store_true", help="also run the tracking pipeline")
    a = ap.parse_args()

    build_frontend()
    procs = []
    if a.track:
        procs.append(subprocess.Popen([sys.executable, str(ROOT / "scripts" / "run_tracking.py")], cwd=ROOT))
    url = f"http://127.0.0.1:{a.port}"
    print(f"dashboard: {url}   API docs: {url}/docs   (Ctrl+C to stop)")
    webbrowser.open(url)
    try:
        subprocess.run([sys.executable, "-m", "uvicorn", "smarteye.api.app:app", "--port", str(a.port)], cwd=ROOT)
    except KeyboardInterrupt:
        pass
    finally:
        for p in procs:
            p.terminate()


if __name__ == "__main__":
    main()
