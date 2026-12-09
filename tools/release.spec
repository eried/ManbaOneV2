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
import re

from PyInstaller.utils.hooks import collect_dynamic_libs
from PyInstaller.utils.win32 import versioninfo as vi

REPO = os.path.dirname(SPECPATH)
FOLDER = "ManbaOne_V2.21_Tool_and_Emulator_EXPERIMENTAL"
ICON = os.path.join(REPO, "tools", "data", "manba_modder.ico")
EMULATOR_ICON = os.path.join(REPO, "emulator", "web", "favicon.ico")     # the tool's icon on blue
PATHS = [os.path.join(REPO, "tools"), os.path.join(REPO, "emulator")]
DATA = [(os.path.join(REPO, "tools", "data", name), ".")
        for name in ("manba_modder.ico", "manba_leds.png", "manba_front.png", "manba_back.png")]
DATA.append((os.path.join(REPO, "updater", "ManbaOne_V2.21.exe"), "."))
# not used: numpy, Pillow's AVIF plugin (8 MB) and OpenSSL (6 MB; hashlib has its own SHA-256)
EXCLUDED = ["numpy", "PIL._avif", "PIL.AvifImagePlugin", "ssl", "_ssl", "_hashlib"]
HIDDEN = ["bluetrum", "patches", "usb_watch", "light_fx", "jieli", "_build", "PIL.ImageTk"]

tool = Analysis([os.path.join(REPO, "tools", "manba_modder.py")], pathex=PATHS, datas=DATA,
                hiddenimports=HIDDEN + ["pad_logger", "macro_compare"], excludes=EXCLUDED)
emulator = Analysis([os.path.join(REPO, "emulator", "live.py")], pathex=PATHS,
                    datas=DATA + [(os.path.join(REPO, "emulator", "web"), "web")],
                    binaries=collect_dynamic_libs("unicorn"),
                    hiddenimports=HIDDEN + ["manba_modder", "mods", "firmware_tool", "webview"], excludes=EXCLUDED)
# only the page: the 3D model is not in the repository (a release gets it as _internal/web/model.glb)
SKIPPED = ("web/model.glb", "web/make_rig.py", ".pyc", "Lorem ipsum.txt")
# parts of Tcl/Tk no window here uses: time zones, translations, sample pictures, test and http packages
UNUSED_TK = ("_tcl_data/tzdata/", "_tcl_data/msgs/", "_tk_data/msgs/", "_tk_data/images/",
             "tcl8/8.5/tcltest", "tcl8/8.6/http")
for analysis in (tool, emulator):
    analysis.datas = [d for d in analysis.datas if not d[0].replace("\\", "/").endswith(SKIPPED)
                      and not d[0].replace("\\", "/").startswith(UNUSED_TK)]

VERSION = re.search(r'^VERSION = "([\d.]+)"', open(os.path.join(REPO, "tools", "manba_modder.py"), encoding="utf-8").read(),
                    re.M).group(1)


def properties(name, description):
    """What Windows shows for the .exe (Properties, Task Manager)."""
    numbers = tuple(int(n) for n in VERSION.split(".")) + (0,)
    strings = {"FileDescription": description, "ProductName": "Manba One V2 mod tools (EXPERIMENTAL)",
               "FileVersion": VERSION, "ProductVersion": VERSION, "OriginalFilename": name + ".exe",
               "InternalName": name, "LegalCopyright": "MIT License, github.com/eried/ManbaOneV2"}
    return vi.VSVersionInfo(
        ffi=vi.FixedFileInfo(filevers=numbers, prodvers=numbers),
        kids=[vi.StringFileInfo([vi.StringTable("040904B0", [vi.StringStruct(k, v) for k, v in strings.items()])]),
              vi.VarFileInfo([vi.VarStruct("Translation", [0x0409, 1200])])])


programs = []
for name, analysis, description, icon in (("ManbaModder", tool, "Manba One V2 Tool", ICON),
                                          ("ManbaEmulator", emulator, "Manba One V2 emulator", EMULATOR_ICON)):
    programs.append(EXE(PYZ(analysis.pure), analysis.scripts, [], exclude_binaries=True, name=name,
                        console=False, icon=icon, version=properties(name, description)))
COLLECT(*programs, tool.binaries, tool.datas, emulator.binaries, emulator.datas, name=FOLDER)
