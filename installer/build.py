"""Build WinFall-Setup.exe from source (runs on Windows, macOS or Linux).

    python installer/build.py                     # -> dist/WinFall-Setup.exe
    python installer/build.py --sign-cmd "..."    # sign WinFall.exe, Uninstall.exe and the setup

Steps:
 1. compile launcher.c, setup.c, uninstall.c for Windows x64 with Zig (pip install ziglang)
 2. download a portable CPython 3.12 for Windows (python-build-standalone, includes Tk)
 3. download the Windows wheels of WinFall's dependencies and unpack them into it
 4. copy the winfall package, precompile it, zip the folder
 5. append the zip to setup.exe:  [setup.exe][payload.zip][u64 size]["WFPAYLD1"]

--sign-cmd is run once per file with {file} replaced, for example with Azure Artifact Signing
or a certificate: 'signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 /a "{file}"'.
Signing the setup last is safe: setup.exe finds its payload before the signature.
"""

from __future__ import annotations

import argparse
import compileall
import shutil
import struct
import subprocess
import sys
import tarfile
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PY_URL = ("https://releases.astral.sh/github/python-build-standalone/releases/download/20260718/"
          "cpython-3.12.13%2B20260718-x86_64-pc-windows-msvc-install_only_stripped.tar.gz")
WHEELS = ["httpx>=0.27,<1", "mss>=9,<11", "pillow", "sounddevice>=0.4.6", "keyring>=24", "pystray>=0.19",
          "uiautomation>=2.0.18", "customtkinter>=5.2", "webrtcvad-wheels>=2.0.14", "pywin32-ctypes",
          "darkdetect", "packaging"]
LINUX_ONLY = ("jeepney", "secretstorage", "python_xlib", "cryptography")
PRUNE = ["include", "libs", "Scripts", "Lib/idlelib", "Lib/test", "Lib/ensurepip", "Lib/turtledemo",
         "Lib/tkinter/test"]


def run(cmd, **kw):
    print("  $", " ".join(map(str, cmd)))
    subprocess.run(cmd, check=True, **kw)


def compile_exes(out: Path) -> None:
    zig = [sys.executable, "-m", "ziglang", "cc", "-target", "x86_64-windows-gnu", "-O2", "-s", "-municode",
           "-Wl,--subsystem,windows"]
    libs = ["-lole32", "-lshell32", "-luuid", "-ladvapi32", "-luser32", "-lgdi32"]
    for name in ("launcher", "setup", "uninstall"):
        run(zig + ["-o", str(out / f"{name}.exe"), str(HERE / f"{name}.c"), str(HERE / f"{name}.rc")] + libs,
            cwd=HERE)


def check(setup: Path) -> None:
    """Read the payload back exactly as setup.c does (after any signature and its padding)."""
    b = setup.read_bytes()
    size = len(b)
    pe = struct.unpack_from("<I", b, 0x3C)[0]
    magic = struct.unpack_from("<H", b, pe + 24)[0]
    dirs = pe + 24 + (112 if magic == 0x20B else 96)
    so, ss = struct.unpack_from("<II", b, dirs + 32)
    if so and so + ss == size:
        size = so
    for skip in range(17):
        if b[size - skip - 8:size - skip] == b"WFPAYLD1":
            size -= skip
            break
        if b[size - skip - 1] != 0:
            raise SystemExit("payload footer not found: the setup would not install")
    n = struct.unpack_from("<Q", b, size - 16)[0]
    with zipfile.ZipFile(__import__("io").BytesIO(b[size - 16 - n:size - 16])) as z:
        if z.testzip() is not None or "WinFall.exe" not in z.namelist():
            raise SystemExit("payload is damaged")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "dist"))
    ap.add_argument("--sign-cmd", default="")
    ap.add_argument("--python-archive", default="", help="use this downloaded Python .tar.gz instead")
    a = ap.parse_args()
    out = Path(a.out)
    work = out / "build"
    stage = work / "WinFall"
    shutil.rmtree(work, ignore_errors=True)
    stage.mkdir(parents=True)

    def sign(f: Path) -> None:
        if a.sign_cmd:
            run(a.sign_cmd.replace("{file}", str(f)), shell=True)

    print("1. Windows programs")
    compile_exes(work)
    shutil.copy(work / "launcher.exe", stage / "WinFall.exe")
    shutil.copy(work / "uninstall.exe", stage / "Uninstall.exe")
    sign(stage / "WinFall.exe")
    sign(stage / "Uninstall.exe")

    print("2. Portable Python")
    tgz = work / "python.tar.gz"
    if a.python_archive:
        shutil.copy(a.python_archive, tgz)
    else:
        req = urllib.request.Request(PY_URL, headers={"User-Agent": "Mozilla/5.0 WinFall-build"})
        with urllib.request.urlopen(req) as r, open(tgz, "wb") as f:
            shutil.copyfileobj(r, f)
    with tarfile.open(tgz) as tf:
        tf.extractall(work, filter="data")
    (work / "python").rename(stage / "runtime")
    rt = stage / "runtime"
    for pth in PRUNE:
        shutil.rmtree(rt / pth, ignore_errors=True)
    sp = rt / "Lib" / "site-packages"
    for old in sp.glob("pip*"):
        shutil.rmtree(old, ignore_errors=True)

    print("3. Windows wheels")
    wheels = work / "wheels"
    run([sys.executable, "-m", "pip", "download", "-q", "--platform", "win_amd64", "--python-version", "3.12",
         "--implementation", "cp", "--only-binary=:all:", "-d", str(wheels)] + WHEELS)
    for w in sorted(wheels.glob("*.whl")):
        if w.name.lower().startswith(LINUX_ONLY):
            continue
        with zipfile.ZipFile(w) as z:
            z.extractall(sp)
    for data in sp.glob("*.data"):
        shutil.rmtree(data, ignore_errors=True)

    print("4. WinFall")
    shutil.copytree(ROOT / "winfall", sp / "winfall", ignore=shutil.ignore_patterns("__pycache__"))
    compileall.compile_dir(str(sp), quiet=1, workers=0,
                           invalidation_mode=compileall.py_compile.PycInvalidationMode.UNCHECKED_HASH)
    payload = work / "payload.zip"
    with zipfile.ZipFile(payload, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for f in sorted(stage.rglob("*")):
            if f.is_file():
                z.write(f, f.relative_to(stage).as_posix())

    print("5. WinFall-Setup.exe")
    from winfall import __version__  # noqa: E402

    setup = out / "WinFall-Setup.exe"  # same name every release: the download link never changes
    data = payload.read_bytes()
    setup.write_bytes((work / "setup.exe").read_bytes() + data + struct.pack("<Q", len(data)) + b"WFPAYLD1")
    sign(setup)
    check(setup)
    print(f"Built {setup} ({setup.stat().st_size / 1e6:.1f} MB)")
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
    sys.exit(main())
