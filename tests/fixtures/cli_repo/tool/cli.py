"""A tiny invented CLI: `greet NAME` prints a greeting."""
import argparse


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="tool")
    parser.add_argument("--version", action="version", version="tool 1.0")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("greet").add_argument("name")
    args = parser.parse_args(argv)
    print(f"hello {args.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
