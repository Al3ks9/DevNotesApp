import asyncio
import getpass
import json
import os
import shutil
import subprocess
import time
import traceback

# Apps launched via LaunchServices (a Finder double-click, or `open`) get a
# minimal PATH (typically just /usr/bin:/bin:/usr/sbin:/sbin) that does not
# include Homebrew's bin directory, unlike an interactive shell where
# `brew shellenv` has usually extended PATH via a profile script. `shutil.which`
# would silently fail to find `brew` in that launch context, so it's resolved
# once against the two standard Homebrew prefixes as a fallback.
_BREW_FALLBACK_PATHS = ["/opt/homebrew/bin/brew", "/usr/local/bin/brew"]


def _brew_path() -> str:
    found = shutil.which("brew")
    if found:
        return found
    for candidate in _BREW_FALLBACK_PATHS:
        if os.path.isfile(candidate):
            return candidate
    return "brew"


def _pg_isready_path() -> str:
    # Homebrew symlinks every installed formula's binaries into the same
    # bin/ directory as `brew` itself, so pg_isready lives alongside it
    # regardless of which postgresql@NN version is installed.
    brew = _brew_path()
    if os.path.isabs(brew):
        candidate = os.path.join(os.path.dirname(brew), "pg_isready")
        if os.path.isfile(candidate):
            return candidate
    found = shutil.which("pg_isready")
    if found:
        return found
    return "pg_isready"


class PostgresStartTimeoutError(Exception):
    pass


class DatabaseSetupError(Exception):
    pass


def current_user() -> str:
    return getpass.getuser()


def _list_services() -> list[dict]:
    result = subprocess.run(
        [_brew_path(), "services", "list", "--json"], capture_output=True, text=True, timeout=10
    )
    if result.returncode != 0:
        return []
    return json.loads(result.stdout)


def find_installed_service() -> str | None:
    for service in _list_services():
        name = service.get("name", "")
        if name.startswith("postgresql"):
            return name
    return None


def is_service_running(name: str) -> bool:
    for service in _list_services():
        if service.get("name") == name:
            return service.get("status") == "started"
    return False


def start_service(name: str) -> None:
    subprocess.run([_brew_path(), "services", "start", name], capture_output=True, text=True, check=False)


def stop_service(name: str) -> None:
    subprocess.run([_brew_path(), "services", "stop", name], capture_output=True, text=True, check=False)


def wait_for_ready(user: str, timeout: float = 30, poll_interval: float = 1) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = subprocess.run([_pg_isready_path(), "-U", user], capture_output=True, timeout=5)
        if result.returncode == 0:
            return
        time.sleep(poll_interval)
    raise PostgresStartTimeoutError(f"Postgres did not become ready within {timeout}s")


async def _ensure_database_async(user: str, db_name: str) -> None:
    import asyncpg

    conn = await asyncpg.connect(user=user, database="postgres", host="localhost")
    try:
        exists = await conn.fetchval("SELECT 1 FROM pg_database WHERE datname = $1", db_name)
        if not exists:
            await conn.execute(f'CREATE DATABASE "{db_name}"')
    finally:
        await conn.close()


def ensure_database(user: str, db_name: str = "devnotes") -> None:
    try:
        asyncio.run(_ensure_database_async(user, db_name))
    except Exception as exc:
        raise DatabaseSetupError(f"{type(exc).__name__}: {exc}\n\n{traceback.format_exc()}") from exc
