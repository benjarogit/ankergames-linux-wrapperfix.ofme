"""Apply the AnkerGames fixes to an installed HLA-NoVR mod.

All three changes are made inside the mod's existing -novr branch, so VR mode keeps
the stock behaviour:

* single subtitle HUD - the spectator and the VR panel both drew the caption
* fake VR during a quickload - keep it enabled before the save is loaded so
  the engine restores the camera in the right place
* the VR save warning - the fake-VR engine creates prop_hmd_avatar on every
  NoVR map and the save stores it, so the mod warned on its own saves
"""

import os
from pathlib import Path
import re
import stat
import sys
import tempfile

SUBTITLE_MARKER = b'-- AnkerGames single subtitle HUD'
QUICKLOAD_MARKER = b'-- AnkerGames quickload fix: enable fake VR before loading'
OLD_QUICKLOAD_MARKER = b'-- AnkerGames quickload fix: F9 switches vr_enable_fake_vr off before'
VR_SAVE_MARKER = b'-- AnkerGames NoVR save check'


def fix_subtitles(content):
    """Keep the flat subtitle HUD instead of the in-world VR panel."""
    if SUBTITLE_MARKER in content:
        return content

    # Spectator-only mode positions the extra panel on screen regardless of
    # the offset. Use world-space placement to move it out of the flat view.
    original = re.compile(rb'^([ \t]*)SendToConsole\("cc_spectator_only 1"\)(\r?\n)', re.M)
    replacement = (
        rb'\1-- AnkerGames single subtitle HUD\2'
        rb'\1SendToConsole("cc_spectator_only 0")\2'
        rb'\1SendToConsole("cc_vr_vertical_offset -1000")\2'
    )
    patched, count = original.subn(replacement, content)
    if count != 1:
        raise ValueError("the mod does not have the expected subtitle setup")
    return patched


def fix_quickload(content):
    """Enable fake VR before restoring the saved camera and player state."""
    if QUICKLOAD_MARKER in content:
        return content

    if OLD_QUICKLOAD_MARKER in content:
        # v3 toggled fake VR during player activation. That can move the camera
        # out of the saved room. Remove only the block that v3 inserted.
        old_patch = re.compile(
            rb'^[ \t]*' + re.escape(OLD_QUICKLOAD_MARKER) + rb'\r?\n'
            rb'(?:[ \t]*--[^\r\n]*\r?\n){3}'
            rb'[ \t]*if not Convars:GetBool\("vr_enable_fake_vr"\) then\r?\n'
            rb'[ \t]*SendToConsole\("vr_enable_fake_vr 1"\)\r?\n'
            rb'[ \t]*end\r?\n', re.M)
        content, count = old_patch.subn(b'', content)
        if count != 1:
            raise ValueError("the previous quickload patch does not match v3")

    original = re.compile(
        rb'^([ \t]*)(SendToConsole\("bind " \.\. QUICK_LOAD \.\. " \\")'
        rb'vr_enable_fake_vr 0;vr_enable_fake_vr 0;load quick(\\""\))(\r?\n)',
        re.M)
    replacement = (
        rb'\1' + QUICKLOAD_MARKER + rb'\4'
        rb'\1\2vr_enable_fake_vr 1;load quick\3\4'
    )
    patched, count = original.subn(replacement, content)
    if count != 1:
        raise ValueError("the mod does not have the expected quickload binding")
    return patched


def fix_vr_save_check(content):
    """Only warn about VR saves that NoVR has not written yet.

    The mod warns when it finds prop_hmd_avatar, assuming the class only comes
    from a VR save. With -novr +vr_enable_fake_vr 1 the engine creates that
    avatar and the VR hands on every map, and the next save stores them, so
    every save written by NoVR carries the class and the warning came back on
    every load. novr_precachemodels is spawned by the mod after this check and
    is therefore in every save NoVR wrote, but not in a save from VR.
    """
    if VR_SAVE_MARKER in content:
        return content

    original = re.compile(
        rb'^([ \t]*)if Entities:FindByClassname\(nil, "prop_hmd_avatar"\) then(\r?\n)',
        re.M)
    replacement = (
        rb'\1-- AnkerGames NoVR save check: the fake-VR engine creates the HMD\2'
        rb'\1-- avatar on every NoVR map and the save stores it, so the class\2'
        rb'\1-- alone does not identify a VR save. novr_precachemodels is spawned\2'
        rb'\1-- by the mod after this point and is in every save NoVR wrote.\2'
        rb'\1if Entities:FindByClassname(nil, "prop_hmd_avatar") and\2'
        rb'\1    not Entities:FindByName(nil, "novr_precachemodels") then\2'
    )
    patched, count = original.subn(replacement, content)
    if count != 1:
        raise ValueError("the mod does not have the expected VR save check")
    return patched


def fix_scripts(game):
    script = game / "hlvr/scripts/vscripts/novr.lua"
    content = script.read_bytes()
    if not content.startswith(b'if GlobalSys:CommandLineCheck("-novr") then'):
        raise ValueError(f"{script} does not have the expected NoVR guard")

    try:
        patched = fix_vr_save_check(fix_quickload(fix_subtitles(content)))
    except ValueError as error:
        raise ValueError(f"{script}: {error}") from error
    if patched == content:
        return

    with tempfile.NamedTemporaryFile(dir=script.parent, delete=False) as output:
        temporary = Path(output.name)
        try:
            output.write(patched)
            output.flush()
            temporary.chmod(stat.S_IMODE(script.stat().st_mode))
            os.replace(temporary, script)
        finally:
            temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    try:
        fix_scripts(Path(sys.argv[1]))
    except (OSError, ValueError) as error:
        sys.exit(f"[half-life-alyx-novr-subtitles] {error}")
