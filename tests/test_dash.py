"""Tests for the YEETUZ-X Dash status scanner (stdlib + pytest only)."""
import json
import os
import subprocess
import sys

import pytest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
import dash  # noqa: E402


def _git(path, *args):
    subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True,
                   env={**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t",
                        "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t"})


@pytest.fixture
def repo(tmp_path):
    p = tmp_path / "proj"
    p.mkdir()
    _git(p, "init", "-q", "-b", "main")
    (p / "a.txt").write_text("x")
    _git(p, "add", "-A")
    _git(p, "commit", "-qm", "first commit")
    return p


def test_git_info_clean_repo(repo):
    info = dash.git_info(str(repo))
    assert info["branch"] == "main"
    assert info["dirty"] is False
    assert info["last_msg"] == "first commit"
    assert isinstance(info["last_ts"], int)


def test_git_info_dirty_repo(repo):
    (repo / "a.txt").write_text("changed")
    assert dash.git_info(str(repo))["dirty"] is True


def test_git_info_untracked_counts_as_dirty(repo):
    (repo / "new.txt").write_text("y")
    assert dash.git_info(str(repo))["dirty"] is True


def test_git_info_non_repo_returns_none(tmp_path):
    assert dash.git_info(str(tmp_path)) is None


def test_git_info_does_not_take_index_lock(repo):
    dash.git_info(str(repo))
    assert not (repo / ".git" / "index.lock").exists()


def test_scan_services_parses_ss_output(monkeypatch):
    sample = (
        'LISTEN 0 128 127.0.0.1:8899 0.0.0.0:* users:(("python3",pid=4242,fd=3))\n'
        'LISTEN 0 4096 0.0.0.0:22 0.0.0.0:*\n'
        'LISTEN 0 4096 [::]:11434 [::]:*\n'
    )

    class R:
        stdout = sample

    monkeypatch.setattr(dash.subprocess, "run", lambda *a, **k: R())
    services = {s["port"]: s for s in dash.scan_services()}
    assert services[8899]["proc"] == "python3" and services[8899]["scope"] == "lokal"
    assert services[22]["scope"] == "alle nett"
    assert services[11434]["label"] == "Ollama"


def _manifest(tmp_path, projects):
    m = tmp_path / "manifest.json"
    m.write_text(json.dumps({"settings": {"home_scan": False, "deploy_timeout": 0.1},
                             "projects": projects}))
    return str(m)


def test_build_status_reads_manifest_projects(tmp_path, monkeypatch, repo):
    home = tmp_path / "home"
    home.mkdir()
    (home / "proj").symlink_to(repo, target_is_directory=True)
    monkeypatch.setattr(dash, "HOME", str(home))
    monkeypatch.setattr(dash, "MANIFEST", _manifest(tmp_path, {
        "proj": {"label": "Proj", "category": "Test"},
        "nope": {"label": "Missing"},
    }))
    monkeypatch.setattr(dash, "scan_services", lambda: [])
    monkeypatch.setattr(dash, "momentum_watch", lambda: None)
    data = dash.build_status()
    by_dir = {p["dir"]: p for p in data["projects"]}
    assert by_dir["proj"]["git"]["branch"] == "main"
    assert by_dir["proj"]["state"] in ("active", "idle")
    assert by_dir["nope"]["state"] == "missing"
    assert data["total"] == 2


def test_one_broken_project_does_not_blank_the_board(tmp_path, monkeypatch, repo):
    home = tmp_path / "home"
    home.mkdir()
    (home / "good").symlink_to(repo, target_is_directory=True)
    (home / "bad").symlink_to(repo, target_is_directory=True)
    monkeypatch.setattr(dash, "HOME", str(home))
    monkeypatch.setattr(dash, "MANIFEST", _manifest(tmp_path, {"good": {}, "bad": {}}))
    monkeypatch.setattr(dash, "scan_services", lambda: [])
    monkeypatch.setattr(dash, "momentum_watch", lambda: None)
    real = dash.assess

    def flaky(meta, path, ports, days):
        if path.endswith("bad"):
            raise RuntimeError("boom")
        return real(meta, path, ports, days)

    monkeypatch.setattr(dash, "assess", flaky)
    data = dash.build_status()
    by_dir = {p["dir"]: p for p in data["projects"]}
    assert by_dir["bad"]["state"] == "error" and "boom" in by_dir["bad"]["error"]
    assert by_dir["good"]["git"] is not None


def test_cached_status_scans_once_within_ttl(monkeypatch):
    calls = []
    monkeypatch.setattr(dash, "build_status", lambda: calls.append(1) or {"n": len(calls)})
    monkeypatch.setattr(dash, "CACHE_TTL", 60)
    dash._CACHE.update(ts=0.0, data=None)
    assert dash.cached_status() == dash.cached_status()
    assert len(calls) == 1


def test_importing_does_not_parse_argv(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["pytest", "tests/test_dash.py"])
    assert dash._port_from_argv() == 8899
