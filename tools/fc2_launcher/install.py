"""Install the FC2 headless launcher on Windows (run in an Administrator command prompt).

Changes the system:
- builds fc2_headless_launcher.exe (PyInstaller, no console) and copies it to %ProgramFiles%\\FC2 Headless Launcher
- registers the scheduled task "FC2_Headless_Launcher_Logon": at logon of any user, start Focusrite Control 2 hidden
- creates Start Menu (all users) and Desktop shortcuts "Focusrite Control 2 - Show Window" / "... - Hide Window"

Uninstall: delete the task (schtasks /delete /tn FC2_Headless_Launcher_Logon /f), the folder and the shortcuts.
Usage: python install.py   (in tools\\fc2_launcher, with pywin32 installed: pip install -r ..\\..\\requirements.txt)
"""

import os
import shutil
import subprocess
import sys

try:
    import win32com.client
except ImportError:
    print("pywin32 is required: pip install pywin32")
    sys.exit(1)

SCRIPT_NAME = "fc2_headless_launcher.py"
EXE_NAME = "fc2_headless_launcher.exe"
TARGET_DIR = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "FC2 Headless Launcher")
EXE_PATH = os.path.join(TARGET_DIR, EXE_NAME)
TASK_NAME = "FC2_Headless_Launcher_Logon"
SHORTCUT_FOLDER = os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"),
                               "Microsoft", "Windows", "Start Menu", "Programs", "FC2 Headless Launcher")
SHORTCUTS = [
    ("Focusrite Control 2 - Show Window", "show", "Show the hidden Focusrite Control 2 window."),
    ("Focusrite Control 2 - Hide Window", "hide", "Hide the Focusrite Control 2 window (it keeps running)."),
]


def fail(message):
    print("ERROR: " + message)
    input("\nPress Enter to exit...")
    sys.exit(1)


def build():
    print("Step 1: Building {} with PyInstaller...".format(EXE_NAME))
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        subprocess.check_call([sys.executable, "-m", "pip", "install", "pyinstaller"])
    subprocess.check_call([sys.executable, "-m", "PyInstaller", "--onefile", "--noconsole",
                           "--name", "fc2_headless_launcher", "--distpath", "dist", "--workpath", "build",
                           "--specpath", ".", SCRIPT_NAME], stdout=subprocess.DEVNULL)


def deploy():
    print("Step 2: Copying to '{}'...".format(TARGET_DIR))
    os.makedirs(TARGET_DIR, exist_ok=True)
    shutil.copy2(os.path.join("dist", EXE_NAME), EXE_PATH)


def register_task():
    print("Step 3: Registering logon task '{}'...".format(TASK_NAME))
    scheduler = win32com.client.Dispatch("Schedule.Service")
    scheduler.Connect()
    root = scheduler.GetFolder("\\")
    try:
        root.DeleteTask(TASK_NAME, 0)
    except Exception:
        pass
    task = scheduler.NewTask(0)
    task.RegistrationInfo.Description = "Start Focusrite Control 2 at logon without a visible window (AES70 server)."
    task.Settings.Enabled = True
    task.Settings.AllowDemandStart = True
    task.Settings.StartWhenAvailable = True
    task.Settings.DisallowStartIfOnBatteries = False
    task.Settings.StopIfGoingOnBatteries = False
    task.Settings.ExecutionTimeLimit = "PT5M"  # the launcher exits after hiding the window; FC2 keeps running
    trigger = task.Triggers.Create(9)  # TASK_TRIGGER_LOGON (any user)
    trigger.Enabled = True
    action = task.Actions.Create(0)  # TASK_ACTION_EXEC
    action.Path = EXE_PATH
    action.Arguments = "start"
    task.Principal.LogonType = 3  # TASK_LOGON_INTERACTIVE_TOKEN: runs in the user's session (needed for the window)
    task.Principal.RunLevel = 0
    root.RegisterTaskDefinition(TASK_NAME, task, 6, None, None, 3)


def create_shortcuts():
    print("Step 4: Creating shortcuts...")
    shell = win32com.client.Dispatch("WScript.Shell")
    os.makedirs(SHORTCUT_FOLDER, exist_ok=True)
    for folder in (SHORTCUT_FOLDER, shell.SpecialFolders("Desktop")):
        for name, argument, description in SHORTCUTS:
            link = shell.CreateShortcut(os.path.join(folder, name + ".lnk"))
            link.TargetPath = EXE_PATH
            link.Arguments = argument
            link.WorkingDirectory = TARGET_DIR
            link.Description = description
            link.Save()


def main():
    if not os.path.exists(SCRIPT_NAME):
        fail("Run this script in the folder that contains {}.".format(SCRIPT_NAME))
    try:
        build()
        deploy()
        register_task()
        create_shortcuts()
    except Exception as e:  # report and keep the window open
        fail(str(e))
    print("\nDone. Test now: schtasks /run /tn {}".format(TASK_NAME))
    input("Press Enter to exit...")


if __name__ == "__main__":
    main()
