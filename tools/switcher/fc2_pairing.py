"""Pairing of the Focusrite Switcher with Focusrite Control 2 (``focusrite_switcher.py pair``).

Step 1: approval request with the client name, the user approves it in FC2. Step 2: FC2 shows a QR code whose content
(a hex string) is sent back. The QR code is read from a screenshot if Pillow and zxing-cpp are installed (optional),
otherwise the user enters its content (or passes it with ``pair --qr <hex>``).
"""

import os
import re
import time

from fc2_backend import load_identity, wait_for_server
from fc2_client import Fc2Client, Fc2Error, Fc2Identity, onboarding_state, request_approval, send_qr_data

QR_SCREEN_TIMEOUT_SECONDS = 60.0
QR_HEX_PATTERN = re.compile(r"(?:[0-9a-fA-F]{2}){16,}")


def find_qr_hex(texts):
    """Return the first decoded QR text that is a hex string (FC2's pairing payload), else None."""
    for text in texts:
        candidate = (text or "").strip()
        if QR_HEX_PATTERN.fullmatch(candidate):
            return candidate
    return None


def read_qr_from_screen(timeout=QR_SCREEN_TIMEOUT_SECONDS, log=print):
    """Optional: read FC2's QR code from a screenshot. Needs Pillow (ImageGrab) and zxing-cpp; returns None without.

    Polls the screen until a QR code with a hex payload is found or ``timeout`` elapses.
    """
    try:
        from PIL import ImageGrab
        import zxingcpp
    except ImportError:
        return None
    log(" -> Looking for the QR code on the screen (Pillow + zxing-cpp) ...")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            image = ImageGrab.grab(all_screens=True)
            qr_hex = find_qr_hex(result.text for result in zxingcpp.read_barcodes(image))
            if qr_hex:
                return qr_hex
        except Exception as e:  # screenshot not possible (e.g. no desktop session)
            log(" -> Reading the screen failed: {}".format(e))
            return None
        time.sleep(1.0)
    log(" -> No QR code found on the screen.")
    return None


def pair(identity_path, client_name, host, wait_seconds, qr_hex=None, log=print, input_fn=input):
    """Pair the switcher's identity with FC2: approval request, then the QR code content. Creates the identity file.

    With ``qr_hex`` only the second step (send the QR code content) is done.
    """
    if os.path.exists(identity_path):
        identity = load_identity(identity_path)
        log(" -> Using the existing identity file {}".format(identity_path))
    elif qr_hex:
        raise Fc2Error("The identity file {} does not exist; run 'pair' without --qr first.".format(identity_path))
    else:
        identity = Fc2Identity.create(identity_path)
        log(" -> Created a new identity file {}".format(identity_path))
    server = wait_for_server(host, wait_seconds, log, identity=identity)  # stores the server data in the identity
    log(" -> Focusrite Control 2 at {}".format(server.host))

    if not qr_hex:
        state = onboarding_state(server)
        if state == "scanning":
            log(" -> Focusrite Control 2 already shows a QR code from an earlier request, continuing with it.")
        else:
            log(" -> Client name '{}': approve the request in Focusrite Control 2 ...".format(client_name))
            decision = request_approval(server, identity, client_name)
            if decision != "approved":
                raise Fc2Error("Focusrite Control 2 did not approve the request (decision: {}).".format(decision))
            log(" -> Approved. Focusrite Control 2 now shows a QR code.")
        qr_hex = read_qr_from_screen(log=log)
        if qr_hex:
            log(" -> QR code read from the screen.")
        else:
            qr_hex = find_qr_hex([input_fn("Enter the content of the QR code (hex string): ")])
            if not qr_hex:
                raise Fc2Error("That is not a hex string. Run 'pair --qr <hex>' to retry the last step.")

    result = send_qr_data(server, qr_hex)
    if result != "approved":
        raise Fc2Error("Focusrite Control 2 did not accept the QR code content (result: {}).".format(result))
    with Fc2Client(server, identity):
        pass  # the secure handshake succeeds only for a paired client
    log(" -> Paired. The secure connection to Focusrite Control 2 works.")
