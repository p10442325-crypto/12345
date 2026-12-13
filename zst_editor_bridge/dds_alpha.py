"""Preserve source alpha when Paint.NET re-encodes BC7 DDS textures."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import os
import struct
from collections.abc import Callable

DDS_MAGIC = b"DDS "
DDS_HEADER_SIZE = 128
DX10_HEADER_SIZE = 20
DXGI_FORMAT_BC7_UNORM = 98
DXGI_FORMAT_BC7_UNORM_SRGB = 99
D3D10_RESOURCE_DIMENSION_TEXTURE2D = 3
MAX_BC7_PIXELS = 16 * 1024 * 1024
# BC7 is a lossy block format. A very small number of edge texels can differ
# more than 24 levels even with the alpha-aware slow profile. Keep a strict
# image-wide mean bound while allowing sparse per-texel quantization outliers.
MAX_ALPHA_MEAN_ERROR = 0.5
MAX_ALPHA_PIXEL_ERROR = 40


class DdsAlphaPreservationError(ValueError):
    """Raised when a DDS cannot be safely alpha-preserved."""


@dataclass(frozen=True)
class Bc7DdsInfo:
    width: int
    height: int
    dxgi_format: int
    mip_levels: int
    array_size: int
    data_offset: int
    data_size: int


def inspect_bc7_dds(path: Path) -> Bc7DdsInfo | None:
    """Return supported single-mip BC7 metadata, or None for non-BC7 DDS."""
    path = Path(path)
    size = path.stat().st_size
    if size < DDS_HEADER_SIZE:
        raise DdsAlphaPreservationError("DDS is shorter than its base header")

    with path.open("rb") as stream:
        header = stream.read(DDS_HEADER_SIZE + DX10_HEADER_SIZE)

    if header[:4] != DDS_MAGIC:
        raise DdsAlphaPreservationError("Missing DDS magic")
    if struct.unpack_from("<I", header, 4)[0] != 124:
        raise DdsAlphaPreservationError("Invalid DDS header size")
    if struct.unpack_from("<I", header, 76)[0] != 32:
        raise DdsAlphaPreservationError("Invalid DDS pixel-format header size")
    if header[84:88] != b"DX10":
        return None
    if len(header) < DDS_HEADER_SIZE + DX10_HEADER_SIZE:
        raise DdsAlphaPreservationError("DDS DX10 header is truncated")

    height, width = struct.unpack_from("<II", header, 12)
    mip_levels = max(1, struct.unpack_from("<I", header, 28)[0])
    dxgi_format, resource_dimension, _misc_flag, array_size, _misc_flags2 = (
        struct.unpack_from("<5I", header, DDS_HEADER_SIZE)
    )

    if dxgi_format not in (DXGI_FORMAT_BC7_UNORM, DXGI_FORMAT_BC7_UNORM_SRGB):
        return None
    if not width or not height:
        raise DdsAlphaPreservationError("BC7 DDS dimensions must be non-zero")
    if width * height > MAX_BC7_PIXELS:
        raise DdsAlphaPreservationError(
            f"BC7 texture exceeds the pixel limit ({MAX_BC7_PIXELS:,})"
        )
    if resource_dimension != D3D10_RESOURCE_DIMENSION_TEXTURE2D:
        raise DdsAlphaPreservationError("Only 2D BC7 textures can preserve alpha")
    if array_size != 1:
        raise DdsAlphaPreservationError("BC7 texture arrays are not supported yet")
    if mip_levels != 1:
        raise DdsAlphaPreservationError(
            "Automatic alpha preservation currently supports one mip level only"
        )
    if width % 4 or height % 4:
        raise DdsAlphaPreservationError(
            "BC7 alpha preservation requires dimensions divisible by 4"
        )

    data_offset = DDS_HEADER_SIZE + DX10_HEADER_SIZE
    data_size = (width // 4) * (height // 4) * 16
    if size != data_offset + data_size:
        raise DdsAlphaPreservationError(
            "BC7 DDS block data size does not match its dimensions; refusing to rewrite it"
        )

    return Bc7DdsInfo(
        width=width,
        height=height,
        dxgi_format=dxgi_format,
        mip_levels=mip_levels,
        array_size=array_size,
        data_offset=data_offset,
        data_size=data_size,
    )


def restore_original_bc7_alpha(
    original_path: Path,
    edited_path: Path,
    *,
    progress_callback: Callable[[str], None] | None = None,
) -> dict:
    """Keep edited RGB, restore original BC7 alpha, and safely re-encode BC7.

    The original and edited DDS must both be single-mip DX10 BC7 2D textures
    with identical dimensions and DXGI formats. The edited DDS is replaced only
    after an encode/decode alpha-quality check passes.
    """
    def report(message: str) -> None:
        if progress_callback is not None:
            progress_callback(message)

    original_path = Path(original_path)
    edited_path = Path(edited_path)
    original_info = inspect_bc7_dds(original_path)
    edited_info = inspect_bc7_dds(edited_path)

    if original_info is None or edited_info is None:
        raise DdsAlphaPreservationError(
            "Automatic alpha preservation requires DX10 BC7 DDS input and output"
        )
    if original_info != edited_info:
        raise DdsAlphaPreservationError(
            "Paint.NET changed BC7 texture dimensions or format; refusing to import"
        )

    try:
        import texture2ddecoder
        import ispc_texcomp
        from PIL import Image, ImageChops
    except ImportError as exc:
        raise DdsAlphaPreservationError(
            "BC7 alpha preservation dependencies are missing. Reinstall the bridge "
            "with install_windows.bat (Python 3.11 or newer)."
        ) from exc

    original_bytes = original_path.read_bytes()
    edited_bytes = edited_path.read_bytes()
    original_header = original_bytes[:original_info.data_offset]
    width, height = original_info.width, original_info.height
    original_blocks = original_bytes[original_info.data_offset:]
    edited_blocks = edited_bytes[edited_info.data_offset:]

    report("원본과 수정본 BC7 텍스처 해독 중...")
    try:
        original_bgra = texture2ddecoder.decode_bc7(original_blocks, width, height)
        edited_bgra = texture2ddecoder.decode_bc7(edited_blocks, width, height)
    except Exception as exc:
        raise DdsAlphaPreservationError(f"Could not decode BC7 texture: {exc}") from exc

    expected_pixels = width * height * 4
    if len(original_bgra) != expected_pixels or len(edited_bgra) != expected_pixels:
        raise DdsAlphaPreservationError("BC7 decoder returned an unexpected pixel count")

    try:
        source_image = Image.frombytes(
            "RGBA", (width, height), original_bgra, "raw", ("BGRA",)
        )
        source_alpha = source_image.getchannel("A")
        edited_image = Image.frombytes(
            "RGBA", (width, height), edited_bgra, "raw", ("BGRA",)
        )
        edited_image.putalpha(source_alpha)
        rgba_pixels = edited_image.tobytes("raw", "RGBA")
        del source_image, edited_image, original_bytes, edited_bytes
        del original_blocks, edited_blocks, original_bgra, edited_bgra

        report("수정한 RGB와 원본 알파를 결합해 BC7로 재압축 중...")
        surface = ispc_texcomp.RGBASurface(
            rgba_pixels, width, height, width * 4
        )
        settings = ispc_texcomp.BC7EncSettings.from_profile("alpha_slow")
        new_blocks = ispc_texcomp.compress_blocks_bc7(surface, settings)
        del surface, settings, rgba_pixels
    except Exception as exc:
        raise DdsAlphaPreservationError(f"Could not re-encode BC7 texture: {exc}") from exc

    if len(new_blocks) != original_info.data_size:
        raise DdsAlphaPreservationError(
            "BC7 encoder returned an unexpected block-data size"
        )

    report("재압축된 BC7 알파 채널 검증 중...")
    try:
        verified_bgra = texture2ddecoder.decode_bc7(new_blocks, width, height)
        verified_image = Image.frombytes(
            "RGBA", (width, height), verified_bgra, "raw", ("BGRA",)
        )
        alpha_difference = ImageChops.difference(
            source_alpha, verified_image.getchannel("A")
        )
        histogram = alpha_difference.histogram()
        pixel_count = width * height
        mean_error = sum(value * count for value, count in enumerate(histogram)) / pixel_count
        max_error = max((value for value, count in enumerate(histogram) if count), default=0)
        del verified_bgra, verified_image, alpha_difference, histogram
    except Exception as exc:
        raise DdsAlphaPreservationError(
            f"Could not verify the re-encoded BC7 alpha channel: {exc}"
        ) from exc

    if mean_error > MAX_ALPHA_MEAN_ERROR or max_error > MAX_ALPHA_PIXEL_ERROR:
        raise DdsAlphaPreservationError(
            "BC7 encoder could not preserve the source alpha closely enough "
            f"(mean error {mean_error:.4f}, max error {max_error}); "
            "the original ZST was not changed."
        )

    staged_path = edited_path.with_name(edited_path.name + ".alpha.tmp")
    try:
        staged_path.write_bytes(original_header + bytes(new_blocks))
        os.replace(staged_path, edited_path)
    finally:
        staged_path.unlink(missing_ok=True)

    return {
        "format": "BC7_UNORM_SRGB" if original_info.dxgi_format == 99 else "BC7_UNORM",
        "width": width,
        "height": height,
        "mean_alpha_error": round(mean_error, 4),
        "max_alpha_error": max_error,
        "alpha_mean_error_limit": MAX_ALPHA_MEAN_ERROR,
        "alpha_max_error_limit": MAX_ALPHA_PIXEL_ERROR,
        "alpha_preserved": True,
    }
