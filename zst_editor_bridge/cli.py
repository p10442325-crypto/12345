"""Command-line front end for the ZST Editor Bridge."""
from __future__ import annotations

import argparse
from pathlib import Path
import shlex
import sys

from .editor_bridge import EditSession
from .zstd_io import inspect_archive


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="zst-editor-bridge")
    sub = parser.add_subparsers(dest="command", required=True)

    inspect_cmd = sub.add_parser("inspect", help="validate and inspect a ZST archive")
    inspect_cmd.add_argument("archive", type=Path)

    edit_cmd = sub.add_parser("edit", help="open an archive in an external editor")
    edit_cmd.add_argument("archive", type=Path)
    edit_cmd.add_argument("--editor", required=True, help="editor executable path")
    edit_cmd.add_argument("--args", default="{file}",
                          help='editor arguments; use "{file}" as the payload path')
    edit_cmd.add_argument("--type", choices=("auto", "dds", "binary"), default="auto")
    edit_cmd.add_argument("--keep-session", action="store_true",
                          help="keep temporary files after the operation")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        if args.command == "inspect":
            result = inspect_archive(args.archive)
            print(f"Valid single-frame ZST: {args.archive}")
            print(f"Payload size: {result['size']} bytes")
            print(f"Payload SHA-256: {result['sha256']}")
            return 0

        session = EditSession(
            args.archive,
            validate_as=(\n                "dds" if args.type == "dds" or\n                (args.type == "auto" and args.archive.with_suffix("").suffix.lower() == ".dds")\n                else None\n            ),
        )
        print(f"Temporary edit file: {session.payload}")
        try:
            command_args = shlex.split(args.args, posix=False)
            command_args = [value.strip('"') for value in command_args]
            process = session.launch(args.editor, command_args)
            print("Editor started. Save your changes, then return here.")
            process.wait()
            if not session.payload.exists():
                raise FileNotFoundError("Editor removed the temporary payload")
            answer = input("Commit edited data back to the .zst archive? [y/N] ").strip().lower()
            if answer not in ("y", "yes"):
                session.cancel(keep_session=args.keep_session)
                print("Cancelled; original archive was not changed.")
                return 0
            result = session.commit()
            print(f"Committed: {result['archive']}")
            if result["backup"]:
                print(f"Backup: {result['backup']}")
            if not args.keep_session:
                session.cleanup()
            return 0
        except Exception:
            session.cancel(keep_session=args.keep_session)
            raise
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
