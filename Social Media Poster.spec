# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import copy_metadata

# Файлы перечислены поимённо, а не каталогами: приложению нужны только
# шрифты и DLL, лицензионные тексты кладём рядом для соблюдения лицензий.
datas = [
    ('settings/settings.json', '.'),
    ('icon256.png', '.'),
    ('font/Inter/Inter_28pt-Bold.ttf', 'font/Inter'),
    ('font/Inter/OFL.txt', 'font/Inter'),
    ('font/Noto_Color_Emoji/NotoColorEmoji-Regular.ttf', 'font/Noto_Color_Emoji'),
    ('font/Noto_Color_Emoji/OFL.txt', 'font/Noto_Color_Emoji'),
    ('font/fribidi/libfribidi-0.dll', 'font/fribidi'),
    ('font/fribidi/COPYING', 'font/fribidi'),
    ('font/fribidi/SOURCE.txt', 'font/fribidi'),
]
datas += copy_metadata('magic_filter')


a = Analysis(
    ['mainwindow.py'],
    pathex=[],
    binaries=[],
    datas=datas,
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
    name='Social Media Poster',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['icon256.ico'],
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='Social Media Poster',
)
