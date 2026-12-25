"""Configuration of the Focusrite Switcher: loading config.yml, merging it with config.default.yml, resolving profiles.

No hardware access and no UI here, so this module is covered by the unit tests in `tests/`.
"""

import os

import yaml

BACKENDS = ("legacy", "fc2")
DEFAULT_BACKEND = "legacy"
DEFAULT_IDENTITY_FILE = "fc2_identity.json"
MANDATORY_SECTIONS = ("network", "profiles", "fc2", "profiles_fc2")


class ConfigError(Exception):
    """Raised for missing or invalid configuration."""


def load_yaml(file_path, required=False):
    """Load a YAML file and return its content as a dictionary.

    A missing or unreadable file raises ConfigError if ``required``, otherwise a warning is printed and ``{}`` is
    returned.
    """
    if not os.path.exists(file_path):
        message = f"Configuration file not found: {file_path}"
        if required:
            raise ConfigError(message)
        print(f" -> WARNING: {message}")
        return {}
    try:
        with open(file_path, "r", encoding="utf-8") as f:
            content = yaml.safe_load(f) or {}
        if not isinstance(content, dict):
            raise ValueError("top level is not a mapping")
        return content
    except Exception as e:
        message = f"Reading configuration file failed: {file_path}. Error: {e}"
        if required:
            raise ConfigError(message)
        print(f" -> WARNING: {message}")
    return {}


def merge_config(default_config, loaded_config):
    """Merge config.yml (``loaded_config``) over config.default.yml (``default_config``).

    - Top-level values that are not mappings (e.g. ``backend``) are taken from config.yml unless missing or null (~).
    - Mappings (sections) are merged one level deep: each key of a section is taken from config.yml unless missing
      or null. So a profile in config.yml replaces the default profile of the same name completely.
    - Extra sections and keys from config.yml are preserved.
    """
    config = {}
    for section, default_val in default_config.items():
        loaded_val = loaded_config.get(section)
        if isinstance(default_val, dict):
            loaded_section = loaded_val if isinstance(loaded_val, dict) else {}
            merged = {}
            for key, default_item in default_val.items():
                loaded_item = loaded_section.get(key)
                merged[key] = default_item if loaded_item is None else loaded_item
            for key, loaded_item in loaded_section.items():
                if key not in merged:
                    merged[key] = loaded_item
            config[section] = merged
        else:
            config[section] = default_val if loaded_val is None else loaded_val

    for section, loaded_val in loaded_config.items():
        if section not in config:
            config[section] = loaded_val

    # Ensure mandatory sections exist to avoid KeyError later on
    for section in MANDATORY_SECTIONS:
        if not isinstance(config.get(section), dict):
            config[section] = {}
    return config


def load_config(default_config_path, config_path):
    """Load config.default.yml (required) and config.yml (optional). Returns (merged config, raw config.yml)."""
    default_config = load_yaml(default_config_path, required=True)
    loaded_config = load_yaml(config_path)
    return merge_config(default_config, loaded_config), loaded_config


def get_backend(config, override=None):
    """Return the configured backend (``legacy`` or ``fc2``); ``override`` (command line) wins."""
    backend = override or config.get("backend") or DEFAULT_BACKEND
    if backend not in BACKENDS:
        raise ConfigError(f"Unknown backend '{backend}', valid: {', '.join(BACKENDS)}")
    return backend


def legacy_profile(config, profile_name):
    """Return the list of XML commands of a legacy profile (section ``profiles``)."""
    commands = config["profiles"].get(profile_name)
    if not commands:
        raise ConfigError(f"Profile '{profile_name}' not found in configuration (section 'profiles').")
    if isinstance(commands, str):
        commands = [commands]
    if not isinstance(commands, list):
        raise ConfigError(f"Profile '{profile_name}' in section 'profiles' must be a list of commands.")
    return commands


def fc2_profile(config, profile_name):
    """Return an FC2 profile (section ``profiles_fc2``) as {role path: value}, validated.

    Values: switches (e.g. ``Outputs/1/RoutedSource``) by position name (``Mix A``) or number, gains and pans as
    numbers, mutes and other booleans as true/false.
    """
    profile = config["profiles_fc2"].get(profile_name)
    if not profile:
        raise ConfigError(f"Profile '{profile_name}' not found in configuration (section 'profiles_fc2').")
    if not isinstance(profile, dict):
        raise ConfigError(f"Profile '{profile_name}' in section 'profiles_fc2' must be a map of path: value.")
    values = {}
    for path, value in profile.items():
        if not isinstance(path, str) or not path.strip("/"):
            raise ConfigError(f"Profile '{profile_name}': invalid object path {path!r}.")
        if value is None or not isinstance(value, (bool, int, float, str)):
            raise ConfigError(f"Profile '{profile_name}': invalid value {value!r} for {path}.")
        values[path.strip("/")] = value
    return values


def fc2_settings(config, config_dir, identity_override=None, host_override=None):
    """Return (identity file path, host or None, wait seconds) of the ``fc2`` section.

    The identity file defaults to ``fc2_identity.json`` next to config.yml (the folder of the exe). It is NOT stored
    per user on purpose: the logon task runs as the user, the shutdown task as SYSTEM, both need the same key pair.
    Relative paths are relative to the folder of config.yml.
    """
    section = config["fc2"]
    identity_file = identity_override or section.get("identity_file") or DEFAULT_IDENTITY_FILE
    identity_file = os.path.expandvars(os.path.expanduser(str(identity_file)))
    if not os.path.isabs(identity_file):
        identity_file = os.path.join(config_dir, identity_file)
    host = host_override or section.get("host") or None
    try:
        wait_seconds = float(section.get("wait_seconds") or 0)
    except (TypeError, ValueError):
        raise ConfigError(f"fc2.wait_seconds must be a number, got {section.get('wait_seconds')!r}.")
    return os.path.normpath(identity_file), host, max(wait_seconds, 0.0)
