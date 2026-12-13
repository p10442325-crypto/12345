# ZST Editor Bridge

A Windows-friendly bridge for editing resources stored as single-frame Zstandard files without manually extracting and repacking them.

## Paint.NET double-click workflow (Windows)

The recommended workflow for DDS textures is supported:

1. Install Python 3.11 or newer.
2. Keep Paint.NET installed. Its official \`paintdotnet:"<path>"\` protocol is used to open the extracted DDS.
3. Extract this repository to a folder.
4. Double-click **install_windows.bat**. This installs the bridge and its DDS codec dependencies.
5. Double-click a DDS archive such as **Diffuse.dds.zst** in Explorer.
6. Edit in Paint.NET, press Ctrl+S, and finish/close the DDS document.
7. Confirm the commit dialog. A progress window stays visible while the bridge restores BC7 alpha, validates the edited DDS, recompresses it, verifies the ZST, and creates a verified backup before replacing the original.

### BC7 alpha-channel preservation

Paint.NET may re-encode a BC7 texture with different alpha values. For supported BC7 textures, the bridge keeps the edited RGB pixels but restores the alpha channel decoded from the original DDS before it writes the ZST. It re-encodes the merged pixels to BC7 using the alpha-aware slow profile and decodes the result again to check the alpha error. Because BC7 is lossy, a few isolated texels can have a larger error even when the image-wide mean is very small; the bridge allows a maximum per-pixel error of 40 only when the image-wide mean error remains at or below 0.5. If either limit is exceeded, the commit is stopped and the original ZST is left untouched. The save dialog reports the measured mean and maximum alpha error.

Automatic alpha preservation currently supports DX10 BC7_UNORM / BC7_UNORM_SRGB 2D textures with one mip level, one array slice, and dimensions divisible by four. Other DDS formats continue through the normal edit workflow without automatic alpha restoration. BC7 recompression is lossy, so RGB data can change slightly during re-encoding.

The installer registers the .zst file association for the current Windows user only. It remembers the previous default association so that **uninstall_windows.bat** can restore it when possible. Windows may still show an “Open with” confirmation; choose **ZST Editor Bridge (Paint.NET)**.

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
- The edited payload is re-compressed to a sibling temporary file, decompressed and SHA-256 verified, checked against the runtime's 512 MiB compressed-file limit, then atomically replaced.
- A verified backup named `<original filename>.bak` (or `.bak.1`, `.bak.2`, etc.) is written beside the source before replacement. The original ZST is not replaced unless the backup exists and its SHA-256 matches the original.
- Commit is explicit; opening Paint.NET never silently commits.
- Temporary decoded DDS data and the original BC7 alpha source are kept under the current user's local application data folder for the edit session.

See docs/EDITOR_BRIDGE.md for architecture and recovery notes.
