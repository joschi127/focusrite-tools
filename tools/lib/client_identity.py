"""Client identity shared by all focusrite-tools clients (legacy Focusrite Control 3.x and Focusrite Control 2).

- Name: ``focusrite-tools-<computer name>``, see :func:`default_client_name`. Shown in Focusrite Control (legacy
  ``hostname`` attribute) and in Focusrite Control 2 (approval request).
- Legacy key (``client-key`` attribute, the approval is bound to it): random 8 digits from
  :func:`generate_client_key`, generated once and persisted by the tool (e.g. the switcher's ``config.yml``). Never
  derive it from the name: anyone on the network could compute it and pose as an approved client.
- Focusrite Control 2 identifies a client by its X25519 public key instead, see ``fc2_client.Fc2Identity``.
"""

import random
import re
import socket

CLIENT_NAME_PREFIX = "focusrite-tools"
CLIENT_NAME_MAX_HOST_LENGTH = 15
CLIENT_KEY_LENGTH = 8


def default_client_name(computer_name=None):
    """Build the client name shown in Focusrite Control: ``focusrite-tools-<computer name>``.

    The computer name (default: this machine's host name) is lowercased, the domain part is dropped and
    everything except ``a-z`` and ``0-9`` is removed (spaces, hyphens, other characters). It is cut to
    15 characters (the Windows computer name limit). Falls back to ``unknown`` if nothing is left.

    Examples: ``AUDIOBOY`` -> ``focusrite-tools-audioboy``, ``Dev-NAS i.local`` -> ``focusrite-tools-devnasi``.
    """
    if computer_name is None:
        computer_name = socket.gethostname()
    short_name = computer_name.split(".")[0].lower()
    short_name = re.sub(r"[^a-z0-9]", "", short_name)[:CLIENT_NAME_MAX_HOST_LENGTH]
    return "{}-{}".format(CLIENT_NAME_PREFIX, short_name or "unknown")


def generate_client_key():
    """Generate a new random legacy client key (8 digits). Persist it - the approval is bound to it."""
    rng = random.SystemRandom()
    return "".join(str(rng.randint(0, 9)) for _ in range(CLIENT_KEY_LENGTH))
