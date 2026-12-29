# -*- mode: python ; coding: utf-8 -*-
a = Analysis(
    ['main.py'],
    pathex=[],
    excludes=['pandas', 'PyQt6', 'unittest', 'pydoc'],
    optimize=1,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name='DesktopPet',
    console=False,
    upx=False,            # packed exes start slower and upset antivirus tools
    icon=['app.ico'],
)
