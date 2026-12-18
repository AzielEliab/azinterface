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
