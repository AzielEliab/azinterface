"""Regression tests for AUD-080: child process environment allowlisting."""
from __future__ import annotations

from azinterface.suite import _child_env


def test_child_env_strips_parent_secrets_and_keeps_allowlist():
    fake_parent = {
        "PATH": "/usr/local/bin:/usr/bin",
        "HOME": "/home/operator",
        "LANG": "en_US.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TMPDIR": "/tmp",
        "RUNTIME_TOKEN": "secret-runtime-tok",
        "CLOUDFLARE_API_TOKEN": "secret-cf-tok",
        "AZIEL_OPERATOR_TOKEN": "secret-op-tok",
        "GITHUB_TOKEN": "ghp_secret",
        "AWS_SECRET_ACCESS_KEY": "aws-secret",
        "CORPUS_INGEST_TOKEN": "corpus-secret",
    }
    env = _child_env({"PYTHONUNBUFFERED": "1"}, source=fake_parent)
    assert env["PATH"] == "/usr/local/bin:/usr/bin"
    assert env["HOME"] == "/home/operator"
    assert env["LANG"] == "en_US.UTF-8"
    assert env["LC_ALL"] == "C.UTF-8"
    assert env["TMPDIR"] == "/tmp"
    assert env["PYTHONUNBUFFERED"] == "1"
    for secret_key in (
        "RUNTIME_TOKEN",
        "CLOUDFLARE_API_TOKEN",
        "AZIEL_OPERATOR_TOKEN",
        "GITHUB_TOKEN",
        "AWS_SECRET_ACCESS_KEY",
        "CORPUS_INGEST_TOKEN",
    ):
        assert secret_key not in env


def test_cli_text_does_not_leak_parent_secret(tmp_path, monkeypatch):
    """AUD-080 P2: Suite._cli_text must run child binaries with the allowlisted env."""
    import sys

    from azinterface.suite import Suite

    monkeypatch.setenv("SECRET_TEST_TOKEN", "synthetic-parent-secret-cli")
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "synthetic-cf-secret-cli")
    probe = tmp_path / "probe.py"
    probe.write_text(
        "import os\n"
        "print('SECRET_TEST_TOKEN=' + os.environ.get('SECRET_TEST_TOKEN', '<absent>'))\n"
        "print('CLOUDFLARE_API_TOKEN=' + os.environ.get('CLOUDFLARE_API_TOKEN', '<absent>'))\n"
        "print('PATH_PRESENT=' + str('PATH' in os.environ))\n",
        encoding="utf-8",
    )
    suite = Suite(refresh=False, vendor=tmp_path / "vendor", catalog=[])
    text = suite._cli_text([sys.executable, str(probe)])
    assert "PATH_PRESENT=True" in text
    assert "SECRET_TEST_TOKEN=<absent>" in text
    assert "CLOUDFLARE_API_TOKEN=<absent>" in text
    assert "synthetic-parent-secret-cli" not in text
    assert "synthetic-cf-secret-cli" not in text


def test_venv_creation_does_not_leak_parent_secret(tmp_path, monkeypatch):
    """AUD-080 P3: python -m venv during install must use the allowlisted env."""
    import subprocess

    import azinterface.suite as suite_mod
    from azinterface.suite import Suite

    monkeypatch.setenv("SECRET_TEST_TOKEN", "synthetic-parent-secret-venv")
    seen: list[tuple[list[str], dict | None]] = []
    real_run = subprocess.run

    def spy_run(argv, *args, **kwargs):
        argv_list = [str(a) for a in argv]
        seen.append((argv_list, kwargs.get("env")))
        if "venv" in argv_list:
            # Record only; do not actually build a venv.
            return subprocess.CompletedProcess(argv, 1, stdout="", stderr="probe stop")
        return real_run(argv, *args, **kwargs)

    monkeypatch.setattr(suite_mod.subprocess, "run", spy_run)
    monkeypatch.setattr(suite_mod, "_download", lambda url: b"probe-archive")

    def fake_extract(blob, src):
        src.mkdir(parents=True, exist_ok=True)
        (src / "pyproject.toml").write_text('[project]\nname = "probe"\nversion = "0"\n', encoding="utf-8")

    monkeypatch.setattr(suite_mod, "_extract", fake_extract)
    suite = Suite(refresh=False, vendor=tmp_path / "vendor", catalog=[])
    card = {"slug": "probe", "download_url": "http://127.0.0.1:9/probe.tar.gz"}
    try:
        suite._install(card)
    except Exception:
        pass
    venv_calls = [env for argv, env in seen if "venv" in argv]
    assert venv_calls, f"venv creation was not reached: {seen}"
    for env in venv_calls:
        assert env is not None, "venv subprocess inherited the parent environment"
        assert "SECRET_TEST_TOKEN" not in env
