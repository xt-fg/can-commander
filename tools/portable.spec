# Build the GUI only; external bridge files are staged by build_portable.py.
from pathlib import Path

root = Path(SPECPATH).resolve().parent
a = Analysis(
    [str(root / 'main.py')],
    pathex=[str(root)],
    binaries=[],
    datas=[(str(root / 'assets' / 'can.ico'), 'assets')],
    hiddenimports=[],
    hookspath=[],
    runtime_hooks=[],
    excludes=['PySide6.QtWebEngineCore', 'PySide6.QtWebEngineWidgets', 'PySide6.QtWebEngineQuick',
              'PySide6.QtQml', 'PySide6.QtQuick', 'PySide6.QtQuickWidgets', 'PySide6.QtDesigner',
              'PySide6.QtPdf', 'PySide6.QtPdfWidgets', 'PySide6.QtMultimedia',
              'PySide6.QtMultimediaWidgets', 'PySide6.QtSql', 'PySide6.QtTest',
              'PySide6.QtOpenGL', 'PySide6.QtNetwork', 'tkinter'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name='CANCommander',
          debug=False, strip=False, upx=False, console=False,
          icon=str(root / 'assets' / 'can.ico'))
coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name='CANCommander')
