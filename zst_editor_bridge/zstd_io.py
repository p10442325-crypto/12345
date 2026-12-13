"""Strict single-frame Zstandard I/O helpers.

The game runtime described by the target project expects a single Zstandard
frame with a known content size and a checksum. Keep that format here.
"""
from __future__ import annotations

import hashlib
from pathlib import Path
import zstandard

DEFAULT_MAX_OUTPUT = 512 * 1024 * 1024
CHUNK_SIZE = 1024 * 1024


class ZstdFormatError(ValueError):
    """The archive is not a supported single-frame Zstandard payload."""


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(CHUNK_SIZE), b""):
            digest.update(chunk)
    return digest.hexdigest()


def decompress_to_file(
    source_zst: Path,
    output_file: Path,
    *,
    max_output_size: int = DEFAULT_MAX_OUTPUT,
) -> dict:
    """Decode exactly one frame to output_file and reject trailing/extra frames."""
    source_zst = Path(source_zst)
    output_file = Path(output_file)
    output_file.parent.mkdir(parents=True, exist_ok=True)

    decoder = zstandard.ZstdDecompressor().decompressobj()
    total = 0
    digest = hashlib.sha256()
    try:
        with source_zst.open("rb") as src, output_file.open("wb") as dst:
            while True:
                chunk = src.read(CHUNK_SIZE)
                if not chunk:
                    break
                decoded = decoder.decompress(chunk)
                if decoded:
                    total += len(decoded)
                    if total > max_output_size:
                        raise ZstdFormatError(
                            f"Decompressed data exceeds limit ({max_output_size} bytes)"
                        )
                    dst.write(decoded)
                    digest.update(decoded)
            if not decoder.eof:
                raise ZstdFormatError("Incomplete Zstandard frame")
            if decoder.unused_data:
                raise ZstdFormatError("Trailing data or multiple Zstandard frames")
    except Exception:
        output_file.unlink(missing_ok=True)
        raise

    return {"size": total, "sha256": digest.hexdigest()}


def compress_file(
    input_file: Path,
    output_zst: Path,
    *,
    level: int = 19,
    max_input_size: int = DEFAULT_MAX_OUTPUT,
) -> dict:
    """Write a checksummed, content-sized single Zstandard frame."""
    input_file = Path(input_file)
    output_zst = Path(output_zst)
    size = input_file.stat().st_size
    if size > max_input_size:
        raise ValueError(f"Input exceeds limit ({max_input_size} bytes)")
    output_zst.parent.mkdir(parents=True, exist_ok=True)
    compressor = zstandard.ZstdCompressor(
        level=level, write_checksum=True, write_content_size=True
    )
    digest = hashlib.sha256()
    try:
        with input_file.open("rb") as src, output_zst.open("wb") as dst:
            with compressor.stream_writer(dst, size=size, closefd=False) as writer:
                while True:
                    chunk = src.read(CHUNK_SIZE)
                    if not chunk:
                        break
                    digest.update(chunk)
                    writer.write(chunk)
    except Exception:
        output_zst.unlink(missing_ok=True)
        raise
    return {"size": size, "sha256": digest.hexdigest()}


def verify_round_trip(source_file: Path, archive_file: Path) -> dict:
    """Verify the newly written archive restores byte-for-byte to source_file."""
    import tempfile

    with tempfile.TemporaryDirectory(prefix="zst-verify-") as temp_dir:
        restored = Path(temp_dir) / "restored.bin"
        result = decompress_to_file(archive_file, restored)
        expected_hash = sha256_file(source_file)
        if result["sha256"] != expected_hash:
            raise ZstdFormatError("Round-trip SHA-256 mismatch")
        if restored.stat().st_size != Path(source_file).stat().st_size:
            raise ZstdFormatError("Round-trip size mismatch")
        return result


def inspect_archive(source_zst: Path, *, max_output_size: int = DEFAULT_MAX_OUTPUT) -> dict:
    """Inspect by decoding to a disposable temporary file (bounded)."""
    import tempfile

    with tempfile.TemporaryDirectory(prefix="zst-inspect-") as temp_dir:
        return decompress_to_file(
            source_zst, Path(temp_dir) / "payload.bin",
            max_output_size=max_output_size,
        )
