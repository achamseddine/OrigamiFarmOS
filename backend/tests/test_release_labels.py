"""v0.8.31: the APK and web labels come from VERSION, and disagreeing labels fail the build.

Builds 123/52 of v0.8.30 were published as v0.8.29 because the version was typed into each workflow.
scripts/check-release-labels.sh runs before every publish; here it is run on copies of the real files.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
FILES = ["VERSION", "product/RELEASES.md", ".github/workflows/build-apk.yml", ".github/workflows/build-web.yml",
         "scripts/check-release-labels.sh"]


@pytest.fixture()
def repo(tmp_path):
    for f in FILES:
        (tmp_path / f).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / f, tmp_path / f)
    return tmp_path


def _check(repo: Path) -> subprocess.CompletedProcess:
    return subprocess.run(["bash", str(repo / "scripts/check-release-labels.sh")], capture_output=True, text=True)


def test_the_repository_labels_agree(repo):
    r = _check(repo)
    assert r.returncode == 0, r.stderr
    version = (ROOT / "VERSION").read_text().strip()
    assert f"release={version}" in r.stdout
    assert f"series={version.rsplit('.', 1)[0]}" in r.stdout


def test_a_bumped_version_without_release_notes_fails(repo):
    (repo / "VERSION").write_text("9.9.9\n")
    r = _check(repo)
    assert r.returncode == 1 and "RELEASES.md" in r.stderr


def test_a_version_typed_into_a_workflow_fails(repo):
    wf = repo / ".github/workflows/build-web.yml"
    wf.write_text(wf.read_text().replace("web-v${{ steps.version.outputs.release }}-build-", "web-v0.8.29-build-"))
    r = _check(repo)
    assert r.returncode == 1 and "build-web.yml" in r.stderr


def test_an_apk_body_about_another_release_fails(repo):
    wf = repo / ".github/workflows/build-apk.yml"
    version = (repo / "VERSION").read_text().strip()
    wf.write_text(wf.read_text().replace(f"- **v{version}:**", "- **v0.0.1:**", 1))
    r = _check(repo)
    assert r.returncode == 1 and "APK release body" in r.stderr


def test_an_apk_body_too_long_for_github_fails(repo):
    """v0.8.31: a body of 20,979 characters made GitHub refuse build-apk.yml; no APK was built."""
    wf = repo / ".github/workflows/build-apk.yml"
    version = (repo / "VERSION").read_text().strip()
    line = f"- **v{version}:**"
    text = wf.read_text()
    i = text.index(line)
    indent = text[text.rindex("\n", 0, i) + 1:i]
    filler = "".join(f"\n{indent}- **v0.0.{n}:** {'an old release line. ' * 20}" for n in range(60))
    eol = text.index("\n", i)
    wf.write_text(text[:eol] + filler + text[eol:])
    r = _check(repo)
    assert r.returncode == 1 and "APK release body is" in r.stderr


def test_the_apk_body_is_measured_and_well_under_the_limit(repo):
    """The measurement sees the real body (not 0) and the real body passes."""
    import re
    script = (repo / "scripts/check-release-labels.sh").read_text()
    awk = re.search(r"awk '(.*?)' \"\$apk\"", script, re.S).group(1)
    out = subprocess.run(["awk", awk, str(repo / ".github/workflows/build-apk.yml")], capture_output=True, text=True)
    assert 2000 < int(out.stdout.strip()) <= 15000, out.stdout


def test_a_malformed_version_fails(repo):
    (repo / "VERSION").write_text("v0.8\n")
    r = _check(repo)
    assert r.returncode == 1 and "MAJOR.MINOR.PATCH" in r.stderr


def test_the_workflows_read_the_version_step():
    for name in ("build-apk.yml", "build-web.yml"):
        text = (ROOT / ".github/workflows" / name).read_text()
        assert "check-release-labels.sh" in text
        assert "-v${{ steps.version.outputs.release }}-build-${{ github.run_number }}" in text
        assert '"VERSION"' in text  # a version bump alone builds
