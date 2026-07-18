import atexit
import os
import signal

import docker_control as dc

APP_URL = "http://localhost:8080"
HEALTH_URL = "http://localhost:8080/api/health"


def resource_path(name: str) -> str:
    resource_dir = os.environ.get("RESOURCEPATH")
    if resource_dir is None:
        resource_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "resources")
    else:
        resource_dir = os.path.join(resource_dir, "resources")
    return os.path.join(resource_dir, name)


COMPOSE_PATH = resource_path("docker-compose.yml")


def window_is_open(window) -> bool:
    import webview

    return window in webview.windows


def set_status(window, text: str) -> None:
    if not window_is_open(window):
        return
    escaped = text.replace("\\", "\\\\").replace("'", "\\'")
    window.evaluate_js(f"setStatus('{escaped}')")


def show_error(window, message: str, details: str = "") -> None:
    if not window_is_open(window):
        return
    window.load_url(resource_path("error.html"))
    escaped_message = message.replace("\\", "\\\\").replace("'", "\\'")
    escaped_details = details.replace("\\", "\\\\").replace("'", "\\'").replace("\n", "\\n")
    window.evaluate_js(f"setError('{escaped_message}', '{escaped_details}')")


def startup_sequence(window) -> None:
    try:
        if not dc.is_docker_installed():
            show_error(
                window,
                "Docker Desktop is not installed.",
                "Install it from https://www.docker.com/products/docker-desktop/ and relaunch DevNotes.",
            )
            return
        if not dc.is_docker_running():
            set_status(window, "Starting Docker Desktop…")
            dc.launch_docker_desktop()
            dc.wait_for_docker()
        set_status(window, "Pulling images (first run can take a few minutes)…")
        dc.compose_up(COMPOSE_PATH)
        set_status(window, "Starting services…")
        dc.wait_for_health(HEALTH_URL)
    except dc.DockerStartTimeoutError:
        show_error(window, "Docker Desktop did not start in time.")
        return
    except dc.ComposeUpError as exc:
        show_error(window, "Failed to start DevNotes containers.", exc.stderr)
        return
    except dc.HealthCheckTimeoutError:
        logs = dc.compose_logs_tail(COMPOSE_PATH, "backend")
        show_error(window, "DevNotes did not become ready in time.", logs)
        return

    if window_is_open(window):
        window.load_url(APP_URL)


_teardown_done = False


def teardown() -> None:
    """Stop the containers this app started. Safe to call more than once —
    only the first call actually invokes `docker compose down`.

    Multiple exit paths can each try to trigger teardown (the window-closed
    event, an `atexit` hook, and a signal handler), so idempotency here is
    what keeps that from doing redundant work or racing itself.
    """
    global _teardown_done
    if _teardown_done:
        return
    _teardown_done = True
    dc.compose_down(COMPOSE_PATH)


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
    # window down (e.g. after the red close button is clicked and
    # `windowWillClose_` runs). Quitting the app as a whole — Cmd+Q, Dock
    # "Quit", or `osascript ... quit` — goes through Cocoa's
    # `applicationShouldTerminate_` instead, which (per pywebview's cocoa
    # backend) only fires `window.events.closing` for each open window and
    # then lets NSApplication terminate the process; `events.closed` never
    # fires on that path, so `on_closed` alone misses it. Binding teardown
    # to `events.closing` as well covers this: pywebview constructs that
    # event with should_lock=True, so its handlers run synchronously
    # in-thread as part of handling the quit, before the process actually
    # exits — unlike `events.closed`, whose handlers run on a background
    # thread pywebview does not wait for.
    #
    # atexit/signal handlers are kept as best-effort extra backstops for
    # termination paths that bypass Cocoa's window-close machinery
    # entirely (e.g. a plain SIGTERM), even though they were empirically
    # not sufficient on their own for the Cmd+Q path.
    # `teardown()` is idempotent, so it doesn't matter how many of these
    # actually fire for a given quit.
    window.events.closing += on_closing
    atexit.register(teardown)
    signal.signal(signal.SIGTERM, _handle_terminate_signal)
    signal.signal(signal.SIGINT, _handle_terminate_signal)

    webview.start(startup_sequence, window)


if __name__ == "__main__":
    main()
