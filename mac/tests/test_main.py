import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "app"))
import main  # noqa: E402
import docker_control as dc  # noqa: E402


def make_window():
    return MagicMock()


def test_startup_sequence_docker_not_installed():
    window = make_window()
    with patch("main.window_is_open", return_value=True), \
         patch.object(dc, "is_docker_installed", return_value=False), \
         patch.object(dc, "is_docker_running") as is_running, \
         patch.object(dc, "compose_up") as compose_up, \
         patch("main.show_error") as show_error:
        main.startup_sequence(window)
    show_error.assert_called_once()
    assert "not installed" in show_error.call_args[0][1]
    is_running.assert_not_called()
    compose_up.assert_not_called()


def test_startup_sequence_launches_docker_when_not_running():
    window = make_window()
    with patch("main.window_is_open", return_value=True), \
         patch.object(dc, "is_docker_installed", return_value=True), \
         patch.object(dc, "is_docker_running", return_value=False), \
         patch.object(dc, "launch_docker_desktop") as launch, \
         patch.object(dc, "wait_for_docker") as wait_docker, \
         patch.object(dc, "compose_up") as compose_up, \
         patch.object(dc, "wait_for_health") as wait_health:
        main.startup_sequence(window)
    launch.assert_called_once()
    wait_docker.assert_called_once()
    compose_up.assert_called_once_with(main.COMPOSE_PATH)
    wait_health.assert_called_once_with(main.HEALTH_URL)
    window.load_url.assert_called_once_with(main.APP_URL)


def test_startup_sequence_skips_launch_when_docker_already_running():
    window = make_window()
    with patch("main.window_is_open", return_value=True), \
         patch.object(dc, "is_docker_installed", return_value=True), \
         patch.object(dc, "is_docker_running", return_value=True), \
         patch.object(dc, "launch_docker_desktop") as launch, \
         patch.object(dc, "wait_for_docker") as wait_docker, \
         patch.object(dc, "compose_up"), \
         patch.object(dc, "wait_for_health"):
        main.startup_sequence(window)
    launch.assert_not_called()
    wait_docker.assert_not_called()


def test_startup_sequence_docker_start_timeout():
    window = make_window()
    with patch("main.window_is_open", return_value=True), \
         patch.object(dc, "is_docker_installed", return_value=True), \
         patch.object(dc, "is_docker_running", return_value=False), \
         patch.object(dc, "launch_docker_desktop"), \
         patch.object(dc, "wait_for_docker", side_effect=dc.DockerStartTimeoutError("timeout")), \
         patch.object(dc, "compose_up") as compose_up, \
         patch("main.show_error") as show_error:
        main.startup_sequence(window)
    compose_up.assert_not_called()
    show_error.assert_called_once()
    assert "did not start in time" in show_error.call_args[0][1]


def test_startup_sequence_compose_up_failure_includes_stderr():
    window = make_window()
    with patch("main.window_is_open", return_value=True), \
         patch.object(dc, "is_docker_installed", return_value=True), \
         patch.object(dc, "is_docker_running", return_value=True), \
         patch.object(dc, "compose_up", side_effect=dc.ComposeUpError("failed", "port in use")), \
         patch("main.show_error") as show_error:
        main.startup_sequence(window)
    show_error.assert_called_once()
    assert show_error.call_args[0][2] == "port in use"


def test_startup_sequence_health_timeout_includes_logs():
    window = make_window()
    with patch("main.window_is_open", return_value=True), \
         patch.object(dc, "is_docker_installed", return_value=True), \
         patch.object(dc, "is_docker_running", return_value=True), \
         patch.object(dc, "compose_up"), \
         patch.object(dc, "wait_for_health", side_effect=dc.HealthCheckTimeoutError("timeout")), \
         patch.object(dc, "compose_logs_tail", return_value="backend crashed\n") as logs, \
         patch("main.show_error") as show_error:
        main.startup_sequence(window)
    logs.assert_called_once_with(main.COMPOSE_PATH, "backend")
    show_error.assert_called_once()
    assert show_error.call_args[0][2] == "backend crashed\n"


def test_startup_sequence_unexpected_exception_shows_error_instead_of_hanging():
    # Any unforeseen failure (e.g. a bare RuntimeError from somewhere in the
    # docker_control calls) must surface as a visible error page rather than
    # propagating out of startup_sequence and leaving the window stuck on
    # the loading page forever.
    window = make_window()
    with patch("main.window_is_open", return_value=True), \
         patch.object(dc, "is_docker_installed", return_value=True), \
         patch.object(dc, "is_docker_running", return_value=True), \
         patch.object(dc, "compose_up", side_effect=RuntimeError("boom")), \
         patch("main.show_error") as show_error:
        main.startup_sequence(window)
    show_error.assert_called_once()
    assert show_error.call_args[0][1] == "DevNotes failed to start."
    assert show_error.call_args[0][2] == "boom"


def test_on_closed_runs_compose_down():
    main._teardown_done = False
    with patch.object(dc, "compose_down") as compose_down:
        main.on_closed()
    compose_down.assert_called_once_with(main.COMPOSE_PATH)


def test_teardown_is_idempotent():
    main._teardown_done = False
    with patch.object(dc, "compose_down") as compose_down:
        main.teardown()
        main.teardown()
    compose_down.assert_called_once_with(main.COMPOSE_PATH)


def test_on_closed_after_teardown_does_not_run_compose_down_again():
    main._teardown_done = False
    with patch.object(dc, "compose_down") as compose_down:
        main.teardown()
        main.on_closed()
    compose_down.assert_called_once_with(main.COMPOSE_PATH)


def test_signal_handler_runs_teardown_once_alongside_other_hooks():
    main._teardown_done = False
    with patch.object(dc, "compose_down") as compose_down:
        main._handle_terminate_signal(None, None)
        main.on_closed()
        main.teardown()
    compose_down.assert_called_once_with(main.COMPOSE_PATH)


def test_on_closing_runs_compose_down():
    # This is the hook that actually fires for Cmd+Q / Dock "Quit" /
    # `osascript ... quit`, since pywebview's cocoa backend does not run
    # `events.closed` on that path (only `events.closing`).
    main._teardown_done = False
    with patch.object(dc, "compose_down") as compose_down:
        main.on_closing()
    compose_down.assert_called_once_with(main.COMPOSE_PATH)


def test_on_closing_and_on_closed_together_only_run_compose_down_once():
    # Regression guard: on the red-button path both `closing` and `closed`
    # fire for the same window; on the quit path only `closing` fires.
    # Either way teardown must only actually run once.
    main._teardown_done = False
    with patch.object(dc, "compose_down") as compose_down:
        main.on_closing()
        main.on_closed()
    compose_down.assert_called_once_with(main.COMPOSE_PATH)
