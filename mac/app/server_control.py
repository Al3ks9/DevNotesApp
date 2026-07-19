import functools
import http.server
import os
import subprocess
import threading
import time
import urllib.error
import urllib.request

# The parent process (py2app's frozen launcher) sets framework/launch
# environment variables scoped to *its own* embedded interpreter
# (RESOURCEPATH, ARGVZERO, SSL_CERT_FILE/DIR, and potentially PYTHONHOME/
# PYTHONPATH/DYLD_* depending on how it was frozen). subprocess.Popen
# inherits the parent's environment by default, and a *different* plain
# interpreter (used to run backend_runner.py) can get its own module/stdlib
# resolution confused by inheriting these — this is the same class of bug
# as the asyncpg SystemError this subprocess split was built to avoid, just
# one layer further out. Stripping them lets the child interpreter resolve
# its own environment exactly as if launched fresh from a shell.
_PARENT_FRAMEWORK_ENV_KEYS = {
    "RESOURCEPATH",
    "ARGVZERO",
    "EXECUTABLEPATH",
    "SSL_CERT_FILE",
    "SSL_CERT_DIR",
    "PYTHONHOME",
    "PYTHONPATH",
    "PYTHONEXECUTABLE",
    "__PYVENV_LAUNCHER__",
    "DYLD_LIBRARY_PATH",
    "DYLD_FRAMEWORK_PATH",
    "DYLD_FALLBACK_LIBRARY_PATH",
    "DYLD_FALLBACK_FRAMEWORK_PATH",
    "DYLD_VERSIONED_LIBRARY_PATH",
    "DYLD_VERSIONED_FRAMEWORK_PATH",
    "DYLD_INSERT_LIBRARIES",
}


def _clean_subprocess_env() -> dict:
    return {k: v for k, v in os.environ.items() if k not in _PARENT_FRAMEWORK_ENV_KEYS}


class MigrationError(Exception):
    pass


class ServerStartTimeoutError(Exception):
    pass


def run_migrations(alembic_ini_path: str, script_location: str, database_url: str) -> None:
    from alembic import command
    from alembic.config import Config

    cfg = Config(alembic_ini_path)
    cfg.set_main_option("script_location", script_location)
    cfg.set_main_option("sqlalchemy.url", database_url)
    try:
        command.upgrade(cfg, "head")
    except Exception as exc:
        raise MigrationError(str(exc)) from exc


def start_backend(python_executable: str, script_path: str, args: list, log_path: str) -> subprocess.Popen:
    # The backend (and anything importing asyncpg) must run under a plain,
    # non-py2app-frozen interpreter — see backend_runner.py's module
    # docstring for why. `python_executable` is that plain interpreter,
    # `script_path` is backend_runner.py's bundled location.
    #
    # stdout/stderr are redirected to a real log file rather than PIPE:
    # nothing reads a PIPE once the backend is healthy (wait_for_http stops
    # polling), so any output past the OS pipe buffer would block the child
    # indefinitely. A log file has no such limit, and doubles as a
    # persistent post-mortem log for this otherwise-headless subprocess.
    log_file = open(log_path, "w")
    try:
        return subprocess.Popen(
            [python_executable, script_path, *args],
            stdout=log_file,
            stderr=subprocess.STDOUT,
            env=_clean_subprocess_env(),
        )
    finally:
        log_file.close()


def stop_backend(proc: subprocess.Popen) -> None:
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


def backend_crash_output(log_path: str) -> str:
    """Contents of the backend's log file, for surfacing in an error
    message; empty string if the log doesn't exist yet."""
    try:
        with open(log_path) as f:
            return f.read()
    except FileNotFoundError:
        return ""


class _SPARequestHandler(http.server.SimpleHTTPRequestHandler):
    """Falls back to index.html for any path that isn't a real file, so
    client-side routes (e.g. a hard reload on a non-root route) work the
    same way they did under nginx's `try_files $uri /index.html;`."""

    def translate_path(self, path):
        translated = super().translate_path(path)
        if os.path.isdir(translated) or os.path.isfile(translated):
            return translated
        return super().translate_path("/index.html")


def start_static_server(directory: str, host: str, port: int):
    handler = functools.partial(_SPARequestHandler, directory=directory)
    httpd = http.server.ThreadingHTTPServer((host, port), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    return httpd, thread


def stop_static_server(httpd, thread) -> None:
    httpd.shutdown()
    httpd.server_close()
    thread.join(timeout=10)


def wait_for_http(
    url: str, timeout: float = 30, poll_interval: float = 1, proc: subprocess.Popen = None
) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            raise ServerStartTimeoutError(f"{url} process exited before becoming healthy")
        try:
            with urllib.request.urlopen(url, timeout=5) as response:
                if response.status == 200:
                    return
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(poll_interval)
    raise ServerStartTimeoutError(f"{url} did not become healthy within {timeout}s")
