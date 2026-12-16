# Building WinFall-Setup.exe

The installer is three small Win32 programs in C, cross-compiled with Zig
(`pip install ziglang`), plus a zip of the app folder appended to setup.exe:

    [setup.exe][payload.zip][u64 payload size]["WFPAYLD1"]

The payload holds WinFall.exe (launcher.c), Uninstall.exe (uninstall.c) and
`runtime/`: a portable CPython 3.12 for Windows (python-build-standalone, with
Tk) whose site-packages has the Windows wheels of WinFall's dependencies and
the `winfall` package. Setup installs per user to
%LOCALAPPDATA%\Programs\WinFall, adds Start menu and desktop shortcuts and an
Installed apps entry, and needs no admin rights. `WinFall-Setup.exe /quiet`
installs without questions.

    zig cc -target x86_64-windows-gnu -O2 -s -municode -Wl,--subsystem,windows \
        -o setup.exe setup.c setup.rc -lole32 -lshell32 -luuid -ladvapi32 -luser32 -lgdi32
