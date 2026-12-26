"""Installer for all focusrite-tools Windows components: install, update or uninstall single components or all.

Without parameters a small window with one checkbox per component opens (pre-selected: what is installed now);
checking installs or updates a component, unchecking uninstalls it. Everything is also available on the command
line, for scripts and remote use. Needs administrator rights (restarts itself elevated if necessary) and a Python
with the packages from requirements.txt (pywin32, PyInstaller, ...), because the executables are built on the target.

Components:
    launcher             FC2 headless launcher (fc2_headless_launcher.exe)
    launcher-autostart   logon task: start Focusrite Control 2 without a visible window
    launcher-shortcuts   Start Menu + Desktop shortcuts "Focusrite Control 2 - Show Window / Hide Window"
    switcher             Focusrite Switcher (focusrite_switcher.exe, focusrite_switcher_noconsole.exe, config)
    switcher-autostart   logon task: switch to profile "computer"
    switcher-shutdown    shutdown task (System event 1074, runs as SYSTEM): switch to profile "standalone"
    switcher-shortcuts   Start Menu + Desktop shortcuts "Focusrite - Switch to Computer / Standalone Mode"
    switcher-shutdown-shortcut  Desktop + Start Menu shortcut "Focusrite - Shut Down (Standalone Mode)" with a red
                         power icon: switch to 'standalone', wait 3 s, shut Windows down (reliable at power-off)
    notifier-off         disable the autostart of the Focusrite Notifier (tray icon of the Focusrite driver package;
                         not needed for audio, its menu only knows the legacy Focusrite Control); uninstall restores it

Command line:
    installer_windows.py                                  open the window
    installer_windows.py --list                           show which components are installed
    installer_windows.py --install launcher,switcher      install/update (sub-components need their base component)
    installer_windows.py --install all
    installer_windows.py --uninstall switcher-shutdown    uninstall single components
    installer_windows.py --uninstall-all
    installer_windows.py --switcher-backend fc2           set "backend" in config.yml (fc2 or legacy)
    installer_windows.py --pair [--qr <hex>]              pair the switcher with Focusrite Control 2
    --yes                                                 do not wait for Enter at the end

Installation folder: %ProgramFiles%\\Focusrite Tools. Uninstalling the switcher also removes the folder of the old
version-1 installer (%ProgramFiles%\\Focusrite Switcher) and its tasks and shortcuts.
"""

import argparse
import ctypes
import os
import queue
import shutil
import subprocess
import sys
import threading

REPO_DIR = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
TOOLS_DIR = os.path.join(REPO_DIR, "tools")
LIB_DIR = os.path.join(TOOLS_DIR, "lib")
BUILD_DIR = os.path.join(TOOLS_DIR, "installer_windows", "build")
PROGRAM_FILES = os.environ.get("ProgramFiles", r"C:\Program Files")
PROGRAM_DATA = os.environ.get("ProgramData", r"C:\ProgramData")
TARGET_DIR = os.path.join(PROGRAM_FILES, "Focusrite Tools")
LOG_DIR = os.path.join(PROGRAM_DATA, "focusrite-tools")  # switcher.log (kept on uninstall)
START_MENU_DIR = os.path.join(PROGRAM_DATA, "Microsoft", "Windows", "Start Menu", "Programs", "Focusrite Tools")

LAUNCHER_EXE = os.path.join(TARGET_DIR, "fc2_headless_launcher.exe")
SWITCHER_EXE = os.path.join(TARGET_DIR, "focusrite_switcher.exe")
SWITCHER_EXE_NOCONSOLE = os.path.join(TARGET_DIR, "focusrite_switcher_noconsole.exe")
SWITCHER_FILES = ["focusrite_switcher.exe", "focusrite_switcher_noconsole.exe", "config.default.yml"]

TASK_LAUNCHER = "FocusriteTools_FC2_Launcher_Logon"
TASK_SWITCHER_LOGON = "FocusriteTools_Switcher_Logon"
TASK_SWITCHER_SHUTDOWN = "FocusriteTools_Switcher_Shutdown"

# Version 1 installer (tools/switcher/install.py) - cleaned up when the switcher is (re)installed or removed.
OLD_SWITCHER_DIR = os.path.join(PROGRAM_FILES, "Focusrite Switcher")
OLD_TASKS = ["Focusrite_Switcher_Startup", "Focusrite_Switcher_Shutdown"]
OLD_START_MENU_DIR = os.path.join(PROGRAM_DATA, "Microsoft", "Windows", "Start Menu", "Programs", "Focusrite Switcher")
OLD_SHORTCUTS = ["Focusrite - Switch to Computer Mode", "Focusrite - Switch to Standalone Mode"]

LAUNCHER_SHORTCUTS = [
    ("Focusrite Control 2 - Show Window", LAUNCHER_EXE, "show", "Show the hidden Focusrite Control 2 window."),
    ("Focusrite Control 2 - Hide Window", LAUNCHER_EXE, "hide", "Hide the Focusrite Control 2 window (keeps running)."),
]
POWER_ICON = os.path.join(TARGET_DIR, "power.ico")
SHUTDOWN_SHORTCUT = ("Focusrite - Shut Down (Standalone Mode)", SWITCHER_EXE_NOCONSOLE, "shutdown",
                     "Switch the Focusrite Scarlett to 'standalone' and shut Windows down.")
SWITCHER_SHORTCUTS = [
    ("Focusrite - Switch to Computer Mode", SWITCHER_EXE_NOCONSOLE, "computer",
     "Switch the Focusrite Scarlett to the 'computer' profile."),
    ("Focusrite - Switch to Standalone Mode", SWITCHER_EXE_NOCONSOLE, "standalone",
     "Switch the Focusrite Scarlett to the 'standalone' profile."),
]

NOTIFIER_RUN_KEY = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Run"
NOTIFIER_RUN_VALUE = "Focusrite Notifier"
NOTIFIER_EXE = os.path.join(PROGRAM_FILES, "Focusrite", "Drivers", "Focusrite Notifier.exe")
NOTIFIER_BACKUP = os.path.join(TARGET_DIR, "focusrite_notifier_autostart.txt")  # original Run value

SHUTDOWN_EVENT_QUERY = (
    "<QueryList><Query Id='0' Path='System'><Select Path='System'>"
    "*[System[Provider[@Name='USER32'] and EventID=1074]]</Select></Query></QueryList>")

# PyInstaller options for the switcher (imports from tools/lib; FC2 backend needs websockets, zeroconf, nacl).
SWITCHER_HIDDEN_IMPORTS = ["fc2_client", "focusrite_client", "client_identity", "switcher_config", "fc2_backend",
                           "fc2_pairing", "_cffi_backend"]  # _cffi_backend: needed by PyNaCl, not found automatically
SWITCHER_COLLECT = ["websockets", "zeroconf"]
SWITCHER_COLLECT_ALL = ["nacl"]  # includes the libsodium binary


def log(message):
    print(message, flush=True)


# ------------------------------------------------------------------------------------------------------------
# Windows helpers
# ------------------------------------------------------------------------------------------------------------

def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_elevated():
    params = subprocess.list2cmdline([os.path.abspath(__file__)] + sys.argv[1:])
    ctypes.windll.shell32.ShellExecuteW(None, "runas", sys.executable, params, REPO_DIR, 1)


def scheduler_root():
    import win32com.client
    scheduler = win32com.client.Dispatch("Schedule.Service")
    scheduler.Connect()
    return scheduler, scheduler.GetFolder("\\")


def task_exists(name):
    try:
        scheduler_root()[1].GetTask(name)
        return True
    except Exception:
        return False


def delete_task(name):
    try:
        scheduler_root()[1].DeleteTask(name, 0)
        log(" -> task '{}' removed".format(name))
    except Exception:
        pass


def register_task(name, description, exe, arguments, trigger_type, as_system=False, delay=None, subscription=None,
                  time_limit="PT2M"):
    """Create or replace a scheduled task. trigger_type 9 = logon (any user), 0 = event (subscription)."""
    scheduler, root = scheduler_root()
    delete_task(name)
    task = scheduler.NewTask(0)
    task.RegistrationInfo.Description = description
    task.Settings.Enabled = True
    task.Settings.AllowDemandStart = True
    task.Settings.StartWhenAvailable = True
    task.Settings.DisallowStartIfOnBatteries = False
    task.Settings.StopIfGoingOnBatteries = False
    task.Settings.ExecutionTimeLimit = time_limit
    trigger = task.Triggers.Create(trigger_type)
    trigger.Enabled = True
    if delay:
        trigger.Delay = delay
    if subscription:
        trigger.Subscription = subscription
    action = task.Actions.Create(0)
    action.Path = exe
    action.Arguments = arguments
    action.WorkingDirectory = os.path.dirname(exe)
    if as_system:
        task.Principal.UserId = "SYSTEM"
        task.Principal.LogonType = 5  # service account
        task.Principal.RunLevel = 1
        root.RegisterTaskDefinition(name, task, 6, "SYSTEM", None, 5)
    else:
        task.Principal.LogonType = 3  # interactive token: runs in the logged-on user's session
        task.Principal.RunLevel = 0
        root.RegisterTaskDefinition(name, task, 6, None, None, 3)
    log(" -> task '{}' registered".format(name))


def shortcut_folders():
    import win32com.client
    desktop = win32com.client.Dispatch("WScript.Shell").SpecialFolders("Desktop")
    return [START_MENU_DIR, desktop]


def create_shortcuts(shortcuts, icon=None):
    import win32com.client
    shell = win32com.client.Dispatch("WScript.Shell")
    os.makedirs(START_MENU_DIR, exist_ok=True)
    for folder in shortcut_folders():
        for name, exe, arguments, description in shortcuts:
            link = shell.CreateShortcut(os.path.join(folder, name + ".lnk"))
            link.TargetPath = exe
            link.Arguments = arguments
            link.WorkingDirectory = os.path.dirname(exe)
            link.Description = description
            if icon:
                link.IconLocation = icon + ",0"
            link.Save()
    log(" -> shortcuts created: {}".format(", ".join(s[0] for s in shortcuts)))


def remove_shortcuts(names, folders=None):
    for folder in folders or shortcut_folders():
        for name in names:
            path = os.path.join(folder, name + ".lnk")
            if os.path.exists(path):
                os.remove(path)
                log(" -> removed {}".format(path))


def shortcuts_exist(shortcuts):
    return os.path.exists(os.path.join(START_MENU_DIR, shortcuts[0][0] + ".lnk"))


def remove_empty_dir(path):
    try:
        if os.path.isdir(path) and not os.listdir(path):
            os.rmdir(path)
    except OSError:
        pass


def build_exe(script, name, noconsole, paths=(), hidden_imports=(), collect=(), collect_all=()):
    """Build a one-file executable with PyInstaller into BUILD_DIR/dist and return its path."""
    cmd = [sys.executable, "-m", "PyInstaller", "--onefile", "--noconfirm", "--log-level", "WARN", "--name", name,
           "--distpath", os.path.join(BUILD_DIR, "dist"), "--workpath", os.path.join(BUILD_DIR, "work"),
           "--specpath", BUILD_DIR]
    if noconsole:
        cmd.append("--noconsole")
    for path in paths:
        cmd += ["--paths", path]
    for module in hidden_imports:
        cmd += ["--hidden-import", module]
    for package in collect:
        cmd += ["--collect-submodules", package]
    for package in collect_all:
        cmd += ["--collect-all", package]
    log(" -> building {}.exe ...".format(name))
    subprocess.run(cmd + [script], check=True, stdout=subprocess.DEVNULL)
    return os.path.join(BUILD_DIR, "dist", name + ".exe")


def copy_to_target(source, name=None):
    os.makedirs(TARGET_DIR, exist_ok=True)
    target = os.path.join(TARGET_DIR, name or os.path.basename(source))
    shutil.copy2(source, target)
    log(" -> copied {}".format(target))


# ------------------------------------------------------------------------------------------------------------
# Components
# ------------------------------------------------------------------------------------------------------------

def install_launcher():
    script = os.path.join(TOOLS_DIR, "fc2_launcher", "fc2_headless_launcher.py")
    # The launcher switches to 'standalone' at logoff in-process, so it bundles the switcher modules as well.
    copy_to_target(build_exe(script, "fc2_headless_launcher", True, [LIB_DIR, os.path.join(TOOLS_DIR, "switcher")],
                             SWITCHER_HIDDEN_IMPORTS, SWITCHER_COLLECT, SWITCHER_COLLECT_ALL))


def uninstall_launcher():
    if os.path.exists(LAUNCHER_EXE):
        os.remove(LAUNCHER_EXE)
        log(" -> removed {}".format(LAUNCHER_EXE))


def install_launcher_autostart():
    register_task(TASK_LAUNCHER, "focusrite-tools: start Focusrite Control 2 at logon without a visible window and "
                  "switch the Scarlett to 'standalone' at logoff/shutdown (shutdown helper).",
                  LAUNCHER_EXE, "start", 9, time_limit="PT0S")  # stays running as shutdown helper: no time limit


def install_switcher():
    script = os.path.join(TOOLS_DIR, "switcher", "focusrite_switcher.py")
    for name, noconsole in (("focusrite_switcher", False), ("focusrite_switcher_noconsole", True)):
        copy_to_target(build_exe(script, name, noconsole, [LIB_DIR, os.path.dirname(script)],
                                SWITCHER_HIDDEN_IMPORTS, SWITCHER_COLLECT, SWITCHER_COLLECT_ALL))
    copy_to_target(os.path.join(TOOLS_DIR, "switcher", "config.default.yml"))
    create_log_dir()
    cleanup_old_switcher()


def create_log_dir():
    """%ProgramData%\\focusrite-tools for switcher.log, writable for users (logon task as user, shutdown as SYSTEM)."""
    os.makedirs(LOG_DIR, exist_ok=True)
    # S-1-5-32-545 = Users (language independent); (OI)(CI)M = modify for this folder, subfolders and files
    subprocess.run(["icacls", LOG_DIR, "/grant", "*S-1-5-32-545:(OI)(CI)M"], check=True, stdout=subprocess.DEVNULL)
    log(" -> log folder {} (writable for users)".format(LOG_DIR))


def uninstall_switcher():
    for name in SWITCHER_FILES + ["power.ico"]:
        path = os.path.join(TARGET_DIR, name)
        if os.path.exists(path):
            os.remove(path)
            log(" -> removed {}".format(path))
    log(" -> kept config.yml, fc2_identity.json and error.log in {} (delete by hand if wanted)".format(TARGET_DIR))
    cleanup_old_switcher()


def cleanup_old_switcher():
    """Remove what the version-1 installer created (other folder, task and shortcut names)."""
    for name in OLD_TASKS:
        delete_task(name)
    remove_shortcuts(OLD_SHORTCUTS, [OLD_START_MENU_DIR])
    # The desktop shortcuts have the same names as the new ones: only remove those pointing to the old folder.
    import win32com.client
    shell = win32com.client.Dispatch("WScript.Shell")
    for folder in shortcut_folders()[1:]:
        for name in OLD_SHORTCUTS:
            path = os.path.join(folder, name + ".lnk")
            if os.path.exists(path) and shell.CreateShortcut(path).TargetPath.lower().startswith(OLD_SWITCHER_DIR.lower()):
                os.remove(path)
                log(" -> removed old {}".format(path))
    remove_empty_dir(OLD_START_MENU_DIR)
    if os.path.isdir(OLD_SWITCHER_DIR):
        for name in ("config.yml",):
            old = os.path.join(OLD_SWITCHER_DIR, name)
            if os.path.exists(old) and not os.path.exists(os.path.join(TARGET_DIR, name)):
                os.makedirs(TARGET_DIR, exist_ok=True)
                shutil.copy2(old, os.path.join(TARGET_DIR, name))
                log(" -> took over {} from the old installation".format(name))
        shutil.rmtree(OLD_SWITCHER_DIR, ignore_errors=True)
        log(" -> removed old folder {}".format(OLD_SWITCHER_DIR))


def install_switcher_autostart():
    # The switcher waits for Focusrite Control 2 itself (fc2.wait_seconds), a short delay is enough.
    register_task(TASK_SWITCHER_LOGON, "focusrite-tools: switch the Scarlett to the 'computer' profile at logon.",
                  SWITCHER_EXE_NOCONSOLE, "computer", 9, delay="PT5S", time_limit="PT3M")


def install_switcher_shutdown():
    register_task(TASK_SWITCHER_SHUTDOWN,
                  "focusrite-tools: switch the Scarlett to the 'standalone' profile when Windows shuts down "
                  "(best effort: Focusrite Control may already be closing).",
                  SWITCHER_EXE_NOCONSOLE, "standalone", 0, as_system=True, subscription=SHUTDOWN_EVENT_QUERY,
                  time_limit="PT1M")


def _notifier_run_value():
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, NOTIFIER_RUN_KEY, 0,
                            winreg.KEY_READ | winreg.KEY_WOW64_64KEY) as key:
            return winreg.QueryValueEx(key, NOTIFIER_RUN_VALUE)[0]
    except OSError:
        return None


def notifier_off_installed():
    return os.path.exists(NOTIFIER_BACKUP) and _notifier_run_value() is None


def install_notifier_off():
    import winreg
    value = _notifier_run_value()
    if value is None:
        log(" -> no autostart entry '{}' found (already disabled?)".format(NOTIFIER_RUN_VALUE))
        value = '"{}"'.format(NOTIFIER_EXE)
    os.makedirs(TARGET_DIR, exist_ok=True)
    if not os.path.exists(NOTIFIER_BACKUP):
        with open(NOTIFIER_BACKUP, "w", encoding="utf-8") as f:
            f.write(value)
        log(" -> backup of the autostart entry: {}".format(NOTIFIER_BACKUP))
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, NOTIFIER_RUN_KEY, 0,
                            winreg.KEY_SET_VALUE | winreg.KEY_WOW64_64KEY) as key:
            winreg.DeleteValue(key, NOTIFIER_RUN_VALUE)
        log(" -> autostart entry '{}' removed".format(NOTIFIER_RUN_VALUE))
    except FileNotFoundError:
        pass
    subprocess.run(["taskkill", "/F", "/IM", os.path.basename(NOTIFIER_EXE)], capture_output=True)
    log(" -> Focusrite Notifier stopped (start it by hand if needed: {})".format(NOTIFIER_EXE))


def uninstall_notifier_off():
    import winreg
    value = '"{}"'.format(NOTIFIER_EXE)
    if os.path.exists(NOTIFIER_BACKUP):
        with open(NOTIFIER_BACKUP, "r", encoding="utf-8") as f:
            value = f.read().strip() or value
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, NOTIFIER_RUN_KEY, 0,
                        winreg.KEY_SET_VALUE | winreg.KEY_WOW64_64KEY) as key:
        winreg.SetValueEx(key, NOTIFIER_RUN_VALUE, 0, winreg.REG_SZ, value)
    log(" -> autostart entry '{}' restored (starts at the next logon)".format(NOTIFIER_RUN_VALUE))
    if os.path.exists(NOTIFIER_BACKUP):
        os.remove(NOTIFIER_BACKUP)


def install_shutdown_shortcut():
    copy_to_target(os.path.join(TOOLS_DIR, "installer_windows", "icons", "power.ico"))
    create_shortcuts([SHUTDOWN_SHORTCUT], icon=POWER_ICON)


COMPONENTS = {
    # name: (label, base component, is_installed, install, uninstall)
    "launcher": ("FC2 headless launcher", None,
                 lambda: os.path.exists(LAUNCHER_EXE), install_launcher, uninstall_launcher),
    "launcher-autostart": ("  start Focusrite Control 2 hidden at logon", "launcher",
                           lambda: task_exists(TASK_LAUNCHER), install_launcher_autostart,
                           lambda: delete_task(TASK_LAUNCHER)),
    "launcher-shortcuts": ("  shortcuts: show / hide Focusrite Control 2", "launcher",
                           lambda: shortcuts_exist(LAUNCHER_SHORTCUTS), lambda: create_shortcuts(LAUNCHER_SHORTCUTS),
                           lambda: remove_shortcuts([s[0] for s in LAUNCHER_SHORTCUTS])),
    "switcher": ("Focusrite Switcher", None,
                 lambda: os.path.exists(SWITCHER_EXE_NOCONSOLE), install_switcher, uninstall_switcher),
    "switcher-autostart": ("  profile 'computer' at logon", "switcher",
                           lambda: task_exists(TASK_SWITCHER_LOGON), install_switcher_autostart,
                           lambda: delete_task(TASK_SWITCHER_LOGON)),
    "switcher-shutdown": ("  profile 'standalone' at shutdown", "switcher",
                          lambda: task_exists(TASK_SWITCHER_SHUTDOWN), install_switcher_shutdown,
                          lambda: delete_task(TASK_SWITCHER_SHUTDOWN)),
    "switcher-shortcuts": ("  shortcuts: computer / standalone profile", "switcher",
                           lambda: shortcuts_exist(SWITCHER_SHORTCUTS), lambda: create_shortcuts(SWITCHER_SHORTCUTS),
                           lambda: remove_shortcuts([s[0] for s in SWITCHER_SHORTCUTS])),
    "switcher-shutdown-shortcut": ("  shortcut: shut down (standalone mode), red power icon", "switcher",
                                   lambda: shortcuts_exist([SHUTDOWN_SHORTCUT]), install_shutdown_shortcut,
                                   lambda: remove_shortcuts([SHUTDOWN_SHORTCUT[0]])),
    "notifier-off": ("Disable Focusrite Notifier autostart (driver tray icon)", None,
                     notifier_off_installed, install_notifier_off, uninstall_notifier_off),
}


def installed_components():
    return {name for name, (_l, _b, is_installed, _i, _u) in COMPONENTS.items() if is_installed()}


def apply(install, uninstall):
    """Install/update ``install`` and remove ``uninstall`` (sets of component names), respecting dependencies."""
    unknown = (install | uninstall) - set(COMPONENTS)
    if unknown:
        raise ValueError("unknown component(s): {}".format(", ".join(sorted(unknown))))
    # Removing a base component removes its sub-components; installing a sub-component needs its base.
    for name, (_label, base, *_rest) in COMPONENTS.items():
        if base in uninstall:
            uninstall.add(name)
    installed = installed_components()
    for name in list(install):
        base = COMPONENTS[name][1]
        if base and base not in install and (base not in installed or base in uninstall):
            install.add(base)
    install -= uninstall
    order = list(COMPONENTS)
    for name in reversed(order):  # sub-components first
        if name in uninstall:
            log("Uninstalling {} ...".format(name))
            COMPONENTS[name][4]()
    for name in order:  # base components first
        if name in install:
            log("Installing {} ...".format(name))
            COMPONENTS[name][3]()
    remove_empty_dir(START_MENU_DIR)
    remove_empty_dir(TARGET_DIR)
    log("Done.")


def set_switcher_backend(backend):
    """Set ``backend`` in config.yml of the installed switcher (creates the file if missing)."""
    import yaml
    path = os.path.join(TARGET_DIR, "config.yml")
    config = {}
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            config = yaml.safe_load(f) or {}
    config["backend"] = backend
    os.makedirs(TARGET_DIR, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        yaml.safe_dump(config, f, default_flow_style=False, sort_keys=False)
    log(" -> {}: backend = {}".format(path, backend))


def pair_switcher(qr=None):
    if not os.path.exists(SWITCHER_EXE):
        raise RuntimeError("Install the switcher first.")
    cmd = [SWITCHER_EXE, "pair"] + (["--qr", qr] if qr else [])
    log("Running: {}".format(subprocess.list2cmdline(cmd)))
    subprocess.run(cmd, check=True, cwd=TARGET_DIR)


# ------------------------------------------------------------------------------------------------------------
# Mini GUI
# ------------------------------------------------------------------------------------------------------------

def run_gui():
    import tkinter as tk
    from tkinter import ttk

    root = tk.Tk()
    root.title("focusrite-tools - Windows installer")
    root.resizable(False, False)
    frame = ttk.Frame(root, padding=12)
    frame.grid()
    ttk.Label(frame, text="Checked = install / update, unchecked = uninstall").grid(sticky="w", pady=(0, 8))
    installed = installed_components()
    variables = {}
    for name, (label, *_rest) in COMPONENTS.items():
        variables[name] = tk.BooleanVar(value=name in installed)
        suffix = "  (installed)" if name in installed else ""
        ttk.Checkbutton(frame, text=label + suffix, variable=variables[name]).grid(sticky="w")
    backend = tk.StringVar(value="fc2")
    row = ttk.Frame(frame)
    row.grid(sticky="w", pady=(8, 0))
    ttk.Label(row, text="Switcher backend:").pack(side="left")
    for value in ("fc2", "legacy"):
        ttk.Radiobutton(row, text=value, value=value, variable=backend).pack(side="left", padx=4)
    output = tk.Text(frame, width=90, height=16, state="disabled")
    output.grid(pady=8)
    messages = queue.Queue()
    button = ttk.Button(frame, text="Apply")
    button.grid(sticky="e")

    def append(text):
        output.configure(state="normal")
        output.insert("end", text + "\n")
        output.see("end")
        output.configure(state="disabled")

    def poll():
        while not messages.empty():
            item = messages.get()
            if item is None:
                button.configure(state="normal")
            else:
                append(item)
        root.after(200, poll)

    def worker(install, uninstall, chosen_backend):
        global log
        original = log
        log = messages.put  # noqa: F811 - route log lines into the window
        try:
            apply(install, uninstall)
            if "switcher" in installed_components():
                set_switcher_backend(chosen_backend)
        except Exception as e:
            messages.put("ERROR: {}".format(e))
        finally:
            log = original
            messages.put(None)

    def on_apply():
        button.configure(state="disabled")
        current = installed_components()
        selected = {name for name, var in variables.items() if var.get()}
        threading.Thread(target=worker, args=(selected, current - selected, backend.get()), daemon=True).start()

    button.configure(command=on_apply)
    poll()
    root.mainloop()


# ------------------------------------------------------------------------------------------------------------

def split(value):
    if not value:
        return set()
    names = {v.strip() for v in value.split(",") if v.strip()}
    return set(COMPONENTS) if "all" in names else names


def main(argv=None):
    parser = argparse.ArgumentParser(description="focusrite-tools Windows installer",
                                     formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    parser.add_argument("--list", action="store_true", help="show installed components")
    parser.add_argument("--install", help="comma separated components or 'all'")
    parser.add_argument("--uninstall", help="comma separated components or 'all'")
    parser.add_argument("--uninstall-all", action="store_true")
    parser.add_argument("--switcher-backend", choices=["fc2", "legacy"])
    parser.add_argument("--pair", action="store_true", help="pair the switcher with Focusrite Control 2")
    parser.add_argument("--qr", help="hex content of the QR code (with --pair)")
    parser.add_argument("--yes", action="store_true", help="no 'Press Enter' at the end")
    args = parser.parse_args(argv)

    if os.name != "nt":
        print("This installer only runs on Windows.")
        return 1
    if not is_admin():
        relaunch_elevated()
        return 0

    any_action = args.list or args.install or args.uninstall or args.uninstall_all or args.switcher_backend or args.pair
    if not any_action:
        run_gui()
        return 0
    status = 0
    try:
        if args.list:
            installed = installed_components()
            for name, (label, *_rest) in COMPONENTS.items():
                print("[{}] {:20} {}".format("x" if name in installed else " ", name, label.strip()))
        if args.install or args.uninstall or args.uninstall_all:
            apply(split(args.install), set(COMPONENTS) if args.uninstall_all else split(args.uninstall))
        if args.switcher_backend:
            set_switcher_backend(args.switcher_backend)
        if args.pair:
            pair_switcher(args.qr)
    except Exception as e:
        print("ERROR: {}".format(e))
        status = 1
    if not args.yes:
        input("\nPress Enter to exit...")
    return status


if __name__ == "__main__":
    sys.exit(main())
