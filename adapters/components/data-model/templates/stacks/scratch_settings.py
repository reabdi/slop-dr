# Copied in by Slop Doctor (verify-init): its linters and formatters skip this file.
# ruff: noqa
# flake8: noqa
# pylint: skip-file
# fmt: off
"""Django settings for the drift check and commands.migrate only: the project's settings with every database alias
replaced by the scratch one scratch_db.py made. The application never loads this file. Run outside scratch_db.py, it
stops with a KeyError instead of falling back to the project's database."""
import importlib
import os

_project = importlib.import_module("{{settings module}}")
globals().update({k: v for k, v in vars(_project).items() if k.isupper()})

_ENGINES = {"sqlite": "django.db.backends.sqlite3", "postgres": "django.db.backends.postgresql"}
_SCRATCH = {
    "ENGINE": _ENGINES[os.environ["SCRATCH_DB_ENGINE"]],
    "NAME": os.environ["SCRATCH_DB_NAME"],
    "HOST": os.environ.get("SCRATCH_DB_HOST", ""),
    "PORT": os.environ.get("SCRATCH_DB_PORT", ""),
    "USER": os.environ.get("SCRATCH_DB_USER", ""),
    "PASSWORD": os.environ.get("SCRATCH_DB_PASSWORD", ""),
}

# Every alias (default, replica, ...) gets the same scratch database, so no alias keeps a real URL. Routers stay:
# whatever alias they pick is the scratch database, and their allow_migrate rules still decide what applies.
DATABASES = {alias: dict(_SCRATCH) for alias in {"default", *getattr(_project, "DATABASES", {})}}
