import tempfile
import unittest
from pathlib import Path
import struct

from zst_editor_bridge.validation import validate_dds, PayloadValidationError


class DdsValidationTests(unittest.TestCase):
    def test_valid_basic_header(self):
        header = bytearray(128)
        header[:4] = b"DDS "
        struct.pack_into("<I", header, 4, 124)
        struct.pack_into("<II", header, 12, 64, 128)
        struct.pack_into("<I", header, 76, 32)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "image.dds"
            path.write_bytes(header)
            self.assertEqual(validate_dds(path)["width"], 128)

    def test_invalid_magic(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bad.dds"
            path.write_bytes(b"x" * 128)
            with self.assertRaises(PayloadValidationError):
                validate_dds(path)


if __name__ == "__main__":
    unittest.main()
