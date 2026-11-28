# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for the Doklady Import connector (one-file windowed exe).

Build from the repository root::

    uv run pyinstaller packaging/DokladyImport.spec --noconfirm
"""

from pathlib import Path

block_cipher = None

root = Path(SPECPATH).parent  # client/

a = Analysis(
    [str(root / "src" / "doklady_import" / "__main__.py")],
    pathex=[str(root / "src")],
    binaries=[],
    datas=[(str(root / "src" / "doklady_import" / "locales"), "doklady_import/locales")],
    hiddenimports=["pystray._win32"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter.tests"],
    win_no_prefer_redirects=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="DokladyImport",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    icon=str(root / "packaging" / "icon.ico"),
)
