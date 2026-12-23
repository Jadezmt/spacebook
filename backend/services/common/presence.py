"""
Proof of presence: checking in needs the code that the room's display is showing right now.

Without it "check in" is a button that works from anywhere, and the no-show release protects
nothing. The display shows a six-digit code that changes every 30 seconds, computed the way
authenticator apps compute theirs (RFC 6238, with HMAC-SHA256): from a key the display and the
server share, and the time. The display needs no connection to do it.

Each space has its own key, derived from one master key and the space's `keyVersion`:

    key = HMAC-SHA256(master, "checkin:<spaceId>:<keyVersion>")

so nothing secret is stored with the space, and raising the version replaces a key that leaked
(the old display then stops working until it is set up again).

A code proves that someone could read the display within the last minute or so. It does not
prove that it was the person who booked: someone in the room can read the code to a friend.
"""
import hashlib
import hmac
import struct

from common import clock, config, keys


def space_key(space_id: str, version: int) -> bytes:
    message = f"checkin:{space_id}:{int(version)}".encode()
    return hmac.new(keys.get(keys.CHECKIN), message, hashlib.sha256).digest()


def code_for(key: bytes, step: int) -> str:
    digest = hmac.new(key, struct.pack(">Q", step), hashlib.sha256).digest()
    offset = digest[-1] & 0x0F
    number = struct.unpack(">I", digest[offset:offset + 4])[0] & 0x7FFFFFFF
    return f"{number % 1_000_000:06d}"


def current_step() -> int:
    return clock.epoch() // config.CHECKIN_CODE_SECONDS


def settings(space: dict) -> dict:
    presence = space.get("presence") or {}
    return {"required": bool(presence.get("required")), "keyVersion": int(presence.get("keyVersion", 0))}


def required(space: dict) -> bool:
    return settings(space)["required"]


def matches(space: dict, code: str) -> bool:
    """`code` is what the space's display shows now, or showed or will show one period away."""
    code = "".join(character for character in str(code or "") if character.isdigit())
    key = space_key(space["spaceId"], settings(space)["keyVersion"])
    step, drift = current_step(), config.CHECKIN_CODE_DRIFT_STEPS
    found = False
    for candidate in range(step - drift, step + drift + 1):   # no early exit: constant work
        found |= hmac.compare_digest(code_for(key, candidate), code)
    return found
