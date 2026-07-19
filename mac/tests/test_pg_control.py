import json
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import pg_control as pc  # noqa: E402


SERVICES_JSON = json.dumps(
    [{"name": "postgresql@18", "status": "started", "user": "Aleks", "file": "x", "exit_code": None}]
)
SERVICES_JSON_STOPPED = json.dumps(
    [{"name": "postgresql@18", "status": "none", "user": None, "file": "x", "exit_code": None}]
)
SERVICES_JSON_EMPTY = json.dumps([])


def test_current_user_uses_getpass():
    with patch("pg_control.getpass.getuser", return_value="alice"):
        assert pc.current_user() == "alice"


def test_brew_path_prefers_shutil_which():
    with patch("pg_control.shutil.which", return_value="/usr/local/bin/brew"):
        assert pc._brew_path() == "/usr/local/bin/brew"


def test_brew_path_falls_back_to_known_prefix_when_which_fails():
    # Apps launched by double-click/`open` get a minimal PATH that doesn't
    # include Homebrew's bin dir, so `shutil.which("brew")` returns None even
    # though Homebrew is installed — this is the actual bug this fallback fixes.
    with patch("pg_control.shutil.which", return_value=None), \
         patch("pg_control.os.path.isfile", side_effect=lambda p: p == "/opt/homebrew/bin/brew"):
        assert pc._brew_path() == "/opt/homebrew/bin/brew"


def test_brew_path_falls_back_to_bare_name_when_nothing_found():
    with patch("pg_control.shutil.which", return_value=None), \
         patch("pg_control.os.path.isfile", return_value=False):
        assert pc._brew_path() == "brew"


def test_pg_isready_path_uses_sibling_of_resolved_brew():
    with patch("pg_control._brew_path", return_value="/opt/homebrew/bin/brew"), \
         patch("pg_control.os.path.isfile", return_value=True):
        assert pc._pg_isready_path() == "/opt/homebrew/bin/pg_isready"


def test_pg_isready_path_falls_back_to_which_when_sibling_missing():
    with patch("pg_control._brew_path", return_value="/opt/homebrew/bin/brew"), \
         patch("pg_control.os.path.isfile", return_value=False), \
         patch("pg_control.shutil.which", return_value="/usr/local/bin/pg_isready"):
        assert pc._pg_isready_path() == "/usr/local/bin/pg_isready"


def test_find_installed_service_found():
    fake_result = MagicMock(returncode=0, stdout=SERVICES_JSON)
    with patch("pg_control._brew_path", return_value="/opt/homebrew/bin/brew"), \
         patch("pg_control.subprocess.run", return_value=fake_result) as run:
        assert pc.find_installed_service() == "postgresql@18"
        run.assert_called_once_with(
            ["/opt/homebrew/bin/brew", "services", "list", "--json"],
            capture_output=True, text=True, timeout=10,
        )


def test_find_installed_service_none_when_no_postgres():
    fake_result = MagicMock(returncode=0, stdout=SERVICES_JSON_EMPTY)
    with patch("pg_control.subprocess.run", return_value=fake_result):
        assert pc.find_installed_service() is None


def test_find_installed_service_none_when_brew_fails():
    fake_result = MagicMock(returncode=1, stdout="")
    with patch("pg_control.subprocess.run", return_value=fake_result):
        assert pc.find_installed_service() is None


def test_is_service_running_true():
    fake_result = MagicMock(returncode=0, stdout=SERVICES_JSON)
    with patch("pg_control.subprocess.run", return_value=fake_result):
        assert pc.is_service_running("postgresql@18") is True


def test_is_service_running_false_when_stopped():
    fake_result = MagicMock(returncode=0, stdout=SERVICES_JSON_STOPPED)
    with patch("pg_control.subprocess.run", return_value=fake_result):
        assert pc.is_service_running("postgresql@18") is False


def test_start_service_calls_brew():
    with patch("pg_control._brew_path", return_value="/opt/homebrew/bin/brew"), \
         patch("pg_control.subprocess.run") as run:
        pc.start_service("postgresql@18")
        run.assert_called_once_with(
            ["/opt/homebrew/bin/brew", "services", "start", "postgresql@18"],
            capture_output=True, text=True, check=False,
        )


def test_stop_service_calls_brew():
    with patch("pg_control._brew_path", return_value="/opt/homebrew/bin/brew"), \
         patch("pg_control.subprocess.run") as run:
        pc.stop_service("postgresql@18")
        run.assert_called_once_with(
            ["/opt/homebrew/bin/brew", "services", "stop", "postgresql@18"],
            capture_output=True, text=True, check=False,
        )


def test_wait_for_ready_succeeds_immediately():
    fake_result = MagicMock(returncode=0)
    with patch("pg_control._pg_isready_path", return_value="/opt/homebrew/bin/pg_isready"), \
         patch("pg_control.subprocess.run", return_value=fake_result) as run, \
         patch("pg_control.time.sleep") as sleep_mock:
        pc.wait_for_ready("alice", timeout=10, poll_interval=1)
        sleep_mock.assert_not_called()
        run.assert_called_once_with(
            ["/opt/homebrew/bin/pg_isready", "-U", "alice"], capture_output=True, timeout=5
        )


def test_wait_for_ready_times_out():
    fake_result = MagicMock(returncode=1)
    with patch("pg_control._pg_isready_path", return_value="/opt/homebrew/bin/pg_isready"), \
         patch("pg_control.subprocess.run", return_value=fake_result), \
         patch("pg_control.time.sleep"), \
         patch("pg_control.time.monotonic", side_effect=[0, 1, 2, 3, 100]):
        with pytest.raises(pc.PostgresStartTimeoutError):
            pc.wait_for_ready("alice", timeout=10, poll_interval=1)


def test_ensure_database_wraps_errors():
    def mock_asyncio_run(coro):
        coro.close()
        raise RuntimeError("connection refused")

    with patch("pg_control.asyncio.run", side_effect=mock_asyncio_run):
        with pytest.raises(pc.DatabaseSetupError) as exc_info:
            pc.ensure_database("alice")
        assert "connection refused" in str(exc_info.value)


def test_ensure_database_succeeds_when_asyncio_run_succeeds():
    def mock_asyncio_run(coro):
        coro.close()
        return None

    with patch("pg_control.asyncio.run", side_effect=mock_asyncio_run) as run:
        pc.ensure_database("alice", db_name="devnotes")
        run.assert_called_once()
