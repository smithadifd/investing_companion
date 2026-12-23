"""The HTTP client logs at WARNING and above only, in the API and in Celery.

Each case runs in a process of its own, because the log levels, the root logger
and Celery's logging belong to the whole process. No request leaves it.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
COMPOSE_LOCAL = BACKEND.parent / "docker-compose.local.yml"

ADDRESS = "https://service.example/shelf/box-417?part=spanner"
ADDRESS_PARTS = ("service.example", "shelf", "box-417", "part=", "spanner")

APP_LINE = "an ordinary line of the app"
HTTPCORE_LINE = "an ordinary line of httpcore"
HTTPX_WARNING = "a warning of httpx"
HTTPCORE_WARNING = "a warning of httpcore"

# Arguments: the address, then steps of the form "<step>=<value>", done in order.
_PROCESS = f"""
import asyncio, importlib, io, json, logging, sys

import httpx
from celery import Celery

printed = io.StringIO()
answered = []


def load(module):
    importlib.import_module(module)


def celery_logging(level):
    tasks = sys.modules.get("app.tasks.celery_app")
    celery = tasks.celery_app if tasks else Celery("other")
    # What a pool process does when it has to set up its logging once more.
    celery.log.already_setup = False
    celery.log.setup(loglevel=level, logfile=printed)


def root_logging(level):
    logging.basicConfig(stream=printed, level=level, force=True)


def answer(request):
    answered.append(str(request.url))
    return httpx.Response(204)


async def send_async(address):
    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as client:
        await client.post(address)


address, *steps = sys.argv[1:]
for step in steps:
    name, _, value = step.partition("=")
    {{"load": load, "celery": celery_logging, "root": root_logging}}[name](value)

with httpx.Client(transport=httpx.MockTransport(answer)) as client:
    client.get(address)
asyncio.run(send_async(address))
logging.getLogger("app.example").info({APP_LINE!r})
logging.getLogger("httpcore.connection").info({HTTPCORE_LINE!r})
logging.getLogger("httpx").warning({HTTPX_WARNING!r})
logging.getLogger("httpcore.connection").warning({HTTPCORE_WARNING!r})
print(json.dumps({{"answered": answered, "printed": printed.getvalue()}}))
"""


def _printed(*steps: str) -> str:
    """What a process that does ``steps`` and then sends two requests logs."""
    done = subprocess.run(
        [sys.executable, "-c", _PROCESS, ADDRESS, *steps],
        cwd=BACKEND,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert done.returncode == 0, done.stderr
    result = json.loads(done.stdout)
    assert result["answered"] == [ADDRESS, ADDRESS]
    return result["printed"]


def _address_parts_in(text: str) -> list[str]:
    return [part for part in ADDRESS_PARTS if part in text]


@pytest.mark.parametrize("logging_step", ["celery=INFO", "root=INFO"])
def test_without_the_app_the_client_logs_at_info(logging_step):
    """The other cases prove something only while this one holds."""
    text = _printed(logging_step)
    assert text.count("HTTP Request: ") == 2
    assert _address_parts_in(text) == list(ADDRESS_PARTS)
    assert HTTPCORE_LINE in text


@pytest.mark.parametrize(
    "steps",
    [
        pytest.param(("load=app.tasks.celery_app", "celery=INFO"), id="celery"),
        pytest.param(
            ("celery=INFO", "load=app.tasks.celery_app"), id="celery-logging-first"
        ),
        pytest.param(
            ("load=app.tasks.celery_app", "celery=INFO", "celery=INFO"),
            id="celery-logging-twice",
        ),
        pytest.param(("load=app.main", "root=INFO"), id="api"),
        pytest.param(("root=INFO", "load=app.main"), id="api-logging-first"),
    ],
)
def test_the_client_logs_warnings_only(steps):
    text = _printed(*steps)
    assert _address_parts_in(text) == []
    assert HTTPCORE_LINE not in text
    assert APP_LINE in text
    assert HTTPX_WARNING in text
    assert HTTPCORE_WARNING in text


def _worker_log_level() -> str:
    """The --loglevel of the one Celery worker in docker-compose.local.yml."""
    levels = re.findall(
        r'^ *command: \["celery", "-A", "app\.tasks\.celery_app", "worker", '
        r'"--loglevel=([a-z]+)"[],]',
        COMPOSE_LOCAL.read_text(),
        flags=re.MULTILINE,
    )
    assert len(levels) == 1, f"one worker command expected, found {len(levels)}"
    return levels[0]


def test_the_client_logs_warnings_only_at_the_workers_own_level():
    text = _printed("load=app.tasks.celery_app", f"celery={_worker_log_level()}")
    assert _address_parts_in(text) == []
    assert HTTPX_WARNING in text
