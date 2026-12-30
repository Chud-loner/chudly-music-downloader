import re
import sys

from PyInstaller.utils.hooks import collect_data_files
from PyInstaller.utils.win32.versioninfo import (
    FixedFileInfo, StringFileInfo, StringStruct, StringTable, VarFileInfo, VarStruct, VSVersionInfo)

sys.path.insert(0, SPECPATH)
from about import APP_NAME, VERSION

numbers = tuple(map(int, re.findall(r"\d+", VERSION)[:3])) + (0,)
about = VSVersionInfo(ffi=FixedFileInfo(filevers=numbers, prodvers=numbers, mask=0x3F, flags=0x2, OS=0x40004,
                                        fileType=1, subtype=0, date=(0, 0)),
                      kids=[StringFileInfo([StringTable("040904B0", [StringStruct(*pair) for pair in (
                          ("FileDescription", APP_NAME), ("FileVersion", VERSION), ("ProductName", APP_NAME),
                          ("ProductVersion", VERSION), ("OriginalFilename", APP_NAME + ".exe"))])]),
                          VarFileInfo([VarStruct("Translation", [1033, 1200])])])
a = Analysis(["app.py"], datas=collect_data_files("ytmusicapi") + [("licenses", "licenses"), ("icon.ico", ".")], hiddenimports=["downloder"],
             # setuptools comes along with Python, but only builders need it
             excludes=["tkinter", "setuptools", "_distutils_hack", "pkg_resources", "distutils", "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtPdf", "PySide6.QtOpenGL"])
a.binaries = [b for b in a.binaries if not any(x in b[0].lower() for x in ("opengl32sw", "qt6pdf", "qt6quick", "qt6qml", "qt6opengl", "virtualkeyboard", "qdirect2d", "qwebp", "qtiff", "qt6svg", "qsvg", "qoffscreen", "qminimal", "qtuiotouch",
    "\\tls\\", "networkinformation", "plugins\\styles", "qwbmp", "qgif", "qicns", "qtga"))]
def needed(name):
    """Only English is used, and the package notes are not needed."""
    name = name.lower().replace("\\", "/")
    if "locales/" in name:
        return name.endswith("en/lc_messages/base.mo")
    if ".dist-info/" in name:
        return name.endswith("/metadata")
    return not any(x in name for x in ("translations", "setuptools", "py.typed"))
a.datas = [d for d in a.datas if needed(d[0])]
exe = EXE(PYZ(a.pure), a.scripts, exclude_binaries=True, name=APP_NAME,
          console=False, upx=False, icon="icon.ico", version=about)
# A folder instead of one big file: it starts faster, and no file is over 25 MB
COLLECT(exe, a.binaries, a.datas, name=APP_NAME)
