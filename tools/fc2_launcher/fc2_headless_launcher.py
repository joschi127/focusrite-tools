"""Start Focusrite Control 2 without a visible window, or show / hide its window again (Windows only).

Focusrite Control 2 (FC2) has no service and no tray mode: its AES70 server (used by the switcher and
`tools/lib/fc2_client.py`) only runs while the FC2 app is open in the logged-in session. Closing the window quits
the app, minimising keeps it running but leaves it in the taskbar. This launcher starts FC2 and hides its window
(`ShowWindow(SW_HIDE)`), which keeps the app and its AES70 server running without a taskbar entry. The approach is
described in brendlij/focusrite-control-service (`docs/FC2-BEHAVIOR.md`, MIT License).

Usage (install with tools/installer_windows/installer_windows.py, component "launcher"):
    fc2_headless_launcher.exe [start]   start FC2 if needed, then hide its window (default; used at logon)
    fc2_headless_launcher.exe show      show and focus the FC2 window
    fc2_headless_launcher.exe hide      hide the FC2 window
Options:
    --exe <path>       path to "Focusrite Control 2.exe" (default: from the uninstall registry entry)
    --timeout <sec>    how long to wait for the FC2 window after starting (default 60)

Note: closing the shown window with X quits FC2 (and its AES70 server); use "hide" instead.
Changes nothing on the device. Uses only the Python standard library (ctypes, winreg).
"""

import argparse
import csv
import ctypes
import io
import os
import subprocess
import sys
import time

FC2_EXE_NAME = "Focusrite Control 2.exe"
FC2_ARGUMENTS = ["--bypass-updater", "--skip-first-update-check"]  # no update dialogs behind a hidden window
UNINSTALL_KEYS = [
    r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
    r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall",
]
FALLBACK_DIRS = [
    os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Focusrite", "Focusrite Control 2"),
    os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Focusrite Control 2"),
]
SW_HIDE, SW_SHOW, SW_RESTORE = 0, 5, 9
# FC2 may show its window again while it initialises; keep hiding it for this long after it first appeared.
HIDE_SETTLE_SECONDS = 15

APP_DIR = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
LOG_FILE_PATH = os.path.join(os.environ.get("LOCALAPPDATA", APP_DIR), "focusrite-tools", "fc2_headless_launcher.log")


def log(message):
    line = "[{}] {}".format(time.strftime("%Y-%m-%d %H:%M:%S"), message)
    print(line)
    try:
        os.makedirs(os.path.dirname(LOG_FILE_PATH), exist_ok=True)
        with open(LOG_FILE_PATH, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except OSError:
        pass


def find_fc2_exe():
    """Locate "Focusrite Control 2.exe" via the uninstall registry entry (InstallLocation) or known folders."""
    import winreg
    for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for key_path in UNINSTALL_KEYS:
            try:
                key = winreg.OpenKey(root, key_path)
            except OSError:
                continue
            with key:
                for i in range(winreg.QueryInfoKey(key)[0]):
                    try:
                        with winreg.OpenKey(key, winreg.EnumKey(key, i)) as sub:
                            name = winreg.QueryValueEx(sub, "DisplayName")[0]
                            if not str(name).startswith("Focusrite Control 2"):
                                continue
                            location = winreg.QueryValueEx(sub, "InstallLocation")[0]
                    except OSError:
                        continue
                    candidate = os.path.join(location, FC2_EXE_NAME)
                    if os.path.exists(candidate):
                        return candidate
    for folder in FALLBACK_DIRS:
        candidate = os.path.join(folder, FC2_EXE_NAME)
        if os.path.exists(candidate):
            return candidate
    return None


def fc2_process_ids():
    """PIDs of running FC2 processes in this session (via tasklist, no extra dependencies)."""
    output = subprocess.run(
        ["tasklist", "/FI", "IMAGENAME eq {}".format(FC2_EXE_NAME), "/FO", "CSV", "/NH"],
        capture_output=True, text=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout
    pids = []
    for row in csv.reader(io.StringIO(output)):
        if len(row) > 1 and row[0].lower() == FC2_EXE_NAME.lower():
            pids.append(int(row[1]))
    return pids


def window_title(hwnd):
    user32 = ctypes.windll.user32
    buffer = ctypes.create_unicode_buffer(user32.GetWindowTextLengthW(hwnd) + 1)
    user32.GetWindowTextW(hwnd, buffer, len(buffer))
    return buffer.value


def top_level_windows(pids, visible_only, title_prefix=None):
    """Handles of top-level windows with a title (optionally starting with ``title_prefix``) of the processes."""
    user32 = ctypes.windll.user32
    handles = []
    enum_proc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def callback(hwnd, _lparam):
        pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids and user32.GetWindowTextLengthW(hwnd) > 0:
            if (not visible_only or user32.IsWindowVisible(hwnd)) and (
                    title_prefix is None or window_title(hwnd).startswith(title_prefix)):
                handles.append(hwnd)
        return True

    user32.EnumWindows(enum_proc(callback), 0)
    return handles


def hide_windows(pids):
    windows = top_level_windows(pids, visible_only=True)
    for hwnd in windows:
        ctypes.windll.user32.ShowWindow(hwnd, SW_HIDE)
    return len(windows)


def show_windows(pids):
    user32 = ctypes.windll.user32
    # Only the main window: JUCE apps own further hidden helper windows that must stay hidden.
    windows = top_level_windows(pids, visible_only=False, title_prefix="Focusrite Control 2")
    for hwnd in windows:
        user32.ShowWindow(hwnd, SW_SHOW)
        user32.ShowWindow(hwnd, SW_RESTORE)
        user32.SetForegroundWindow(hwnd)
    return len(windows)


def launch_detached(command, cwd):
    """Start a program independent of this (PyInstaller one-file) process.

    The one-file bootloader extracts to a temporary _MEI folder and sets the DLL search directory to it. A child
    started normally inherits that and loads runtime DLLs from the folder, so the bootloader cannot delete it on exit
    ("Failed to remove temporary directory" warning that blocks until OK is clicked, seen on audioboy 2026-12-25).
    Therefore reset the DLL directory and remove the bootloader's environment entries before starting FC2.
    """
    env = dict(os.environ)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        ctypes.windll.kernel32.SetDllDirectoryW(None)
        env = {k: v for k, v in env.items() if not k.upper().startswith(("_MEI", "_PYI"))}
        env["PATH"] = os.pathsep.join(p for p in env.get("PATH", "").split(os.pathsep)
                                      if p and not os.path.normcase(p).startswith(os.path.normcase(meipass)))
    flags = getattr(subprocess, "DETACHED_PROCESS", 0x8) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
    subprocess.Popen(command, cwd=cwd, env=env, close_fds=True, creationflags=flags)


def start(exe, timeout):
    pids = fc2_process_ids()
    if not pids:
        exe = exe or find_fc2_exe()
        if not exe:
            log("ERROR: Focusrite Control 2 not found (no uninstall entry, no known folder). Use --exe.")
            return 1
        log("Starting {} {}".format(exe, " ".join(FC2_ARGUMENTS)))
        launch_detached([exe] + FC2_ARGUMENTS, os.path.dirname(exe))
    else:
        log("Focusrite Control 2 already running (PID {}), hiding its window.".format(", ".join(map(str, pids))))

    deadline = time.monotonic() + timeout
    first_hidden = None
    while time.monotonic() < deadline:
        pids = fc2_process_ids()
        if pids and hide_windows(pids):
            if first_hidden is None:
                first_hidden = time.monotonic()
                log("Window hidden.")
        if first_hidden is not None and time.monotonic() - first_hidden > HIDE_SETTLE_SECONDS:
            return 0
        time.sleep(0.5)
    if first_hidden is None:
        log("WARNING: no Focusrite Control 2 window appeared within {} s.".format(timeout))
        return 1
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description="Start Focusrite Control 2 hidden, or show/hide its window.")
    parser.add_argument("command", nargs="?", default="start", choices=["start", "show", "hide"])
    parser.add_argument("--exe", help="path to Focusrite Control 2.exe")
    parser.add_argument("--timeout", type=int, default=60)
    args = parser.parse_args(argv)
    if os.name != "nt":
        print("This tool only works on Windows.")
        return 1
    if args.command == "start":
        return start(args.exe, args.timeout)
    pids = fc2_process_ids()
    if not pids:
        log("Focusrite Control 2 is not running.")
        return 1
    count = show_windows(pids) if args.command == "show" else hide_windows(pids)
    log("{}: {} window(s).".format(args.command, count))
    return 0


if __name__ == "__main__":
    sys.exit(main())
