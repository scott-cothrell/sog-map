# PyInstaller build recipe for the SOG System Map desktop application.
from pathlib import Path

root = Path(SPECPATH)
sde_dir = root / "gts" / "eve-online-static-data-3772124-jsonl"

a = Analysis(
    [str(root / "gts" / "ui" / "map_demo.py")],
    pathex=[str(root)],
    binaries=[],
    datas=[(str(sde_dir), "eve-online-static-data-3772124-jsonl")],
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="SOG System Map",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="SOG System Map",
)
