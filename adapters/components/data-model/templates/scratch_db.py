#!/usr/bin/env python3
# Copied in by Slop Doctor (verify-init): its linters and formatters skip this file.
# ruff: noqa
# flake8: noqa
# pylint: skip-file
# fmt: off
"""Run one command against a scratch database made for it, then remove the database. Standard library only.

    python3 scratch_db.py [--canary] [--engine sqlite|postgres] [--url-var NAME]... [--prisma-schema PATH] -- <command> [args...]

The command gets an empty database and nothing else. Each --url-var NAME (DATABASE_URL when neither option is
given) holds its URL. --prisma-schema PATH reads that schema's datasource block and sets the variable behind every
`url`, `directUrl` and `shadowDatabaseUrl = env("NAME")` as well; a literal URL there, an unreadable file or no
datasource block is refused with 2 before anything runs. SCRATCH_DB_ENGINE, SCRATCH_DB_NAME, SCRATCH_DB_HOST,
SCRATCH_DB_PORT, SCRATCH_DB_USER and SCRATCH_DB_PASSWORD hold its parts, for settings that do not read a URL. The
exit code is the command's; 2 means the scratch database could not be made or the schema could not be covered.

  sqlite    (default) a file in a new temporary folder, deleted afterwards.
  postgres  a new database named slopdr_scratch_<random> on the server SLOPDR_SCRATCH_PG names, such as
            postgresql://postgres:postgres@localhost:5432/postgres, dropped afterwards. The server must be on this
            machine (localhost, 127.0.0.1 or ::1): a throwaway container or the CI job's service. Needs psql.

--canary proves the command reads those variables before it is trusted: it runs the command once, for at most 60s,
with every variable and SCRATCH_DB_* part pointing at a database that cannot exist (sqlite: a file under a missing
folder in a read-only temporary one; postgres: postgresql://slopdr-canary.invalid:5432/x) and creates nothing else.
Exit 0 means the command failed there and its output shows that database, so it reads them; 3 means it exited 0,
so it reads its database from somewhere else (a settings file, a default path) and must not be run through this
wrapper; 4 means it failed but its output does not show that database (a broken import, a missing setting), so
nothing is proven; 2 means it hung past the timeout or the options were refused; 127 means the command could not be
started. The --engine, --url-var and --prisma-schema options apply as they do to a real run.

It never connects to the database the application uses. Existing databases are never touched: the scratch one is
created with a fresh name and only that one is dropped.
"""
import argparse
import os
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import urllib.parse

LOOPBACK = {"localhost", "127.0.0.1", "::1"}
CANARY_PG = "postgresql://slopdr-canary.invalid:5432/x"
CANARY_TIMEOUT = 60
DATASOURCE = re.compile(r"^\s*datasource\s+\w+\s*\{(.*?)^\s*\}", re.MULTILINE | re.DOTALL)
URL_FIELD = re.compile(r"^\s*(url|directUrl|shadowDatabaseUrl)\s*=\s*(.*)$", re.MULTILINE)
ENV_CALL = re.compile(r'env\(\s*"([^"]+)"\s*\)')


def prisma_url_vars(path: str) -> list[str]:
    """The variable behind every datasource URL in a Prisma schema; ValueError when one is not env("NAME")."""
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
    except OSError as e:
        raise ValueError(f"could not read the Prisma schema {path}: {e}") from e
    block = DATASOURCE.search(text)
    if not block:
        raise ValueError(f"{path} has no datasource block, so its database URLs are unknown; nothing was run")
    names = []
    for field, value in URL_FIELD.findall(block.group(1)):
        m = ENV_CALL.match(value)
        if not m:
            raise ValueError(f'{path}: datasource {field} is not env("NAME"), so the scratch database cannot '
                             "replace it; nothing was run")
        names.append(m.group(1))
    return names


def _psql(server: str, sql: str) -> None:
    subprocess.run(["psql", server, "-v", "ON_ERROR_STOP=1", "-q", "-c", sql], check=True,
                   stdout=subprocess.DEVNULL)


def _run(command: list[str], env: dict) -> int:
    try:
        return subprocess.run(command, env=env, check=False).returncode
    except OSError as e:  # not found or not executable: the runner reads 127 as an error, never a fail or a pass
        print(f"scratch_db: could not run {command[0]}: {e}", file=sys.stderr)
        return 127


def canary(command: list[str], url_vars: list[str], engine: str) -> int:
    """Run the command once with every URL it would get pointing at a database that cannot exist. 0 when it fails
    and its output shows that database (it reads the variables); 3 when it exits 0 (it reads its database from
    somewhere else); 4 when it fails without showing that database (proves nothing); 2 when it hangs past the
    timeout; 127 when it cannot be started."""
    folder = tempfile.mkdtemp(prefix="slopdr-canary-")
    env, path = dict(os.environ), ""
    if engine == "sqlite":
        path = os.path.join(folder, "missing", "canary.db")  # the folder is read-only, so this never appears
        env.update({**dict.fromkeys(url_vars, f"sqlite:///{path}"), "SCRATCH_DB_ENGINE": "sqlite",
                    "SCRATCH_DB_NAME": path})
    else:
        env.update({**dict.fromkeys(url_vars, CANARY_PG), "SCRATCH_DB_ENGINE": "postgres", "SCRATCH_DB_NAME": "x",
                    "SCRATCH_DB_HOST": "slopdr-canary.invalid", "SCRATCH_DB_PORT": "5432", "SCRATCH_DB_USER": "",
                    "SCRATCH_DB_PASSWORD": ""})
    names = ", ".join(url_vars) + " and the SCRATCH_DB_* parts"  # the command may read either
    os.chmod(folder, 0o500)
    try:
        done = subprocess.run(command, env=env, timeout=CANARY_TIMEOUT, check=False, capture_output=True,
                              text=True, errors="replace")
        code, said = done.returncode, done.stdout + done.stderr
        sys.stderr.write(said)
    except OSError as e:
        print(f"scratch_db: could not run {command[0]}: {e}", file=sys.stderr)
        return 127
    except subprocess.TimeoutExpired:  # a hang proves nothing either way
        print(f"scratch_db: canary: the command ran past {CANARY_TIMEOUT}s with {names} pointing at a database that "
              "cannot exist, so it is not known whether it reads them; do not trust it", file=sys.stderr)
        return 2
    finally:
        os.chmod(folder, 0o700)
        shutil.rmtree(folder, ignore_errors=True)
    if code == 0:
        print(f"scratch_db: canary: the command exited 0 with {names} pointing at a database that cannot exist, so "
              "it does not read the variable(s) it was given and would reach another database; do not run or "
              "register it through this wrapper", file=sys.stderr)
        return 3
    # ponytail: a plain non-zero exit proves nothing (a broken import fails too); the output must show the database
    marks = ("slopdr-canary.invalid", path) if engine != "sqlite" else (path, "unable to open database")
    if not any(m.lower() in said.lower() for m in marks):
        print(f"scratch_db: canary: the command failed (exit {code}) but its output does not show it tried the "
              f"database {names} named, so it is not known whether it reads them; fix the other failure first, "
              "and do not register it until the canary exits 0", file=sys.stderr)
        return 4
    print(f"scratch_db: canary: the command failed (exit {code}) with {names} pointing at a database that cannot "
          "exist, so it reads the variable(s) it was given", file=sys.stderr)
    return 0


def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--engine", choices=("sqlite", "postgres"), default="sqlite")
    p.add_argument("--url-var", action="append", help="repeatable; DATABASE_URL when neither this nor "
                                                      "--prisma-schema is given")
    p.add_argument("--prisma-schema", help="set the variable behind every datasource URL in this schema")
    p.add_argument("--canary", action="store_true", help="prove the command reads the variables: run it once "
                                                             "against a database that cannot exist; exit 3 if it "
                                                             "still succeeds")
    p.add_argument("command", nargs=argparse.REMAINDER)
    a = p.parse_args(argv)
    command = a.command[1:] if a.command[:1] == ["--"] else a.command
    if not command:
        p.error("give the command after --")
    url_vars = list(a.url_var or ([] if a.prisma_schema else ["DATABASE_URL"]))
    if a.prisma_schema:
        try:
            url_vars += prisma_url_vars(a.prisma_schema)
        except ValueError as e:
            print(f"scratch_db: {e}", file=sys.stderr)
            return 2
    if not url_vars:  # a datasource with no URL (Prisma 7 reads it from prisma.config.ts) and no --url-var
        print(f"scratch_db: {a.prisma_schema} names no datasource URL; pass the variable the URL comes from with "
              "--url-var", file=sys.stderr)
        return 2
    if a.canary:
        return canary(command, url_vars, a.engine)
    env = dict(os.environ)
    if a.engine == "sqlite":
        folder = tempfile.mkdtemp(prefix="slopdr-scratch-")
        path = os.path.join(folder, "scratch.db")
        env.update({**dict.fromkeys(url_vars, f"sqlite:///{path}"), "SCRATCH_DB_ENGINE": "sqlite",
                    "SCRATCH_DB_NAME": path})
        try:
            return _run(command, env)
        finally:
            shutil.rmtree(folder, ignore_errors=True)
    server = os.environ.get("SLOPDR_SCRATCH_PG", "")
    u = urllib.parse.urlsplit(server)
    if u.scheme not in ("postgres", "postgresql") or u.hostname not in LOOPBACK:
        print("scratch_db: SLOPDR_SCRATCH_PG must be a postgresql:// URL to a server on this machine "
              "(localhost, 127.0.0.1 or ::1)", file=sys.stderr)
        return 2
    name = f"slopdr_scratch_{secrets.token_hex(4)}"
    try:
        _psql(server, f'CREATE DATABASE "{name}"')
    except (OSError, subprocess.CalledProcessError) as e:
        print(f"scratch_db: could not create the scratch database: {e}", file=sys.stderr)
        return 2
    env.update({**dict.fromkeys(url_vars, urllib.parse.urlunsplit(u._replace(path="/" + name))),
                "SCRATCH_DB_ENGINE": "postgres", "SCRATCH_DB_NAME": name, "SCRATCH_DB_HOST": u.hostname,
                "SCRATCH_DB_PORT": str(u.port or 5432), "SCRATCH_DB_USER": urllib.parse.unquote(u.username or ""),
                "SCRATCH_DB_PASSWORD": urllib.parse.unquote(u.password or "")})
    try:
        return _run(command, env)
    finally:
        try:
            _psql(server, f'DROP DATABASE IF EXISTS "{name}"')
        except (OSError, subprocess.CalledProcessError):
            print(f"scratch_db: could not drop {name}; drop it by hand", file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
