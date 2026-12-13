import tempfile
import unittest
from pathlib import Path

from zst_editor_bridge.windows_integration import build_paintnet_uri


class PaintNetIntegrationTests(unittest.TestCase):
    def test_protocol_uri_quotes_paths_with_spaces(self):
        with tempfile.TemporaryDirectory(prefix="folder with spaces ") as folder:
            payload = Path(folder) / "edited image.dds"
            uri = build_paintnet_uri(payload)
            self.assertTrue(uri.startswith('paintdotnet:"'))
            self.assertTrue(uri.endswith('"'))
            self.assertIn("edited image.dds", uri)


if __name__ == "__main__":
    unittest.main()
