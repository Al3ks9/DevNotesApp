import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import main  # noqa: E402
import pg_control as pc  # noqa: E402
import server_control as sc  # noqa: E402


def make_window():
    return MagicMock()


def _reset_state():
    main._state.update(
        backend_process=None, static_httpd=None,
        static_thread=None, pg_service_name=None, started_postgres=False,
    )


def _patch_all(**overrides):
    defaults = dict(
        find_installed_service=MagicMock(return_value="postgresql@18"),
        is_service_running=MagicMock(return_value=True),
        start_service=MagicMock(),
        wait_for_ready=MagicMock(),
        current_user=MagicMock(return_value="alice"),
    )
    defaults.update(overrides)
    return defaults


def test_startup_sequence_postgres_not_installed():
    window = make_window()
    patches = _patch_all(find_installed_service=MagicMock(return_value=None))
    with patch.object(pc, "find_installed_service", patches["find_installed_service"]), \
         patch.object(pc, "current_user", patches["current_user"]), \
         patch.object(pc, "is_service_running") as is_running, \
         patch("main.show_error") as show_error, \
         patch("main.window_is_open", return_value=True):
        _reset_state()
        main.startup_sequence(window)
    show_error.assert_called_once()
    assert "not installed" in show_error.call_args[0][1]
    is_running.assert_not_called()


def test_startup_sequence_starts_postgres_when_not_running_and_runs_full_flow():
    window = make_window()
    patches = _patch_all(is_service_running=MagicMock(return_value=False))
    fake_proc = MagicMock()
    with patch.object(pc, "find_installed_service", patches["find_installed_service"]), \
         patch.object(pc, "current_user", patches["current_user"]), \
         patch.object(pc, "is_service_running", patches["is_service_running"]), \
         patch.object(pc, "start_service", patches["start_service"]), \
         patch.object(pc, "wait_for_ready", patches["wait_for_ready"]), \
         patch.object(sc, "start_backend", return_value=fake_proc) as start_backend, \
         patch.object(sc, "start_static_server", return_value=(MagicMock(), MagicMock())) as start_static, \
         patch.object(sc, "wait_for_http") as wait_http, \
         patch("main._python_executable", return_value="/path/to/python3"), \
         patch("main.window_is_open", return_value=True):
        _reset_state()
        main.startup_sequence(window)

    patches["start_service"].assert_called_once_with("postgresql@18")
    patches["wait_for_ready"].assert_called_once_with("alice")
    start_backend.assert_called_once()
    call_args = start_backend.call_args[0]
    assert call_args[0] == "/path/to/python3"
    assert call_args[1].endswith("backend_runner.py")
    assert "alice" in call_args[2]
    assert "devnotes" in call_args[2]
    assert call_args[3] == main.BACKEND_LOG_PATH
    start_static.assert_called_once()
    assert wait_http.call_count == 2
    assert wait_http.call_args_list[0].kwargs.get("proc") is fake_proc
    assert main._state["started_postgres"] is True
    assert main._state["backend_process"] is fake_proc
    window.load_url.assert_called_once_with(main.FRONTEND_URL)


def test_startup_sequence_skips_start_when_already_running():
    window = make_window()
    patches = _patch_all(is_service_running=MagicMock(return_value=True))
    with patch.object(pc, "find_installed_service", patches["find_installed_service"]), \
         patch.object(pc, "current_user", patches["current_user"]), \
         patch.object(pc, "is_service_running", patches["is_service_running"]), \
         patch.object(pc, "start_service", patches["start_service"]), \
         patch.object(pc, "wait_for_ready", patches["wait_for_ready"]), \
         patch.object(sc, "start_backend", return_value=MagicMock()), \
         patch.object(sc, "start_static_server", return_value=(MagicMock(), MagicMock())), \
         patch.object(sc, "wait_for_http"), \
         patch("main._python_executable", return_value="/path/to/python3"), \
         patch("main.window_is_open", return_value=True):
        _reset_state()
        main.startup_sequence(window)

    patches["start_service"].assert_not_called()
    assert main._state["started_postgres"] is False


def test_startup_sequence_postgres_start_timeout():
    window = make_window()
    patches = _patch_all(is_service_running=MagicMock(return_value=False))
    with patch.object(pc, "find_installed_service", patches["find_installed_service"]), \
         patch.object(pc, "current_user", patches["current_user"]), \
         patch.object(pc, "is_service_running", patches["is_service_running"]), \
         patch.object(pc, "start_service", patches["start_service"]), \
         patch.object(pc, "wait_for_ready", side_effect=pc.PostgresStartTimeoutError("timeout")), \
         patch.object(sc, "start_backend") as start_backend, \
         patch("main.show_error") as show_error, \
         patch("main.window_is_open", return_value=True):
        _reset_state()
        main.startup_sequence(window)
    start_backend.assert_not_called()
    show_error.assert_called_once()
    assert "did not start in time" in show_error.call_args[0][1]


def test_startup_sequence_backend_crash_output_included_in_error():
    window = make_window()
    patches = _patch_all(is_service_running=MagicMock(return_value=True))
    fake_proc = MagicMock()
    with patch.object(pc, "find_installed_service", patches["find_installed_service"]), \
         patch.object(pc, "current_user", patches["current_user"]), \
         patch.object(pc, "is_service_running", patches["is_service_running"]), \
         patch.object(sc, "start_backend", return_value=fake_proc), \
         patch.object(sc, "wait_for_http", side_effect=sc.ServerStartTimeoutError("timed out")), \
         patch.object(sc, "backend_crash_output", return_value="Traceback...\nSystemError: boom") as crash_output, \
         patch("main._python_executable", return_value="/path/to/python3"), \
         patch("main.show_error") as show_error, \
         patch("main.window_is_open", return_value=True):
        _reset_state()
        main.startup_sequence(window)
    crash_output.assert_called_once_with(main.BACKEND_LOG_PATH)
    show_error.assert_called_once()
    detail = show_error.call_args[0][2]
    assert "timed out" in detail
    assert "SystemError: boom" in detail


def test_teardown_stops_backend_and_static_but_leaves_postgres_when_not_started_by_app():
    with patch.object(sc, "stop_backend") as stop_backend, \
         patch.object(sc, "stop_static_server") as stop_static, \
         patch.object(pc, "stop_service") as stop_service:
        main._teardown_done = False
        main._state.update(
            backend_process=MagicMock(),
            static_httpd=MagicMock(), static_thread=MagicMock(),
            pg_service_name="postgresql@18", started_postgres=False,
        )
        main.teardown()
    stop_backend.assert_called_once()
    stop_static.assert_called_once()
    stop_service.assert_not_called()


def test_teardown_stops_postgres_when_started_by_app():
    with patch.object(sc, "stop_backend"), \
         patch.object(sc, "stop_static_server"), \
         patch.object(pc, "stop_service") as stop_service:
        main._teardown_done = False
        main._state.update(
            backend_process=MagicMock(),
            static_httpd=MagicMock(), static_thread=MagicMock(),
            pg_service_name="postgresql@18", started_postgres=True,
        )
        main.teardown()
    stop_service.assert_called_once_with("postgresql@18")


def test_teardown_is_idempotent():
    with patch.object(sc, "stop_backend") as stop_backend, \
         patch.object(pc, "stop_service"):
        main._teardown_done = True
        main._state.update(backend_process=MagicMock())
        main.teardown()
    stop_backend.assert_not_called()
