"""Keep the flat subtitle HUD in the installed HLA-NoVR mod."""

import os
from pathlib import Path
import re
import stat
import sys
import tempfile


def fix_subtitles(game):
    script = game / "hlvr/scripts/vscripts/novr.lua"
    content = script.read_bytes()
    if not content.startswith(b'if GlobalSys:CommandLineCheck("-novr") then'):
        raise ValueError(f"{script} does not have the expected NoVR guard")

    if b'-- AnkerGames single subtitle HUD' in content:
        return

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
        raise ValueError(f"{script} does not have the expected subtitle setup")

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
        fix_subtitles(Path(sys.argv[1]))
    except (OSError, ValueError) as error:
        sys.exit(f"[half-life-alyx-novr-subtitles] {error}")
