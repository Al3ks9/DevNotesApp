"""Runs the Postgres database setup, migrations, and the FastAPI backend.

This script is invoked as a subprocess using a plain (non-py2app-frozen)
Python interpreter — never imported in-process by main.py. Compiled
extensions like asyncpg raise `SystemError: ... raised unreported exception`
when imported inside py2app's frozen interpreter/bootstrap, even though the
exact same compiled files import fine under a normal interpreter. Running
this as a separate, plain-interpreter process sidesteps that entirely.

Usage: backend_runner.py <vendor_dir> <app_dir> <user> <db_name>
           <database_url> <cors_origins_json> <alembic_ini> <alembic_script_location>
           <host> <port>
"""
import os
import sys


def main() -> None:
    (
        vendor_dir,
        app_dir,
        user,
        db_name,
        database_url,
        cors_origins_json,
        alembic_ini,
        alembic_script_location,
        host,
        port,
    ) = sys.argv[1:11]

    sys.path.insert(0, vendor_dir)
    sys.path.insert(0, app_dir)

    import pg_control as pc
    import server_control as sc

    pc.ensure_database(user, db_name)

    os.environ["DATABASE_URL"] = database_url
    os.environ["CORS_ORIGINS"] = cors_origins_json

    sc.run_migrations(alembic_ini, alembic_script_location, database_url)

    from app.main import app as fastapi_app
    import uvicorn

    uvicorn.run(fastapi_app, host=host, port=int(port), log_level="warning")


if __name__ == "__main__":
    main()
