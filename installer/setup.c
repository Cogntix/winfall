/* WinFall-Setup.exe: one-click, per-user install (no admin rights).

   The app folder is appended to this exe as a zip:
       [setup.exe][payload.zip][u64 payload size][8 bytes "WFPAYLD1"]
   Setup copies the zip to %TEMP%, unpacks it into %LOCALAPPDATA%\Programs\WinFall
   with Windows' own tar.exe (PowerShell's Expand-Archive as a fallback), adds
   Start menu and desktop shortcuts and an "Installed apps" entry, then opens WinFall. */
#include "common.h"

static const char MAGIC[8] = {'W', 'F', 'P', 'A', 'Y', 'L', 'D', '1'};

static HWND g_status;

static void status_window(void) {
    int w = 440, h = 120;
    int x = (GetSystemMetrics(SM_CXSCREEN) - w) / 2, y = (GetSystemMetrics(SM_CYSCREEN) - h) / 2;
    g_status = CreateWindowExW(WS_EX_TOPMOST | WS_EX_TOOLWINDOW, L"STATIC", L"",
                               WS_POPUP | WS_BORDER | WS_VISIBLE | SS_CENTER | SS_CENTERIMAGE, x, y, w, h, NULL, NULL,
                               GetModuleHandleW(NULL), NULL);
    NONCLIENTMETRICSW ncm;
    ZeroMemory(&ncm, sizeof ncm);
    ncm.cbSize = sizeof ncm;
    if (SystemParametersInfoW(SPI_GETNONCLIENTMETRICS, sizeof ncm, &ncm, 0)) {
        ncm.lfMessageFont.lfHeight = ncm.lfMessageFont.lfHeight * 13 / 10;
        HFONT f = CreateFontIndirectW(&ncm.lfMessageFont);
        SendMessageW(g_status, WM_SETFONT, (WPARAM)f, TRUE);
    }
    pump_messages();
}

static void status(const wchar_t *text) {
    if (g_status) {
        SetWindowTextW(g_status, text);
        UpdateWindow(g_status);
        pump_messages();
    }
}

static void fail(const wchar_t *what) {
    if (g_status) ShowWindow(g_status, SW_HIDE);
    wchar_t msg[BIG];
    swprintf(msg, BIG, L"WinFall could not be installed.\n\n%ls", what);
    MessageBoxW(NULL, msg, L"WinFall Setup", MB_OK | MB_ICONERROR);
}

/* Copy the appended zip out of this exe. */
static int write_payload(const wchar_t *out) {
    wchar_t me[BIG];
    GetModuleFileNameW(NULL, me, BIG);
    HANDLE in = CreateFileW(me, GENERIC_READ, FILE_SHARE_READ, NULL, OPEN_EXISTING, 0, NULL);
    if (in == INVALID_HANDLE_VALUE) return 0;
    LARGE_INTEGER size, pos;
    GetFileSizeEx(in, &size);
    unsigned char tail[16];
    DWORD got = 0;
    /* A code signature (Authenticode) is appended after the payload: if there is one,
       the payload ends where the signature starts. */
    {
        unsigned char hdr[512];
        pos.QuadPart = 0;
        SetFilePointerEx(in, pos, NULL, FILE_BEGIN);
        if (ReadFile(in, hdr, sizeof hdr, &got, NULL) && got == sizeof hdr) {
            DWORD pe = *(DWORD *)(hdr + 0x3C);
            if (pe + 24 + 152 <= sizeof hdr && memcmp(hdr + pe, "PE\0\0", 4) == 0) {
                WORD magic = *(WORD *)(hdr + pe + 24);
                DWORD dirs = pe + 24 + (magic == 0x20B ? 112 : 96);
                DWORD sec_off = *(DWORD *)(hdr + dirs + 4 * 8), sec_size = *(DWORD *)(hdr + dirs + 4 * 8 + 4);
                if (sec_off && (LONGLONG)sec_off + sec_size == size.QuadPart) size.QuadPart = sec_off;
            }
        }
    }
    /* Signing pads the file to an 8-byte boundary before the signature: skip up to 16 zero bytes. */
    {
        unsigned char back[48];
        pos.QuadPart = size.QuadPart - (LONGLONG)sizeof back;
        SetFilePointerEx(in, pos, NULL, FILE_BEGIN);
        if (!ReadFile(in, back, sizeof back, &got, NULL) || got != sizeof back) {
            CloseHandle(in);
            return 0;
        }
        int end = (int)sizeof back, found = 0;
        for (int skip = 0; skip <= 16 && end - skip >= 16; skip++) {
            if (memcmp(back + end - skip - 8, MAGIC, 8) == 0) {
                memcpy(tail, back + end - skip - 16, 16);
                size.QuadPart -= skip;
                found = 1;
                break;
            }
            if (back[end - skip - 1] != 0) break;  /* only zero padding may follow the payload */
        }
        if (!found) {
            CloseHandle(in);
            return 0;
        }
    }
    unsigned long long n = 0;
    memcpy(&n, tail, 8);
    if (n == 0 || n > (unsigned long long)size.QuadPart - 16) {
        CloseHandle(in);
        return 0;
    }
    pos.QuadPart = size.QuadPart - 16 - (LONGLONG)n;
    SetFilePointerEx(in, pos, NULL, FILE_BEGIN);
    HANDLE o = CreateFileW(out, GENERIC_WRITE, 0, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_TEMPORARY, NULL);
    if (o == INVALID_HANDLE_VALUE) {
        CloseHandle(in);
        return 0;
    }
    static unsigned char buf[1 << 20];
    int ok = 1;
    while (n > 0) {
        DWORD want = n > sizeof buf ? (DWORD)sizeof buf : (DWORD)n, w = 0;
        if (!ReadFile(in, buf, want, &got, NULL) || got == 0 || !WriteFile(o, buf, got, &w, NULL) || w != got) {
            ok = 0;
            break;
        }
        n -= got;
        pump_messages();
    }
    CloseHandle(o);
    CloseHandle(in);
    return ok;
}

static int make_link(const wchar_t *lnk, const wchar_t *target, const wchar_t *workdir, const wchar_t *icon,
                     const wchar_t *desc) {
    IShellLinkW *sl = NULL;
    IPersistFile *pf = NULL;
    int ok = 0;
    if (FAILED(CoCreateInstance(&CLSID_ShellLink, NULL, CLSCTX_INPROC_SERVER, &IID_IShellLinkW, (void **)&sl)))
        return 0;
    IShellLinkW_SetPath(sl, target);
    IShellLinkW_SetWorkingDirectory(sl, workdir);
    IShellLinkW_SetIconLocation(sl, icon, 0);
    IShellLinkW_SetDescription(sl, desc);
    if (SUCCEEDED(IShellLinkW_QueryInterface(sl, &IID_IPersistFile, (void **)&pf))) {
        ok = SUCCEEDED(IPersistFile_Save(pf, lnk, TRUE));
        IPersistFile_Release(pf);
    }
    IShellLinkW_Release(sl);
    return ok;
}

static void reg_str(HKEY k, const wchar_t *name, const wchar_t *val) {
    RegSetValueExW(k, name, 0, REG_SZ, (const BYTE *)val, (DWORD)((wcslen(val) + 1) * sizeof(wchar_t)));
}

static void reg_dword(HKEY k, const wchar_t *name, DWORD val) {
    RegSetValueExW(k, name, 0, REG_DWORD, (const BYTE *)&val, sizeof val);
}

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE prev, PWSTR args, int show) {
    (void)inst; (void)prev; (void)show;
    int quiet = args && wcsstr(args, L"/quiet") != NULL;
    CoInitializeEx(NULL, COINIT_APARTMENTTHREADED);

    if (app_running()) {
        MessageBoxW(NULL,
                    L"WinFall is running.\n\nQuit it first (right-click its tray icon near the clock and choose "
                    L"Quit WinFall), then run Setup again.",
                    L"WinFall Setup", MB_OK | MB_ICONINFORMATION);
        return 1;
    }
    if (!quiet &&
        MessageBoxW(NULL,
                    L"Install WinFall by Cogntix LLC on this PC?\n\n"
                    L"WinFall is a hands-free voice and screen assistant: just talk, and it looks at your screen and "
                    L"uses your mouse and keyboard for you. It installs for your Windows account only and needs no "
                    L"admin rights.",
                    L"WinFall Setup \u00b7 Cogntix LLC", MB_OKCANCEL | MB_ICONINFORMATION) != IDOK)
        return 0;

    wchar_t local[BIG], dir[BIG], tmp[BIG], zip[BIG], cmd[BIG * 2], sys[MAX_PATH];
    if (!GetEnvironmentVariableW(L"LOCALAPPDATA", local, BIG)) {
        fail(L"Your user folder could not be found.");
        return 1;
    }
    swprintf(dir, BIG, L"%ls\\Programs\\WinFall", local);
    GetTempPathW(BIG, tmp);
    swprintf(zip, BIG, L"%lsWinFall-setup-%lu.zip", tmp, GetCurrentProcessId());

    status_window();
    status(L"Preparing WinFall…");
    if (!write_payload(zip)) {
        fail(L"This setup file is damaged or incomplete. Please download it again.");
        return 1;
    }

    /* Upgrade: remove the old app files (settings and keys are kept elsewhere). */
    wchar_t old[BIG];
    swprintf(old, BIG, L"%ls\\runtime", dir);
    if (GetFileAttributesW(old) != INVALID_FILE_ATTRIBUTES) {
        status(L"Removing the previous version…");
        swprintf(cmd, BIG * 2, L"cmd.exe /c rmdir /s /q \"%ls\"", old);
        run_hidden(cmd, 1);
    }
    SHCreateDirectoryExW(NULL, dir, NULL);

    status(L"Installing WinFall…  this takes under a minute");
    GetSystemDirectoryW(sys, MAX_PATH);
    swprintf(cmd, BIG * 2, L"\"%ls\\tar.exe\" -xf \"%ls\" -C \"%ls\"", sys, zip, dir);
    long code = run_hidden(cmd, 1);
    wchar_t app[BIG];
    swprintf(app, BIG, L"%ls\\WinFall.exe", dir);
    swprintf(old, BIG, L"%ls\\runtime\\pythonw.exe", dir);
    if (code != 0 || !file_exists(app) || !file_exists(old)) {
        status(L"Installing WinFall (slower method)…");
        swprintf(cmd, BIG * 2,
                 L"powershell.exe -NoProfile -NonInteractive -Command \"Expand-Archive -LiteralPath '%ls' "
                 L"-DestinationPath '%ls' -Force\"",
                 zip, dir);
        run_hidden(cmd, 1);
    }
    DeleteFileW(zip);
    if (!file_exists(app) || !file_exists(old)) {
        fail(L"The files could not be unpacked. Check that you have free disk space (about 250 MB), then try "
             L"again. If your antivirus quarantined a file, allow WinFall and try again.");
        return 1;
    }

    status(L"Adding shortcuts…");
    wchar_t icon[BIG], folder[BIG], lnk[BIG], uninst[BIG];
    swprintf(icon, BIG, L"%ls\\WinFall.exe", dir);
    swprintf(uninst, BIG, L"%ls\\Uninstall.exe", dir);
    if (known_folder(&FOLDERID_Programs, folder, BIG)) {
        swprintf(lnk, BIG, L"%ls\\WinFall.lnk", folder);
        make_link(lnk, app, dir, icon, L"WinFall: talk, it clicks");
    }
    if (known_folder(&FOLDERID_Desktop, folder, BIG)) {
        swprintf(lnk, BIG, L"%ls\\WinFall.lnk", folder);
        make_link(lnk, app, dir, icon, L"WinFall: talk, it clicks");
    }

    HKEY k;
    if (RegCreateKeyExW(HKEY_CURRENT_USER, UNINSTALL_KEY, 0, NULL, 0, KEY_WRITE, NULL, &k, NULL) == ERROR_SUCCESS) {
        wchar_t q[BIG];
        reg_str(k, L"DisplayName", APP_NAME);
        reg_str(k, L"DisplayVersion", APP_VERSION);
        reg_str(k, L"Publisher", APP_PUBLISHER);
        reg_str(k, L"DisplayIcon", icon);
        reg_str(k, L"InstallLocation", dir);
        swprintf(q, BIG, L"\"%ls\"", uninst);
        reg_str(k, L"UninstallString", q);
        reg_dword(k, L"NoModify", 1);
        reg_dword(k, L"NoRepair", 1);
        reg_dword(k, L"EstimatedSize", 230 * 1024);
        RegCloseKey(k);
    }
    SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, NULL, NULL);

    ShowWindow(g_status, SW_HIDE);
    if (!quiet)
        MessageBoxW(NULL,
                    L"WinFall is installed.\n\n"
                    L"It opens now. Look for the round WinFall button at the top of your screen (drag it anywhere).\n\n"
                    L"\u2022 Just talk: say what you want\n"
                    L"\u2022 Say \u201cstop\u201d or press Esc twice to stop it",
                    L"WinFall Setup", MB_OK | MB_ICONINFORMATION);
    ShellExecuteW(NULL, L"open", app, NULL, dir, SW_SHOWNORMAL);
    CoUninitialize();
    return 0;
}
