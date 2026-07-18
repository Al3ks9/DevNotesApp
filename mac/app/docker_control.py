import os
import subprocess
import time
import urllib.error
import urllib.request

DOCKER_APP_PATH = "/Applications/Docker.app"


class DockerStartTimeoutError(Exception):
    pass


class ComposeUpError(Exception):
    def __init__(self, message: str, stderr: str):
        super().__init__(message)
        self.stderr = stderr


class HealthCheckTimeoutError(Exception):
    pass


def is_docker_installed() -> bool:
    return os.path.isdir(DOCKER_APP_PATH)


def is_docker_running() -> bool:
    try:
        result = subprocess.run(["docker", "info"], capture_output=True, timeout=10)
    except subprocess.TimeoutExpired:
        return False
    return result.returncode == 0


def launch_docker_desktop() -> None:
    subprocess.run(["open", "-a", "Docker"], check=False)


def wait_for_docker(timeout: float = 90, poll_interval: float = 2) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if is_docker_running():
            return
        time.sleep(poll_interval)
    raise DockerStartTimeoutError(f"Docker did not start within {timeout}s")


def compose_up(compose_path: str) -> None:
    result = subprocess.run(
        ["docker", "compose", "-f", compose_path, "up", "-d"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise ComposeUpError("docker compose up failed", result.stderr)


def compose_down(compose_path: str) -> None:
    subprocess.run(
        ["docker", "compose", "-f", compose_path, "down"],
        capture_output=True,
        text=True,
    )


def wait_for_health(url: str, timeout: float = 90, poll_interval: float = 2) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=5) as response:
                if response.status == 200:
                    return
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(poll_interval)
    raise HealthCheckTimeoutError(f"{url} did not become healthy within {timeout}s")


def compose_logs_tail(compose_path: str, service: str, lines: int = 40) -> str:
    result = subprocess.run(
        ["docker", "compose", "-f", compose_path, "logs", "--tail", str(lines), service],
        capture_output=True,
        text=True,
    )
    return result.stdout
