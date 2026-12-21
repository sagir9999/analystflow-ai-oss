"""Isolated Phase 3.11 lifecycle, recovery, streaming-limit, and timing verifier.

Exercises Sections 20 (reproducibility), 22 (backend restart persistence),
24 (chunked >64 KiB streaming body without Content-Length), 26 (backend
interruption & recovery), and 28 (lightweight local timing observations) against
a disposable temporary runtime directory and ephemeral loopback ports without
touching `%LOCALAPPDATA%\\AnalystFlowAI`.
"""

from __future__ import annotations

import http.client
import json
import os
import shutil
import socket
import sqlite3
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_DIR = REPO_ROOT / "backend"
FRONTEND_DIR = REPO_ROOT / "frontend"


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(message)


def _free_port(exclude: int | None = None) -> int:
    while True:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            port = int(sock.getsockname()[1])
        if exclude is None or port != exclude:
            return port


def _resolve_backend_bins() -> tuple[str, str]:
    sub = "Scripts" if os.name == "nt" else "bin"
    py_name = "python.exe" if os.name == "nt" else "python"
    al_name = "alembic.exe" if os.name == "nt" else "alembic"
    return str(BACKEND_DIR / ".venv" / sub / py_name), str(BACKEND_DIR / ".venv" / sub / al_name)


def _stop_proc(proc: subprocess.Popen[bytes] | None) -> None:
    if proc is None or proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


def _wait_ready(url: str, timeout: float = 25.0) -> float:
    start = time.perf_counter()
    deadline = start + timeout
    while time.perf_counter() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2) as resp:  # noqa: S310
                body = json.loads(resp.read().decode("utf-8"))
                if resp.status == 200 and body.get("foundation_ready") is True:
                    return (time.perf_counter() - start) * 1000.0
        except Exception:
            time.sleep(0.25)
    raise RuntimeError(f"Readiness timeout waiting for {url}")


def main() -> int:
    node_bin = shutil.which("node")
    _require(node_bin is not None, "node executable is required on PATH.")
    next_bin = str(FRONTEND_DIR / "node_modules" / "next" / "dist" / "bin" / "next")
    _require((FRONTEND_DIR / ".next" / "BUILD_ID").is_file(), "Run `npm run build` first.")

    py_bin, alembic_bin = _resolve_backend_bins()
    be_port = _free_port()
    fe_port = _free_port(exclude=be_port)
    tmp_root = Path(tempfile.mkdtemp(prefix="analystflow-p311-"))
    posix_tmp = tmp_root.as_posix()

    be_env = os.environ.copy()
    be_env.update(
        {
            "LOCAL_RUNTIME_ROOT": str(tmp_root),
            "DATABASE_URL": f"sqlite:///{posix_tmp}/database/analystflow.db",
            "CHECKPOINT_DATABASE_URL": f"sqlite:///{posix_tmp}/checkpoints/langgraph.db",
            "BACKEND_HOST": "127.0.0.1",
            "BACKEND_PORT": str(be_port),
            "FRONTEND_URL": f"http://127.0.0.1:{fe_port}",
            "CORS_ALLOWED_ORIGINS": json.dumps([f"http://127.0.0.1:{fe_port}"]),
            "LOG_LEVEL": "WARNING",
        }
    )
    fe_env = os.environ.copy()
    fe_env.update(
        {
            "NEXT_PUBLIC_APP_NAME": "AnalystFlow AI",
            "BACKEND_API_BASE_URL": f"http://127.0.0.1:{be_port}",
            "BACKEND_ALLOWED_PORTS": str(be_port),
            "ANALYSTFLOW_ALLOWED_ORIGIN": f"http://127.0.0.1:{fe_port}",
            "NODE_ENV": "production",
            "PORT": str(fe_port),
            "HOSTNAME": "127.0.0.1",
        }
    )

    be_proc: subprocess.Popen[bytes] | None = None
    fe_proc: subprocess.Popen[bytes] | None = None
    be_log = None
    fe_log = None
    timings: dict[str, float] = {}

    try:
        # 1. Reproducible CLI setup + idempotent double provisioning
        for cmd_label, cmd in [
            ("alembic", [alembic_bin, "upgrade", "head"]),
            ("id1", [py_bin, "-m", "analystflow", "provision-dev-identity"]),
            ("id2", [py_bin, "-m", "analystflow", "provision-dev-identity"]),
            ("ws1", [py_bin, "-m", "analystflow", "provision-dev-workspace"]),
            ("ws2", [py_bin, "-m", "analystflow", "provision-dev-workspace"]),
        ]:
            proc = subprocess.run(  # noqa: S603
                cmd, cwd=str(BACKEND_DIR), env=be_env, capture_output=True, text=True, check=True
            )
            if cmd_label in ("id2", "ws2"):
                _require(
                    "outcome=existing" in proc.stdout,
                    f"Expected idempotent existing result on {cmd_label}",
                )

        be_log = (tmp_root / "backend.log").open("ab")
        fe_log = (tmp_root / "frontend.log").open("ab")

        be_proc = subprocess.Popen(  # noqa: S603
            [py_bin, "-m", "analystflow"],
            cwd=str(BACKEND_DIR),
            env=be_env,
            stdout=be_log,
            stderr=be_log,
        )
        timings["backend_startup_ms"] = round(
            _wait_ready(f"http://127.0.0.1:{be_port}/health/ready"), 1
        )

        fe_proc = subprocess.Popen(  # noqa: S603
            [str(node_bin), next_bin, "start", "-H", "127.0.0.1", "-p", str(fe_port)],
            cwd=str(FRONTEND_DIR),
            env=fe_env,
            stdout=fe_log,
            stderr=fe_log,
        )
        timings["frontend_startup_ms"] = round(
            _wait_ready(f"http://127.0.0.1:{fe_port}/api/bff/health/ready"), 1
        )

        # 2. Timed foundation endpoints through BFF
        t0 = time.perf_counter()
        with urllib.request.urlopen(
            f"http://127.0.0.1:{fe_port}/api/bff/health/ready", timeout=5
        ) as r:
            _require(r.status == 200, "Expected 200 on BFF health/ready")
        timings["health_ready_ms"] = round((time.perf_counter() - t0) * 1000.0, 1)

        t0 = time.perf_counter()
        with urllib.request.urlopen(f"http://127.0.0.1:{fe_port}/api/bff/v1/me", timeout=5) as r:
            _require(r.status == 200, "Expected 200 on BFF v1/me")
        timings["me_ms"] = round((time.perf_counter() - t0) * 1000.0, 1)

        t0 = time.perf_counter()
        with urllib.request.urlopen(
            f"http://127.0.0.1:{fe_port}/api/bff/v1/projects", timeout=5
        ) as r:
            _require(r.status == 200, "Expected 200 on BFF v1/projects")
            _require(
                json.loads(r.read().decode("utf-8"))["items"] == [],
                "Expected empty initial list",
            )
        timings["list_projects_ms"] = round((time.perf_counter() - t0) * 1000.0, 1)

        create_req = urllib.request.Request(
            f"http://127.0.0.1:{fe_port}/api/bff/v1/projects",
            data=json.dumps(
                {
                    "name": "Recovery Test Project",
                    "domain": "churn",
                    "business_objective": "Survive backend interruption and restart cleanly.",
                }
            ).encode("utf-8"),
            method="POST",
            headers={
                "Content-Type": "application/json",
                "Origin": f"http://127.0.0.1:{fe_port}",
            },
        )
        t0 = time.perf_counter()
        with urllib.request.urlopen(create_req, timeout=5) as r:  # noqa: S310
            _require(r.status == 201, "Expected 201 on project create")
            created = json.loads(r.read().decode("utf-8"))
        timings["create_project_ms"] = round((time.perf_counter() - t0) * 1000.0, 1)
        proj_id = created["id"]

        patch_req = urllib.request.Request(
            f"http://127.0.0.1:{fe_port}/api/bff/v1/projects/{proj_id}",
            data=json.dumps(
                {
                    "expected_row_version": 1,
                    "name": "Recovery Test Project Updated",
                }
            ).encode("utf-8"),
            method="PATCH",
            headers={
                "Content-Type": "application/json",
                "Origin": f"http://127.0.0.1:{fe_port}",
            },
        )
        t0 = time.perf_counter()
        with urllib.request.urlopen(patch_req, timeout=5) as r:  # noqa: S310
            _require(r.status == 200, "Expected 200 on project PATCH")
            updated = json.loads(r.read().decode("utf-8"))
            _require(updated["row_version"] == 2, "Expected row_version == 2")
        timings["update_project_ms"] = round((time.perf_counter() - t0) * 1000.0, 1)

        # 3. Streaming >64 KiB Transfer-Encoding: chunked request WITHOUT Content-Length -> 413
        conn = http.client.HTTPConnection("127.0.0.1", fe_port, timeout=5)
        conn.putrequest("POST", "/api/bff/v1/projects")
        conn.putheader("Content-Type", "application/json")
        conn.putheader("Origin", f"http://127.0.0.1:{fe_port}")
        conn.putheader("Transfer-Encoding", "chunked")
        conn.endheaders()
        chunk_payload = ('{"name":"' + ("z" * 70000) + '"}').encode("utf-8")
        conn.send(f"{len(chunk_payload):x}\r\n".encode("ascii") + chunk_payload + b"\r\n0\r\n\r\n")
        stream_resp = conn.getresponse()
        stream_body = json.loads(stream_resp.read().decode("utf-8"))
        conn.close()
        _require(stream_resp.status == 413, f"Expected 413, got {stream_resp.status}")
        _require(stream_body["code"] == "PAYLOAD_TOO_LARGE", "Expected PAYLOAD_TOO_LARGE code")
        print("CHUNKED_OVERSIZE_STATUS=413")

        # 4. Kill backend mid-session -> FE page remains up, BFF endpoints fail safely
        _stop_proc(be_proc)
        be_proc = None

        with urllib.request.urlopen(f"http://127.0.0.1:{fe_port}/overview", timeout=5) as r:
            _require(r.status == 200, "Frontend /overview shell should stay responsive")

        for down_path in ("/api/bff/health/ready", "/api/bff/v1/projects"):
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{fe_port}{down_path}", timeout=5)
                raise RuntimeError(
                    f"Expected unavailable error while backend stopped on {down_path}"
                )
            except urllib.error.HTTPError as err:
                _require(err.code in (502, 503), f"Expected 502/503, got {err.code}")
        print("INTERRUPTION_SAFE_FAILURE=ok")

        # 5. Restart backend pointing to the SAME temp DB -> verify recovery & persistence
        be_proc = subprocess.Popen(  # noqa: S603
            [py_bin, "-m", "analystflow"],
            cwd=str(BACKEND_DIR),
            env=be_env,
            stdout=be_log,
            stderr=be_log,
        )
        _wait_ready(f"http://127.0.0.1:{be_port}/health/ready")
        _wait_ready(f"http://127.0.0.1:{fe_port}/api/bff/health/ready")

        with urllib.request.urlopen(
            f"http://127.0.0.1:{fe_port}/api/bff/v1/projects/{proj_id}", timeout=5
        ) as r:
            _require(r.status == 200, "Expected 200 retrieving recovered project")
            reloaded = json.loads(r.read().decode("utf-8"))
            _require(reloaded["name"] == "Recovery Test Project Updated", "Updated name missing")
            _require(reloaded["row_version"] == 2, "Updated row_version missing")
            _require(reloaded["status"] == "draft", "Lifecycle status mutated unexpectedly")
        print("RESTART_RECOVERY_PERSISTENCE=ok")
        print("TIMINGS_MS=" + json.dumps(timings, sort_keys=True))
    finally:
        _stop_proc(fe_proc)
        _stop_proc(be_proc)
        for handle in (fe_log, be_log):
            if handle is not None:
                handle.close()
        if (
            tmp_root.parent == Path(tempfile.gettempdir()).resolve()
            or tmp_root.parent == Path(tempfile.gettempdir())
        ) and tmp_root.name.startswith("analystflow-p311-"):
            for attempt in range(10):
                try:
                    shutil.rmtree(tmp_root)
                    break
                except OSError:
                    if attempt == 9:
                        raise
                    time.sleep(0.2)

    # Confirm persistent DB untouched
    if os.name == "nt" and "LOCALAPPDATA" in os.environ:
        persist_db = (
            Path(os.environ["LOCALAPPDATA"]) / "AnalystFlowAI" / "database" / "analystflow.db"
        )
        if persist_db.is_file():
            db_conn = sqlite3.connect(f"file:{persist_db.as_posix()}?mode=ro", uri=True)
            cnt = db_conn.execute("SELECT count(*) FROM projects").fetchone()[0]
            db_conn.close()
            _require(cnt == 0, f"Unexpected persistent project rows: {cnt}")
            print("PERSISTENT_DB_PROJECTS=0")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
