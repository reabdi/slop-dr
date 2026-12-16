"""Where adapters/ and templates/ live: bundled in an installed wheel, else next to the package in a checkout."""
import sys
from pathlib import Path

PACKAGE = Path(__file__).resolve().parent


def data_dir(name: str) -> Path:
    # The bundled copy wins: in site-packages, PACKAGE.parent / name could be another project's folder.
    bundled = PACKAGE / "_data" / name
    return bundled if bundled.is_dir() else PACKAGE.parent / name


def console() -> int:
    """The `slopdr` console script installed by pyproject.toml."""
    from slopdr.__main__ import main
    return main(sys.argv[1:])
