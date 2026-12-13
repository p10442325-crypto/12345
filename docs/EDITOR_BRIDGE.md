# Editor Bridge design

## Paint.NET double-click integration

On Windows, install the package with install_windows.bat. The installer registers a per-user .zst open command that invokes this package through pythonw.exe, avoiding a console window for normal Explorer double-clicks.

For a DDS-based archive, the bridge:

1. Records the source archive SHA-256 and extracts one bounded Zstandard frame.
2. Checks the basic DDS header before opening an editor.
3. For supported BC7 textures, stores an untouched copy of the original DDS as the alpha-channel source.
4. Opens the temporary .dds using Paint.NET's officially supported paintdotnet:"<path>" protocol.
5. Displays a confirmation dialog. The user must save in Paint.NET before confirming.
6. For supported BC7 textures, decodes the original and edited BC7 blocks, merges edited RGB with original alpha, re-encodes BC7 using the alpha-aware slow profile, and verifies the resulting alpha error before continuing.
7. Re-compresses the edited payload into one checksummed, content-sized Zstandard frame.
8. Verifies a byte-for-byte round trip, enforces the runtime's compressed-file size limit, checks for concurrent source changes, verifies a .bak backup, and atomically replaces the source. A visible progress window reports each stage.

Paint.NET may already be running. Its protocol opens the requested image in the existing instance. Therefore the bridge deliberately uses an explicit “saved and ready to import?” dialog instead of assuming the short-lived protocol launcher process represents the editor's lifetime. Save the DDS with Ctrl+S before confirming.

BC7 alpha preservation currently supports DX10 BC7_UNORM / BC7_UNORM_SRGB 2D textures with one mip level, one array slice, and dimensions divisible by four. It uses the texture2ddecoder package to decode BC7 and ispc-texcomp to re-encode BC7. If the edited DDS changes dimensions or format, dependencies are missing, or the alpha verification exceeds either threshold (mean error 0.5 or maximum per-pixel error 40), the commit stops and the original ZST remains untouched. These are lossy-codec tolerances, not a claim of bit-exact alpha preservation. Other DDS formats use the existing workflow without alpha restoration.

Run uninstall_windows.bat to remove the association and restore the previous default when one was recorded. The Python package is left installed so any running session is not interrupted; remove it separately with py -3 -m pip uninstall zst-editor-bridge.

## Other editors / CLI

The generic edit command still supports editors launched with a normal executable path and an argument template containing {file}. The caller waits for that editor process and then explicitly chooses whether to commit.

## Scope and non-goal

Ordinary Zstandard frames are not random-access editable. Editing decodes to a managed temporary file and recompresses on import; it does not edit compressed bytes in place.

## Safety model

- One Zstandard frame only; trailing bytes / concatenated frames are rejected.
- Decompressed size is capped (default 512 MiB).
- New frames are written with checksum and content size.
- The original archive SHA-256 is checked before replacement.
- The edited payload is round-trip verified before replacement.
- A .bak copy is hash-verified before replacement. The compressed output must also remain within the runtime's 512 MiB compressed-file limit.
- DDS validation checks the magic, base header size, pixel-format header size, and non-zero dimensions. Format-specific BC7 alpha preservation additionally checks DX10 metadata, dimensions, mip count, array size, and encoded block-data size. It does not prove that the game accepts the resulting texture.
- Non-DDS resources remain opaque binary payloads unless a format-specific validator is added.

## Windows file association notes

The registry entries are written under HKEY_CURRENT_USER only and do not require administrator rights. The previous .zst default is saved and restored by the uninstall command when available. Windows protected default-app settings can still display an Open with prompt; select the bridge when asked.

The .zst extension is shared by many kinds of Zstandard data. The Paint.NET workflow therefore validates the decompressed payload as DDS before launching Paint.NET. A non-DDS archive is rejected and left untouched.
