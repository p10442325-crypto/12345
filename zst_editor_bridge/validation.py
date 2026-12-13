"""Format-specific validation for editor outputs."""
from __future__ import annotations

from pathlib import Path
import struct


class PayloadValidationError(ValueError):
    pass


def validate_dds(path: Path) -> dict:
    """Validate the basic DDS container header; does not decode pixel blocks."""
    path = Path(path)
    size = path.stat().st_size
    if size < 128:
        raise PayloadValidationError("DDS is shorter than the 128-byte base header")
    with path.open("rb") as stream:
        header = stream.read(128)
    if header[:4] != b"DDS ":
        raise PayloadValidationError("Missing DDS magic")
    header_size = struct.unpack_from("<I", header, 4)[0]
    if header_size != 124:
        raise PayloadValidationError(f"Unexpected DDS header size: {header_size}")
    height, width = struct.unpack_from("<II", header, 12)
    pixel_format_size = struct.unpack_from("<I", header, 76)[0]
    if pixel_format_size != 32:
        raise PayloadValidationError("Invalid DDS pixel-format header size")
    if not width or not height:
        raise PayloadValidationError("DDS dimensions must be non-zero")
    return {"width": width, "height": height, "size": size}
