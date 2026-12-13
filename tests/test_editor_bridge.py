import struct
import tempfile
import unittest
from pathlib import Path

from zst_editor_bridge.editor_bridge import EditSession
from zst_editor_bridge.zstd_io import compress_file, sha256_file


def make_minimal_dds() -> bytes:
    header = bytearray(128)
    header[:4] = b"DDS "
    struct.pack_into("<I", header, 4, 124)
    struct.pack_into("<II", header, 12, 4, 4)
    struct.pack_into("<I", header, 76, 32)
    return bytes(header)


class EditSessionSaveDetectionTests(unittest.TestCase):
    def test_unchanged_dds_is_not_reported_as_saved(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "source.dds"
            archive = root / "texture.dds.zst"
            source.write_bytes(make_minimal_dds())
            compress_file(source, archive)

            archive_hash_before = sha256_file(archive)
            session = EditSession(
                archive,
                session_root=root / "sessions",
                validate_as="dds",
            )
            try:
                with self.assertRaisesRegex(
                    ValueError, "No saved changes were detected"
                ):
                    session.commit()

                self.assertEqual(sha256_file(archive), archive_hash_before)
                self.assertFalse(Path(str(archive) + ".bak").exists())
                self.assertTrue(session.payload.exists())
            finally:
                session.cancel(keep_session=False)


if __name__ == "__main__":
    unittest.main()
