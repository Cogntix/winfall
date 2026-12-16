/* WinFall.exe: starts the app with the private Python next to it, no console. */
#include "common.h"

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE prev, PWSTR args, int show) {
    (void)inst; (void)prev; (void)args; (void)show;
    wchar_t dir[BIG], exe[BIG], cmd[BIG * 2];
    self_dir(dir, BIG);
    swprintf(exe, BIG, L"%ls\\runtime\\pythonw.exe", dir);
    if (!file_exists(exe)) {
        MessageBoxW(NULL, L"WinFall's files are missing. Please run WinFall-Setup.exe again.", APP_NAME,
                    MB_OK | MB_ICONERROR);
        return 1;
    }
    swprintf(cmd, BIG * 2, L"\"%ls\" -s -m winfall.gui", exe);
    /* Keep the private Python isolated from any other Python on this PC. */
    SetEnvironmentVariableW(L"PYTHONHOME", NULL);
    SetEnvironmentVariableW(L"PYTHONPATH", NULL);
    SetEnvironmentVariableW(L"PYTHONNOUSERSITE", L"1");
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof si);
    ZeroMemory(&pi, sizeof pi);
    si.cb = sizeof si;
    if (!CreateProcessW(exe, cmd, NULL, NULL, FALSE, 0, NULL, dir, &si, &pi)) {
        wchar_t msg[BIG];
        swprintf(msg, BIG, L"WinFall could not start (error %lu). Please run WinFall-Setup.exe again.",
                 GetLastError());
        MessageBoxW(NULL, msg, APP_NAME, MB_OK | MB_ICONERROR);
        return 1;
    }
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return 0;
}
