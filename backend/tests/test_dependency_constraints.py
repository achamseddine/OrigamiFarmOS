"""The backend's dependency pins: what broke CI on 2026-12-04 must not come back unnoticed.

opentelemetry-api 1.46.0 made `opentelemetry._logs.get_logger` keyword-only; FastAPI's built-in telemetry calls
it positionally, so every request raised TypeError (876 failed tests, backend CI run 47396898239).
"""
from __future__ import annotations

import importlib.util
import pathlib
import warnings

from packaging.requirements import Requirement
from packaging.version import Version

BACKEND = pathlib.Path(__file__).resolve().parent.parent
ROOT = BACKEND.parent


def _requirements() -> list[Requirement]:
    reqs = []
    for line in (BACKEND / "requirements.txt").read_text().splitlines():
        line = line.split("#", 1)[0].strip()
        if line:
            reqs.append(Requirement(line))
    return reqs


def _check_module():
    spec = importlib.util.spec_from_file_location("check_python_deps", ROOT / "scripts" / "check-python-deps.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_broken_opentelemetry_release_is_excluded_and_not_pinned():
    otel = next(r for r in _requirements() if r.name == "opentelemetry-api")
    assert not otel.specifier.contains("1.46.0")
    assert otel.specifier.contains("1.46.1") and otel.specifier.contains("1.45.2")
    pins = _check_module().pinned((BACKEND / "constraints.txt").read_text())
    assert pins["opentelemetry-api"] != "1.46.0"


def test_every_requirement_is_pinned_to_a_version_it_allows():
    check = _check_module()
    pins = check.pinned((BACKEND / "constraints.txt").read_text())
    for req in _requirements():
        if req.marker is not None and not req.marker.evaluate():
            continue
        name = check.canon(req.name)
        assert name in pins, f"{req.name} is required but not pinned in constraints.txt"
        assert req.specifier.contains(Version(pins[name]), prereleases=True), (
            f"constraints.txt pins {name}=={pins[name]}, which requirements.txt ({req}) does not allow")


def test_the_installed_get_logger_takes_fastapis_positional_call():
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", DeprecationWarning)
        from opentelemetry import _logs
    logger = _logs.get_logger("fastapi", "0.0.0", None, schema_url="https://opentelemetry.io/schemas/1.26.0")
    assert logger is not None


def test_a_request_through_the_app_reaches_the_route(client):
    assert client.get("/health").status_code == 200


def test_the_check_names_each_difference():
    check = _check_module()
    problems = check.mismatches({"fastapi": "0.162.5", "alembic": "1.20.1"},
                                {"fastapi": "0.165.1"})
    assert problems == ["alembic: not installed (constraints.txt pins 1.20.1)",
                        "fastapi: installed 0.165.1, constraints.txt pins 0.162.5"]
