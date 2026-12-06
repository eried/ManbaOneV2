# The release folder: the tool and the emulator, two programs sharing one set of files.
#
#     python -m PyInstaller tools\release.spec
#
# gives dist\ManbaOne_V2.21_Tool_and_Emulator_EXPERIMENTAL\ with both .exe and _internal\ (Python,
# Tk, Pillow, Unicorn, the stock updater, the emulator's web page; a release adds the 3D model
# there). A folder starts at once; a single-file .exe unpacks about 1000 files on every start
# (about 1 s).
# Then: python emulator\no_cfg.py on the emulator .exe (see no_cfg.py).

import os

from PyInstaller.utils.hooks import collect_dynamic_libs

REPO = os.path.dirname(SPECPATH)
FOLDER = "ManbaOne_V2.21_Tool_and_Emulator_EXPERIMENTAL"
ICON = os.path.join(REPO, "tools", "data", "manba_modder.ico")
PATHS = [os.path.join(REPO, "tools"), os.path.join(REPO, "emulator")]
DATA = [(os.path.join(REPO, "tools", "data", name), ".")
        for name in ("manba_modder.ico", "manba_leds.png", "manba_front.png")]
DATA.append((os.path.join(REPO, "updater", "ManbaOne_V2.21.exe"), "."))
# not used: numpy, Pillow's AVIF plugin (8 MB) and OpenSSL (6 MB; hashlib has its own SHA-256)
EXCLUDED = ["numpy", "PIL._avif", "PIL.AvifImagePlugin", "ssl", "_ssl", "_hashlib"]
HIDDEN = ["bluetrum", "patches", "usb_watch", "light_fx", "jieli", "_build", "PIL.ImageTk"]

tool = Analysis([os.path.join(REPO, "tools", "manba_modder.py")], pathex=PATHS, datas=DATA,
                hiddenimports=HIDDEN, excludes=EXCLUDED)
emulator = Analysis([os.path.join(REPO, "emulator", "live.py")], pathex=PATHS,
                    datas=DATA + [(os.path.join(REPO, "emulator", "web"), "web")],
                    binaries=collect_dynamic_libs("unicorn"),
                    hiddenimports=HIDDEN + ["manba_modder", "mods", "firmware_tool", "webview"], excludes=EXCLUDED)
# only the page: the 3D model is not in the repository (a release gets it as _internal/web/model.glb)
SKIPPED = ("web/model.glb", "web/make_rig.py", ".pyc", "Lorem ipsum.txt")
for analysis in (tool, emulator):
    analysis.datas = [d for d in analysis.datas if not d[0].replace("\\", "/").endswith(SKIPPED)]

programs = []
for name, analysis in (("ManbaModder", tool), ("ManbaEmulator", emulator)):
    programs.append(EXE(PYZ(analysis.pure), analysis.scripts, [], exclude_binaries=True, name=name,
                        console=False, icon=ICON))
COLLECT(*programs, tool.binaries, tool.datas, emulator.binaries, emulator.datas, name=FOLDER)
