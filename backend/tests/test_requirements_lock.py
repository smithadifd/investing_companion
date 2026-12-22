"""requirements.txt is the lock generated from requirements.in; it must not fall behind it."""

from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

# backend/tests/<this file> -> backend/ is one parent up; independent of cwd.
BACKEND_DIR = Path(__file__).resolve().parents[1]
REGENERATE = (
    "regenerate from backend/: uv pip compile requirements.in -o requirements.txt "
    "--universal --python-version 3.12"
)


def _requirements(name: str) -> list[Requirement]:
    lines = (BACKEND_DIR / name).read_text(encoding="utf-8").splitlines()
    stripped = (line.split("#", 1)[0].strip() for line in lines)
    return [Requirement(line) for line in stripped if line]


def _locked_versions() -> dict[str, list[str]]:
    versions: dict[str, list[str]] = {}
    for pin in _requirements("requirements.txt"):
        specifiers = list(pin.specifier)
        assert (
            len(specifiers) == 1
            and specifiers[0].operator == "=="
            and not specifiers[0].version.endswith(".*")
        ), f"lock line is not an exact pin: {pin}; {REGENERATE}"
        versions.setdefault(canonicalize_name(pin.name), []).append(
            specifiers[0].version
        )
    return versions


def test_every_lock_line_is_an_exact_pin():
    assert _locked_versions(), f"the lock is empty; {REGENERATE}"


def test_every_direct_requirement_is_locked():
    direct = _requirements("requirements.in")
    assert direct, "requirements.in lists nothing"
    locked = _locked_versions()
    missing = [str(r) for r in direct if canonicalize_name(r.name) not in locked]
    assert not missing, f"missing from the lock: {missing}; {REGENERATE}"


def test_locked_versions_satisfy_the_ranges():
    locked = _locked_versions()
    outside = [
        f"{requirement} (locked {version})"
        for requirement in _requirements("requirements.in")
        for version in locked.get(canonicalize_name(requirement.name), [])
        if not requirement.specifier.contains(version, prereleases=True)
    ]
    assert not outside, f"locked outside the range: {outside}; {REGENERATE}"
