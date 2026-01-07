# -*- mode: python ; coding: utf-8 -*-

a = Analysis(
    ['EyesProtect.py'],
    pathex=[],
    binaries=[],
    datas=[('EyesProtect.ico', '.')],  # 将图标文件打包进去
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
    a.binaries,
    a.datas,
    [],
    name='EyesProtect',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon='EyesProtect.ico',  # exe 文件本身的图标
)

