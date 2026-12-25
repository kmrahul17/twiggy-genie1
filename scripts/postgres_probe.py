"""Verify real hosted PostgreSQL before deployment; creates synthetic demo users only."""
import getpass
import os
import secrets
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from pathlib import Path

import httpx

from app.core import Profile, Store
from app.database import DuplicateKeyError

ROOT = Path(__file__).resolve().parents[1]


def require(condition, description):
    if not condition:
        raise AssertionError(description)
    print("PASS:", description, flush=True)


def run(url):
    os.environ["ORDER_STEP_SECONDS"] = "60"
    profile = Profile(city="Bengaluru", diet="veg", allergens=["peanut"], budget=500)
    with ExitStack() as stack:
        def connect():
            store = Store(database_url=url)
            stack.callback(store.db.close)
            return store

        a, b = connect(), connect()
        require(a.backend == b.backend == "postgresql", "Two independent PostgreSQL connections")
        email = f"neon-probe-{secrets.token_hex(8)}@example.test"
        password = secrets.token_urlsafe(24)
        token = a.create(profile, email, password)
        uid = a.identity(token)[0]
        require(b.identity(token)[0] == uid and b.profile(uid) == profile.model_dump(),
                "Token and profile persist across independent connections")
        require(bool(b.login(email, password)), "Password login works against PostgreSQL")
        try:
            b.create(profile, email, password)
        except DuplicateKeyError:
            print("PASS: Duplicate email rejected", flush=True)
        else:
            raise AssertionError("Duplicate email accepted")
        other = b.identity(b.create(profile))[0]
        dish = a.search(uid, max_price=300, max_eta_minutes=30, min_spice=3)["dishes"][0]
        require(a.add(uid, dish["id"], max_total=300)["ok"], "Safe cart mutation works")
        a.set_state(uid, {"probe": True})
        require(b.cart(uid)["total"] == dish["price"] and b.state(uid) == {"probe": True},
                "Cart and conversation persist across connections")
        preview = a.preview(uid)
        cid = preview["confirmation_id"]
        require(not b.place(other, cid)["ok"], "Cross-user confirmation rejected")
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda store: store.place(uid, cid), (a, b)))
        winners = [result for result in results if result["ok"]]
        require(len(winners) == 1, "Concurrent confirmation consumption places exactly one order")
        oid = winners[0]["order_id"]
        # A new connection emulates the state boundary after application restart.
        c = connect()
        require(c.identity(token)[0] == uid and c.track(uid, oid)["ok"] and
                len(c.history(uid)) == 1 and not c.cart(uid)["items"],
                "Fresh connection restores authenticated order history and cleared cart")
        require(not c.track(other, oid)["ok"] and not c.place(uid, cid)["ok"],
                "Order isolation and confirmation replay survive reconnection")
        require(c.cancel(uid, oid)["ok"] and b.track(uid, oid)["status"] == "CANCELLED",
                "Cancellation persists across PostgreSQL connections")
        isolated = Store(":memory:")
        stack.callback(isolated.db.close)
        require(isolated.backend == "sqlite", "Safety Lab remains isolated on SQLite")

    # Actual HTTP app and official MCP SDK, with connection URL passed only
    # through the subprocess environment (not the command line).
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    env = dict(os.environ, DATABASE_URL=url, PUBLIC_URL=base, ORDER_STEP_SECONDS="60",
               GROQ_API_KEY="", SARVAM_API_KEY="")
    env.pop("TWIGGY_DB", None)
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)],
        cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        ready = False
        with httpx.Client(timeout=3, trust_env=False) as client:
            for _ in range(90):
                if server.poll() is not None:
                    break
                try:
                    response = client.get(base + "/health")
                    if response.status_code == 200 and response.json().get("storage") == "postgresql":
                        ready = True
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(1)
        require(ready, "Actual FastAPI server starts on PostgreSQL")
        subprocess.run([sys.executable, "scripts/mcp_probe.py", base, "--full"],
                       cwd=ROOT, check=True, timeout=180)
    finally:
        server.terminate()
        try:
            server.wait(timeout=10)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()


if __name__ == "__main__":
    url = os.environ.get("DATABASE_URL") or getpass.getpass("Paste Neon connection URL (hidden): ").strip()
    if not url.startswith(("postgresql://", "postgres://")):
        sys.exit("Expected a PostgreSQL connection URL; no secret was printed.")
    try:
        run(url)
    except AssertionError as exc:
        sys.exit(f"FAIL: {exc}")
    except Exception as exc:
        # Never print provider errors that might contain connection credentials.
        sys.exit(f"FAIL: {type(exc).__name__}. Verify dependencies, connection URL, database access and network.")
    print("NEON POSTGRESQL + MCP PROBE PASSED")
