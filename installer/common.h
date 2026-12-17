/* Shared helpers for WinFall's launcher, setup and uninstaller (Win32, C). */
#ifndef WINFALL_COMMON_H
#define WINFALL_COMMON_H

#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#define COBJMACROS
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <objbase.h>
#include <shlobj.h>
#include <shobjidl.h>
#include <shellapi.h>
#include <wchar.h>
#include <stdio.h>

#define APP_NAME L"WinFall"
#define APP_VERSION L"1.0.0"
#define APP_PUBLISHER L"Cogntix LLC"
#define MUTEX_NAME L"Local\\WinFall.SingleInstance"
#define UNINSTALL_KEY L"Software\\Microsoft\\Windows\\CurrentVersion\\Uninstall\\WinFall"
#define BIG 2048

static void self_dir(wchar_t *out, DWORD n) {
    GetModuleFileNameW(NULL, out, n);
    wchar_t *slash = wcsrchr(out, L'\\');
    if (slash) *slash = 0;
}

static int app_running(void) {
    HANDLE m = OpenMutexW(SYNCHRONIZE, FALSE, MUTEX_NAME);
    if (m) {
        CloseHandle(m);
        return 1;
    }
    return 0;
}

static void pump_messages(void) {
    MSG msg;
    while (PeekMessageW(&msg, NULL, 0, 0, PM_REMOVE)) {
        TranslateMessage(&msg);
        DispatchMessageW(&msg);
    }
}

/* Run a command line with no console window. wait=1 waits (keeping our UI alive)
   and returns the exit code; wait=0 returns 0 once started. -1 if it failed to start. */
static long run_hidden(const wchar_t *cmdline, int wait) {
    wchar_t buf[BIG * 2];
    wcsncpy(buf, cmdline, BIG * 2 - 1);
    buf[BIG * 2 - 1] = 0;
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof si);
    ZeroMemory(&pi, sizeof pi);
    si.cb = sizeof si;
    si.dwFlags = STARTF_USESHOWWINDOW;
    si.wShowWindow = SW_HIDE;
    if (!CreateProcessW(NULL, buf, NULL, NULL, FALSE, CREATE_NO_WINDOW, NULL, NULL, &si, &pi)) return -1;
    DWORD code = 0;
    if (wait) {
        for (;;) {
            DWORD r = MsgWaitForMultipleObjects(1, &pi.hProcess, FALSE, INFINITE, QS_ALLINPUT);
            if (r == WAIT_OBJECT_0) break;
            pump_messages();
        }
        GetExitCodeProcess(pi.hProcess, &code);
    }
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    return (long)code;
}

static int known_folder(REFKNOWNFOLDERID id, wchar_t *out, size_t n) {
    PWSTR p = NULL;
    if (FAILED(SHGetKnownFolderPath(id, 0, NULL, &p))) return 0;
    wcsncpy(out, p, n - 1);
    out[n - 1] = 0;
    CoTaskMemFree(p);
    return 1;
}

static int file_exists(const wchar_t *path) {
    DWORD a = GetFileAttributesW(path);
    return a != INVALID_FILE_ATTRIBUTES && !(a & FILE_ATTRIBUTE_DIRECTORY);
}

#endif
