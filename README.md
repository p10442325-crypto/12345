# ZST Editor Bridge

A Windows-friendly bridge for editing resources stored as single-frame Zstandard files without manually extracting and repacking them.

## Paint.NET double-click workflow (Windows)

The recommended workflow for DDS textures is now supported:

1. Install Python 3.10 or newer.
2. Keep Paint.NET installed. It supports DDS files and its official paintdotnet: protocol is used to open the extracted DDS.
3. Extract this repository to a folder.
4. Double-click **install_windows.bat**.
5. Double-click a DDS archive such as **Diffuse.dds.zst** in Explorer.
6. Edit in Paint.NET, press Ctrl+S, and finish/close the DDS document.
7. Confirm the commit dialog. The bridge recompresses the DDS and updates the original ZST.

The installer registers the .zst file association for the current Windows user only. It remembers the previous default association so that **uninstall_windows.bat** can restore it when possible. Windows may still show an “Open with” confirmation; choose ZST Editor Bridge (Paint.NET) and allow it to open the file.

Only .zst files whose decompressed payload is a valid basic DDS file are accepted by the Paint.NET double-click workflow. Other ZST resources are not modified by that workflow.

## Manual command-line use

Install dependencies:

    python -m pip install -r requirements.txt
    python -m pip install .

Inspect an archive:

    python -m zst_editor_bridge.cli inspect "C:\Mods\Diffuse.dds.zst"

Open a DDS archive in Paint.NET:

    python -m zst_editor_bridge.cli open "C:\Mods\Diffuse.dds.zst"

Open with another editor:

    python -m zst_editor_bridge.cli edit "C:\Mods\Diffuse.dds.zst" --editor "C:\Tools\DdsEditor.exe" --args "{file}"

For non-DDS resources, use --type binary; this checks the Zstandard stream and round-trip integrity but cannot establish that arbitrary BUF/IB/VB data is semantically valid.

## Safety model

- One Zstandard frame only; trailing bytes / concatenated frames are rejected.
- Decompressed size is capped (default 512 MiB).
- Zstandard checksum is verified when present; new frames are written with checksum and content size.
- The source archive's SHA-256 is checked again before commit to prevent overwriting concurrent changes.
- The edited payload is re-compressed to a sibling temporary file, decompressed and SHA-256 verified, then atomically replaced.
- A .bak copy is retained before replacement.
- Commit is explicit; opening Paint.NET never silently commits.
- Temporary decoded DDS data is stored under the current user's local application data folder.

See docs/EDITOR_BRIDGE.md for architecture and recovery notes.
