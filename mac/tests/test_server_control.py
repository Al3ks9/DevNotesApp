import sys
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import server_control as sc  # noqa: E402


def test_run_migrations_success():
    fake_cfg = MagicMock()
    fake_config_cls = MagicMock(return_value=fake_cfg)
    fake_command = MagicMock()
    with patch.dict(
        "sys.modules",
        {
            "alembic": MagicMock(command=fake_command),
            "alembic.config": MagicMock(Config=fake_config_cls),
            "alembic.command": fake_command,
        },
    ):
        sc.run_migrations("/path/alembic.ini", "/path/alembic", "postgresql+asyncpg://u@localhost/devnotes")
    fake_config_cls.assert_called_once_with("/path/alembic.ini")
    fake_cfg.set_main_option.assert_any_call("script_location", "/path/alembic")
    fake_cfg.set_main_option.assert_any_call(
        "sqlalchemy.url", "postgresql+asyncpg://u@localhost/devnotes"
    )
    fake_command.upgrade.assert_called_once_with(fake_cfg, "head")


def test_run_migrations_wraps_errors():
    fake_cfg = MagicMock()
    fake_config_cls = MagicMock(return_value=fake_cfg)
    fake_command = MagicMock()
    fake_command.upgrade.side_effect = RuntimeError("bad migration")
    with patch.dict(
        "sys.modules",
        {
            "alembic": MagicMock(command=fake_command),
            "alembic.config": MagicMock(Config=fake_config_cls),
            "alembic.command": fake_command,
        },
    ):
        with pytest.raises(sc.MigrationError) as exc_info:
            sc.run_migrations("/path/alembic.ini", "/path/alembic", "postgresql+asyncpg://u@localhost/devnotes")
    assert "bad migration" in str(exc_info.value)


def test_start_backend_spawns_subprocess_with_log_file(tmp_path):
    fake_proc = MagicMock()
    log_path = str(tmp_path / "backend.log")
    with patch("server_control.subprocess.Popen", return_value=fake_proc) as popen, \
         patch("server_control.os.environ", {"PATH": "/usr/bin", "RESOURCEPATH": "/some/app/Resources"}):
        proc = sc.start_backend("/path/to/python3", "/path/to/backend_runner.py", ["arg1", "arg2"], log_path)
    call_args, call_kwargs = popen.call_args
    assert call_args[0] == ["/path/to/python3", "/path/to/backend_runner.py", "arg1", "arg2"]
    assert call_kwargs["stderr"] == sc.subprocess.STDOUT
    assert call_kwargs["env"] == {"PATH": "/usr/bin"}
    # stdout is a real file handle open on log_path, not a PIPE
    assert call_kwargs["stdout"].name == log_path
    assert proc is fake_proc


def test_clean_subprocess_env_strips_py2app_framework_vars():
    fake_env = {
        "PATH": "/usr/bin",
        "HOME": "/Users/alice",
        "RESOURCEPATH": "/App.app/Contents/Resources",
        "ARGVZERO": "DevNotes",
        "SSL_CERT_FILE": "/App.app/Contents/Resources/cacert.pem",
        "SSL_CERT_DIR": "",
        "PYTHONHOME": "/App.app/Contents/Frameworks/Python.framework",
        "DYLD_LIBRARY_PATH": "/App.app/Contents/Frameworks",
    }
    with patch("server_control.os.environ", fake_env):
        cleaned = sc._clean_subprocess_env()
    assert cleaned == {"PATH": "/usr/bin", "HOME": "/Users/alice"}


def test_stop_backend_terminates_and_waits():
    fake_proc = MagicMock()
    fake_proc.wait.return_value = 0
    sc.stop_backend(fake_proc)
    fake_proc.terminate.assert_called_once()
    fake_proc.wait.assert_called_once_with(timeout=10)
    fake_proc.kill.assert_not_called()


def test_stop_backend_kills_if_terminate_times_out():
    fake_proc = MagicMock()
    fake_proc.wait.side_effect = [sc.subprocess.TimeoutExpired(cmd="x", timeout=10), 0]
    sc.stop_backend(fake_proc)
    fake_proc.terminate.assert_called_once()
    fake_proc.kill.assert_called_once()
    assert fake_proc.wait.call_count == 2


def test_backend_crash_output_returns_empty_when_log_missing(tmp_path):
    log_path = str(tmp_path / "does-not-exist.log")
    assert sc.backend_crash_output(log_path) == ""


def test_backend_crash_output_returns_log_contents(tmp_path):
    log_path = tmp_path / "backend.log"
    log_path.write_text("Traceback ...\nSystemError: boom")
    assert sc.backend_crash_output(str(log_path)) == "Traceback ...\nSystemError: boom"


def test_start_and_stop_static_server():
    fake_httpd = MagicMock()
    fake_httpd_cls = MagicMock(return_value=fake_httpd)
    fake_http_server_module = MagicMock()
    fake_http_server_module.ThreadingHTTPServer = fake_httpd_cls
    fake_http_server_module.SimpleHTTPRequestHandler = MagicMock()
    with patch("server_control.http.server", fake_http_server_module):
        httpd, thread = sc.start_static_server("/some/dir", "127.0.0.1", 30080)
        thread.join(timeout=2)
    assert httpd is fake_httpd
    fake_httpd_cls.assert_called_once()
    sc.stop_static_server(httpd, thread)
    fake_httpd.shutdown.assert_called_once()
    fake_httpd.server_close.assert_called_once()


def test_wait_for_http_succeeds():
    fake_response = MagicMock()
    fake_response.status = 200
    fake_response.__enter__.return_value = fake_response
    with patch("server_control.urllib.request.urlopen", return_value=fake_response):
        sc.wait_for_http("http://localhost:30081/health", timeout=10, poll_interval=1)


def test_wait_for_http_times_out():
    with patch("server_control.urllib.request.urlopen", side_effect=urllib.error.URLError("refused")), \
         patch("server_control.time.sleep"), \
         patch("server_control.time.monotonic", side_effect=[0, 1, 2, 3, 100]):
        with pytest.raises(sc.ServerStartTimeoutError):
            sc.wait_for_http("http://localhost:30081/health", timeout=10, poll_interval=1)


def test_wait_for_http_raises_immediately_when_process_already_exited():
    fake_proc = MagicMock()
    fake_proc.poll.return_value = 1
    with patch("server_control.urllib.request.urlopen") as urlopen, \
         patch("server_control.time.sleep") as sleep_mock:
        with pytest.raises(sc.ServerStartTimeoutError, match="process exited"):
            sc.wait_for_http("http://localhost:30081/health", timeout=30, poll_interval=1, proc=fake_proc)
    urlopen.assert_not_called()
    sleep_mock.assert_not_called()


def test_wait_for_http_keeps_polling_while_process_alive():
    fake_proc = MagicMock()
    fake_proc.poll.return_value = None
    fake_response = MagicMock()
    fake_response.status = 200
    fake_response.__enter__.return_value = fake_response
    with patch("server_control.urllib.request.urlopen", return_value=fake_response):
        sc.wait_for_http("http://localhost:30081/health", timeout=10, poll_interval=1, proc=fake_proc)


def test_static_server_falls_back_to_index_html_for_spa_routes(tmp_path):
    (tmp_path / "index.html").write_text("<html>spa shell</html>")
    (tmp_path / "app.js").write_text("console.log('real asset');")

    httpd, thread = sc.start_static_server(str(tmp_path), "127.0.0.1", 0)
    port = httpd.server_address[1]
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/app.js") as r:
            assert r.read() == b"console.log('real asset');"

        # A client-side route with no matching file on disk (e.g. a hard
        # reload on /notes/abc123) must fall back to index.html, the same
        # way nginx's `try_files $uri /index.html;` did before.
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/notes/abc123") as r:
            assert r.read() == b"<html>spa shell</html>"

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/") as r:
            assert r.read() == b"<html>spa shell</html>"
    finally:
        sc.stop_static_server(httpd, thread)
