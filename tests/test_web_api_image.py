"""The web app's image runs the web server and a private API copy together (issue #338).

The entrypoint is exercised with stand-ins for uvicorn and node on PATH: a tiny HTTP server answers /healthz for the
API, and the node stand-in records the API address it was given.
"""

import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
ENTRYPOINT = ROOT / "infra/web-api-entrypoint.sh"
DOCKERFILE = ROOT / "infra/web-api.Dockerfile"

API_STUB = """#!/usr/bin/env bash
port=""
while [ $# -gt 0 ]; do [ "$1" = "--port" ] && port=$2; shift; done
echo "$port" > "$STUB_DIR/api.port"
[ -n "${API_NEVER_HEALTHY:-}" ] && exec sleep 60
exec "$STUB_PYTHON" -c '
import http.server, os, sys, threading, time
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200 if self.path == "/healthz" else 404); self.end_headers()
    def log_message(self, *a): pass
server = http.server.HTTPServer(("127.0.0.1", int(sys.argv[1])), H)
limit = float(os.environ.get("API_EXIT_AFTER", "0") or 0)
if limit:
    threading.Thread(target=lambda: (time.sleep(limit), os._exit(3)), daemon=True).start()
server.serve_forever()
' "$port"
"""

NODE_STUB = """#!/usr/bin/env bash
echo "$API_INTERNAL_URL" > "$STUB_DIR/node.api_url"
"$STUB_PYTHON" -c 'import urllib.request,sys; urllib.request.urlopen(sys.argv[1] + "/healthz", timeout=2)' \
  "$API_INTERNAL_URL" && echo up > "$STUB_DIR/node.saw_api"
[ -n "${NODE_EXIT_AFTER:-}" ] && { sleep "$NODE_EXIT_AFTER"; exit 0; }
exec sleep 60
"""


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def stubs(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, body in (("uvicorn", API_STUB), ("node", NODE_STUB)):
        path = bin_dir / name
        path.write_text(body)
        path.chmod(0o755)
    (bin_dir / "python").symlink_to(sys.executable)
    env = {
        **os.environ,
        "PATH": f"{bin_dir}:{os.environ['PATH']}",
        "STUB_DIR": str(tmp_path),
        "STUB_PYTHON": sys.executable,
        "SARJY_LOCAL_API_PORT": str(_free_port()),
        "SARJY_LOCAL_API_WAIT_SECONDS": "10",
    }
    return tmp_path, env


def _start(env, **extra):
    return subprocess.Popen(
        ["bash", str(ENTRYPOINT)],
        env={**env, **extra},
        cwd=env["STUB_DIR"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def _wait_for(path: Path, timeout: float = 10) -> str:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if path.exists() and path.read_text().strip():
            return path.read_text().strip()
        time.sleep(0.05)
    raise AssertionError(f"{path.name} never appeared")


def _no_children_left(process) -> bool:
    # Every process the entrypoint started shares its session; none may outlive it.
    result = subprocess.run(["pgrep", "-s", str(process.pid)], capture_output=True, text=True)
    return result.stdout.strip() == ""


def test_the_web_server_starts_after_the_local_api_answers_and_is_pointed_at_it(stubs):
    tmp_path, env = stubs
    process = _start(env, NODE_EXIT_AFTER="0.5")
    try:
        assert process.wait(timeout=15) != 0, "a stopped web server must stop the container"
    finally:
        process.kill()
    port = env["SARJY_LOCAL_API_PORT"]
    assert (tmp_path / "api.port").read_text().strip() == port
    assert (tmp_path / "node.api_url").read_text().strip() == f"http://127.0.0.1:{port}"
    assert (tmp_path / "node.saw_api").read_text().strip() == "up", "node started before the API answered"
    assert _no_children_left(process)


def test_a_stopped_api_stops_the_web_server_and_the_container(stubs):
    tmp_path, env = stubs
    process = _start(env, API_EXIT_AFTER="3")
    try:
        _wait_for(tmp_path / "node.api_url")
        assert process.wait(timeout=15) != 0
    finally:
        process.kill()
    assert _no_children_left(process)


def test_an_api_that_never_answers_fails_the_start_without_the_web_server(stubs):
    tmp_path, env = stubs
    process = _start(env, API_NEVER_HEALTHY="1", SARJY_LOCAL_API_WAIT_SECONDS="1")
    try:
        assert process.wait(timeout=15) == 1
    finally:
        process.kill()
    assert not (tmp_path / "node.api_url").exists()
    assert _no_children_left(process)


def test_sigterm_while_waiting_for_the_api_stops_at_once(stubs):
    tmp_path, env = stubs
    process = _start(env, API_NEVER_HEALTHY="1", SARJY_LOCAL_API_WAIT_SECONDS="30")
    try:
        _wait_for(tmp_path / "api.port")
        time.sleep(0.5)
        started = time.monotonic()
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=10) == 143
        assert time.monotonic() - started < 5
    finally:
        process.kill()
    assert not (tmp_path / "node.api_url").exists()
    assert _no_children_left(process)


def test_sigterm_stops_both_processes(stubs):
    tmp_path, env = stubs
    process = _start(env)
    try:
        _wait_for(tmp_path / "node.saw_api")
        process.send_signal(signal.SIGTERM)
        assert process.wait(timeout=15) == 143
    finally:
        process.kill()
    assert _no_children_left(process)


def test_the_api_listens_on_loopback_only_and_no_migration_runs_at_start():
    script = ENTRYPOINT.read_text()
    assert "API_HOST=127.0.0.1" in script
    assert '--host "$API_HOST"' in script and "0.0.0.0" not in script
    assert "alembic" not in script and "alembic" not in DOCKERFILE.read_text().split("CMD")[-1]


def test_the_image_carries_the_api_the_web_build_and_the_entrypoint():
    dockerfile = DOCKERFILE.read_text()
    for line in (
        "RUN uv sync --locked --no-dev",
        "COPY apps/api ./apps/api",
        "COPY --from=web /app/apps/web/build ./build",
        "COPY apps/web/server.js ./server.js",
        "COPY infra/web-api-entrypoint.sh ./entrypoint.sh",
        "COPY --from=node:22-slim /usr/local/bin/node /usr/local/bin/node",
        'CMD ["bash", "./entrypoint.sh"]',
    ):
        assert line in dockerfile, line
    assert "PORT=3000" in dockerfile and "EXPOSE 3000" in dockerfile
