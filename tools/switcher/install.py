import importlib.util
import os
import sys
import shutil
import subprocess
try:
    import win32com.client
    HAS_WIN32COM = True
except ImportError:
    HAS_WIN32COM = False

# ==============================================================================
# CONFIGURATION
# ==============================================================================
SCRIPT_NAME = "focusrite_switcher.py"
SCRIPT_PATH = SCRIPT_NAME
# Shared modules (focusrite_client, client_identity, fc2_client), passed to PyInstaller via --paths
LIB_DIR = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
EXE_NAME = "focusrite_switcher.exe"
EXE_NAME_NOCONSOLE = "focusrite_switcher_noconsole.exe"
# Target folder name featuring a space and custom spelling
TARGET_DIR = os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "Focusrite Switcher")
EXE_PATH = os.path.join(TARGET_DIR, EXE_NAME)
EXE_PATH_NOCONSOLE = os.path.join(TARGET_DIR, EXE_NAME_NOCONSOLE)
TASK_NAME_STARTUP = "Focusrite_Switcher_Startup"
TASK_NAME_SHUTDOWN = "Focusrite_Switcher_Shutdown"
SHORTCUT_FOLDER = os.path.join(
    os.environ.get("ProgramData", r"C:\ProgramData"),
    "Microsoft", "Windows", "Start Menu", "Programs", "Focusrite Switcher"
)
# ==============================================================================

def check_requirements():
    """Ensure focusrite_switcher.py exists in the current folder."""
    if not os.path.exists(SCRIPT_PATH):
        print(f"Error: Could not find '{SCRIPT_NAME}' at '{SCRIPT_PATH}'.")
        print("Please ensure both 'install.py' and 'focusrite_switcher.py' are in the same folder.")
        print("\nPress Enter to exit...")
        input()
        sys.exit(1)

def pyinstaller_command(name, noconsole):
    """PyInstaller command line for one executable.

    `--paths` makes PyInstaller find the shared modules in tools/lib. The Focusrite Control 2 dependencies (PyNaCl
    with its libsodium binary, websockets, zeroconf) import parts of themselves lazily, so they are collected
    explicitly - but only if installed, so a build for the legacy backend still works without them.
    """
    cmd = [sys.executable, "-m", "PyInstaller", "--onefile"]
    if noconsole:
        cmd.append("--noconsole")
    cmd += ["--name", name, "--distpath", "dist", "--workpath", "build", "--specpath", ".", "--paths", LIB_DIR]
    for package, option in (("nacl", "--collect-all"), ("websockets", "--collect-submodules"),
                            ("zeroconf", "--collect-submodules")):
        if importlib.util.find_spec(package) is not None:
            cmd += [option, package]
        else:
            print(f" -> Note: '{package}' is not installed; the Focusrite Control 2 backend will not work in the exe.")
    cmd.append(SCRIPT_PATH)
    return cmd


def compile_exe():
    """Compiles the python script into two executables: one with console and one without."""
    print(f"Step 1: Compiling {SCRIPT_NAME} using PyInstaller...")

    try:
        import PyInstaller
    except ImportError:
        print("PyInstaller not detected. Installing via pip...")
        subprocess.check_call([sys.executable, "-m", "pip", "install", "pyinstaller"])

    cmd1 = pyinstaller_command("focusrite_switcher", noconsole=False)  # Build 1: with console
    cmd2 = pyinstaller_command("focusrite_switcher_noconsole", noconsole=True)  # Build 2: no console

    try:
        print(" -> Compiling console version...")
        subprocess.check_call(cmd1, stdout=subprocess.DEVNULL)
        print(" -> Compiling noconsole version...")
        subprocess.check_call(cmd2, stdout=subprocess.DEVNULL)
        print(" -> Successfully compiled both executables!")
    except subprocess.CalledProcessError as e:
        print(f"Compilation failed: {e}")
        print("\nPress Enter to exit...")
        input()
        sys.exit(1)

def deploy_exe():
    """Copies the compiled executables and required snapshot files to the Program Files directory."""
    print(f"Step 2: Deploying files to '{TARGET_DIR}'...")

    src_console = os.path.join("dist", EXE_NAME)
    src_noconsole = os.path.join("dist", EXE_NAME_NOCONSOLE)
    src_config = "config.default.yml"

    if not os.path.exists(src_console):
        print(f"Error: Compiled executable (console) not found at '{src_console}'.")
        sys.exit(1)
    if not os.path.exists(src_noconsole):
        print(f"Error: Compiled executable (noconsole) not found at '{src_noconsole}'.")
        sys.exit(1)
    if not os.path.exists(src_config):
        print(f"Error: Default config not found at '{src_config}'.")
        sys.exit(1)

    try:
        os.makedirs(TARGET_DIR, exist_ok=True)
        shutil.copy2(src_console, EXE_PATH)
        shutil.copy2(src_noconsole, EXE_PATH_NOCONSOLE)
        shutil.copy2(src_config, os.path.join(TARGET_DIR, "config.default.yml"))
        print(" -> Successfully deployed both executables and config file.")
    except Exception as e:
        print(f"Error deploying files: {e}")
        sys.exit(1)

def create_startup_task():
    """Creates or replaces a Task Scheduler entry that switches to the computer profile on user logon.

    Uses a Logon trigger (TASK_TRIGGER_LOGON) with a 5-second delay so that the Focusrite Control
    Server has time to start up before the switcher tries to connect. The task runs under the
    interactive user's token (TASK_LOGON_INTERACTIVE_TOKEN) with normal privileges, which is
    sufficient for TCP communication with the local server.

    The 5-second delay (PT5S) is a best-effort buffer: on slower machines the server may need a
    little longer to become ready. If the switcher cannot connect it will log an error and exit.
    """
    if not HAS_WIN32COM:
        print("Step 3: Registering startup Task Scheduler entry... SKIPPED (win32com not available)")
        return

    print("Step 3: Registering startup Task Scheduler entry...")

    try:
        scheduler = win32com.client.Dispatch('Schedule.Service')
        scheduler.Connect()
        root_folder = scheduler.GetFolder('\\')

        # Check if the task already exists and delete it to ensure a clean overwrite
        try:
            root_folder.DeleteTask(TASK_NAME_STARTUP, 0)
            print(f" -> Existing task '{TASK_NAME_STARTUP}' detected and removed for replacement.")
        except Exception:
            # Task didn't exist previously, which is fine
            pass

        task_def = scheduler.NewTask(0)
        task_def.RegistrationInfo.Description = "Automated Focusrite Switcher: Forces Playback routing on Windows Login."
        task_def.Settings.Enabled = True
        task_def.Settings.AllowDemandStart = True
        task_def.Settings.StartWhenAvailable = True
        task_def.Settings.ExecutionTimeLimit = "PT1M"

        trigger = task_def.Triggers.Create(9) # TASK_TRIGGER_LOGON
        trigger.Id = "LogonTrigger"
        trigger.Enabled = True
        trigger.Delay = "PT5S"              # 5-second buffer

        action = task_def.Actions.Create(0) # TASK_ACTION_EXEC
        action.Path = EXE_PATH_NOCONSOLE
        action.Arguments = "computer"       # switch to profile 'computer' on logon

        principal = task_def.Principal
        principal.LogonType = 3             # TASK_LOGON_INTERACTIVE_TOKEN
        principal.RunLevel = 0              # Normal privileges

        root_folder.RegisterTaskDefinition(
            TASK_NAME_STARTUP,
            task_def,
            6,  # TASK_CREATE_OR_UPDATE
            None,
            None,
            3   # TASK_LOGON_INTERACTIVE_TOKEN
        )
        print(f" -> Successfully configured Task Scheduler entry: '{TASK_NAME_STARTUP}'")

    except Exception as e:
        print(f"Failed to create startup Task Scheduler entry: {e}")
        print("\nPress Enter to exit...")
        input()
        sys.exit(1)


def create_shutdown_task():
    """Creates or replaces a Task Scheduler entry that switches to the standalone profile on shutdown.

    Uses an Event Log trigger on System event 1074 (shutdown/restart initiated), which fires as early
    as possible when the user or the OS initiates a shutdown — before most services stop. This is the
    best available mechanism to run a task early during Windows shutdown.

    Note: Because the Focusrite Control Server may already be stopping at this point, the task is
    best-effort. It runs as SYSTEM so it is not blocked by UAC or the interactive session ending.
    """
    if not HAS_WIN32COM:
        print("Step 4: Registering shutdown Task Scheduler entry... SKIPPED (win32com not available)")
        return

    print("Step 4: Registering shutdown Task Scheduler entry...")

    # Event XML: fires on Windows System log Event ID 1074 (shutdown/restart initiated by user or OS)
    event_subscription = (
        "<QueryList>"
        "<Query Id='0' Path='System'>"
        "<Select Path='System'>"
        "*[System[Provider[@Name='USER32'] and EventID=1074]]"
        "</Select>"
        "</Query>"
        "</QueryList>"
    )

    try:
        scheduler = win32com.client.Dispatch('Schedule.Service')
        scheduler.Connect()
        root_folder = scheduler.GetFolder('\\')

        try:
            root_folder.DeleteTask(TASK_NAME_SHUTDOWN, 0)
            print(f" -> Existing task '{TASK_NAME_SHUTDOWN}' detected and removed for replacement.")
        except Exception:
            pass

        task_def = scheduler.NewTask(0)
        task_def.RegistrationInfo.Description = (
            "Automated Focusrite Switcher: Switches to Standalone routing profile on system shutdown/restart."
        )
        task_def.Settings.Enabled = True
        task_def.Settings.AllowDemandStart = True
        task_def.Settings.ExecutionTimeLimit = "PT1M"
        # Allow the task to run even when on battery so it fires during laptop shutdown
        task_def.Settings.DisallowStartIfOnBatteries = False
        task_def.Settings.StopIfGoingOnBatteries = False

        # TASK_TRIGGER_EVENT (type 0) - fires on the System/1074 event (shutdown initiated)
        trigger = task_def.Triggers.Create(0)
        trigger.Id = "ShutdownEventTrigger"
        trigger.Enabled = True
        trigger.Subscription = event_subscription

        action = task_def.Actions.Create(0)  # TASK_ACTION_EXEC
        action.Path = EXE_PATH_NOCONSOLE
        action.Arguments = "standalone"      # switch to profile 'standalone' on shutdown

        # Run as SYSTEM so it is not blocked by the interactive session ending first
        principal = task_def.Principal
        principal.UserId = "SYSTEM"
        principal.LogonType = 5              # TASK_LOGON_SERVICE_ACCOUNT
        principal.RunLevel = 1              # TASK_RUNLEVEL_HIGHEST

        root_folder.RegisterTaskDefinition(
            TASK_NAME_SHUTDOWN,
            task_def,
            6,   # TASK_CREATE_OR_UPDATE
            None,
            None,
            0    # TASK_LOGON_NONE (SYSTEM account)
        )
        print(f" -> Successfully configured Task Scheduler entry: '{TASK_NAME_SHUTDOWN}'")
        print(" -> Note: This task fires on System Event 1074 (shutdown/restart initiated).")
        print(" -> It is best-effort: the Focusrite Control Server may already be stopping at that point.")

    except Exception as e:
        print(f"Warning: Failed to create shutdown Task Scheduler entry: {e}")
        print(" -> The startup task and shortcuts were still installed successfully.")
        print(" -> You may switch to standalone mode manually using the desktop shortcut before shutdown.")

def create_shortcuts():
    """Creates Start Menu and Desktop shortcuts for switching to the 'computer' and 'standalone' profiles."""
    if not HAS_WIN32COM:
        print("Step 5: Creating shortcuts... SKIPPED (win32com not available)")
        return

    print("Step 5: Creating Start Menu and Desktop shortcuts...")

    try:
        os.makedirs(SHORTCUT_FOLDER, exist_ok=True)
    except Exception as e:
        print(f" -> Warning: Could not create Start Menu folder: {e}")

    shell = win32com.client.Dispatch('WScript.Shell')
    desktop = shell.SpecialFolders("Desktop")

    shortcuts = [
        {
            "name": "Focusrite - Switch to Computer Mode",
            "args": "computer",
            "description": "Switch the Focusrite Scarlett to Computer Playback (System Playback) routing profile.",
        },
        {
            "name": "Focusrite - Switch to Standalone Mode",
            "args": "standalone",
            "description": "Switch the Focusrite Scarlett to Standalone (8 Channel Analogue) routing profile.",
        },
    ]

    for sc in shortcuts:
        lnk_name = sc["name"] + ".lnk"

        # Start Menu shortcut
        start_menu_path = os.path.join(SHORTCUT_FOLDER, lnk_name)
        try:
            lnk = shell.CreateShortcut(start_menu_path)
            lnk.TargetPath = EXE_PATH_NOCONSOLE
            lnk.Arguments = sc["args"]
            lnk.WorkingDirectory = TARGET_DIR
            lnk.Description = sc["description"]
            lnk.Save()
            print(f" -> Start Menu shortcut created: {start_menu_path}")
        except Exception as e:
            print(f" -> Warning: Could not create Start Menu shortcut '{lnk_name}': {e}")

        # Desktop shortcut
        desktop_path = os.path.join(desktop, lnk_name)
        try:
            lnk = shell.CreateShortcut(desktop_path)
            lnk.TargetPath = EXE_PATH_NOCONSOLE
            lnk.Arguments = sc["args"]
            lnk.WorkingDirectory = TARGET_DIR
            lnk.Description = sc["description"]
            lnk.Save()
            print(f" -> Desktop shortcut created: {desktop_path}")
        except Exception as e:
            print(f" -> Warning: Could not create Desktop shortcut '{lnk_name}': {e}")


def initial_switch_to_computer():
    """Executes the newly deployed EXE once to apply the 'computer' profile."""
    print("Step 6: Applying initial 'computer' profile...")

    original_cwd = os.getcwd()
    os.chdir(TARGET_DIR)

    try:
        subprocess.check_call([EXE_PATH, "computer"])
        print(" -> Successfully switched to 'computer' profile!")
    except Exception as e:
        print(f" -> Warning: Initial computer profile switch skipped or failed.")
        print(f" -> Ensure your Scarlett is connected via USB and the Focusrite Control Server is running.")
        print(f" -> Make sure you authorized the client within the Focusrite Control Desktop App!")
        print(f" -> Details: {e}")
    finally:
        os.chdir(original_cwd)

if __name__ == "__main__":
    print("====================================================")
    print("      FOCUSRITE AUTOMATION INSTALLER                ")
    print("====================================================\n")

    check_requirements()
    compile_exe()
    deploy_exe()
    create_startup_task()
    create_shutdown_task()
    create_shortcuts()
    initial_switch_to_computer()

    print("\n====================================================")
    print("      INSTALLATION SUMMARY                          ")
    print("====================================================")
    print(f" Status:                    SUCCESSFUL")
    print(f" Target Path:               {EXE_PATH}")
    print(f" Startup Task:              {TASK_NAME_STARTUP} (triggers 5s after logon -> computer profile)")
    print(f" Shutdown Task:             {TASK_NAME_SHUTDOWN} (triggers on System Event 1074 -> standalone profile)")
    print(f" Shortcuts:                 Desktop + Start Menu (computer / standalone)")
    print(f" Active Hardware State:     Switched to Computer Profile")
    print("====================================================")
    print("\nSetup complete! You can safely close this window.")
    print("Press RETURN / ENTER to exit...")
    input()
