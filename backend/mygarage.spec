# PyInstaller 规格文件。用法：cd backend && pyinstaller mygarage.spec
# 产物：dist/mygarage/mygarage.exe；将 frontend/dist 目录放到 exe 同级 frontend/ 下即可。
a = Analysis(
    ['run.py'],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=[
        'uvicorn.logging', 'uvicorn.loops', 'uvicorn.loops.auto',
        'uvicorn.protocols', 'uvicorn.protocols.http.auto',
        'uvicorn.protocols.websockets.auto', 'uvicorn.lifespan',
        'uvicorn.lifespan.on',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, [],
    exclude_binaries=True,
    name='mygarage',
    console=False,
    icon=None,
)
coll = COLLECT(exe, a.binaries, a.datas, name='mygarage')
