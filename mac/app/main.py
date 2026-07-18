import os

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


def on_closed() -> None:
    dc.compose_down(COMPOSE_PATH)


def main() -> None:
    import webview

    window = webview.create_window("DevNotes", resource_path("loading.html"), width=1280, height=860)
    window.events.closed += on_closed
    webview.start(startup_sequence, window)


if __name__ == "__main__":
    main()
