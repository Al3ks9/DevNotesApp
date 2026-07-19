import atexit
import json
import os
import signal
import sys
import threading

FRONTEND_PORT = 30080
BACKEND_PORT = 30081
FRONTEND_URL = f"http://localhost:{FRONTEND_PORT}"
BACKEND_HEALTH_URL = f"http://localhost:{BACKEND_PORT}/health"
BACKEND_LOG_PATH = os.path.expanduser("~/Library/Logs/DevNotes/backend.log")


def resource_path(name: str) -> str:
    resource_dir = os.environ.get("RESOURCEPATH")
    if resource_dir is None:
        resource_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "resources")
    return os.path.join(resource_dir, name)


sys.path.insert(0, resource_path("vendor"))

import pg_control as pc  # noqa: E402
import server_control as sc  # noqa: E402

_state = {
    "backend_process": None,
    "static_httpd": None,
    "static_thread": None,
    "pg_service_name": None,
    "started_postgres": False,
}

_lock = threading.Lock()


def window_is_open(window) -> bool:
    import webview

    return window in webview.windows


def set_status(window, text: str) -> None:
    if not window_is_open(window):
        return
    window.evaluate_js(f"setStatus({json.dumps(text)})")


def show_error(window, message: str, details: str = "") -> None:
    if not window_is_open(window):
        return
    window.load_url(resource_path("error.html"))
    window.evaluate_js(f"setError({json.dumps(message)}, {json.dumps(details)})")


def _python_executable() -> str:
    with open(resource_path("runtime_python.txt")) as f:
        return f.read().strip()


def _start_backend_process(user: str) -> None:
    database_url = f"postgresql+asyncpg://{user}@localhost:5432/devnotes"
    cors_origins_json = json.dumps([FRONTEND_URL])
    args = [
        resource_path("vendor"),
        resource_path("backend_scripts"),
        user,
        "devnotes",
        database_url,
        cors_origins_json,
        resource_path(os.path.join("migrations", "alembic.ini")),
        resource_path(os.path.join("migrations", "alembic")),
        "127.0.0.1",
        str(BACKEND_PORT),
    ]
    os.makedirs(os.path.dirname(BACKEND_LOG_PATH), exist_ok=True)
    proc = sc.start_backend(
        _python_executable(),
        resource_path(os.path.join("backend_scripts", "backend_runner.py")),
        args,
        BACKEND_LOG_PATH,
    )
    _state["backend_process"] = proc


def startup_sequence(window) -> None:
    user = pc.current_user()
    try:
        service_name = pc.find_installed_service()
        if service_name is None:
            show_error(
                window,
                "Postgres is not installed.",
                "Install it with `brew install postgresql@15` (or any recent version), "
                "then relaunch DevNotes.",
            )
            return
        _state["pg_service_name"] = service_name

        if not pc.is_service_running(service_name):
            set_status(window, "Starting Postgres…")
            pc.start_service(service_name)
            pc.wait_for_ready(user)
            _state["started_postgres"] = True

        # Database setup, migrations, and the backend itself all run inside
        # backend_runner.py under a plain (non-py2app-frozen) interpreter —
        # asyncpg's compiled extension raises `SystemError: ... raised
        # unreported exception` when imported inside py2app's frozen
        # bootstrap, even though the same compiled files import fine under a
        # normal interpreter. See backend_runner.py's module docstring.
        set_status(window, "Starting backend…")
        _start_backend_process(user)
        try:
            sc.wait_for_http(BACKEND_HEALTH_URL, proc=_state["backend_process"])
        except sc.ServerStartTimeoutError as exc:
            crash_output = sc.backend_crash_output(BACKEND_LOG_PATH)
            detail = f"{exc}\n\n{crash_output}" if crash_output else str(exc)
            raise sc.ServerStartTimeoutError(detail) from exc

        set_status(window, "Starting frontend…")
        httpd, static_thread = sc.start_static_server(
            resource_path("frontend_dist"), "127.0.0.1", FRONTEND_PORT
        )
        _state["static_httpd"] = httpd
        _state["static_thread"] = static_thread
        sc.wait_for_http(FRONTEND_URL)
    except pc.PostgresStartTimeoutError:
        show_error(window, "Postgres did not start in time.")
        return
    except sc.ServerStartTimeoutError as exc:
        show_error(window, "DevNotes did not become ready in time.", str(exc))
        return
    except OSError as exc:
        show_error(window, "Failed to start DevNotes.", str(exc))
        return
    except Exception as exc:
        show_error(window, "DevNotes failed to start.", str(exc))
        return

    if window_is_open(window):
        window.load_url(FRONTEND_URL)


_teardown_done = False


def teardown() -> None:
    """Stop what this app started. Safe to call more than once — only the
    first call actually tears anything down.

    Multiple exit paths can each try to trigger teardown (the window-closed
    event, an `atexit` hook, and a signal handler), so idempotency here is
    what keeps that from doing redundant work or racing itself.
    """
    global _teardown_done
    with _lock:
        if _teardown_done:
            return
        _teardown_done = True

    if _state["backend_process"] is not None:
        sc.stop_backend(_state["backend_process"])
    if _state["static_httpd"] is not None:
        sc.stop_static_server(_state["static_httpd"], _state["static_thread"])
    if _state["started_postgres"] and _state["pg_service_name"] is not None:
        pc.stop_service(_state["pg_service_name"])


def on_closed() -> None:
    teardown()


def on_closing() -> None:
    teardown()


def _handle_terminate_signal(signum, frame) -> None:
    teardown()


def main() -> None:
    import webview

    window = webview.create_window("DevNotes", resource_path("loading.html"), width=1280, height=860)
    window.events.closed += on_closed

    # `window.events.closed` only fires once pywebview actually tears a
    # window down (e.g. after the red close button is clicked). Quitting the
    # app as a whole — Cmd+Q, Dock "Quit" — goes through Cocoa's
    # `applicationShouldTerminate_` instead, which only fires
    # `window.events.closing` and then lets NSApplication terminate the
    # process; `events.closed` never fires on that path. Binding teardown to
    # `events.closing` as well covers this, and pywebview constructs that
    # event with should_lock=True so its handlers run synchronously in-thread
    # before the process actually exits.
    window.events.closing += on_closing
    atexit.register(teardown)
    signal.signal(signal.SIGTERM, _handle_terminate_signal)
    signal.signal(signal.SIGINT, _handle_terminate_signal)

    webview.start(startup_sequence, window)


if __name__ == "__main__":
    main()
