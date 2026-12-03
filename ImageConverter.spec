# PyInstaller recipe for "Image Converter.app". Run ./build.sh rather than this directly.
# core.py imports pyperclipimg and AppKit inside functions; PyInstaller still finds them.

a = Analysis(['main.py'])
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Image Converter',
    console=False,
)
app_files = COLLECT(exe, a.binaries, a.datas, name='Image Converter')

app = BUNDLE(
    app_files,
    name='Image Converter.app',
    bundle_identifier='local.imageconverter',
    version='0.2.0',
    info_plist={
        'CFBundleDisplayName': 'Image Converter',
        'NSHighResolutionCapable': True,
        'NSRequiresAquaSystemAppearance': False,  # follow Dark Mode
    },
)
