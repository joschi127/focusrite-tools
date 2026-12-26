"""Start Focusrite Control 2 without a visible window, or show / hide its window again (Windows only).

Focusrite Control 2 (FC2) has no service and no tray mode: its AES70 server (used by the switcher and
`tools/lib/fc2_client.py`) only runs while the FC2 app is open in the logged-in session. Closing the window quits
the app, minimising keeps it running but leaves it in the taskbar. This launcher starts FC2 and hides its window
(`ShowWindow(SW_HIDE)`), which keeps the app and its AES70 server running without a taskbar entry. The approach is
described in brendlij/focusrite-control-service (`docs/FC2-BEHAVIOR.md`, MIT License).

Usage (install with tools/installer_windows/installer_windows.py, component "launcher"):
    fc2_headless_launcher.exe [start]   start FC2 if needed, then hide its window (default; used at logon)
    fc2_headless_launcher.exe show      show and focus the FC2 window (starts FC2 if it is not running)
    fc2_headless_launcher.exe hide      hide the FC2 window
Options:
    --exe <path>       path to "Focusrite Control 2.exe" (default: from the uninstall registry entry)
    --timeout <sec>    how long to wait for the FC2 window after starting (default 60)

Note: closing the shown window with X quits FC2 (and its AES70 server); use "hide" instead.

Shutdown helper: after "start" the launcher stays running invisibly in the session (one instance, see --no-resident).
When Windows logs off or shuts down, FC2 (a JUCE app) quits at the first WM_QUERYENDSESSION, too early for the
switcher's shutdown task (seen on audioboy 2026-12-25: FC2 gone 1 s after event 1074). The helper registers a higher
shutdown priority (SetProcessShutdownParameters), so Windows asks it before FC2, and then runs the shutdown command
(default: focusrite_switcher_noconsole.exe standalone next to this exe) while it blocks the shutdown briefly
(ShutdownBlockReasonCreate). Options: --on-shutdown "<command>", --no-resident.

The launcher itself changes nothing on the device; the shutdown command does. Standard library only (ctypes, winreg).
"""

import argparse
import csv
import ctypes
import ctypes.wintypes as wintypes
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
    if getattr(sys, "_MEIPASS", None):
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    env = clean_child_environment()
    flags = getattr(subprocess, "DETACHED_PROCESS", 0x8) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x200)
    subprocess.Popen(command, cwd=cwd, env=env, close_fds=True, creationflags=flags)


def clean_child_environment():
    """Environment for child processes without the one-file bootloader's entries (see launch_detached())."""
    env = dict(os.environ)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        env = {k: v for k, v in env.items() if not k.upper().startswith(("_MEI", "_PYI"))}
        env["PATH"] = os.pathsep.join(p for p in env.get("PATH", "").split(os.pathsep)
                                      if p and not os.path.normcase(p).startswith(os.path.normcase(meipass)))
    return env


# -- Shutdown helper ----------------------------------------------------------------------------------------

WM_DESTROY, WM_CLOSE, WM_QUERYENDSESSION, WM_ENDSESSION = 0x0002, 0x0010, 0x0011, 0x0016
SHUTDOWN_PRIORITY = 0x3FF  # highest level for applications (0x100-0x3FF): asked first at logoff/shutdown
SHUTDOWN_COMMAND_TIMEOUT = 15
LOGOFF_FLUSH_SECONDS = 1.5  # give FC2 time to send the values to the interface before it is asked to end
MUTEX_NAME = "Local\\FocusriteTools_FC2_Launcher"
DEFAULT_SHUTDOWN_COMMAND = [os.path.join(APP_DIR, "focusrite_switcher_noconsole.exe"), "standalone"]

LRESULT = ctypes.c_ssize_t
WNDPROC = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)(  # CFUNCTYPE only to allow importing on Linux
    LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH), ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR)]


ACTIVITY_LOG = os.path.join(os.environ.get("ProgramData", APP_DIR), "focusrite-tools", "switcher.log")


def write_activity(message):
    """Same activity log as the switcher (created writable for users by the installer)."""
    line = "[{}] INFO ({}): {}\n".format(time.strftime("%Y-%m-%d %H:%M:%S"), os.environ.get("USERNAME", "?"), message)
    try:
        with open(ACTIVITY_LOG, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass


def make_inprocess_switch(app_dir, profile_name="standalone"):
    """Prepare switching ``profile_name`` inside this process, or return None (no fc2 config, not paired, ...).

    Needed because Windows refuses to start new processes while the session logs off (0xC000026B,
    STATUS_DLL_INIT_FAILED_LOGOFF, seen on audioboy 2026-12-25). Config, profile and identity are loaded now; at
    logoff only the connection to FC2 (direct, host from config, normally 127.0.0.1) and one batch of writes remain.
    """
    if not getattr(sys, "frozen", False):  # running as script: use the repository modules
        tools = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        sys.path[:0] = [os.path.join(tools, "lib"), os.path.join(tools, "switcher")]
    try:
        import fc2_backend
        from switcher_config import fc2_profile, fc2_settings, get_backend, load_config
        config, _loaded = load_config(os.path.join(app_dir, "config.default.yml"), os.path.join(app_dir, "config.yml"))
        if get_backend(config) != "fc2":
            log("In-process switch not used: switcher backend is not fc2.")
            return None
        profile = fc2_profile(config, profile_name)
        identity_path, host, _wait = fc2_settings(config, app_dir)
        identity = fc2_backend.load_identity(identity_path)
    except Exception as e:
        log("In-process switch not available: {}".format(e))
        return None

    def switch():
        started = time.monotonic()
        client = fc2_backend.connect(identity, host or "127.0.0.1", 3, log=log)
        try:
            # Not forced at logoff: FC2 knows the device state here (set by us at logon), and fewer device writes have
            # a better chance before Windows removes the interface (audioboy 2026-12-25 18:20 worked unforced).
            mismatches = fc2_backend.apply_profile(client, profile, log=log, force=False)
        finally:
            client.close()
        result = "set and verified" if not mismatches else "set with {} mismatches".format(len(mismatches))
        message = "Profile '{}' {} (fc2, launcher at logoff, {} values, {:.1f} s).".format(
            profile_name, result, len(profile), time.monotonic() - started)
        write_activity(message)
        log(message)

    log("In-process switch ready: profile '{}', {} values, host {}.".format(profile_name, len(profile),
                                                                          host or "127.0.0.1"))
    return switch


def run_shutdown_helper(command, inprocess_switch=None):
    """Stay invisible in the session; on logoff/shutdown switch to standalone before FC2 quits (in this process if
    ``inprocess_switch`` is given, else by running ``command``). Blocks until logoff."""
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    user32.DefWindowProcW.restype = LRESULT
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.ShutdownBlockReasonCreate.argtypes = [wintypes.HWND, wintypes.LPCWSTR]
    if not kernel32.SetProcessShutdownParameters(SHUTDOWN_PRIORITY, 0):
        log("WARNING: SetProcessShutdownParameters failed ({}).".format(ctypes.GetLastError()))
    state = {"done": False}

    def on_end_session():
        if state["done"]:
            return
        state["done"] = True
        user32.ShutdownBlockReasonCreate(hwnd, "Switching the Focusrite interface to standalone ...")
        if inprocess_switch:
            log("Session ends: switching in-process.")
            try:
                inprocess_switch()
                # Windows asks the applications one after the other (this helper first): while we wait, FC2 does not
                # get its end-session message yet and can send the values to the interface.
                time.sleep(LOGOFF_FLUSH_SECONDS)
            except Exception as e:  # never keep Windows from shutting down
                log("ERROR: in-process switch failed: {}".format(e))
            finally:
                user32.ShutdownBlockReasonDestroy(hwnd)
            return
        log("Session ends: running {}".format(subprocess.list2cmdline(command)))
        started = time.monotonic()
        try:
            result = subprocess.run(command, cwd=os.path.dirname(command[0]) or None, env=clean_child_environment(),
                                    timeout=SHUTDOWN_COMMAND_TIMEOUT,
                                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))
            log("Shutdown command finished with exit code {} after {:.1f} s.".format(
                result.returncode, time.monotonic() - started))
        except Exception as e:  # never keep Windows from shutting down
            log("ERROR: shutdown command failed: {}".format(e))
        finally:
            user32.ShutdownBlockReasonDestroy(hwnd)

    def window_proc(hwnd_, message, wparam, lparam):
        if message == WM_QUERYENDSESSION:
            on_end_session()
            return 1  # allow the logoff/shutdown
        if message == WM_ENDSESSION:
            if wparam:
                on_end_session()
                user32.PostQuitMessage(0)
            else:
                state["done"] = False  # cancelled: switch again next time
            return 0
        if message == WM_CLOSE:
            return 0  # ignore close requests (e.g. task manager "end task" uses a different path)
        if message == WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd_, message, wparam, lparam)

    proc = WNDPROC(window_proc)  # keep a reference
    instance = kernel32.GetModuleHandleW(None)
    window_class = WNDCLASSW(lpfnWndProc=proc, hInstance=instance, lpszClassName="FocusriteToolsShutdownHelper")
    user32.RegisterClassW(ctypes.byref(window_class))
    # A hidden top-level window (message-only windows do not get WM_QUERYENDSESSION).
    hwnd = user32.CreateWindowExW(0, window_class.lpszClassName, "focusrite-tools shutdown helper", 0,
                                  0, 0, 0, 0, None, None, instance, None)
    if not hwnd:
        log("ERROR: could not create the helper window ({}).".format(ctypes.GetLastError()))
        return 1
    log("Shutdown helper active (priority 0x{:X}), command: {}".format(SHUTDOWN_PRIORITY,
                                                                      subprocess.list2cmdline(command)))
    message = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
        user32.TranslateMessage(ctypes.byref(message))
        user32.DispatchMessageW(ctypes.byref(message))
    return 0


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
        if not top_level_windows(pids, visible_only=True):
            log("No visible window (already hidden).")
            return 0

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
    parser.add_argument("--on-shutdown", help="command to run at logoff/shutdown (default: switcher standalone)")
    parser.add_argument("--no-resident", action="store_true", help="exit after hiding the window (no shutdown helper)")
    args = parser.parse_args(argv)
    if os.name != "nt":
        print("This tool only works on Windows.")
        return 1
    if args.command == "start":
        if args.no_resident:
            return start(args.exe, args.timeout)
        # Become the shutdown helper right away and start/hide FC2 in a background thread: a shutdown shortly after
        # logon must already be caught (seen on audioboy 2026-12-26: shutdown 14 s after logon, helper not yet active).
        import threading
        status = 0
        starter = threading.Thread(target=start, args=(args.exe, args.timeout), daemon=True)
        starter.start()
        import shlex
        command = shlex.split(args.on_shutdown, posix=False) if args.on_shutdown else DEFAULT_SHUTDOWN_COMMAND
        command = [c.strip('"') for c in command]
        if not os.path.exists(command[0]) and not os.path.exists(os.path.join(APP_DIR, "config.yml")):
            log("No shutdown helper: neither {} nor a switcher config found.".format(command[0]))
            starter.join()
            return status
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        mutex = kernel32.CreateMutexW(None, False, MUTEX_NAME)
        if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS: another launcher is the helper already
            log("Shutdown helper already running in this session.")
            starter.join()
            return status
        if getattr(sys, "_MEIPASS", None):
            ctypes.windll.kernel32.SetDllDirectoryW(None)  # children must not load DLLs from our _MEI folder
        inprocess = make_inprocess_switch(APP_DIR) if not args.on_shutdown else None
        try:
            return run_shutdown_helper(command, inprocess)
        finally:
            ctypes.windll.kernel32.CloseHandle(mutex)
    pids = fc2_process_ids()
    if not pids and args.command == "show":
        # Not running (e.g. closed with X): start it visibly. The logon task cannot be started again while the
        # resident shutdown helper keeps it running.
        exe = args.exe or find_fc2_exe()
        if not exe:
            log("ERROR: Focusrite Control 2 not found. Use --exe.")
            return 1
        log("show: Focusrite Control 2 is not running, starting {}".format(exe))
        launch_detached([exe] + FC2_ARGUMENTS, os.path.dirname(exe))
        return 0
    if not pids:
        log("Focusrite Control 2 is not running.")
        return 1
    count = show_windows(pids) if args.command == "show" else hide_windows(pids)
    log("{}: {} window(s).".format(args.command, count))
    return 0


if __name__ == "__main__":
    sys.exit(main())
