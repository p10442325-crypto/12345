# ZST Editor Bridge

A small Windows-friendly bridge for editing resources stored as single-frame Zstandard files without manually extracting/repacking them.

## Status

This repository contains the first standalone implementation of the **temporary-file editor bridge**. It does not modify a ZST file in-place (that is not generally possible with ordinary Zstandard frames). It extracts to a managed temporary session, launches the configured editor, and only replaces the original ZST after explicit commit and validation.

## Requirements

- Python 3.10+
- `pip install -r requirements.txt`

## Quick start

```powershell
python -m zst_editor_bridge.cli inspect path\to\Diffuse.dds.zst
python -m zst_editor_bridge.cli edit path\to\Diffuse.dds.zst --editor "C:\Tools\DdsEditor.exe" --args "{file}"
```

The editor receives a temporary `.dds` file. Save it in the editor, return to the CLI, and choose whether to commit. The original archive is not changed merely by opening the editor.

For non-DDS resources, use `--no-dds-validation`; this checks the Zstandard stream and round-trip integrity but cannot establish that arbitrary BUF/IB/VB data is semantically valid.

## Safety model

- One Zstandard frame only; trailing bytes / concatenated frames are rejected.
- Decompressed size is capped (default 512 MiB).
- Zstandard checksum is verified when present; new frames are written with checksum and content size.
- The source archive's SHA-256 is checked again before commit to prevent overwriting concurrent changes.
- The edited payload is re-compressed to a sibling temporary file, decompressed and SHA-256 verified, then atomically replaced.
- A `.bak` copy is retained before replacement.
- Commit is explicit; closing or cancelling the editor never silently commits.

See [docs/EDITOR_BRIDGE.md](docs/EDITOR_BRIDGE.md) for the architecture and integration notes.
