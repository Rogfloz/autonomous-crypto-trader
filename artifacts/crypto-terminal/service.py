"""One service supervisor: starts collection without waiting for a browser."""
import logging
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

from collector import load_config, single_instance
from market_store import DATA, HEARTBEAT_TIMEOUT, MarketStore
from ledger import Ledger

ROOT = Path(__file__).resolve().parent
LOG = logging.getLogger("service")


def terminate(child):
    if child.poll() is None:
        child.terminate()
        try:
            child.wait(timeout=15)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait()


def serve():
    import streamlit
    # Only the installed framework's public assets, never the account data directory.
    os.environ["STREAMLIT_STATIC_DIR"] = str(Path(streamlit.__file__).resolve().parent / "static" / "static")
    load_config()  # Invalid operator settings fail loudly, not an endless restart loop.
    store = MarketStore()
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    commands = {
        "collector": [sys.executable, "-u", str(ROOT / "collector.py")],
        "worker": [sys.executable, "-u", str(ROOT / "worker.py")],
        "lab": [sys.executable, "-u", str(ROOT / "lab_service.py")],
        "gateway": ["pnpm","exec","tsx","auth-server.ts"],
        "dashboard": [sys.executable, "-m", "streamlit", "run", str(ROOT / "app.py"),
                      "--server.port", "18501","--server.baseUrlPath","terminal",
                      "--server.address", "127.0.0.1", "--server.headless", "true"],
    }
    children, started, retry_at, failures = {}, {}, {}, {}
    try:
        while not stop.is_set():
            now = time.time()
            for name, command in commands.items():
                child = children.get(name)
                if child is not None and child.poll() is None and name=="worker":
                    try: beat=Ledger().setting("worker_health",{}).get("heartbeat",0)
                    except Exception: beat=0
                    if now-max(started[name],beat)>180:
                        LOG.error("Paper worker heartbeat expired; restarting")
                        terminate(child)
                if child is not None and child.poll() is None and name == "collector":
                    heartbeat = store.health().get("heartbeat", 0)
                    if now - max(started[name], heartbeat) > HEARTBEAT_TIMEOUT:
                        LOG.error("Collector heartbeat expired; restarting")
                        terminate(child)
                if child is not None and child.poll() is not None:
                    lifetime = now - started[name]
                    failures[name] = 1 if lifetime > 300 else failures.get(name, 0) + 1
                    retry_at[name] = now + min(60, 2 ** min(failures[name], 6))
                    LOG.warning("%s exited (%s); retry in %.0fs", name, child.returncode,
                                retry_at[name] - now)
                    del children[name]
                if name not in children and now >= retry_at.get(name, 0):
                    children[name] = subprocess.Popen(command, cwd=ROOT)
                    started[name] = now
                    LOG.info("Started %s", name)
            stop.wait(1)
    finally:
        for child in children.values():
            terminate(child)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    with single_instance(DATA / "service.lock"):
        serve()
