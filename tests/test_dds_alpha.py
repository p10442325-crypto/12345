import struct
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from zst_editor_bridge.dds_alpha import (
    DdsAlphaPreservationError,
    inspect_bc7_dds,
    restore_original_bc7_alpha,
)


def make_bc7_dds(blocks: bytes, *, width: int = 4, height: int = 4, dxgi: int = 99, mips: int = 1) -> bytes:
    header = bytearray(148)
    header[:4] = b"DDS "
    struct.pack_into("<I", header, 4, 124)
    struct.pack_into("<II", header, 12, height, width)
    struct.pack_into("<I", header, 28, mips)
    struct.pack_into("<I", header, 76, 32)
    header[84:88] = b"DX10"
    struct.pack_into("<5I", header, 128, dxgi, 3, 0, 1, 0)
    return bytes(header) + blocks


class Bc7CodecDependencySmokeTests(unittest.TestCase):
    def test_real_bc7_encoder_and_decoder_are_available(self):
        import ispc_texcomp
        import texture2ddecoder

        rgba = bytes(
            channel
            for _ in range(16)
            for channel in (40, 90, 180, 0 if _ < 8 else 255)
        )
        surface = ispc_texcomp.RGBASurface(rgba, 4, 4, 16)
        settings = ispc_texcomp.BC7EncSettings.from_profile("alpha_slow")
        encoded = ispc_texcomp.compress_blocks_bc7(surface, settings)
        decoded = texture2ddecoder.decode_bc7(encoded, 4, 4)

        self.assertEqual(len(encoded), 16)
        self.assertEqual(len(decoded), 4 * 4 * 4)


class Bc7AlphaTests(unittest.TestCase):
    def test_inspect_supported_bc7_dds(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "texture.dds"
            path.write_bytes(make_bc7_dds(b"O" * 16))
            info = inspect_bc7_dds(path)
        self.assertEqual(info.width, 4)
        self.assertEqual(info.height, 4)
        self.assertEqual(info.dxgi_format, 99)
        self.assertEqual(info.data_offset, 148)

    def test_real_bc7_alpha_restore_round_trip(self):
        import ispc_texcomp
        import texture2ddecoder
        from PIL import Image, ImageChops

        source_rgba = bytes(
            channel
            for y in range(4)
            for x in range(4)
            for channel in (x * 70, y * 70, (x + y) * 30, (0, 64, 128, 255)[x])
        )
        edited_rgba = bytes(
            channel
            for y in range(4)
            for x in range(4)
            for channel in (255 - x * 50, 255 - y * 50, 20, 255)
        )

        def encode(rgba):
            surface = ispc_texcomp.RGBASurface(rgba, 4, 4, 16)
            settings = ispc_texcomp.BC7EncSettings.from_profile("alpha_slow")
            return ispc_texcomp.compress_blocks_bc7(surface, settings)

        original_blocks = encode(source_rgba)
        edited_blocks = encode(edited_rgba)

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            original = root / "original.dds"
            edited = root / "edited.dds"
            original.write_bytes(make_bc7_dds(original_blocks))
            edited.write_bytes(make_bc7_dds(edited_blocks))

            result = restore_original_bc7_alpha(original, edited)
            final_blocks = edited.read_bytes()[148:]
            source_decoded = texture2ddecoder.decode_bc7(original_blocks, 4, 4)
            final_decoded = texture2ddecoder.decode_bc7(final_blocks, 4, 4)
            source_image = Image.frombytes("RGBA", (4, 4), source_decoded, "raw", ("BGRA",))
            final_image = Image.frombytes("RGBA", (4, 4), final_decoded, "raw", ("BGRA",))
            difference = ImageChops.difference(
                source_image.getchannel("A"), final_image.getchannel("A")
            )

            self.assertTrue(result["alpha_preserved"])
            self.assertLessEqual(max(difference.getextrema()), 24)

    def test_non_bc7_dds_is_not_modified_by_alpha_path(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "texture.dds"
            path.write_bytes(make_bc7_dds(b"O" * 16, dxgi=28))
            self.assertIsNone(inspect_bc7_dds(path))

    def test_rejects_multiple_mip_levels(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "texture.dds"
            path.write_bytes(make_bc7_dds(b"O" * 16, mips=2))
            with self.assertRaises(DdsAlphaPreservationError):
                inspect_bc7_dds(path)

    def test_restores_original_alpha_and_keeps_edited_rgb(self):
        width = height = 4
        pixels = width * height
        source_bgra = bytes(channel for _ in range(pixels) for channel in (30, 20, 10, 40))
        edited_bgra = bytes(channel for _ in range(pixels) for channel in (100, 150, 200, 255))
        state = {}

        def decode_bc7(blocks, decode_width, decode_height):
            self.assertEqual((decode_width, decode_height), (width, height))
            if blocks == b"O" * 16:
                return source_bgra
            if blocks == b"E" * 16:
                return edited_bgra
            if blocks == b"N" * 16:
                rgba = state["rgba"]
                return bytes(
                    channel
                    for offset in range(0, len(rgba), 4)
                    for channel in (rgba[offset + 2], rgba[offset + 1], rgba[offset], rgba[offset + 3])
                )
            raise AssertionError("Unexpected BC7 block data")

        class FakeSurface:
            def __init__(self, data, surface_width, surface_height, stride):
                self.data = data
                self.width = surface_width
                self.height = surface_height
                self.stride = stride

        class FakeSettings:
            @staticmethod
            def from_profile(profile):
                state["profile"] = profile
                return profile

        def compress_blocks_bc7(surface, settings):
            state["rgba"] = surface.data
            state["settings"] = settings
            return b"N" * 16

        fake_decoder = types.SimpleNamespace(decode_bc7=decode_bc7)
        fake_encoder = types.SimpleNamespace(
            RGBASurface=FakeSurface,
            BC7EncSettings=FakeSettings,
            compress_blocks_bc7=compress_blocks_bc7,
        )

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            original = root / "original.dds"
            edited = root / "edited.dds"
            original_header = make_bc7_dds(b"O" * 16)
            edited_header = bytearray(make_bc7_dds(b"E" * 16))
            struct.pack_into("<I", edited_header, 144, 1)
            edited_header = bytes(edited_header)
            original.write_bytes(original_header)
            edited.write_bytes(edited_header)

            with patch.dict(sys.modules, {
                "texture2ddecoder": fake_decoder,
                "ispc_texcomp": fake_encoder,
            }):
                result = restore_original_bc7_alpha(original, edited)

            final = edited.read_bytes()
            self.assertEqual(final[:148], original_header[:148])
            self.assertEqual(final[148:], b"N" * 16)
            self.assertEqual(state["profile"], "alpha_slow")
            self.assertEqual(state["rgba"][:4], bytes((200, 150, 100, 40)))
            self.assertTrue(result["alpha_preserved"])
            self.assertEqual(result["max_alpha_error"], 0)

    def test_allows_sparse_bc7_alpha_quantization_outlier(self):
        width = height = 16
        block_bytes = (width // 4) * (height // 4) * 16
        source = bytearray(bytes(channel for _ in range(width * height) for channel in (0, 0, 0, 100)))
        edited = bytes(channel for _ in range(width * height) for channel in (20, 40, 60, 255))
        encoded = bytearray(source)
        encoded[3] = 133  # One texel differs by 33; image-wide mean remains low.

        def decode_bc7(blocks, _width, _height):
            if blocks == b"O" * block_bytes:
                return bytes(source)
            if blocks == b"E" * block_bytes:
                return edited
            if blocks == b"N" * block_bytes:
                return bytes(encoded)
            raise AssertionError("Unexpected BC7 block data")

        class FakeSurface:
            def __init__(self, _data, _width, _height, _stride):
                pass

        class FakeSettings:
            @staticmethod
            def from_profile(_profile):
                return object()

        fake_decoder = types.SimpleNamespace(decode_bc7=decode_bc7)
        fake_encoder = types.SimpleNamespace(
            RGBASurface=FakeSurface,
            BC7EncSettings=FakeSettings,
            compress_blocks_bc7=lambda _surface, _settings: b"N" * block_bytes,
        )

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            original = root / "original.dds"
            edited_path = root / "edited.dds"
            original.write_bytes(make_bc7_dds(b"O" * block_bytes, width=width, height=height))
            edited_path.write_bytes(make_bc7_dds(b"E" * block_bytes, width=width, height=height))
            with patch.dict(sys.modules, {
                "texture2ddecoder": fake_decoder,
                "ispc_texcomp": fake_encoder,
            }):
                result = restore_original_bc7_alpha(original, edited_path)

        self.assertTrue(result["alpha_preserved"])
        self.assertEqual(result["max_alpha_error"], 33)
        self.assertLess(result["mean_alpha_error"], 0.5)

    def test_refuses_alpha_reencode_with_large_error(self):
        source_bgra = bytes(channel for _ in range(16) for channel in (0, 0, 0, 0))
        edited_bgra = bytes(channel for _ in range(16) for channel in (0, 0, 0, 255))

        def decode_bc7(blocks, _width, _height):
            if blocks == b"O" * 16:
                return source_bgra
            if blocks == b"E" * 16:
                return edited_bgra
            if blocks == b"N" * 16:
                return bytes(channel for _ in range(16) for channel in (0, 0, 0, 255))
            raise AssertionError("Unexpected BC7 block data")

        class FakeSurface:
            def __init__(self, _data, _width, _height, _stride):
                pass

        class FakeSettings:
            @staticmethod
            def from_profile(_profile):
                return object()

        fake_decoder = types.SimpleNamespace(decode_bc7=decode_bc7)
        fake_encoder = types.SimpleNamespace(
            RGBASurface=FakeSurface,
            BC7EncSettings=FakeSettings,
            compress_blocks_bc7=lambda _surface, _settings: b"N" * 16,
        )

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            original = root / "original.dds"
            edited = root / "edited.dds"
            original.write_bytes(make_bc7_dds(b"O" * 16))
            edited_bytes = make_bc7_dds(b"E" * 16)
            edited.write_bytes(edited_bytes)
            with patch.dict(sys.modules, {
                "texture2ddecoder": fake_decoder,
                "ispc_texcomp": fake_encoder,
            }):
                with self.assertRaises(DdsAlphaPreservationError):
                    restore_original_bc7_alpha(original, edited)
            self.assertEqual(edited.read_bytes(), edited_bytes)


if __name__ == "__main__":
    unittest.main()
