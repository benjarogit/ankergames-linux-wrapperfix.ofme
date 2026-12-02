"""Apply the AnkerGames fixes to an installed HLA-NoVR mod.

Keep the screen subtitle HUD and avoid a false VR-save warning when a
save carries the NoVR marker. Restore the upstream quickload binding and
provide an interaction fallback for the Scout figure in Russell's lab.
All edits are inside the existing -novr branch.
"""

import hashlib
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import sys
import tempfile
import time

SUBTITLE_MARKER = b'-- AnkerGames single subtitle HUD'
QUICKLOAD_MARKER = b'-- AnkerGames quickload fix: enable fake VR before loading'
OLD_QUICKLOAD_MARKER = b'-- AnkerGames quickload fix: F9 switches vr_enable_fake_vr off before'
VR_SAVE_MARKER = b'-- AnkerGames NoVR save check'
SCOUT_MARKER = b'-- AnkerGames Russell lab pickup'
SCOUT_HINT_MARKER = b'-- AnkerGames Russell lab hint'

# Windows server.dll from the Alyx build used to reproduce the NoVR issue.
# The pistol calls the player virtual method at +0xa88 for its shot origin.
# In the reproduced NoVR state that VR-hand lookup returned the map origin.
# The engine's own diagnostic shot uses the eye-position method at +0x5a0.
PISTOL_SERVER_HASH = "d42176738b96e66a6a233dd0dc4d35f421cbe7de37c30e0db25339165f38d082"
PISTOL_SHOT_RVA = 0xa27516
PISTOL_SHOT_ORIGINAL = bytes.fromhex("ff 90 88 0a 00 00")
PISTOL_SHOT_EYE = bytes.fromhex("ff 90 a0 05 00 00")
SCOUT_SCRIPT = br'''
    -- AnkerGames Russell lab pickup
    local scoutHolderName = "ankergames_scout_holder"

    local function scoutView(player, offset)
        return player:EyePosition() + RotatePosition(Vector(0, 0, 0), player:GetAngles(), offset)
    end

    local function scoutTrace(player, distance)
        local trace = {
            startpos = player:EyePosition(),
            endpos = scoutView(player, Vector(distance, 0, 0)),
            ignore = player,
            mask = -1
        }
        TraceLine(trace)
        return trace
    end

    local function scoutOrigin(position)
        return string.format("%f %f %f", position.x, position.y, position.z)
    end

    local function trackScout(player, figure, holder)
        holder:SetThink(function()
            if not IsValidEntity(player) or not IsValidEntity(figure) or figure:GetMoveParent() ~= holder then
                return nil
            end
            holder:SetOrigin(scoutView(player, Vector(24, -7, -9)))
            return 0.02
        end, "CarryScout", 0)
    end

    Convars:RegisterCommand("ankergames_scout_interact", function()
        local player = Entities:GetLocalPlayer()
        if not player then return end
        local figure = Entities:FindByName(nil, "figure_player")
        if GetMapName() ~= "a1_intro_world_2" or not figure or figure:GetClassname() ~= "prop_physics" then
            SendToConsole("+use;useextra")
            return
        end

        local holder = Entities:FindByName(nil, scoutHolderName)
        local tableTrigger = Entities:FindByName(nil, "trigger_map_figure")
        if holder and figure:GetMoveParent() == holder then
            local trace = scoutTrace(player, 72)
            local position = (trace.pos or trace.endpos) + Vector(0, 0, 6)
            -- Allow the figurine to settle inside the small trigger when
            -- the player aims at the spot on the hologram table.
            if tableTrigger and VectorDistanceSq(trace.pos or trace.endpos, tableTrigger:GetOrigin()) <= 144 then
                position = tableTrigger:GetOrigin() + Vector(0, 0, 10)
            end
            local teleporter = SpawnEntityFromTableSynchronous("point_teleport", {
                target = "figure_player", origin = scoutOrigin(position)
            })
            if not teleporter then return end
            figure:SetParent(nil, "")
            DoEntFireByInstanceHandle(teleporter, "Teleport", "", 0, player, player)
            DoEntFireByInstanceHandle(figure, "EnableMotion", "", 0.05, player, player)
            DoEntFireByInstanceHandle(teleporter, "Kill", "", 0.15, nil, nil)
            DoEntFireByInstanceHandle(holder, "Kill", "", 0.15, nil, nil)
            return
        end

        if not tableTrigger or scoutTrace(player, 80).enthit ~= figure then
            SendToConsole("+use;useextra")
            return
        end

        holder = SpawnEntityFromTableSynchronous("info_target", {
            targetname = scoutHolderName,
            origin = scoutOrigin(scoutView(player, Vector(24, -7, -9)))
        })
        if not holder then return end
        DoEntFireByInstanceHandle(figure, "DisableMotion", "", 0, player, player)
        figure:SetParent(holder, "")
        figure:SetLocalOrigin(Vector(0, 0, 0))
        trackScout(player, figure, holder)
    end, "", 0)
'''
SCOUT_HINT_SCRIPT = br'''
    -- AnkerGames Russell lab hint
    local function watchScoutScene(player)
        local hintShown = false
        player:SetThink(function()
            local tableTrigger = Entities:FindByName(nil, "trigger_map_figure")
            if not tableTrigger or not Entities:FindByName(nil, "figure_player") then
                SendToConsole("alias +useextra \"+use;useextra\"")
                return nil
            end

            if not hintShown and VectorDistanceSq(player:GetOrigin(), tableTrigger:GetOrigin()) <= 192 * 192 then
                local key = "[" .. string.upper(INTERACT) .. "]"
                local message = key .. " Pick up the Scout figure and place it on the hologram table."
                if GlobalSys:CommandLineCheck("-ankergames-german") then
                    message = key .. " Scout-Figur aufnehmen und auf den Holotisch legen."
                end
                local hint = SpawnEntityFromTableSynchronous("game_text", {
                    message = message, spawnflags = 1, channel = 4,
                    x = -1, y = 0.68, effect = 0, color = "230 230 230",
                    fadein = 0.1, fadeout = 0.3, holdtime = 7
                })
                if hint then
                    DoEntFireByInstanceHandle(hint, "Display", "", 0, player, player)
                    DoEntFireByInstanceHandle(hint, "Kill", "", 8, nil, nil)
                end
                hintShown = true
            end
            return 0.25
        end, "WatchScoutScene", 0.25)
    end
'''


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


def restore_quickload(content):
    """Remove earlier wrapper changes to F9 and fake-VR activation."""
    if OLD_QUICKLOAD_MARKER in content:
        old_patch = re.compile(
            rb'^[ \t]*' + re.escape(OLD_QUICKLOAD_MARKER) + rb'\r?\n'
            rb'(?:[ \t]*--[^\r\n]*\r?\n){3}'
            rb'[ \t]*if not Convars:GetBool\("vr_enable_fake_vr"\) then\r?\n'
            rb'[ \t]*SendToConsole\("vr_enable_fake_vr 1"\)\r?\n'
            rb'[ \t]*end\r?\n', re.M)
        content, count = old_patch.subn(b'', content)
        if count != 1:
            raise ValueError("the previous quickload patch does not match v3")

    if QUICKLOAD_MARKER in content:
        old_binding = re.compile(
            rb'^[ \t]*' + re.escape(QUICKLOAD_MARKER) + rb'\r?\n'
            rb'([ \t]*SendToConsole\("bind " \.\. QUICK_LOAD \.\. " \\")'
            rb'vr_enable_fake_vr 1;load quick(\\""\)\r?\n)', re.M)
        content, count = old_binding.subn(
            rb'\1vr_enable_fake_vr 0;vr_enable_fake_vr 0;load quick\2', content)
        if count != 1:
            raise ValueError("the previous quickload binding does not match v4")

    return content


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


def fix_russell_pickup(content):
    """Keep normal NoVR use except when aiming at or carrying the Scout."""
    if SCOUT_MARKER in content:
        return content

    command = b'    Convars:RegisterCommand("useextra", function()'
    binding = br'                SendToConsole("alias +useextra \"+use;useextra\"")'
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    if content.count(command + newline) != 1 or content.count(binding + newline) != 1:
        raise ValueError("the mod does not have the expected interaction command and binding")

    setup = br'''                if GetMapName() == "a1_intro_world_2" then
                    SendToConsole("alias +useextra ankergames_scout_interact")
                    local player = Entities:GetLocalPlayer()
                    local figure = Entities:FindByName(nil, "figure_player")
                    local holder = Entities:FindByName(nil, scoutHolderName)
                    if figure and holder and figure:GetMoveParent() == holder then
                        trackScout(player, figure, holder)
                    end
                else
                    SendToConsole("alias +useextra \"+use;useextra\"")
                end'''
    content = content.replace(command, SCOUT_SCRIPT.strip(b'\n').replace(b'\n', newline) + newline * 2 + command, 1)
    return content.replace(binding, setup.replace(b'\n', newline), 1)


def fix_russell_hint(content):
    """Add the lab instruction to new installations and to v7 installations."""
    if SCOUT_HINT_MARKER in content:
        return content

    command = b'    Convars:RegisterCommand("ankergames_scout_interact", function()'
    setup = br'''                if GetMapName() == "a1_intro_world_2" then
                    SendToConsole("alias +useextra ankergames_scout_interact")'''
    scoped_setup = br'''                if GetMapName() == "a1_intro_world_2" and Entities:FindByName(nil, "trigger_map_figure") then
                    SendToConsole("alias +useextra ankergames_scout_interact")'''
    player = b'                    local player = Entities:GetLocalPlayer()'
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    activation = newline.join((setup.replace(b'\n', newline), player, b''))
    if content.count(command + newline) != 1 or content.count(activation) != 1:
        raise ValueError("the mod does not have the expected lab interaction setup")

    hint = SCOUT_HINT_SCRIPT.strip(b'\n').replace(b'\n', newline)
    activation_with_hint = newline.join((scoped_setup.replace(b'\n', newline), player,
                                         b'                    watchScoutScene(player)', b''))
    content = content.replace(command, hint + newline * 2 + command, 1)
    return content.replace(activation, activation_with_hint, 1)


def fix_scripts(game):
    script = game / "hlvr/scripts/vscripts/novr.lua"
    content = script.read_bytes()
    if not content.startswith(b'if GlobalSys:CommandLineCheck("-novr") then'):
        raise ValueError(f"{script} does not have the expected NoVR guard")

    try:
        patched = restore_quickload(content)
        patched = fix_subtitles(patched)
        patched = fix_vr_save_check(patched)
        patched = fix_russell_pickup(patched)
        patched = fix_russell_hint(patched)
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


def launcher_processes(pid):
    """Follow the owned launch through UMU and its Wine runtime."""
    pending = [pid]
    seen = set()
    while pending:
        process = pending.pop()
        if process in seen:
            continue
        seen.add(process)
        proc = Path("/proc") / str(process)
        yield proc
        for children in (proc / "task").glob("*/children"):
            try:
                pending.extend(map(int, children.read_text().split()))
            except (OSError, ValueError):
                continue


def fix_pistol_process(proc, server):
    """Correct the one pistol call after verifying the loaded game module."""
    if (proc / "comm").read_text().strip() != "hlvr.exe":
        return False
    arguments = (proc / "cmdline").read_bytes().split(b'\0')
    if b'-novr' not in arguments:
        return False

    server_inode = server.stat().st_ino
    for line in (proc / "maps").read_text().splitlines():
        address, _permissions, offset, _device, inode, *path = line.split(maxsplit=5)
        if offset != "00000000" or int(inode) != server_inode or not path:
            continue
        if Path(path[0]) != server:
            continue
        call = int(address.split("-", 1)[0], 16) + PISTOL_SHOT_RVA
        with (proc / "mem").open("r+b", buffering=0) as memory:
            fd = memory.fileno()
            instruction = os.pread(fd, len(PISTOL_SHOT_ORIGINAL), call)
            if instruction == PISTOL_SHOT_EYE:
                return True
            if instruction != PISTOL_SHOT_ORIGINAL:
                return False
            written = os.pwrite(fd, PISTOL_SHOT_EYE[2:4], call + 2)
            if written == 2 and os.pread(fd, len(PISTOL_SHOT_EYE), call) == PISTOL_SHOT_EYE:
                return True
            os.pwrite(fd, PISTOL_SHOT_ORIGINAL[2:4], call + 2)
            raise OSError("the pistol origin correction could not be verified")
    return False


def launch_with_pistol_fix(game, command):
    server = game / "hlvr/bin/win64/server.dll"
    try:
        digest = hashlib.sha256(server.read_bytes()).hexdigest()
    except OSError:
        digest = None
    if digest != PISTOL_SERVER_HASH:
        os.execvpe(command[0], command, os.environ)

    child = subprocess.Popen(command)

    def forward(signum, _frame):
        if child.poll() is None:
            child.send_signal(signum)

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, forward)

    deadline = time.monotonic() + 60
    while child.poll() is None and time.monotonic() < deadline:
        applied = False
        for proc in launcher_processes(child.pid):
            try:
                if fix_pistol_process(proc, server):
                    applied = True
                    break
            except OSError:
                continue
        if applied:
            print("[half-life-alyx-starter] NoVR pistol origin fix applied", file=sys.stderr, flush=True)
            break
        time.sleep(0.1)
    else:
        if child.poll() is None:
            print("[half-life-alyx-starter] could not apply the NoVR pistol origin fix",
                  file=sys.stderr, flush=True)
    status = child.wait()
    return status if status >= 0 else 128 - status


if __name__ == "__main__":
    try:
        if sys.argv[1] == "--launch-pistol-origin":
            sys.exit(launch_with_pistol_fix(Path(sys.argv[2]).resolve(), sys.argv[3:]))
        fix_scripts(Path(sys.argv[1]))
    except (OSError, ValueError) as error:
        sys.exit(f"[half-life-alyx-novr-subtitles] {error}")
