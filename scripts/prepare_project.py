"""Explicit first-run preparation. Does not read credentials or call a model API."""
import argparse
import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
MODEL = "BAAI/bge-small-zh-v1.5"
REVISION = "7999e1d3359715c523056ef9478215996d62a620"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--excel", type=Path, help="Your downloaded Online Retail.xlsx")
    parser.add_argument("--download-model", action="store_true", help="Download BGE to this project's cache")
    args = parser.parse_args()
    for folder in ["data/raw", "data/agent_sessions", "reports", "models/huggingface/hub"]:
        (ROOT / folder).mkdir(parents=True, exist_ok=True)
    destination = ROOT / "data/raw/Online Retail.xlsx"
    if args.excel:
        source = args.excel.expanduser().resolve(strict=True)
        if source != destination.resolve():
            if destination.exists():
                raise SystemExit("Existing raw Excel was preserved. Use it or move it aside explicitly.")
            shutil.copy2(source, destination)
    if not (ROOT / ".env").exists():
        shutil.copy2(ROOT / ".env.example", ROOT / ".env")
        print("Created .env template. Fill credentials locally before starting the API.")
    if destination.exists() and not (ROOT / "data/ecommerce.db").exists():
        for package in ["pandas", "openpyxl"]:
            if importlib.util.find_spec(package) is None:
                raise SystemExit("Install preparation dependencies: python -m pip install pandas==3.1.1 openpyxl==3.1.5 huggingface-hub==2.5.0")
        subprocess.run([sys.executable, str(ROOT / "scripts/build_database.py")], cwd=ROOT, check=True)
    elif (ROOT / "data/ecommerce.db").exists():
        print("Existing database preserved; no rebuild or index migration performed.")
    else:
        print("Database missing. Download UCI Online Retail.xlsx and pass --excel PATH.")
    if args.download_model:
        from huggingface_hub import snapshot_download
        snapshot_download(repo_id=MODEL, revision=REVISION, cache_dir=str(ROOT / "models/huggingface/hub"))
        print("Embedding model downloaded. Runtime uses this cache offline.")
    model_path = ROOT / "models/huggingface/hub/models--BAAI--bge-small-zh-v1.5/snapshots" / REVISION
    missing = []
    if not (ROOT / "data/ecommerce.db").is_file():
        missing.append("database")
    if not (model_path / "config.json").is_file() or not any(model_path.glob("*.safetensors")):
        missing.append("embedding model (run --download-model)")
    if missing:
        print("Still needed: " + ", ".join(missing))
        return 1
    print("Local files prepared. Check .env, then run: docker compose up -d --build")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
