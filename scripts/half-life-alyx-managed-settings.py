#!/usr/bin/env python3
"""Validate and apply managed NoVR bindings immediately before game startup."""
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

ACTIONS = frozenset("""
GRENADE COVER_MOUTH MAIN_MENU PAUSE VIEWM_INSPECT DROP_ITEM UNEQUIP_WEARABLE ANKER_VOLUME_UP ANKER_VOLUME_DOWN
CROUCH SPRINT MOVE_FORWARD MOVE_BACK MOVE_LEFT MOVE_RIGHT JUMP INTERACT
FLASHLIGHT RELOAD QUICK_SWAP USE_HEALTHPEN QUICK_SAVE QUICK_LOAD PRIMARY_ATTACK
SECONDARY_ATTACK TERTIARY_ATTACK ZOOM CONSOLE NOCLIP ANKER_GOD_MODE ANKER_IMPULSE_101
""".split())
EXTRA = frozenset("""
CTRL RCTRL SHIFT RSHIFT ALT RALT SPACE TAB BACKSPACE INS DEL HOME END PGUP
PGDN UPARROW DOWNARROW LEFTARROW RIGHTARROW MOUSE1 MOUSE2 MOUSE3 MOUSE4 MOUSE5
""".split())
# Keep escape hatches for the wrapper's established cheat-key alternatives.
RESERVED = frozenset(("F7", "F8"))
OPTIONAL_DEFAULTS = {
    "ANKER_VOLUME_UP": "PGUP", "ANKER_VOLUME_DOWN": "PGDN",
    "CONSOLE": "C", "NOCLIP": "L", "ANKER_GOD_MODE": "O", "ANKER_IMPULSE_101": "I",
}

DISABLED_PREFIX = "ANKER_DISABLED_"
CLEAR_KEYS = "ANKER_MANAGED_CLEAR_KEYS"
RUNTIME_MARKER = b"-- AnkerGames managed key transfers v4"
SIMPLE = re.compile(r"(?:[A-Z0-9]|F(?:[1-69]|1[0-2]))\Z")
ASSIGNMENT = re.compile(rb'^[ \t]*([A-Z_][A-Z_0-9]*)[ \t]*=[ \t]*"([^"\r\n]*)"[ \t]*(?:--[^\r\n]*)?\r?$', re.M)


def supported(value: object) -> bool:
    return isinstance(value, str) and value not in RESERVED and (
        value in EXTRA or SIMPLE.fullmatch(value) is not None
    )


def apply(game: Path, payload: str) -> None:
    if len(payload) > 4096:
        raise ValueError("NoVR key settings are too large")
    requested = json.loads(payload)
    if not isinstance(requested, dict) or not requested.keys() <= ACTIONS:
        raise ValueError("Unsupported NoVR action")
    if not requested:
        return
    if game.name != "game":
        raise ValueError("Unexpected game root")
    root = game.resolve(strict=True)
    if not (root / ".novr-files").is_file() or not (root / "novr/pak01_dir.vpk").is_file():
        raise ValueError("NoVR installation markers not found")
    file = root / "hlvr/scripts/vscripts/bindings.lua"
    if file.resolve(strict=True) != file or not file.is_file():
        raise ValueError("Unexpected NoVR bindings path")
    original = file.read_bytes()
    entries = {}
    for match in ASSIGNMENT.finditer(original):
        name = match[1].decode("ascii")
        if name in entries:
            raise ValueError(f"Duplicate Lua assignment: {name}")
        entries[name] = match
    if not entries:
        raise ValueError("No unambiguous NoVR bindings found")
    # Defaults participate in collision checks even though Lua need not be
    # changed to represent an untouched default.
    synthetic = {
        name: default
        for name, default in OPTIONAL_DEFAULTS.items()
        if name not in entries and not re.search(
            rb"^[ \t]*(?:local[ \t]+)?" + name.encode("ascii") + rb"[ \t]*=", original, re.M
        )
    }
    before = {
        name: match[2].decode("ascii").upper() for name, match in entries.items()
        if not name.startswith(DISABLED_PREFIX) and name != CLEAR_KEYS
    }
    before.update(synthetic)
    final = before.copy()
    disabled = set()
    for name in ACTIONS:
        marker = entries.get(DISABLED_PREFIX + name)
        if marker is not None and marker[2] not in (b"0", b"1"):
            raise ValueError(f"Invalid managed disabled state for {name}")
        if marker is not None and marker[2] == b"1":
            disabled.add(name)
    final_disabled = disabled.copy()
    for name, value in requested.items():
        if name not in final:
            raise ValueError(f"No Lua binding for {name}")
        if value is None:
            final_disabled.add(name)
        elif supported(value):
            final[name] = value
            final_disabled.discard(name)
        else:
            raise ValueError(f"Unsupported or reserved key for {name}")
    active = {name: key for name, key in final.items() if name not in final_disabled}
    for name, value in requested.items():
        if value is not None and any(other != name and mapped == value for other, mapped in active.items()):
            raise ValueError(f"Conflicting NoVR binding for {name}")

    changes = {name: value for name, value in requested.items() if value is not None}
    if disabled or final_disabled or CLEAR_KEYS in entries or file.with_name("novr.lua").exists():
        lua = file.with_name("novr.lua")
        if lua.resolve(strict=True) != lua or not lua.is_file() or RUNTIME_MARKER not in lua.read_bytes():
            raise ValueError("This NoVR fix does not support confirmed key transfers")
        for name in sorted(disabled ^ final_disabled):
            changes[DISABLED_PREFIX + name] = "1" if name in final_disabled else "0"
        old = entries.get(CLEAR_KEYS)
        old_released = old[2].decode("ascii").split(",") if old and old[2] else []
        if not all(supported(key) for key in old_released):
            raise ValueError("Invalid managed released keys")
        released = set(old_released)
        for name in requested:
            if (name not in disabled and supported(before[name])
                    and (name in final_disabled or before[name] != final[name])):
                released.add(before[name])
        released.difference_update(active.values())
        changes[CLEAR_KEYS] = ",".join(sorted(released))

    # Do not let an unrecognized existing Lua declaration be silently shadowed.
    for name in changes.keys() - entries.keys():
        if re.search(rb"^[ \t]*(?:local[ \t]+)?" + name.encode("ascii") + rb"[ \t]*=", original, re.M):
            raise ValueError(f"Unsupported Lua declaration for {name}")
    edited = original
    for match in reversed(list(entries.values())):
        name = match[1].decode("ascii")
        if name in changes:
            start, end = match.span(2)
            edited = edited[:start] + changes[name].encode("ascii") + edited[end:]
    new_assignments = changes.keys() - entries.keys()
    if new_assignments:
        line_ending = b"\r\n" if b"\r\n" in original else b"\n"
        if not edited.endswith(b"\n"):
            edited += line_ending
        for name in sorted(new_assignments, key=lambda val: (val.startswith("ANKER_"), val)):
            edited += f'{name} = "{changes[name]}"'.encode("ascii") + line_ending
    if edited == original:
        return
    backup = file.with_name("bindings.lua.before-ankergames-managed")
    try:
        fd = os.open(backup, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(fd, "wb") as saved:
            saved.write(original)
    mode = stat.S_IMODE(file.stat().st_mode)
    with tempfile.NamedTemporaryFile(dir=file.parent, prefix=".ankergames-bindings-", delete=False) as staged:
        try:
            staged.write(edited)
            staged.flush()
            os.fsync(staged.fileno())
            os.fchmod(staged.fileno(), mode)
            if file.read_bytes() != original:
                raise ValueError("NoVR bindings changed during setup; reopen the launcher")
            os.replace(staged.name, file)
        finally:
            Path(staged.name).unlink(missing_ok=True)
    print("[half-life-alyx-managed-settings] applied: " + ", ".join(sorted(requested)))


if __name__ == "__main__":
    try:
        apply(Path(sys.argv[1]), os.environ.get("HLA_ANKER_BINDINGS_JSON", "{}"))
    except (OSError, UnicodeError, ValueError) as error:
        raise SystemExit(f"[half-life-alyx-managed-settings] {error}") from None
