"""External-editor session lifecycle with explicit, guarded commit."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import uuid
from collections.abc import Callable

from .zstd_io import (
    DEFAULT_MAX_OUTPUT, compress_file, decompress_to_file, sha256_file,
    verify_round_trip,
)
from .validation import validate_dds

DEFAULT_SESSION_ROOT = Path(
    os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")
) / "ZSTEditorBridge" / "Sessions"


class EditConflictError(RuntimeError):
    """The original archive changed after the edit session was created."""


class EditSession:
    def __init__(
        self,
        archive: Path,
        *,
        session_root: Path | None = None,
        max_output_size: int = DEFAULT_MAX_OUTPUT,
        validate_as: str | None = None,
        preserve_alpha: bool = False,
    ):
        self.archive = Path(archive).expanduser().resolve()
        if not self.archive.is_file():
            raise FileNotFoundError(self.archive)
        if self.archive.suffix.lower() != ".zst":
            raise ValueError("Expected a .zst archive")
        self.session_id = uuid.uuid4().hex
        self.directory = Path(session_root or DEFAULT_SESSION_ROOT) / self.session_id
        self.directory.mkdir(parents=True, exist_ok=False)
        self.payload_suffix = self.archive.with_suffix("").suffix or ".bin"
        self.payload = self.directory / f"working{self.payload_suffix}"
        self.metadata_path = self.directory / "session.json"
        self.max_output_size = max_output_size
        self.validate_as = validate_as
        self.preserve_alpha = preserve_alpha
        self.original_alpha_payload: Path | None = None
        self.original_archive_sha256 = sha256_file(self.archive)
        self.created_at = time.time()
        self.closed = False

        try:
            restored = decompress_to_file(
                self.archive, self.payload, max_output_size=max_output_size
            )
            self.original_payload_sha256 = restored["sha256"]
            if self.preserve_alpha and self.validate_as == "dds":
                from .dds_alpha import inspect_bc7_dds

                if inspect_bc7_dds(self.payload) is not None:
                    self.original_alpha_payload = self.directory / "original_alpha_source.dds"
                    shutil.copy2(self.payload, self.original_alpha_payload)
            self._write_metadata("EXTRACTED")
        except Exception:
            shutil.rmtree(self.directory, ignore_errors=True)
            raise

    def _write_metadata(self, state: str) -> None:
        data = {
            "session_id": self.session_id,
            "state": state,
            "archive": str(self.archive),
            "payload": str(self.payload),
            "original_archive_sha256": self.original_archive_sha256,
            "original_payload_sha256": self.original_payload_sha256,
            "preserve_alpha": self.preserve_alpha,
            "has_original_alpha_source": self.original_alpha_payload is not None,
            "created_at": self.created_at,
            "updated_at": time.time(),
        }
        self.metadata_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def launch(self, executable: str | Path, arguments: list[str] | None = None) -> subprocess.Popen:
        """Launch editor. Use {file} in arguments to select the working payload."""
        executable = str(executable)
        if not Path(executable).is_file():
            raise FileNotFoundError(f"Editor executable not found: {executable}")
        args = [str(arg).replace("{file}", str(self.payload)) for arg in (arguments or [])]
        if not any("{file}" in str(arg) for arg in (arguments or [])):
            args.append(str(self.payload))
        self._write_metadata("EDITOR_LAUNCHED")
        return subprocess.Popen([executable, *args], shell=False)

    def validate(self) -> dict:
        if not self.payload.is_file():
            raise FileNotFoundError("Edited payload no longer exists")
        if self.payload.stat().st_size == 0:
            raise ValueError("Edited payload is empty")
        if self.payload.stat().st_size > self.max_output_size:
            raise ValueError("Edited payload exceeds configured size limit")
        details = {"size": self.payload.stat().st_size,
                   "sha256": sha256_file(self.payload)}
        if self.validate_as == "dds":
            details["format"] = validate_dds(self.payload)
        return details

    def commit(
        self,
        *,
        backup: bool = True,
        level: int = 19,
        progress_callback: Callable[[str], None] | None = None,
    ) -> dict:
        """Recompress, round-trip verify, conflict-check, then atomically replace."""
        if self.closed:
            raise RuntimeError("Edit session is already closed")

        def report(message: str) -> None:
            if progress_callback is not None:
                progress_callback(message)

        report("수정된 DDS 파일 확인 중...")
        details = self.validate()
        if (
            self.validate_as == "dds"
            and details["sha256"] == self.original_payload_sha256
        ):
            raise ValueError(
                "No saved changes were detected in the temporary DDS. "
                "Paint.NET may have saved a different copy, or the document may "
                "not have been saved yet. Use Ctrl+S on the DDS opened by the "
                "ZST Editor Bridge, close that document, then try again. "
                f"Expected file: {self.payload}. The original ZST was not changed."
            )

        alpha_preservation = None
        if self.original_alpha_payload is not None:
            from .dds_alpha import restore_original_bc7_alpha

            report("BC7 텍스처의 원본 알파 채널 복원 및 재압축 중...")
            alpha_preservation = restore_original_bc7_alpha(
                self.original_alpha_payload,
                self.payload,
                progress_callback=report,
            )
        report("최종 DDS 검사 중...")
        details = self.validate()
        current_archive_hash = sha256_file(self.archive)
        if current_archive_hash != self.original_archive_sha256:
            raise EditConflictError(
                "Original ZST changed during editing; refusing to overwrite it"
            )

        staged = self.archive.with_name(
            f".{self.archive.name}.{self.session_id}.tmp"
        )
        backup_path = self.archive.with_name(self.archive.name + ".bak")
        if backup and backup_path.exists():
            suffix = 1
            while backup_path.exists():
                backup_path = self.archive.with_name(
                    self.archive.name + f".bak.{suffix}"
                )
                suffix += 1
        backup_staged = backup_path.with_name(
            f".{backup_path.name}.{self.session_id}.tmp"
        )
        try:
            report("편집된 DDS를 ZST로 압축 중...")
            compress_file(self.payload, staged, level=level,
                          max_input_size=self.max_output_size)
            report("ZST 압축 무결성 및 원본 데이터 일치 여부 확인 중...")
            verify_round_trip(self.payload, staged)
            if staged.stat().st_size > DEFAULT_MAX_OUTPUT:
                raise ValueError(
                    "Compressed ZST exceeds the runtime's 512 MiB file-size limit; "
                    "the original archive was not changed."
                )
            staged_archive_sha256 = sha256_file(staged)

            # Check once more immediately before creating the backup.
            if sha256_file(self.archive) != self.original_archive_sha256:
                raise EditConflictError(
                    "Original ZST changed before backup creation; refusing replacement"
                )

            if backup:
                report("원본 ZST 백업 파일 생성 및 검증 중...")
                shutil.copy2(self.archive, backup_staged)
                if sha256_file(backup_staged) != self.original_archive_sha256:
                    raise OSError(
                        "Backup verification failed. The original ZST was not replaced."
                    )
                os.replace(backup_staged, backup_path)
                if (
                    not backup_path.is_file()
                    or sha256_file(backup_path) != self.original_archive_sha256
                ):
                    raise OSError(
                        f"Backup file could not be verified: {backup_path}. "
                        "The original ZST was not replaced."
                    )

            # Check the source again after backup creation and immediately before
            # replacing it. Never replace the source if the backup is missing.
            if sha256_file(self.archive) != self.original_archive_sha256:
                raise EditConflictError(
                    "Original ZST changed before final replacement; refusing replacement"
                )
            if backup and (
                not backup_path.is_file()
                or sha256_file(backup_path) != self.original_archive_sha256
            ):
                raise OSError(
                    f"Verified backup disappeared before replacement: {backup_path}"
                )

            report("검증이 끝났습니다. 원본 ZST 파일 교체 중...")
            os.replace(staged, self.archive)
            final_archive_sha256 = sha256_file(self.archive)
            if final_archive_sha256 != staged_archive_sha256:
                # Restore the exact original ZST from its verified backup.
                if backup and backup_path.is_file():
                    restore_staged = self.archive.with_name(
                        f".{self.archive.name}.{self.session_id}.restore"
                    )
                    try:
                        shutil.copy2(backup_path, restore_staged)
                        if sha256_file(restore_staged) == self.original_archive_sha256:
                            os.replace(restore_staged, self.archive)
                    finally:
                        restore_staged.unlink(missing_ok=True)
                raise OSError(
                    "The replaced ZST did not match the verified staged archive. "
                    "The original was restored when possible."
                )

            self._write_metadata("COMMITTED")
            self.closed = True
            report("저장 및 백업 확인 완료")
            return {
                "archive": str(self.archive),
                "backup": str(backup_path) if backup else None,
                "payload": details,
                "alpha_preservation": alpha_preservation,
                "archive_sha256": final_archive_sha256,
            }
        finally:
            staged.unlink(missing_ok=True)
            backup_staged.unlink(missing_ok=True)

    def cancel(self, *, keep_session: bool = False) -> None:
        if self.closed:
            return
        self._write_metadata("CANCELLED")
        self.closed = True
        if not keep_session:
            shutil.rmtree(self.directory, ignore_errors=True)

    def cleanup(self) -> None:
        """Remove session files after successful commit or after user confirmation."""
        if self.directory.exists():
            shutil.rmtree(self.directory, ignore_errors=True)


def edit_archive(
    archive: Path,
    executable: str | Path,
    arguments: list[str] | None = None,
    *,
    validate_as: str | None = None,
    wait: bool = False,
) -> EditSession:
    """Create a session and launch an editor; caller decides when to commit."""
    session = EditSession(archive, validate_as=validate_as)
    try:
        process = session.launch(executable, arguments)
        if wait:
            process.wait()
        return session
    except Exception:
        session.cancel()
        raise
