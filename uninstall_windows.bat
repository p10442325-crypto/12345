@echo off
setlocal

echo Removing the ZST Editor Bridge .zst file association...
py -3 -m zst_editor_bridge.cli uninstall-association

echo.
echo The Python package was left installed so existing sessions are not disrupted.
echo To remove it manually, run: py -3 -m pip uninstall zst-editor-bridge
pause
