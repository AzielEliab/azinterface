"""AUD-081: Start suite must not auto-install/auto-start AZVPN without explicit operator consent,
and the AZVPN project archive must not be installed from an unpinned https download."""

from __future__ import annotations

import hashlib
import io
import tarfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from azinterface import suite as suite_mod
from azinterface.suite import Suite

CATALOG = [
    {"name": "Map", "slug": "4dmap", "ui_cmd": "4dmap ui", "fraggate_status": "live", "door": "fraggate"},
    {"name": "AZVPN", "slug": "azvpn", "ui_cmd": "azvpn ui", "ui_port": 8787, "download_url": None, "fraggate_status": "live", "door": "fraggate"},
]


def _suite(tmp_path: Path, **kw) -> tuple[Suite, list[tuple[str, bool]]]:
    suite = Suite(refresh=False, vendor=tmp_path / "vendor", catalog=[dict(c) for c in CATALOG], **kw)
    calls: list[tuple[str, bool]] = []

    def fake(slug: str, allow_install: bool = True, confirm: bool = False) -> dict[str, str]:
        calls.append((slug, allow_install))
        return {"ok": True}

    suite.boot = fake  # type: ignore[method-assign]
    return suite, calls


def test_start_all_does_not_touch_azvpn_without_consent(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("AZINTERFACE_ENABLE_AZVPN", raising=False)
    suite, calls = _suite(tmp_path)
    suite._start_all()
    assert all(slug != "azvpn" for slug, _ in calls), calls
    assert any(slug == "4dmap" for slug, _ in calls)
    row = suite._state.get("azvpn") or {}
    assert "consent" in str(row.get("reason", ""))


def test_start_all_env_opt_out_values_do_not_enable(tmp_path: Path, monkeypatch) -> None:
    for value in ("0", "false", "", "no"):
        monkeypatch.setenv("AZINTERFACE_ENABLE_AZVPN", value)
        suite, calls = _suite(tmp_path / value.strip() or tmp_path / "empty")
        suite._start_all()
        assert all(slug != "azvpn" for slug, _ in calls), (value, calls)


def test_start_all_boots_azvpn_when_env_opts_in(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("AZINTERFACE_ENABLE_AZVPN", "1")
    suite, calls = _suite(tmp_path)
    suite._start_all()
    assert calls[0] == ("azvpn", True)


def test_start_all_boots_azvpn_when_constructor_opts_in(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("AZINTERFACE_ENABLE_AZVPN", raising=False)
    suite, calls = _suite(tmp_path, allow_azvpn_autostart=True)
    suite._start_all()
    assert calls[0] == ("azvpn", True)
    suite2, calls2 = _suite(tmp_path / "b", allow_azvpn_autostart=False)
    monkeypatch.setenv("AZINTERFACE_ENABLE_AZVPN", "1")
    suite2._start_all()
    assert all(slug != "azvpn" for slug, _ in calls2)


def _serve(archive: Path) -> tuple[ThreadingHTTPServer, str]:
    class H(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            data = archive.read_bytes()
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *a) -> None:
            return

    httpd = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd, f"http://127.0.0.1:{httpd.server_address[1]}/download"


def test_unpinned_https_project_archive_is_refused(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("AZINTERFACE_AZVPN_SHA256", raising=False)
    archive = tmp_path / "azvpn.tar.gz"
    with tarfile.open(archive, "w:gz") as tar:
        data = b"// azvpn\n"
        info = tarfile.TarInfo("pkg/cli.js")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    httpd, loop_url = _serve(archive)
    fetched: list[str] = []
    real_download = suite_mod._download

    def spy(url: str):
        fetched.append(url)
        return real_download(loop_url)

    monkeypatch.setattr(suite_mod, "_download", spy)
    # Treat the project archive as the https GitHub source it is.
    monkeypatch.setattr(suite_mod, "AZVPN_SOURCE", "https://github.example.invalid/AzielEliab/azvpn/archive/refs/heads/main.tar.gz")
    suite = Suite(refresh=False, vendor=tmp_path / "vendor", catalog=[dict(c) for c in CATALOG])
    try:
        opened = suite.boot("azvpn")
        assert "digest" in str(opened.get("reason", "")).lower(), opened
        assert fetched == []
        assert not (tmp_path / "vendor" / "azvpn" / "download.bin").exists()

        # With an operator pin that does not match, the download is refused too.
        monkeypatch.setenv("AZINTERFACE_AZVPN_SHA256", "0" * 64)
        refused = suite.boot("azvpn")
        assert "does not match" in str(refused.get("reason", "")), refused
        assert not (tmp_path / "vendor" / "azvpn" / "src").exists()
    finally:
        suite.stop()
        httpd.shutdown()
        httpd.server_close()
