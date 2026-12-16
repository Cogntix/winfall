/* Uninstall.exe: removes WinFall (shortcuts, the Installed apps entry, the app
   folder) and, if the user wants, their settings and logs. */
#include "common.h"

static void remove_link(REFKNOWNFOLDERID id) {
    wchar_t folder[BIG], lnk[BIG];
    if (known_folder(id, folder, BIG)) {
        swprintf(lnk, BIG, L"%ls\\WinFall.lnk", folder);
        DeleteFileW(lnk);
    }
}

int WINAPI wWinMain(HINSTANCE inst, HINSTANCE prev, PWSTR args, int show) {
    (void)inst; (void)prev; (void)args; (void)show;
    CoInitializeEx(NULL, COINIT_APARTMENTTHREADED);
    if (MessageBoxW(NULL, L"Remove WinFall from this PC?", L"Uninstall WinFall", MB_OKCANCEL | MB_ICONQUESTION) !=
        IDOK)
        return 0;
    if (app_running()) {
        MessageBoxW(NULL,
                    L"WinFall is running. Quit it first (right-click its tray icon and choose Quit WinFall), then "
                    L"uninstall again.",
                    L"Uninstall WinFall", MB_OK | MB_ICONINFORMATION);
        return 1;
    }
    int wipe = MessageBoxW(NULL,
                           L"Also delete your WinFall settings and logs?\n\n"
                           L"Choose No to keep them for a future install. Saved API keys stay in Windows "
                           L"Credential Manager either way.",
                           L"Uninstall WinFall", MB_YESNO | MB_ICONQUESTION) == IDYES;

    remove_link(&FOLDERID_Programs);
    remove_link(&FOLDERID_Desktop);
    remove_link(&FOLDERID_Startup);
    RegDeleteTreeW(HKEY_CURRENT_USER, UNINSTALL_KEY);
    RegDeleteKeyValueW(HKEY_CURRENT_USER, L"Software\\Microsoft\\Windows\\CurrentVersion\\Run", L"WinFall");
    SHChangeNotify(SHCNE_ASSOCCHANGED, SHCNF_IDLIST, NULL, NULL);

    wchar_t dir[BIG], cmd[BIG * 2], extra[BIG] = L"";
    self_dir(dir, BIG);
    if (wipe) {
        wchar_t roaming[BIG], local[BIG];
        if (GetEnvironmentVariableW(L"APPDATA", roaming, BIG) && GetEnvironmentVariableW(L"LOCALAPPDATA", local, BIG))
            swprintf(extra, BIG, L" & rmdir /s /q \"%ls\\WinFall\" & rmdir /s /q \"%ls\\WinFall\"", roaming, local);
    }
    MessageBoxW(NULL, L"WinFall was removed.", L"Uninstall WinFall", MB_OK | MB_ICONINFORMATION);
    /* This exe lives in the folder being deleted: delete it after we exit. */
    swprintf(cmd, BIG * 2, L"cmd.exe /c ping 127.0.0.1 -n 3 > nul & rmdir /s /q \"%ls\"%ls", dir, extra);
    run_hidden(cmd, 0);
    CoUninitialize();
    return 0;
}
