import subprocess
import sys
import urllib.error
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import docker_control  # noqa: E402


def test_is_docker_installed_true(tmp_path, monkeypatch):
    fake_docker_app = tmp_path / "Docker.app"
    fake_docker_app.mkdir()
    monkeypatch.setattr(docker_control, "DOCKER_APP_PATH", str(fake_docker_app))
    assert docker_control.is_docker_installed() is True


def test_is_docker_installed_false(tmp_path, monkeypatch):
    monkeypatch.setattr(docker_control, "DOCKER_APP_PATH", str(tmp_path / "NoDocker.app"))
    assert docker_control.is_docker_installed() is False


def test_is_docker_running_true():
    fake_result = MagicMock(returncode=0)
    with patch("docker_control.subprocess.run", return_value=fake_result) as run:
        assert docker_control.is_docker_running() is True
        run.assert_called_once_with(["docker", "info"], capture_output=True, timeout=10)


def test_is_docker_running_false():
    fake_result = MagicMock(returncode=1)
    with patch("docker_control.subprocess.run", return_value=fake_result):
        assert docker_control.is_docker_running() is False


def test_is_docker_running_false_when_docker_info_hangs():
    # A cold-starting Docker Desktop can leave `docker info` hanging past
    # the timeout; that should read as "not running yet", not raise, so
    # wait_for_docker's polling loop can keep retrying instead of crashing
    # startup_sequence.
    with patch("docker_control.subprocess.run", side_effect=subprocess.TimeoutExpired(cmd="docker info", timeout=10)):
        assert docker_control.is_docker_running() is False


def test_launch_docker_desktop_calls_open():
    with patch("docker_control.subprocess.run") as run:
        docker_control.launch_docker_desktop()
        run.assert_called_once_with(["open", "-a", "Docker"], check=False)


def test_wait_for_docker_succeeds_immediately():
    with patch("docker_control.is_docker_running", return_value=True), \
         patch("docker_control.time.sleep") as sleep_mock:
        docker_control.wait_for_docker(timeout=10, poll_interval=1)
        sleep_mock.assert_not_called()


def test_wait_for_docker_times_out():
    with patch("docker_control.is_docker_running", return_value=False), \
         patch("docker_control.time.sleep"), \
         patch("docker_control.time.monotonic", side_effect=[0, 1, 2, 3, 100]):
        with pytest.raises(docker_control.DockerStartTimeoutError):
            docker_control.wait_for_docker(timeout=10, poll_interval=1)


def test_compose_up_success():
    fake_result = MagicMock(returncode=0, stderr="")
    with patch("docker_control.subprocess.run", return_value=fake_result) as run:
        docker_control.compose_up("/path/docker-compose.yml")
        run.assert_called_once_with(
            ["docker", "compose", "-f", "/path/docker-compose.yml", "up", "-d"],
            capture_output=True,
            text=True,
        )


def test_compose_up_failure_raises_with_stderr():
    fake_result = MagicMock(returncode=1, stderr="port is already allocated")
    with patch("docker_control.subprocess.run", return_value=fake_result):
        with pytest.raises(docker_control.ComposeUpError) as exc_info:
            docker_control.compose_up("/path/docker-compose.yml")
        assert exc_info.value.stderr == "port is already allocated"


def test_compose_down_never_passes_volume_flag():
    fake_result = MagicMock(returncode=0, stderr="")
    with patch("docker_control.subprocess.run", return_value=fake_result) as run:
        docker_control.compose_down("/path/docker-compose.yml")
        args = run.call_args[0][0]
        assert "-v" not in args
        assert args == ["docker", "compose", "-f", "/path/docker-compose.yml", "down"]


def test_wait_for_health_succeeds():
    fake_response = MagicMock()
    fake_response.status = 200
    fake_response.__enter__.return_value = fake_response
    with patch("docker_control.urllib.request.urlopen", return_value=fake_response):
        docker_control.wait_for_health("http://localhost:8080/api/health", timeout=10, poll_interval=1)


def test_wait_for_health_times_out():
    with patch("docker_control.urllib.request.urlopen", side_effect=urllib.error.URLError("refused")), \
         patch("docker_control.time.sleep"), \
         patch("docker_control.time.monotonic", side_effect=[0, 1, 2, 3, 100]):
        with pytest.raises(docker_control.HealthCheckTimeoutError):
            docker_control.wait_for_health("http://localhost:8080/api/health", timeout=10, poll_interval=1)


def test_compose_logs_tail_returns_stdout():
    fake_result = MagicMock(returncode=0, stdout="line1\nline2\n")
    with patch("docker_control.subprocess.run", return_value=fake_result) as run:
        output = docker_control.compose_logs_tail("/path/docker-compose.yml", "backend", lines=40)
        assert output == "line1\nline2\n"
        run.assert_called_once_with(
            ["docker", "compose", "-f", "/path/docker-compose.yml", "logs", "--tail", "40", "backend"],
            capture_output=True,
            text=True,
        )
