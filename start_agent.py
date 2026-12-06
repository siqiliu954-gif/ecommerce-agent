"""Keep this launcher running; Ctrl+C stops only the two children it started."""
import argparse
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.error import URLError
from urllib.request import urlopen
from uuid import uuid4
import webbrowser


HOST = "127.0.0.1"
URL = "http://127.0.0.1:8502"


def port_busy(port):
    with socket.socket() as connection:
        connection.settimeout(0.4)
        return connection.connect_ex((HOST, port)) == 0


def ready(url):
    try:
        with urlopen(url, timeout=1) as response:
            return response.status == 200
    except (OSError, URLError):
        return False


def validate(root, python):
    required = ["agent_api.py", "agent_web.py", "scripts/web_agent_service.py", ".env", "data/ecommerce.db"]
    missing = [name for name in required if not (root / name).is_file()]
    if missing:
        raise ValueError("Missing project files: " + ", ".join(missing))
    probe = subprocess.run([python, "-c",
        "import importlib.util,json; print(json.dumps([n for n in "
        "['fastapi','uvicorn','streamlit','pandas','openai','dotenv','sqlglot'] "
        "if importlib.util.find_spec(n) is None]))"],
        capture_output=True, text=True, timeout=20, check=True)
    missing = json.loads(probe.stdout.strip())
    if missing:
        raise ValueError("Missing Python packages: " + ", ".join(missing))


def stop_children(children):
    # These are our Popen handles, never processes discovered from occupied ports.
    for child in reversed(children):
        if child.poll() is None:
            child.terminate()
    for child in reversed(children):
        try:
            child.wait(timeout=10)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=5)


def start(root, python, open_browser=True):
    busy = [port for port in (8000, 8502) if port_busy(port)]
    if busy:
        print("Ports already in use:", busy)
        print("Stop your old FastAPI/Streamlit terminals with Ctrl+C, then run again.")
        print("No existing process was stopped.")
        return 1
    folder = root / "reports" / "service_logs"
    folder.mkdir(parents=True, exist_ok=True)
    token = time.strftime("%Y%m%d_%H%M%S") + "_" + uuid4().hex[:6]
    api_log = folder / (token + "_api.log")
    web_log = folder / (token + "_web.log")
    commands = [
        [python, "-m", "uvicorn", "agent_api:app", "--app-dir", str(root),
         "--host", HOST, "--port", "8000", "--workers", "1"],
        [python, "-m", "streamlit", "run", str(root / "agent_web.py"),
         "--server.address", HOST, "--server.port", "8502",
         "--server.headless", "true", "--browser.gatherUsageStats", "false"],
    ]
    children, handles = [], []
    flags = (subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP) if os.name == "nt" else 0
    env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
    try:
        for command, path in zip(commands, (api_log, web_log)):
            handle = path.open("ab")
            handles.append(handle)
            children.append(subprocess.Popen(command, cwd=root, env=env,
                stdin=subprocess.DEVNULL, stdout=handle, stderr=subprocess.STDOUT,
                creationflags=flags))
        print("Starting FastAPI (8000) and webpage (8502)...", flush=True)
        print("API log:", api_log)
        print("Web log:", web_log)
        deadline, last_notice = time.monotonic() + 90, time.monotonic()
        while not (ready("http://127.0.0.1:8000/health") and ready(URL + "/_stcore/health")):
            if any(child.poll() is not None for child in children):
                raise RuntimeError("A service exited. Check the logs above.")
            if time.monotonic() >= deadline:
                raise TimeoutError("Startup timed out. Check the logs above.")
            if time.monotonic() - last_notice >= 10:
                print("Waiting for services...", flush=True)
                last_notice = time.monotonic()
            time.sleep(0.3)
        print("Ready:", URL, flush=True)
        print("Keep this terminal open. Press Ctrl+C to stop both services.", flush=True)
        if open_browser:
            try:
                webbrowser.open(URL)
            except Exception:
                print("Open the URL above in your browser.")
        while True:
            if any(child.poll() is not None for child in children):
                raise RuntimeError("A service stopped. Check the logs above.")
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("Stopping services...")
        return 0
    except (OSError, RuntimeError, TimeoutError) as exc:
        print(str(exc))
        return 1
    finally:
        stop_children(children)
        for handle in handles:
            handle.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Check files and packages only; start nothing")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    try:
        validate(root, sys.executable)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print("Check failed:", str(exc))
        return 1
    if args.check:
        print("Project files and Python packages: OK. No services started.")
        return 0
    return start(root, sys.executable, not args.no_browser)


if __name__ == "__main__":
    raise SystemExit(main())
