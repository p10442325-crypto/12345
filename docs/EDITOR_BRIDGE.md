# Editor Bridge design

## Scope and non-goal

Ordinary Zstandard frames are not random-access editable. Changing bytes in a compressed frame generally requires decoding and re-encoding the frame. This bridge hides that work from the user; it does not promise zero temporary files.

## Data flow

1. Resolve the source `.zst` archive and record its SHA-256.
2. Decode one bounded Zstandard frame into a per-session temporary directory.
3. Launch the editor with the temporary payload path.
4. Wait for the editor process to exit (CLI MVP) and ask for explicit commit.
5. Validate the payload (basic DDS header validation when selected).
6. Compress to a sibling staging file with checksum and content size.
7. Decode the staged archive and compare SHA-256 and byte count with the edited payload.
8. Re-check the original archive hash; if it changed, abort.
9. Copy a `.bak` backup and atomically replace the original archive.
10. Remove temporary session data unless the user asked to retain it.

## Why temporary files

Most desktop editors expect a normal filesystem path and may use memory mapping, sidecar files, or save-by-rename behavior. A temporary working file is the broadest-compatible MVP. The source Mods directory remains compressed; only the managed session directory contains the decoded payload.

## Runtime compatibility

The initial implementation deliberately emits a single Zstandard frame with:
- checksum enabled
- content size enabled
- compression level 19 by default

The bridge rejects incomplete frames and trailing bytes / concatenated frames. The default decompressed payload limit is 512 MiB. Keep these constraints aligned with the consumer runtime. Do not introduce chunked or multi-frame output until the runtime loader explicitly supports it.

## Format validation

DDS validation checks the magic, base header size, pixel-format header size, and non-zero dimensions. It does not decode BCn blocks or prove that the texture is accepted by the game. BUF/IB/VB are treated as opaque binary payloads; round-trip integrity does not imply semantic validity.

## Integrating with a Tkinter application

- Add an "Open with external editor" action to the selected resource context menu.
- Add per-extension editor profiles (executable plus argument template).
- Keep an `EditSession` object alive for each active session.
- Do not commit on editor launch or on file-change notification alone. Offer an explicit "Import changes" action.
- Show source conflict, validation, backup, and commit status in the UI.
- Clean up abandoned sessions on next startup only after checking their metadata and age; never delete a session currently in use.

## Future virtual filesystem

A Dokan/WinFsp mount could expose decoded virtual files and translate write/rename/close operations back into ZST commits. This is a separate phase: applications may use memory mapping, temp-file saves, file locks, or atomic renames. The filesystem layer must implement those semantics before it can claim broad editor compatibility.
