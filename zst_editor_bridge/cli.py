"""Command-line front end for the ZST Editor Bridge."""
from __future__ import annotations

import argparse
import queue
from pathlib import Path
import shlex
import sys
import threading

from .editor_bridge import EditSession
from .validation import validate_dds
from .windows_integration import (
    install_zst_association,
    launch_paintnet,
    uninstall_zst_association,
)
from .zstd_io import inspect_archive


def _validate_mode(archive: Path, requested: str) -> str | None:
    if requested == "dds":
        return "dds"
    if requested == "binary":
        return None
    inner_suffix = archive.with_suffix("").suffix.lower()
    return "dds" if inner_suffix == ".dds" else None


def _show_message(kind: str, title: str, message: str) -> None:
    """Display a Windows dialog when running from pythonw; otherwise use stderr."""
    try:
        import tkinter
        from tkinter import messagebox

        root = tkinter.Tk()
        root.withdraw()
        try:
            if kind == "error":
                messagebox.showerror(title, message, parent=root)
            else:
                messagebox.showinfo(title, message, parent=root)
        finally:
            root.destroy()
    except Exception:
        print(f"{title}: {message}", file=sys.stderr)


def _commit_with_progress(session: EditSession) -> dict:
    """Run the lengthy commit in a worker while keeping a visible Windows dialog."""
    try:
        import tkinter
        from tkinter import ttk
    except Exception:
        return session.commit(progress_callback=lambda message: print(message, file=sys.stderr))

    updates: queue.Queue[str | None] = queue.Queue()
    outcome: dict = {}

    root = tkinter.Tk()
    root.withdraw()
    dialog = tkinter.Toplevel(root)
    dialog.title("ZST Editor Bridge - 저장 중")
    dialog.resizable(False, False)
    dialog.attributes("-topmost", True)

    label = tkinter.Label(
        dialog,
        text="저장 준비 중...",
        justify="left",
        wraplength=440,
        padx=20,
        pady=16,
    )
    label.pack(fill="x")

    progress = ttk.Progressbar(dialog, mode="indeterminate", length=400)
    progress.pack(padx=20, pady=(0, 18))
    progress.start(12)
    dialog.protocol("WM_DELETE_WINDOW", lambda: None)

    def run_commit() -> None:
        try:
            outcome["result"] = session.commit(progress_callback=updates.put)
        except Exception as exc:
            outcome["error"] = exc
        finally:
            updates.put(None)

    worker = threading.Thread(
        target=run_commit,
        name="ZST-Editor-Commit",
        daemon=True,
    )
    worker.start()

    def poll_updates() -> None:
        finished = False
        while True:
            try:
                message = updates.get_nowait()
            except queue.Empty:
                break
            if message is None:
                finished = True
                break
            label.configure(text=message)

        if finished:
            progress.stop()
            dialog.destroy()
            root.quit()
        else:
            root.after(100, poll_updates)

    root.after(100, poll_updates)
    root.mainloop()
    root.destroy()
    worker.join()

    if "error" in outcome:
        raise outcome["error"]
    return outcome["result"]


def _open_in_paintnet(archive: Path, keep_session: bool = False) -> int:
    """Extract a DDS, open Paint.NET, then explicitly confirm before repacking."""
    if sys.platform != "win32":
        raise OSError("The Paint.NET double-click workflow is Windows-only.")

    try:
        session = EditSession(archive, validate_as="dds", preserve_alpha=True)
    except Exception as exc:
        _show_message("error", "ZST Editor Bridge - 열기 실패", str(exc))
        return 2

    try:
        validate_dds(session.payload)
        launch_paintnet(session.payload)

        try:
            import tkinter
            from tkinter import messagebox

            root = tkinter.Tk()
            root.withdraw()
            try:
                should_commit = messagebox.askyesno(
                    "ZST Editor Bridge - 편집 완료 확인",
                    "Paint.NET에서 DDS 편집을 마쳤나요?\n\n"
                    "1. Paint.NET에서 Ctrl+S로 저장하세요.\n"
                    "2. DDS 문서를 닫거나 저장이 끝난 것을 확인하세요.\n"
                    "3. 여기서 예를 누르면 원본 .zst를 갱신합니다.\n\n"
                    "아니오를 누르면 변경 사항을 취소하고 원본을 유지합니다.",
                    default=messagebox.NO,
                    parent=root,
                )
            finally:
                root.destroy()
        except Exception:
            answer = input(
                "Paint.NET에서 저장을 마쳤나요? Commit changes? [y/N] "
            ).strip().lower()
            should_commit = answer in ("y", "yes")

        if not should_commit:
            session.cancel(keep_session=keep_session)
            _show_message(
                "info", "ZST Editor Bridge",
                "편집을 취소했습니다. 원본 .zst 파일은 변경되지 않았습니다.",
            )
            return 0

        result = _commit_with_progress(session)
        if not keep_session:
            session.cleanup()
        alpha_result = result.get("alpha_preservation")
        alpha_message = ""
        if alpha_result:
            alpha_message = (
                "원본 BC7 알파 채널 복원 완료 "
                f"(평균 오차 {alpha_result['mean_alpha_error']:.4f}, "
                f"최대 오차 {alpha_result['max_alpha_error']})\n"
            )
        _show_message(
            "info",
            "ZST Editor Bridge - 저장 완료",
            "편집한 DDS를 .zst로 다시 압축하고 원본에 반영했습니다.\n"
            + alpha_message
            + f"\n적용한 파일:\n{result['archive']}\n\n백업 파일: {result['backup']}",
        )
        return 0
    except Exception as exc:
        session.cancel(keep_session=True)
        _show_message(
            "error",
            "ZST Editor Bridge - 오류",
            f"{exc}\n\n대상 원본 파일:\n{session.archive}\n\n복구용 임시 파일 위치:\n{session.payload}",
        )
        return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="zst-editor-bridge")
    sub = parser.add_subparsers(dest="command", required=True)

    inspect_cmd = sub.add_parser("inspect", help="validate and inspect a ZST archive")
    inspect_cmd.add_argument("archive", type=Path)

    edit_cmd = sub.add_parser("edit", help="open an archive in an external editor")
    edit_cmd.add_argument("archive", type=Path)
    edit_cmd.add_argument("--editor", required=True, help="editor executable path")
    edit_cmd.add_argument(
        "--args", default="{file}",
        help='editor arguments; use "{file}" as the payload path',
    )
    edit_cmd.add_argument("--type", choices=("auto", "dds", "binary"), default="auto")
    edit_cmd.add_argument(
        "--keep-session", action="store_true",
        help="keep temporary files after the operation",
    )

    open_cmd = sub.add_parser(
        "open", help="open a DDS-based ZST archive in Paint.NET (Windows)"
    )
    open_cmd.add_argument("archive", type=Path)
    open_cmd.add_argument("--keep-session", action="store_true")

    sub.add_parser(
        "install-association",
        help="make double-clicking .zst open DDS resources in Paint.NET (Windows)",
    )
    sub.add_parser(
        "uninstall-association",
        help="remove the .zst association and restore the previous default when possible",
    )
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

        if args.command == "install-association":
            command = install_zst_association()
            print("Registered .zst handler for the current Windows user.")
            print(f"Command: {command}")
            return 0

        if args.command == "uninstall-association":
            restored = uninstall_zst_association()
            print("Removed the ZST Editor Bridge file association.")
            print(
                "Previous .zst default was restored."
                if restored else
                "No previous default association was available to restore."
            )
            return 0

        if args.command == "open":
            return _open_in_paintnet(args.archive, keep_session=args.keep_session)

        validate_as = _validate_mode(args.archive, args.type)
        session = EditSession(args.archive, validate_as=validate_as)
        print(f"Temporary edit file: {session.payload}")
        try:
            command_args = shlex.split(args.args, posix=False)
            command_args = [value.strip('"') for value in command_args]
            process = session.launch(args.editor, command_args)
            print("Editor started. Save your changes, then return here.")
            process.wait()
            if not session.payload.exists():
                raise FileNotFoundError("Editor removed the temporary payload")
            answer = input(
                "Commit edited data back to the .zst archive? [y/N] "
            ).strip().lower()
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
