# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller recipe for QQ Bots Launcher (Windows one-dir build)."""

from pathlib import Path

desktop = Path(SPECPATH)
resources = desktop / "resources"

a = Analysis(
    [str(desktop / "main.py")],
    pathex=[str(desktop)],
    binaries=[],
    datas=[(str(resources), "resources")],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter"],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="QQ Bots Launcher",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(resources / "icon.ico"),
    version=str(desktop / "version_info.txt"),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="QQ Bots Launcher",
)
