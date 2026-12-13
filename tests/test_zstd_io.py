import tempfile
import unittest
from pathlib import Path

from zst_editor_bridge.zstd_io import (
    compress_file, decompress_to_file, verify_round_trip,
)


class ZstdIoTests(unittest.TestCase):
    def test_round_trip(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "payload.dds"
            archive = root / "payload.dds.zst"
            restored = root / "restored.dds"
            source.write_bytes(b"test payload" * 1000)
            compress_file(source, archive)
            result = decompress_to_file(archive, restored)
            self.assertEqual(source.read_bytes(), restored.read_bytes())
            self.assertEqual(result["size"], source.stat().st_size)
            verify_round_trip(source, archive)

    def test_reject_trailing_bytes(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            source = root / "payload.bin"
            archive = root / "payload.zst"
            output = root / "output.bin"
            source.write_bytes(b"payload")
            compress_file(source, archive)
            with archive.open("ab") as stream:
                stream.write(b"trailing")
            with self.assertRaises(Exception):
                decompress_to_file(archive, output)


if __name__ == "__main__":
    unittest.main()
