"""The access log: no query, no API token, and every other part of the line kept.

All codes and tokens here are made up.
"""

import asyncio
import http.client
import io
import json
import logging
import os
import re
import signal
import socket
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path

import pytest
from uvicorn.config import LOGGING_CONFIG, Config
from uvicorn.logging import AccessFormatter
from uvicorn.server import ServerState

from app.core.access_log import AccessLogFilter
from app.main import app

BACKEND = Path(__file__).resolve().parents[2]
ACCESS = "uvicorn.access"
OWN_LOG = "app.core.access_log"

TOKEN = "ict_madeup00_not-a-real-token_123"
TOKEN_ENCODED_ONCE = "".join(f"%{ord(c):02X}" for c in TOKEN)
CODE = "C0.madeup-code%2Fwith%40signs%3D"
STATE = "madeup-state-value"
ERROR = "madeup-error-value"


@pytest.fixture
def access_logger():
    """uvicorn's access logger with no handler; its state comes back afterwards."""
    log = logging.getLogger(ACCESS)
    saved = (log.handlers, log.filters, log.level, log.propagate, log.disabled)
    log.handlers, log.filters = [], list(log.filters)
    log.propagate = log.disabled = False
    log.setLevel(logging.INFO)
    yield log
    log.handlers, log.filters, level, log.propagate, log.disabled = saved
    log.setLevel(level)


@pytest.fixture
def printed(access_logger):
    """What uvicorn's own formatter, with its own format, prints."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(
        AccessFormatter(LOGGING_CONFIG["formatters"]["access"]["fmt"], use_colors=False)
    )
    access_logger.addHandler(handler)
    return stream


async def _get(protocol: str, target: str) -> int:
    """GET ``target``, byte for byte, through uvicorn's protocol class.

    Returns the client's port, which the access line names.
    """
    config = Config(app=app, http=protocol, log_config=None, lifespan="off")
    config.load()
    state = ServerState()
    server = await asyncio.get_running_loop().create_server(
        lambda: config.http_protocol_class(
            config=config, server_state=state, app_state={}
        ),
        "127.0.0.1",
        0,
    )
    try:
        port = server.sockets[0].getsockname()[1]
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        client_port = writer.get_extra_info("sockname")[1]
        writer.write(
            f"GET {target} HTTP/1.1\r\n"
            "Host: 127.0.0.1\r\nConnection: close\r\n\r\n".encode("ascii")
        )
        await asyncio.wait_for(reader.read(), 10)
        writer.close()
        await writer.wait_closed()
    finally:
        server.close()
        await server.wait_closed()
    return client_port


# ---------------------------------------------------------------------------
# Real requests, through both protocol classes: the whole printed line
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("protocol", ["httptools", "h11"])
@pytest.mark.parametrize(
    ("target", "path", "status"),
    [
        pytest.param(
            f"/api/v1/schwab/callback?code={CODE}&state={STATE}&error={ERROR}",
            "/api/v1/schwab/callback",
            "302 Found",
            id="broker-callback",
        ),
        pytest.param("/health", "/health", "200 OK", id="no-query"),
        pytest.param("/health?", "/health", "200 OK", id="empty-query"),
        pytest.param(
            "/nowhere?a=1?b=2", "/nowhere", "404 Not Found", id="two-question-marks"
        ),
        pytest.param(
            "/nowhere%3Fa=1",
            "/nowhere%3Fa=1",
            "404 Not Found",
            id="encoded-question-mark-is-path",
        ),
        pytest.param(
            f"/nowhere?token={TOKEN}", "/nowhere", "404 Not Found", id="token-in-query"
        ),
        pytest.param(
            f"/nowhere/{TOKEN}/tail",
            "/nowhere/ict_[redacted]/tail",
            "404 Not Found",
            id="token-in-path",
        ),
        pytest.param(
            f"/nowhere/{TOKEN_ENCODED_ONCE}/tail",
            "/nowhere/ict_[redacted]/tail",
            "404 Not Found",
            id="token-in-path-encoded-once",
        ),
    ],
)
async def test_printed_line(printed, protocol, target, path, status):
    client_port = await _get(protocol, target)
    assert printed.getvalue() == (
        f'INFO:     127.0.0.1:{client_port} - "GET {path} HTTP/1.1" {status}\n'
    )


# ---------------------------------------------------------------------------
# A record of unknown form
# ---------------------------------------------------------------------------
class _Keep(logging.Handler):
    """Keeps records unformatted, so no formatter error can hide one."""

    def __init__(self) -> None:
        super().__init__()
        self.records: list[logging.LogRecord] = []

    def emit(self, record: logging.LogRecord) -> None:
        self.records.append(record)


_TARGET = f"/x?code={CODE}"


@pytest.mark.parametrize(
    ("message", "args"),
    [
        pytest.param(f"GET {_TARGET}", (), id="no-arguments"),
        pytest.param("%s %s %s %s", ("c", "GET", _TARGET, "1.1"), id="four"),
        pytest.param(
            "%s %s %s %s %d %s", ("c", "GET", _TARGET, "1.1", 200, "x"), id="six"
        ),
        pytest.param(
            "%s %s %s %s %d",
            ("c", "GET", _TARGET.encode(), "1.1", 200),
            id="path-not-a-string",
        ),
        pytest.param(
            "%(client)s %(method)s %(path)s %(version)s %(status)d",
            (
                {
                    "client": "c",
                    "method": "GET",
                    "path": _TARGET,
                    "version": "1.1",
                    "status": 200,
                },
            ),
            id="mapping-of-five",
        ),
    ],
)
def test_unknown_form_is_dropped_with_one_warning(access_logger, caplog, message, args):
    keep = _Keep()
    access_logger.addHandler(keep)
    # A fresh filter: the one of this process may have warned already.
    access_logger.filters = [AccessLogFilter()]

    access_logger.info(message, *args)
    access_logger.info(message, *args)

    assert keep.records == []
    warnings = [r for r in caplog.records if r.name == OWN_LOG]
    assert [(r.levelno, r.getMessage(), r.args) for r in warnings] == [
        (
            logging.WARNING,
            "Dropped an access-log record of unknown form; "
            "further ones are dropped without a warning",
            (),
        )
    ]

    # The filter goes on working for the records it knows.
    access_logger.info('%s - "%s %s HTTP/%s" %d', "c", "GET", _TARGET, "1.1", 200)
    assert [r.getMessage() for r in keep.records] == ['c - "GET /x HTTP/1.1" 200']


# ---------------------------------------------------------------------------
# The start: each process that serves has the filter, once
# ---------------------------------------------------------------------------
_IMPORT_LIKE_UVICORN = """
import importlib, json, logging, sys
from uvicorn.config import Config

seen = {}

def note(step):
    filters = logging.getLogger("uvicorn.access").filters
    seen[step] = [type(f).__name__ for f in filters]

config = Config("app.main:app")
note("logging configured")
config.load()
note("app loaded")
importlib.reload(sys.modules["app.main"])
note("app reloaded")
del sys.modules["app.main"], sys.modules["app.core.access_log"]
importlib.import_module("app.main")
note("both modules imported afresh")
Config("app.main:app")
note("logging configured again")
print(json.dumps(seen))
"""


def test_importing_the_app_attaches_one_filter():
    done = subprocess.run(
        [sys.executable, "-c", _IMPORT_LIKE_UVICORN],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    assert json.loads(done.stdout) == {
        "logging configured": [],
        "app loaded": ["AccessLogFilter"],
        "app reloaded": ["AccessLogFilter"],
        "both modules imported afresh": ["AccessLogFilter"],
        "logging configured again": ["AccessLogFilter"],
    }


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@contextmanager
def _uvicorn(folder: Path, port: int, *options: str):
    """The app under a real uvicorn command, in a process group of its own."""
    command = [sys.executable, "-m", "uvicorn", "app.main:app"]
    command += ["--host", "127.0.0.1", "--port", str(port), *options]
    with (folder / "out").open("wb") as out, (folder / "err").open("wb") as err:
        process = subprocess.Popen(
            command,
            cwd=BACKEND,
            stdin=subprocess.DEVNULL,
            stdout=out,
            stderr=err,
            start_new_session=True,
        )
    try:
        yield process
    finally:
        process.terminate()
        try:
            process.wait(10)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()


def _wait_for_workers(process: subprocess.Popen, err: Path, count: int) -> list[int]:
    """Process ids of the workers, once each of them has started the app."""
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        text = err.read_text()
        if text.count("Application startup complete.") >= count:
            return [
                int(p) for p in re.findall(r"Started server process \[(\d+)\]", text)
            ]
        assert process.poll() is None, text
        time.sleep(0.05)
    raise AssertionError(f"no start within 40 s:\n{err.read_text()}")


def _ask(port: int, target: str) -> int:
    """GET ``target``; returns the client's port. Retries until the port listens."""
    deadline = time.monotonic() + 10
    while True:
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=15)
        try:
            connection.connect()
        except ConnectionRefusedError:
            assert time.monotonic() < deadline, "nothing listens on the port"
            time.sleep(0.05)
            continue
        client_port = connection.sock.getsockname()[1]
        connection.request("GET", target, headers={"Connection": "close"})
        assert connection.getresponse().status == 404
        connection.close()
        return client_port


@pytest.mark.parametrize(
    ("options", "workers"),
    [
        pytest.param(("--workers", "2", "--proxy-headers"), 2, id="production"),
        pytest.param(("--reload",), 1, id="development"),
    ],
)
def test_every_worker_of_a_real_start_has_the_filter(tmp_path, options, workers):
    port = _free_port()
    expected = []
    with _uvicorn(tmp_path, port, *options) as process:
        pids = _wait_for_workers(process, tmp_path / "err", workers)
        assert len(pids) == workers
        for number, pid in enumerate(pids):
            # Hold the other workers still, so that this one has to answer.
            others = [other for other in pids if other != pid]
            for other in others:
                os.kill(other, signal.SIGSTOP)
            try:
                client_port = _ask(
                    port, f"/nowhere/{number}/{TOKEN}?code={CODE}&state={STATE}"
                )
            finally:
                for other in others:
                    os.kill(other, signal.SIGCONT)
            expected.append(
                f'INFO:     127.0.0.1:{client_port} - "GET /nowhere/{number}/'
                'ict_[redacted] HTTP/1.1" 404 Not Found'
            )
    out = (tmp_path / "out").read_text()
    assert out.splitlines() == expected
    everything = out + (tmp_path / "err").read_text()
    for secret in (TOKEN, CODE, STATE):
        assert secret not in everything
