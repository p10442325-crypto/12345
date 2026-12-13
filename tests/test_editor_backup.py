import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from zst_editor_bridge.editor_bridge import EditSession
from zst_editor_bridge.zstd_io import compress_file, sha256_file, decompress_to_file


def make_minimal_dds() -> bytes:
    header = bytearray(128)
    header[:4] = b"DDS "
    struct.pack_into("<I", header, 4, 124)
    struct.pack_into("<II", header, 12, 4, 4)
    struct.pack_into("<I", header, 76, 32)
    return bytes(header)


class EditSessionBackupTests(unittest.TestCase):
    def _create_session(self, root: Path):
        source = root / "source.dds"
        archive = root / "texture.dds.zst"
        source.write_bytes(make_minimal_dds())
        compress_file(source, archive)
        session = EditSession(
            archive,
            session_root=root / "sessions",
            validate_as="dds",
        )
        session.payload.write_bytes(session.payload.read_bytes() + b"edited")
        return archive, session

    def test_backup_is_created_and_verified_before_archive_replacement(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archive, session = self._create_session(root)
            original_bytes = archive.read_bytes()

            result = session.commit()
            backup = Path(result["backup"])

            self.assertTrue(backup.is_file())
            self.assertEqual(backup.read_bytes(), original_bytes)
            self.assertNotEqual(archive.read_bytes(), original_bytes)
            self.assertEqual(
                sha256_file(backup), session.original_archive_sha256
            )

    def test_commit_reports_progress_stages(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            _archive, session = self._create_session(root)
            progress = []
            session.commit(progress_callback=progress.append)

            self.assertIn("편집된 DDS를 ZST로 압축 중...", progress)
            self.assertIn("ZST 압축 무결성 및 원본 데이터 일치 여부 확인 중...", progress)
            self.assertIn("원본 ZST 백업 파일 생성 및 검증 중...", progress)
            self.assertEqual(progress[-1], "저장 및 백업 확인 완료")

    def test_backup_failure_leaves_original_archive_untouched(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            archive, session = self._create_session(root)
            original_bytes = archive.read_bytes()

            with patch(
                "zst_editor_bridge.editor_bridge.shutil.copy2",
                side_effect=OSError("simulated backup failure"),
            ):
                with self.assertRaisesRegex(OSError, "simulated backup failure"):
                    session.commit()

            self.assertEqual(archive.read_bytes(), original_bytes)
            self.assertFalse(Path(str(archive) + ".bak").exists())
            session.cancel(keep_session=False)


if __name__ == "__main__":
    unittest.main()
