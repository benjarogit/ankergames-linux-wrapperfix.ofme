"""Apply the AnkerGames fixes to an installed HLA-NoVR mod.

Keep the screen subtitle HUD and avoid a false VR-save warning when a
save carries the NoVR marker. Restore the upstream quickload binding and
provide an interaction fallback for the Scout figure in Russell's lab
and a crouch-jump hint at the Quarantine Zone window.
Restore the multitool on Quarantine Zone saves that do not contain it.
Collect loose ammo and resin within reach and show the train-door bar hint.
Show health station guidance and restore the weapon selector glyphs.
Lua edits are inside the existing -novr branch. The glyphs only affect the
mod's own package.
"""

from contextlib import ExitStack
import errno
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import time
import zipfile
import zlib

SUBTITLE_MARKER = b'-- AnkerGames single subtitle HUD'
QUICKLOAD_MARKER = b'-- AnkerGames quickload fix: enable fake VR before loading'
OLD_QUICKLOAD_MARKER = b'-- AnkerGames quickload fix: F9 switches vr_enable_fake_vr off before'
VR_SAVE_MARKER = b'-- AnkerGames NoVR save check'
SCOUT_MARKER = b'-- AnkerGames Russell lab pickup'
SCOUT_HINT_MARKER = b'-- AnkerGames Russell lab hint'
WINDOW_HINT_MARKER = b'-- AnkerGames Quarantine Zone window hint'
MULTITOOL_MARKER = b'-- AnkerGames Quarantine Zone multitool recovery'
SUPPLY_PICKUP_MARKER = b'-- AnkerGames direct ammo and resin pickup'
TRAIN_BAR_HINT_MARKER = b'-- AnkerGames train-door bar hint'
HEALTH_STATION_HINT_MARKER = b'-- AnkerGames health station hint'
IMPULSE_101_MARKER = b'-- AnkerGames desktop loadout after the native all-weapons cheat'

WEAPON_ICON_GLYPHS = {
    b"weapon_physcannon": b"b",
    b"weapon_pistol": b"c",
    b"weapon_shotgun": b"d",
    b"weapon_ar2": b"e",
    b"weapon_smg1": b"e",
}
HUD_PACK_FILES = {
    (b"scripts", b"weapon_manifest", b"txt"),
    (b"resource", b"clientscheme", b"res"),
    (b"scripts", b"hudlayout", b"res"),
    *((b"scripts", name, b"txt") for name in WEAPON_ICON_GLYPHS),
}

# Windows server.dll from the Alyx build used to reproduce the NoVR issue.
# The pistol and both shotgun firing paths ask the player for a VR-hand
# position at +0xa88. In NoVR that can return the map origin. Use the same
# eye-position method (+0x5a0) that the diagnostic shot uses.
WEAPON_SERVER_HASH = "d42176738b96e66a6a233dd0dc4d35f421cbe7de37c30e0db25339165f38d082"
WEAPON_SHOT_ORIGINAL = bytes.fromhex("ff 90 88 0a 00 00")
WEAPON_SHOT_EYE = bytes.fromhex("ff 90 a0 05 00 00")
WEAPON_ORIGIN_PATCHES = tuple(
    (offset, WEAPON_SHOT_ORIGINAL, WEAPON_SHOT_EYE)
    for offset in (0xa27516, 0x854551, 0x854a17, 0x6029b4)
) + (
    # A hybrid save can keep the virtual hand's angles after the cheat.
    # In the NoVR process, use the existing desktop eye-angle fallback.
    (0xa4eccd, bytes.fromhex("0f 87 43 02 00 00"), bytes.fromhex("e9 44 02 00 00 90")),
)
# Player weapon switching can continue past the empty-ammo check.
EMPTY_WEAPON_SWITCH_PATCH = (0x324d32, bytes.fromhex("75 66"), bytes.fromhex("eb 66"))
# Keep the client weapon selection visibility check and allow an empty entry.
EMPTY_WEAPON_SELECTION_PATCH = (0x533036, bytes.fromhex("74 08"), bytes.fromhex("90 90"))

# Windows client.dll for the same build. A NoVR save can restore a VR
# avatar while the active weapon still uses the desktop ammo counter.
# In that counter alone, continue with the desktop weapon and call the
# VGUI setters directly so they honor the counter's visibility request.
HUD_CLIENT_HASH = "304140d1f858a5c9ac6dc991df1b65c8d2d2460e9eeb4d31a4ed4c04e2fcea46"
HUD_PATCHES = (
    # Route missing VR hands and unresolved gloves to the status update.
    (0x0bdb7c, bytes.fromhex("0f 84 4b 17 00 00"), bytes.fromhex("0f 84 78 12 00 00")),
    (0x0bdbf9, bytes.fromhex("0f 84 16 13 00 00"), bytes.fromhex("0f 84 fb 11 00 00")),
    (0x0bf030, bytes.fromhex("e9 e0 fe ff ff"), bytes.fromhex("e9 c5 fd ff ff")),
    # Feed the existing heart renderer and resin label from the local pawn's
    # GetHealth() and m_nCraftingCurrency, without looking through a VR hand.
    (0x0bee07, bytes.fromhex("41 8b 96 88 09 00 00 b8 ff 7f 00 00 4c 8b 05 be 6f f5 00 8b ca 81 e1 ff 7f 00 00 "
                            "83 fa ff 0f 45 c1 81 e2 00 80 ff ff 0b c2 83 f8 fd"),
     bytes.fromhex("48 8b 4d 80 48 8b 01 ff 90 20 05 00 00 8b d0 48 8b ce e8 b2 63 17 00 "
                   "48 8b 45 80 8b 98 44 2b 00 00 eb 4c") + b"\x90" * 9),
    # Reuse the skipped VR resin lookup for the NoVR visibility check. Hide
    # the HUD during startup and all-HUD suppression (hidehud bits 32 and 4).
    (0x0bee43, bytes.fromhex("4d 8b 44 c8 18 4d 85 c0 74 26 8b ca 81 e1 ff 01 00 00 48 6b d1 78 "
                            "49 03 d0 74 15 39 42 10 75 10"),
     bytes.fromhex("48 8b 05 4e 71 fc 00 48 85 c0 0f 84 7e 04 00 00 f6 40 58 24 0f 85 74 04 00 00 "
                   "e9 60 04 00 00 90")),
    # A missing glove path never saved a pointer in this stack slot.
    (0x0bef10, bytes.fromhex("4c 8b 7c 24 70"), bytes.fromhex("4d 31 ff 66 90")),
    # Replace the glove requirement and keep the original HUD size check.
    (0x0bf2bd, bytes.fromhex("4d 85 ff 74 0f"), bytes.fromhex("e9 81 fb ff ff")),
    (0x70e344, bytes.fromhex("74 14"), bytes.fromhex("eb 14")),
    (0x70e39c, bytes.fromhex("41 ff 90 70 01 00 00"), bytes.fromhex("e8 4f d9 2d 00 66 90")),
    (0x70e3ab, bytes.fromhex("41 ff 90 68 01 00 00"), bytes.fromhex("e8 e0 d8 2d 00 66 90")),
    # NoVR's weapon definitions leave the ammo glyph blank. Keep the two
    # counts and skip the separate pass that draws the clipped placeholder.
    (0x70ec48, bytes.fromhex("0f 84 fb 00 00 00"), bytes.fromhex("e9 fc 00 00 00 90")),
)

FIX_REPO = "benjarogit/ankergames-linux-wrapperfix.ofme"
FIX_TAG = re.compile(r"alyx-linux-v([1-9][0-9]{0,8})")
FIX_ARCHIVE = "alyx-linux-fix.zip"
FIX_FILES = (
    "fix-half-life-alyx.sh",
    "prepare-half-life-alyx-launcher.sh",
    "half-life-alyx-starter.sh",
    "install-half-life-alyx-novr.sh",
    "half-life-alyx-novr-subtitles.py",
)
STARTER = "half-life-alyx-starter.sh"
FIX_HELPER = "half-life-alyx-novr-subtitles.py"
FIX_MAX_BYTES = 2 * 1024 * 1024
FIX_CHECK_INTERVAL = 24 * 60 * 60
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
LEGACY_SCOUT_HINT_DISPLAY = br'''                local hint = SpawnEntityFromTableSynchronous("game_text", {
                    message = message, spawnflags = 1, channel = 4,
                    x = -1, y = 0.68, effect = 0, color = "230 230 230",
                    fadein = 0.1, fadeout = 0.3, holdtime = 7
                })
                if hint then
                    DoEntFireByInstanceHandle(hint, "Display", "", 0, player, player)
                    DoEntFireByInstanceHandle(hint, "Kill", "", 8, nil, nil)
                end
                hintShown = true'''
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
                hintShown = showNoVRHint(player, message, 7)
            end
            return 0.25
        end, "WatchScoutScene", 0.25)
    end
'''
WINDOW_HINT_SCRIPT = br'''
    -- AnkerGames Quarantine Zone window hint
    local function showNoVRHint(player, message, seconds, y)
        -- NoVR refreshes the wrist-pocket HUD on channel 4.
        local hint = SpawnEntityFromTableSynchronous("game_text", {
            targetname = "ankergames_guidance_hint", spawnflags = "1", channel = 5,
            x = -1, y = y or 0.68, effect = 0, color = "230 230 230",
            fadein = 0.1, fadeout = 0.3, holdtime = seconds
        })
        if not hint then return false end
        DoEntFireByInstanceHandle(hint, "SetText", message, 0, player, player)
        DoEntFireByInstanceHandle(hint, "Display", "", 0.05, player, player)
        DoEntFireByInstanceHandle(hint, "Kill", "", seconds + 1, nil, nil)
        return true
    end

    local function watchQuarantineWindow(player)
        -- Use the map's traversal window and its exterior direction. The
        -- original hint volume is enabled only while the puzzle crate is in place.
        local window = Vector(-2219, 2808, 192)
        player:SetThink(function()
            local offset = player:GetOrigin() - window
            if offset.z < -32 or offset.z > 76 or
                offset.x * offset.x + offset.y * offset.y > 160 * 160 or
                offset.x * 76 + offset.y * 92 <= 0 then
                return 0.25
            end

            local jump = string.upper(JUMP)
            local crouch = string.upper(CROUCH)
            local message
            if GlobalSys:CommandLineCheck("-ankergames-german") then
                if jump == "SPACE" then jump = "Leertaste" end
                if crouch == "CTRL" then crouch = "Strg" end
                message = "Ins Fenster springen mit [" .. jump .. "] und in der Luft [" .. crouch .. "] halten."
            else
                message = "Jump through the window with [" .. jump .. "] and hold [" .. crouch .. "] in midair."
            end
            if not showNoVRHint(player, message, 8) then return 0.25 end
        end, "WatchQuarantineWindow", 0.25)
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


def fix_quarantine_window_hint(content):
    """Display the window hint on approach, including after loading a save."""
    if WINDOW_HINT_MARKER in content:
        return content

    newline = b'\r\n' if b'\r\n' in content else b'\n'
    early_hint = b'    ' + SCOUT_HINT_MARKER
    callback = b'    function ShowCrouchJumpTutorial()'
    setup = newline.join((
        b'                if GetMapName() == "a2_quarantine_entrance" then',
        b'                    if not loading_save_file then',
        b'                        -- Default Junction Rotations',
    ))
    redirect = newline.join((
        b'                        ent = Entities:FindByName(nil, "28677_hint_mantle_delay")',
        b'                        ent:RedirectOutput("OnTrigger", "ShowCrouchJumpTutorial", ent)',
        b'', b'',
    ))
    if any(content.count(anchor) != 1 for anchor in (early_hint, callback, setup, redirect)):
        raise ValueError("the mod does not have the expected Quarantine Zone window tutorial")

    hint = WINDOW_HINT_SCRIPT.strip(b'\n').replace(b'\n', newline)
    # An existing save may still connect the original callback to the relay.
    skip_saved_redirect = b'        if GetMapName() == "a2_quarantine_entrance" then return end'
    content = content.replace(early_hint, hint + newline * 2 + early_hint, 1)
    content = content.replace(
        LEGACY_SCOUT_HINT_DISPLAY.replace(b'\n', newline),
        b'                hintShown = showNoVRHint(player, message, 7)', 1)
    content = content.replace(callback, callback + newline + skip_saved_redirect, 1)
    content = content.replace(redirect, b'', 1)
    start = b'                    watchQuarantineWindow(Entities:GetLocalPlayer())'
    return content.replace(setup, setup.replace(newline, newline + start + newline, 1), 1)


def fix_quarantine_multitool(content):
    """Keep NoVR saves playable if the initial multitool grant was missed."""
    if MULTITOOL_MARKER in content:
        return content

    newline = b'\r\n' if b'\r\n' in content else b'\n'
    anchor = newline.join((
        b'            else',
        b'                if is_on_map_or_later("a2_pistol") then',
        b'                    SendToConsole("give weapon_physcannon")',
        b'                end',
        b'',
        b'                ent = Entities:FindByClassname(nil, "info_hlvr_toner_port")',
    ))
    if content.count(anchor) != 1:
        raise ValueError("the mod does not have the expected saved-game multitool grant")

    recovery = newline.join((
        b'                -- AnkerGames Quarantine Zone multitool recovery',
        b'                elseif GetMapName() == "a2_quarantine_entrance" and',
        b'                    not Entities:FindByClassname(nil, "weapon_physcannon") then',
        b'                    SendToConsole("give weapon_physcannon")',
    ))
    return content.replace(anchor, anchor.replace(
        newline + b'                end', newline + recovery + newline + b'                end', 1), 1)


SUPPLY_PICKUP_SCRIPT = br'''
    -- AnkerGames direct ammo and resin pickup
    local supplyClasses = {
        item_hlvr_crafting_currency_small = true,
        item_hlvr_crafting_currency_large = true,
        item_hlvr_clip_energygun = true,
        item_hlvr_clip_generic_pistol = true,
        item_hlvr_clip_energygun_multiple = true,
        item_hlvr_clip_generic_pistol_multiple = true,
        item_hlvr_clip_shotgun_multiple = true,
        item_hlvr_clip_shotgun_single = true,
        item_hlvr_clip_rapidfire = true
    }

    local function canCollectSupply(ent)
        if not ent then return false end
        local class = ent:GetClassname()
        -- This magazine is held by a scripted barnacle until its release.
        return supplyClasses[class] and not ent:GetMoveParent() and
            ent:GetName() ~= "base_dropdown_barnacle_2_ammo" and
            ((class ~= "item_hlvr_clip_energygun_multiple" and
              class ~= "item_hlvr_clip_generic_pistol_multiple") or ent:Attribute_GetIntValue("used", 0) == 0)
    end

    local function findSupplyInReach(player)
        local reach = 80
        local trace = scoutTrace(player, reach)
        local target = trace.enthit
        if canCollectSupply(target) then return target end
        -- Keep a direct hit on any other entity available to the normal Use path.
        if target and target:GetClassname() ~= "worldent" then return nil end

        -- Give small items on the floor a narrow margin around the reticle.
        local eye = trace.startpos
        local aim = (trace.endpos - eye) * (1 / reach)
        local best, bestOffset = nil, 8 * 8
        for _, ent in pairs(Entities:FindAllInSphere(trace.pos or trace.endpos, 16)) do
            if canCollectSupply(ent) then
                local center = ent:GetCenter()
                local delta = center - eye
                local depth = delta.x * aim.x + delta.y * aim.y + delta.z * aim.z
                local offset = VectorDistanceSq(center, eye + aim * depth)
                if depth > 0 and VectorDistanceSq(center, eye) <= reach * reach and offset < bestOffset then
                    local sight = {startpos = eye, endpos = center, ignore = player, mask = -1}
                    TraceLine(sight)
                    if sight.enthit == ent then
                        best, bestOffset = ent, offset
                    end
                end
            end
        end
        return best
    end

    Convars:RegisterCommand("ankergames_collect_or_use", function()
        local player = Entities:GetLocalPlayer()
        if not player or player:GetHealth() <= 0 then return end
        local supply = findSupplyInReach(player)
        if supply then
            -- Run NoVR's pickup handler before native Use can pull or drop the item.
            DoEntFireByInstanceHandle(supply, "RunScriptFile", "useextra", 0, player, player)
        else
            SendToConsole("+use;useextra")
        end
    end, "", 0)
'''

TRAIN_BAR_HINT_SCRIPT = br'''
    -- AnkerGames train-door bar hint
    local function watchTrainDoorBars(player)
        if GetMapName() ~= "a2_pistol" then return end
        local bars = {["9074"] = true, ["9075"] = true}

        player:SetThink(function()
            local eye = player:EyePosition()
            for id in pairs(bars) do
                local bar = Entities:FindByName(nil, id .. "_rebar")
                -- The loose pipe can still exist after the door has been freed.
                if not bar or not Entities:FindByName(nil, id .. "_constraint_rebar") then
                    bars[id] = nil
                elseif VectorDistanceSq(eye, bar:GetCenter()) <= 120 * 120 then
                    if scoutTrace(player, 120).enthit == bar then
                        local message = "Shoot the bar to free the train door."
                        if GlobalSys:CommandLineCheck("-ankergames-german") then
                            message = "Schie\195\159e auf die Stange, um die Zugt\195\188r freizugeben."
                        end
                        if showNoVRHint(player, message, 5) then bars[id] = nil end
                        break
                    end
                end
            end
            if next(bars) then return 0.25 end
        end, "WatchTrainDoorBars", 0.25)
    end
'''


def fix_supply_pickup(content):
    """Prefer the existing inventory action for loose ammo and resin within reach."""
    if SUPPLY_PICKUP_MARKER in content:
        return content

    newline = b'\r\n' if b'\r\n' in content else b'\n'
    anchor = b'    Convars:RegisterCommand("useextra", function()'
    binding = br'SendToConsole("alias +useextra \"+use;useextra\"")'
    scout_fallback = b'SendToConsole("+use;useextra")'
    if content.count(anchor) != 1 or content.count(binding) != 2 or content.count(scout_fallback) != 2:
        raise ValueError("the mod does not have the expected NoVR interaction bindings")
    content = content.replace(binding, b'SendToConsole("alias +useextra ankergames_collect_or_use")')
    content = content.replace(scout_fallback, b'SendToConsole("ankergames_collect_or_use")')
    return content.replace(anchor, SUPPLY_PICKUP_SCRIPT.replace(b'\n', newline) + newline + anchor, 1)



SUPPLY_REACH_MARKER = b'-- AnkerGames visible loose health pens and supplies'


def fix_loose_supply_reach(content):
    if SUPPLY_REACH_MARKER in content:
        return content
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    edits = (
        (b'    local function findSupplyInReach(player)\n'
         b'        local reach = 80\n'
         b'        local trace = scoutTrace(player, reach)',
         b'    local function findSupplyInReach(player, trace)\n'
         b'        local reach = 80\n'
         b'        trace = trace or scoutTrace(player, reach)'),
        (b'    local supplyClasses = {',
         b'    ' + SUPPLY_REACH_MARKER + b'\n    local supplyClasses = {\n        item_healthvial = true,'),
        (b'        return supplyClasses[class] and not ent:GetMoveParent() and\n',
         b'        return supplyClasses[class] and not ent:GetMoveParent() and\n'
         b'            ent:Attribute_GetIntValue("no_pick_up", 0) == 0 and\n'
         b'            (class ~= "item_healthvial" or ent:Attribute_GetIntValue("picked_up", 0) == 0) and\n'),
        (b'        local best, bestOffset = nil, 8 * 8\n'
         b'        for _, ent in pairs(Entities:FindAllInSphere(trace.pos or trace.endpos, 16)) do',
         b'        local best, bestOffset = nil, math.huge\n'
         b'        for _, ent in pairs(Entities:FindAllInSphere(eye + aim * (reach / 2), reach / 2 + 2)) do'),
        (b'                if depth > 0 and VectorDistanceSq(center, eye) <= reach * reach and offset < bestOffset then',
         b'                local margin = ent:GetClassname() == "item_healthvial" and 11 or 8\n'
         b'                if depth > 0 and VectorDistanceSq(center, eye) <= reach * reach and\n'
         b'                    offset <= margin * margin and offset < bestOffset then'),
        (b'                    local sight = {startpos = eye, endpos = center, ignore = player, mask = -1}',
         b'                    local endpos = center + delta:Normalized() * 2\n'
         b'                    local sight = {startpos = eye, endpos = endpos, ignore = player, mask = -1}'),
    )
    for old, new in edits:
        old, new = old.replace(b'\n', newline), new.replace(b'\n', newline)
        if content.count(old) != 1:
            raise ValueError("the mod does not have the expected loose-supply pickup code")
        content = content.replace(old, new, 1)
    return content


def fix_first_health_pen_pickup(content):
    marker = b'-- AnkerGames store the first health pen while showing its tutorial'
    if marker in content:
        return content
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    start = b'elseif class == "item_healthvial" then' + newline
    finish = b'elseif class == "item_hlvr_prop_battery" or class == "item_hlvr_health_station_vial"'
    if content.count(start) != 1:
        return content
    lo = content.index(start)
    hi = content.find(finish, lo)
    if hi < 0:
        return content
    block = content[lo:hi]
    old = (
        b'    elseif player:Attribute_GetIntValue("syringe_tutorial_shown", 0) == 0 then\n'
        b'        player:Attribute_SetIntValue("syringe_tutorial_shown", 1)\n'
        b'        SendToConsole("ent_fire text_syringe ShowMessage")\n'
        b'        SendToConsole("snd_sos_start_soundevent Instructor.StartLesson")\n'
        b'    else\n'
        b'        WristPockets_PickUpHealthPen(player, thisEntity)\n'
        b'        FireGameEvent("item_pickup", item_pickup_params)\n'
    ).replace(b'\n', newline)
    if block.count(old) != 1:
        return content
    replacement = (
        b'    elseif WristPockets_PlayerHasFreePocketSlot(player) then\n'
        b'        ' + marker + b'\n'
        b'        if player:Attribute_GetIntValue("syringe_tutorial_shown", 0) == 0 then\n'
        b'            player:Attribute_SetIntValue("syringe_tutorial_shown", 1)\n'
        b'            SendToConsole("ent_fire text_syringe ShowMessage")\n'
        b'            SendToConsole("snd_sos_start_soundevent Instructor.StartLesson")\n'
        b'        end\n'
        b'        WristPockets_PickUpHealthPen(player, thisEntity)\n'
        b'        FireGameEvent("item_pickup", item_pickup_params)\n'
    ).replace(b'\n', newline)
    return content[:lo] + block.replace(old, replacement, 1) + content[hi:]


def fix_train_bar_hint(content):
    """Explain how to free the train doors on a fresh map and after loading."""
    if TRAIN_BAR_HINT_MARKER in content:
        return content

    newline = b'\r\n' if b'\r\n' in content else b'\n'
    reminder = b'    ' + SCOUT_HINT_MARKER
    setup = newline.join((
        b'                elseif GetMapName() == "a2_pistol" then',
        b'                    if not loading_save_file then',
        b'                        ent = Entities:FindByName(nil, "trigger_if_player_navs_over_boards")',
    ))
    if content.count(setup) != 1 or content.count(reminder) != 1:
        raise ValueError("the mod does not have the expected Quarantine Zone train setup")
    content = content.replace(reminder, TRAIN_BAR_HINT_SCRIPT.replace(b'\n', newline) + newline + reminder, 1)
    start = b'                    watchTrainDoorBars(Entities:GetLocalPlayer())'
    return content.replace(setup, setup.replace(newline, newline + start + newline, 1), 1)


HEALTH_STATION_HINT_SCRIPT = br'''
    -- AnkerGames health station hint
    local function watchHealthStations(player)
        local stationAssets = "models/props_combine/health_charger/"
        local padModel = stationAssets .. "combine_health_charger_vr_pad.vmdl"
        local station, shownState
        player:SetThink(function()
            local target = scoutTrace(player, 72).enthit
            if not target then return 0.25 end
            local class = target:GetClassname()
            if class ~= "item_health_station_charger" and class ~= "item_healthcharger_reservoir" and
                not string.find(target:GetModelName() or "", stationAssets, 1, true) then
                return 0.25
            end

            local origin = target:GetOrigin()
            local charger = Entities:FindByClassnameNearest("item_health_station_charger", origin, 32)
            if not charger then return 0.25 end
            local pad = Entities:FindByModelWithin(nil, padModel, charger:GetOrigin(), 32)
            if not pad then return 0.25 end

            local key = "[" .. string.upper(INTERACT) .. "]"
            local drop = "[" .. string.upper(DROP_ITEM) .. "]"
            local german = GlobalSys:CommandLineCheck("-ankergames-german")
            local state, message
            if player:GetHealth() >= player:GetMaxHealth() then
                state = "full"
                message = german and "Heilstation: Deine Gesundheit ist voll." or "Health station: Your health is full."
            elseif charger:Attribute_GetIntValue("used", 0) == 0 then
                state = "closed"
                message = german and (key .. " Heilstation \195\182ffnen.") or (key .. " Open the health station.")
            elseif tostring(pad:GetMaterialGroupMask()) ~= "5" then
                state = "unpowered"
                message = german and ("Heilkanister einsetzen. Aus der Handgelenktasche: " .. drop) or
                    ("Insert a healing canister. From a wrist pocket: " .. drop)
            else
                local health = Entities:FindByClassnameNearest("item_healthcharger", origin, 32)
                if health and health:Attribute_GetIntValue("charges", 75) == 0 then
                    state = "spent"
                    message = german and "Der Heilkanister ist leer." or "The healing canister is empty."
                else
                    state = "ready"
                    message = german and (key .. " auf der Handfl\195\164che zum Heilen halten.") or
                        ("Hold " .. key .. " on the hand pad to heal.")
                end
            end
            if station ~= charger or shownState ~= state then
                if showNoVRHint(player, message, 5) then
                    station, shownState = charger, state
                end
            end
            return 0.25
        end, "WatchHealthStations", 0.25)
    end
'''


def fix_health_station_hint(content):
    """Explain health station interactions when aimed at nearby station parts."""
    if HEALTH_STATION_HINT_MARKER in content:
        return content
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    anchor = b'    ' + TRAIN_BAR_HINT_MARKER
    setup = newline.join((
        b'            if is_on_map_or_later("a2_quarantine_entrance") then',
        b'                ent = Entities:GetLocalPlayer()',
        b'                if not STEAM_DECK then',
        b'                    HUDHearts_StartUpdateLoop()',
    ))
    if content.count(anchor) != 1 or content.count(setup) != 1:
        raise ValueError("the mod does not have the expected HUD setup")
    content = content.replace(anchor, HEALTH_STATION_HINT_SCRIPT.replace(b'\n', newline) + newline + anchor, 1)
    start = b'                ent = Entities:GetLocalPlayer()'
    watch = b'                watchHealthStations(ent)'
    return content.replace(setup, setup.replace(start, start + newline + watch, 1), 1)


DRAINAGE_WHEEL_HINT_MARKER = b'-- AnkerGames drainage wheel hints'
DRAINAGE_WHEEL_HINT_SCRIPT = br'''
    -- AnkerGames drainage wheel hints
    local function watchDrainageWheels(player)
        if GetMapName() ~= "a2_drainage" then return end
        local stages = {
            wheel_physics = "carry", wheel2_physics = "carry", wheel_physics_special = "carry",
            wheel_socket = "carry", wheel2_socket = "carry",
            interactive_wheel = "turn", interactive_wheel2 = "turn"
        }
        local lastTarget, lastStage
        local function message(stage, key, german)
            if stage == "carry" then
                return german and (key .. " Rad aufnehmen und an der Halterung ablegen.") or
                                  (key .. " Pick up the wheel and set it down at the mount.")
            elseif stage == "fit" then
                return german and (key .. " Rad an der Halterung einsetzen.") or
                                  (key .. " Fit the wheel onto the mount.")
            end
            return german and (key .. " Eingesetztes Rad drehen.") or (key .. " Turn the fitted wheel.")
        end
        player:SetThink(function()
            local trace = scoutTrace(player, 92)
            local target = trace.enthit
            local stage = target and stages[target:GetName()]
            if Entities:FindByName(nil, "ankergames_drainage_wheel_holder") then
                local receiver = Entities:FindByName(nil, "trigger_socket_wheel2")
                if receiver and VectorDistanceSq(trace.startpos, receiver:GetCenter()) <= 68 * 68 and
                    VectorDistanceSq(trace.pos, receiver:GetCenter()) <= 20 * 20 then
                    target, stage = receiver, "fit"
                end
            end
            if stage and (target ~= lastTarget or stage ~= lastStage) then
                local key = "[" .. string.upper(INTERACT) .. "]"
                local german = GlobalSys:CommandLineCheck("-ankergames-german")
                if showNoVRHint(player, message(stage, key, german), 4, 0.57) then
                    lastTarget, lastStage = target, stage
                end
            end
            return 0.25
        end, "WatchDrainageWheels", 0.25)
    end
'''


def fix_drainage_wheel_hints(content):
    if DRAINAGE_WHEEL_HINT_MARKER in content:
        return content
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    anchor = b'    ' + TRAIN_BAR_HINT_MARKER
    setup = newline.join((
        b'                    if GetMapName() == "a2_drainage" then',
        b'                        if not loading_save_file then',
        b'                            Entities:FindByName(nil, "wheel2_physics"):SetOrigin(Vector(208, -2581, 420))',
    ))
    if content.count(anchor) != 1 or content.count(setup) != 1:
        raise ValueError("the mod does not have the expected Drainage wheel setup")
    script = DRAINAGE_WHEEL_HINT_SCRIPT.replace(b'\n', newline)
    content = content.replace(anchor, script + newline + anchor, 1)
    start = b'                        watchDrainageWheels(Entities:GetLocalPlayer())'
    return content.replace(setup, setup.replace(newline, newline + start + newline, 1), 1)



DRAINAGE_BAR_MARKER = b'-- AnkerGames drainage gate bar'
DRAINAGE_BAR_SCRIPT = br'''
    -- AnkerGames drainage gate bar
    local function interactWithDrainageGate(player, trace)
        if GetMapName() ~= "a2_drainage" then return false end
        local gate = Entities:FindByName(nil, "electric_door_puzzle")
        local bar = Entities:FindByName(nil, "electric_door_puzzle_bar")
        if not gate or not bar or bar:GetMoveParent() or
            bar:GetClassname() ~= "prop_physics" then return false end
        local center = bar:GetCenter()
        if VectorDistanceSq(center, gate:GetCenter()) > 44 * 44 then return false end
        trace = trace or scoutTrace(player, 76)
        if trace.enthit ~= bar and trace.enthit ~= gate then return false end
        if VectorDistanceSq(trace.pos, center) > 20 * 20 then return false end
        local approach = trace.pos - trace.startpos
        local distance = math.min(28, approach:Length() - 12)
        if distance < 18 then return false end
        local destination = trace.startpos + approach:Normalized() * distance
        if VectorDistanceSq(destination, center) < 30 * 30 then return false end
        -- Keep the original puzzle prop and its outputs. Set it down on the
        -- near side of the traced gate instead of remapping the gate state.
        bar:StopThink("GrabItem")
        bar:Attribute_SetIntValue("picked_up", 0)
        bar:SetOrigin(bar:GetOrigin() + destination - center)
        bar:EnableMotion()
        local message = "Rod removed. Use the gate to open it."
        if GlobalSys:CommandLineCheck("-ankergames-german") then
            message = "Rohr entfernt. Benutze die Gittert\195\188r, um sie zu \195\182ffnen."
        end
        showNoVRHint(player, message, 4, 0.57)
        return true
    end
'''


def fix_drainage_gate_bar(content):
    if DRAINAGE_BAR_MARKER in content:
        return content
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    anchor = b'    Convars:RegisterCommand("ankergames_collect_or_use", function()'
    activation = b'        if interactWithTunnelWinch(player) then return end'
    if content.count(anchor) != 1 or content.count(activation) != 1:
        raise ValueError("the mod does not have the expected NoVR interaction handler")
    content = content.replace(anchor, DRAINAGE_BAR_SCRIPT.replace(b'\n', newline) + newline + anchor, 1)
    return content.replace(
        activation, activation + newline + b'        if interactWithDrainageGate(player) then return end', 1
    )



DRAINAGE_WHEEL_CARRY_MARKER = b'-- AnkerGames drainage wheel carry'
DRAINAGE_WHEEL_CARRY_SCRIPT = br'''
    -- AnkerGames drainage wheel carry
    local wheelHolderName = "ankergames_drainage_wheel_holder"
    local function drainageWheelCarryPosition(player)
        local tr = scoutTrace(player, 36)
        local offset = tr.pos - tr.startpos
        local reach = math.max(12, math.min(32, offset:Length() - 3))
        return scoutView(player, Vector(reach, 0, -13))
    end

    local function trackDrainageWheel(player, holder, wheel)
        holder:SetThink(function()
            if not IsValidEntity(wheel) or wheel:GetMoveParent() ~= holder then
                holder:Kill()
                return
            end
            if not IsValidEntity(player) or player:GetHealth() <= 0 then
                wheel:SetParent(nil, "")
                wheel:EnableMotion()
                holder:Kill()
                return
            end
            holder:SetOrigin(drainageWheelCarryPosition(player))
            return 0.02
        end, "CarryDrainageWheel", 0)
    end

    local function interactWithDrainageWheel(player, trace)
        if GetMapName() ~= "a2_drainage" then return false end
        local wheel = Entities:FindByName(nil, "wheel2_physics")
        local contact = Entities:FindByName(nil, "wheel2_socket")
        if not wheel or not contact or contact:GetMoveParent() ~= wheel or
            wheel:GetClassname() ~= "prop_physics" then return false end
        trace = trace or scoutTrace(player, 72)
        local holder = Entities:FindByName(nil, wheelHolderName)
        if holder and wheel:GetMoveParent() == holder then
            local location = wheel:GetOrigin()
            local receiver = Entities:FindByName(nil, "trigger_socket_wheel2")
            if receiver and VectorDistanceSq(receiver:GetCenter(), trace.startpos) <= 68 * 68 and
                VectorDistanceSq(receiver:GetCenter(), trace.pos) <= 20 * 20 then
                local sight = {startpos = trace.startpos, endpos = receiver:GetCenter(),
                    ignore = player, mask = -1}
                TraceLine(sight)
                if (not sight.enthit or sight.enthit == wheel or sight.enthit == contact or
                    VectorDistanceSq(sight.pos, receiver:GetCenter()) <= 8 * 8) then
                    location = location + receiver:GetCenter() - contact:GetCenter()
                end
            end
            wheel:SetParent(nil, "")
            wheel:SetOrigin(location)
            wheel:EnableMotion()
            holder:Kill()
            return true
        end
        if wheel:GetMoveParent() or (trace.enthit ~= wheel and trace.enthit ~= contact) or
            VectorDistanceSq(trace.startpos, wheel:GetCenter()) > 72 * 72 then return false end
        holder = SpawnEntityFromTableSynchronous("info_target", {
            targetname = wheelHolderName, origin = scoutOrigin(drainageWheelCarryPosition(player))
        })
        if not holder then return false end
        wheel:StopThink("GrabItem")
        DoEntFireByInstanceHandle(wheel, "DisableMotion", "", 0, player, player)
        wheel:SetParent(holder, "")
        wheel:SetLocalOrigin(Vector(0, 0, 0))
        trackDrainageWheel(player, holder, wheel)
        return true
    end
'''


def fix_drainage_wheel_carry(content):
    if DRAINAGE_WHEEL_CARRY_MARKER in content:
        return content
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    anchor = b'    Convars:RegisterCommand("ankergames_collect_or_use", function()'
    activation = b'        if interactWithDrainageGate(player) then return end'
    setup = b'                        watchDrainageWheels(Entities:GetLocalPlayer())'
    if any(content.count(part) != 1 for part in (anchor, activation, setup)):
        raise ValueError("the mod does not have the expected Drainage wheel handler")
    content = content.replace(anchor, DRAINAGE_WHEEL_CARRY_SCRIPT.replace(b'\n', newline) + newline + anchor, 1)
    content = content.replace(
        activation, b'        if interactWithDrainageWheel(player) then return end' + newline + activation, 1
    )
    resume = newline.join((
        b'                        local holder = Entities:FindByName(nil, wheelHolderName)',
        b'                        local wheel = Entities:FindByName(nil, "wheel2_physics")',
        b'                        if holder and wheel and wheel:GetMoveParent() == holder then',
        b'                            trackDrainageWheel(Entities:GetLocalPlayer(), holder, wheel)',
        b'                        end',
    ))
    return content.replace(setup, setup + newline + resume, 1)



DRAINAGE_SHARED_WHEEL_MARKER = b'-- AnkerGames shared carrier for both Drainage wheels'


def fix_both_drainage_wheels(content):
    if DRAINAGE_SHARED_WHEEL_MARKER in content:
        return content
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    new = (
        b'    ' + DRAINAGE_SHARED_WHEEL_MARKER + b'\n'
        b'    local drainageWheels = {\n'
        b'        {"wheel2_physics", "wheel2_socket", "trigger_socket_wheel2"},\n'
        b'        {"wheel_physics", "wheel_socket", "trigger_socket"},\n'
        b'    }\n'
        b'    local function findDrainageWheel(trace, holder)\n'
        b'        for _, rule in ipairs(drainageWheels) do\n'
        b'            local wheel = Entities:FindByName(nil, rule[1])\n'
        b'            local contact = Entities:FindByName(nil, rule[2])\n'
        b'            if wheel and contact and contact:GetMoveParent() == wheel and\n'
        b'                wheel:GetClassname() == "prop_physics" then\n'
        b'                if holder and wheel:GetMoveParent() == holder then return wheel, contact, rule[3] end\n'
        b'                if not holder and not wheel:GetMoveParent() and\n'
        b'                    (trace.enthit == wheel or trace.enthit == contact) and\n'
        b'                    VectorDistanceSq(trace.startpos, wheel:GetCenter()) <= 72 * 72 then\n'
        b'                    -- Leave the first wheel alone while it is suspended at the barnacle.\n'
        b'                    -- Older saves can leave it on the floor with native pickup disabled.\n'
        b'                    if rule[1] == "wheel_physics" and wheel:GetCenter().z > 24 then\n'
        b'                        local barnacle = Entities:FindByClassnameNearest("npc_barnacle", Vector(941, -1666, 255), 20)\n'
        b'                        if barnacle and barnacle:GetHealth() > 0 then return end\n'
        b'                    end\n'
        b'                    return wheel, contact, rule[3]\n'
        b'                end\n'
        b'            end\n'
        b'        end\n'
        b'    end\n\n'
    )
    edits = (
        (b'    local function interactWithDrainageWheel(player, trace)', new + b'    local function interactWithDrainageWheel(player, trace)'),
        (b'        local wheel = Entities:FindByName(nil, "wheel2_physics")\n'
         b'        local contact = Entities:FindByName(nil, "wheel2_socket")\n'
         b'        if not wheel or not contact or contact:GetMoveParent() ~= wheel or\n'
         b'            wheel:GetClassname() ~= "prop_physics" then return false end\n'
         b'        trace = trace or scoutTrace(player, 72)\n'
         b'        local holder = Entities:FindByName(nil, wheelHolderName)',
         b'        trace = trace or scoutTrace(player, 72)\n'
         b'        local holder = Entities:FindByName(nil, wheelHolderName)\n'
         b'        local wheel, contact, receiverName = findDrainageWheel(trace, holder)\n'
         b'        if not wheel then return false end'),
        (b'            local receiver = Entities:FindByName(nil, "trigger_socket_wheel2")\n'
         b'            if receiver and VectorDistanceSq(receiver:GetCenter(), trace.startpos)',
         b'            local receiver = Entities:FindByName(nil, receiverName)\n'
         b'            if receiver and VectorDistanceSq(receiver:GetCenter(), trace.startpos)'),
        (b'                        local wheel = Entities:FindByName(nil, "wheel2_physics")\n',
         b'                        local wheel = holder and holder:GetChildren()[1]\n'),
        (b'            if Entities:FindByName(nil, "ankergames_drainage_wheel_holder") then\n'
         b'                local receiver = Entities:FindByName(nil, "trigger_socket_wheel2")',
         b'            local holder = Entities:FindByName(nil, "ankergames_drainage_wheel_holder")\n'
         b'            local held = holder and holder:GetChildren()[1]\n'
         b'            if held then\n'
         b'                local receiverName = held:GetName() == "wheel_physics" and "trigger_socket" or "trigger_socket_wheel2"\n'
         b'                local receiver = Entities:FindByName(nil, receiverName)'),
    )
    for old, replacement in edits:
        old, replacement = old.replace(b'\n', newline), replacement.replace(b'\n', newline)
        if content.count(old) != 1:
            raise ValueError("the mod does not have the expected Drainage wheel carrier")
        content = content.replace(old, replacement, 1)
    return content



DRAINAGE_WHEEL_DROP_MARKER = b'-- AnkerGames controlled Drainage wheel drop'
DRAINAGE_WHEEL_DROP_SCRIPT = br'''
    -- AnkerGames controlled Drainage wheel drop
    local function findDrainageWheelDrop(player, wheel)
        local eye, feet = player:EyePosition(), player:GetOrigin()
        local yaw = QAngle(0, player:GetAngles().y, 0)
        local minBounds, maxBounds = wheel:GetBoundingMins(), wheel:GetBoundingMaxs()
        -- Allow for the wheel's orientation and its small attached contact.
        local radius = 3 + math.max(math.abs(minBounds.x), math.abs(minBounds.y),
            math.abs(minBounds.z), math.abs(maxBounds.x), math.abs(maxBounds.y), math.abs(maxBounds.z))
        local mins = Vector(-radius, -radius, -radius)
        local maxs = Vector(radius, radius, radius)
        for _, offset in ipairs({
            Vector(35,0,0), Vector(35,-20,0), Vector(35,20,0),
            Vector(48,0,0), Vector(0,-35,0), Vector(0,35,0)
        }) do
            local point = Vector(feet.x, feet.y, eye.z - 5) + RotatePosition(Vector(0,0,0), yaw, offset)
            local sight = {startpos = eye, endpos = point, ignore = player, mask = 33636363}
            TraceLine(sight)
            if not sight.hit then
                local floor = {startpos = point, endpos = point - Vector(0,0,56),
                    ignore = wheel, mask = 33636363, min = mins, max = maxs}
                TraceHull(floor)
                -- A trace starting inside a wall or hitting a ledge at its start
                -- is not a suitable support point.
                if floor.hit and not floor.startsolid and point.z - floor.pos.z > 1 and
                    (not floor.normal or floor.normal.z > 0.5) and
                    (not floor.enthit or floor.enthit:GetClassname() ~= "prop_door_rotating_physics") then
                    return floor.pos + Vector(0,0,2)
                end
            end
        end
    end
'''


def fix_drainage_wheel_drop(content):
    if DRAINAGE_WHEEL_DROP_MARKER in content:
        return content
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    edits = (
        (b'    local function interactWithDrainageWheel(player, trace)',
         DRAINAGE_WHEEL_DROP_SCRIPT + b'\n    local function interactWithDrainageWheel(player, trace)'),
        (b'            local location = wheel:GetOrigin()\n'
         b'            local receiver = Entities:FindByName(nil, receiverName)',
         b'            local location\n'
         b'            local receiver = Entities:FindByName(nil, receiverName)'),
        (b'                    location = location + receiver:GetCenter() - contact:GetCenter()',
         b'                    location = wheel:GetAbsOrigin() + receiver:GetCenter() - contact:GetCenter()'),
        (b'            wheel:SetParent(nil, "")\n'
         b'            wheel:SetOrigin(location)\n'
         b'            wheel:EnableMotion()\n'
         b'            holder:Kill()',
         b'            local fitting = location ~= nil\n'
         b'            if not fitting then\n'
         b'                location = findDrainageWheelDrop(player, wheel)\n'
         b'                if not location then\n'
         b'                    local hint = "No room to set down the wheel. Step into a clear area."\n'
         b'                    if GlobalSys:CommandLineCheck("-ankergames-german") then\n'
         b'                        hint = "Kein Platz f\\195\\188r das Rad. Geh ein St\\195\\188ck zur Seite."\n'
         b'                    end\n'
         b'                    showNoVRHint(player, hint, 3, 0.57)\n'
         b'                    return true\n'
         b'                end\n'
         b'            end\n'
         b'            wheel:SetParent(nil, "")\n'
         b'            wheel:SetAbsOrigin(location)\n'
         b'            if not fitting then\n'
         b'                wheel:SetVelocity(Vector(0,0,0))\n'
         b'                wheel:SetAngularVelocity(0,0,0)\n'
         b'            end\n'
         b'            wheel:EnableMotion()\n'
         b'            holder:Kill()'),
    )
    for old, replacement in edits:
        old, replacement = old.replace(b'\n', newline), replacement.replace(b'\n', newline)
        if content.count(old) != 1:
            raise ValueError("the mod does not have the expected Drainage wheel release path")
        content = content.replace(old, replacement, 1)
    return content



DRAINAGE_BARNACLE_WHEEL_MARKER = b'-- AnkerGames keep the Barnacle wheel puzzle intact'


def fix_drainage_barnacle_wheel(content):
    if DRAINAGE_BARNACLE_WHEEL_MARKER in content:
        return content
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    anchor = b'    ' + DRAINAGE_WHEEL_HINT_MARKER
    helper = (
        b'    ' + DRAINAGE_BARNACLE_WHEEL_MARKER + b'\n'
        b'    local function drainageBarnacleHoldsWheel(wheel)\n'
        b'        if not wheel or wheel:GetName() ~= "wheel_physics" then return false end\n'
        b'        -- The native tongue can constrain a grounded wheel with no Lua move parent.\n'
        b'        local barnacle = Entities:FindByClassnameNearest("npc_barnacle", Vector(941, -1666, 255), 24)\n'
        b'        return barnacle ~= nil and barnacle:GetHealth() > 0\n'
        b'    end\n\n'
        b'    local function drainageBarnacleWheelHint(player)\n'
        b'        local message = "Shoot the Barnacle on the ceiling to free the wheel."\n'
        b'        if GlobalSys:CommandLineCheck("-ankergames-german") then\n'
        b'            message = "Schie\\195\\159 den Barnacle an der Decke ab, damit er das Rad losl\\195\\164sst."\n'
        b'        end\n'
        b'        return showNoVRHint(player, message, 4, 0.445)\n'
        b'    end\n\n'
    )
    edits = (
        (anchor, helper + anchor),
        (b'            if stage and (target ~= lastTarget or stage ~= lastStage) then\n'
         b'                local key = "[" .. string.upper(INTERACT) .. "]"\n'
         b'                local german = GlobalSys:CommandLineCheck("-ankergames-german")\n'
         b'                if showNoVRHint(player, message(stage, key, german), 4, 0.57) then',
         b'            if target and (target:GetName() == "wheel_physics" or target:GetName() == "wheel_socket") and\n'
         b'                drainageBarnacleHoldsWheel(Entities:FindByName(nil, "wheel_physics")) then\n'
         b'                stage = "barnacle"\n'
         b'            end\n'
         b'            if stage and (target ~= lastTarget or stage ~= lastStage) then\n'
         b'                local key = "[" .. string.upper(INTERACT) .. "]"\n'
         b'                local german = GlobalSys:CommandLineCheck("-ankergames-german")\n'
         b'                local displayed\n'
         b'                if stage == "barnacle" then\n'
         b'                    displayed = drainageBarnacleWheelHint(player)\n'
         b'                else\n'
         b'                    displayed = showNoVRHint(player, message(stage, key, german), 4, 0.57)\n'
         b'                end\n'
         b'                if displayed then'),
        (b'                    -- Leave the first wheel alone while it is suspended at the barnacle.\n'
         b'                    -- Older saves can leave it on the floor with native pickup disabled.\n'
         b'                    if rule[1] == "wheel_physics" and wheel:GetCenter().z > 24 then\n'
         b'                        local barnacle = Entities:FindByClassnameNearest("npc_barnacle", Vector(941, -1666, 255), 20)\n'
         b'                        if barnacle and barnacle:GetHealth() > 0 then return end\n'
         b'                    end\n',
         b'                    if drainageBarnacleHoldsWheel(wheel) then return end\n'),
        (b'        local holder = Entities:FindByName(nil, wheelHolderName)\n'
         b'        local wheel, contact, receiverName = findDrainageWheel(trace, holder)',
         b'        local holder = Entities:FindByName(nil, wheelHolderName)\n'
         b'        local first = Entities:FindByName(nil, "wheel_physics")\n'
         b'        if drainageBarnacleHoldsWheel(first) and\n'
         b'            ((holder and first:GetMoveParent() == holder) or\n'
         b'             (trace.enthit and (trace.enthit == first or trace.enthit:GetName() == "wheel_socket") and\n'
         b'              VectorDistanceSq(trace.startpos, first:GetCenter()) <= 72 * 72)) then\n'
         b'            drainageBarnacleWheelHint(player)\n'
         b'            return true\n'
         b'        end\n'
         b'        local wheel, contact, receiverName = findDrainageWheel(trace, holder)'),
        (b'            if not IsValidEntity(player) or player:GetHealth() <= 0 then\n'
         b'                wheel:SetParent(nil, "")',
         b'            -- Recover saves made while an older helper was carrying the tethered wheel.\n'
         b'            if not IsValidEntity(player) or player:GetHealth() <= 0 or drainageBarnacleHoldsWheel(wheel) then\n'
         b'                wheel:SetParent(nil, "")'),
    )
    for old, replacement in edits:
        old, replacement = old.replace(b'\n', newline), replacement.replace(b'\n', newline)
        if content.count(old) != 1:
            raise ValueError("the mod does not have the expected Barnacle wheel hooks")
        content = content.replace(old, replacement, 1)
    return content



TRAIN_BATTERY_MARKER = b'-- AnkerGames seat the original train-yard console battery'
TRAIN_BATTERY_SCRIPT = br'''
-- AnkerGames seat the original train-yard console battery
local function trainBatterySocket(player, trace)
    if GetMapName() ~= "a2_train_yard" then return end
    local console = Entities:FindByName(nil, "5325_3947_combine_console")
    if not console or console:Attribute_GetIntValue("ag_train_battery_seated", 0) ~= 0 then return end
    local eye = player:EyePosition()
    for _, ghost in pairs(Entities:FindAllByClassnameWithin("item_hlvr_prop_battery", eye, 64)) do
        if ghost:GetModelName() == "models/props_combine/combine_battery/combine_battery_hologram.vmdl" and
            VectorDistanceSq(ghost:GetAbsOrigin(), console:GetOrigin()) < 72 * 72 then
            local at = ghost:GetAbsOrigin()
            local direction = (trace.endpos - eye):Normalized()
            local delta = at - eye
            local depth = delta.x * direction.x + delta.y * direction.y + delta.z * direction.z
            local sight = {startpos = eye, endpos = at, ignore = player, mask = 33636363}
            TraceLine(sight)
            local target = depth > 0 and VectorDistanceSq(at, eye + direction * depth) <= 23 * 23 and
                (not sight.hit or VectorDistanceSq(sight.pos, at) <= 17 * 17)
            return console, ghost, target
        end
    end
end

local function trainBatteryHint(player, message, german)
    if GlobalSys:CommandLineCheck("-ankergames-german") then message = german end
    local panel = SpawnEntityFromTableSynchronous("game_text", {
        spawnflags = "1", channel = 5, x = -1, y = 0.445, color = "230 230 230",
        fadein = 0, fadeout = 0.2, holdtime = 3
    })
    if panel then
        DoEntFireByInstanceHandle(panel, "SetText", message, 0, player, player)
        DoEntFireByInstanceHandle(panel, "Display", "", 0.05, player, player)
        DoEntFireByInstanceHandle(panel, "Kill", "", 4, nil, nil)
    end
end

local function clearSeatedTrainBattery(player, slot)
    local prefix = "pocketslots_slot" .. slot
    if player:Attribute_GetIntValue(prefix, 0) ~= 3 or
        Storage:LoadString(prefix .. "_objname") ~= "console_battery" then return end
    player:Attribute_SetIntValue(prefix, 0)
    Storage:SaveString(prefix .. "_objname", "")
    Storage:SaveString(prefix .. "_objmodel", "")
    Storage:SaveString(prefix .. "_materialgrouphash", "")
    Storage:SaveBoolean(prefix .. "_keepacrossmaps", false)
    Storage:SaveBoolean(prefix .. "_keepiteminstance", false)
end

function WristPockets_TryTrainBatteryInsert(player, trace, slot)
    if GetMapName() ~= "a2_train_yard" then return false end
    local station = Entities:FindByName(nil, "5325_3947_combine_console")
    if slot and station and station:Attribute_GetIntValue("ag_train_battery_seated", 0) == 1 then
        clearSeatedTrainBattery(player, slot)
        return true
    end
    local console, ghost, targeting = trainBatterySocket(player, trace)
    if not console then return false end
    if console:GetContext("ag_train_battery_trying") == "1" then return true end
    local battery = Entities:FindByName(nil, "console_battery")
    if battery and battery:GetClassname() ~= "item_hlvr_prop_battery" then return false end
    local at = ghost:GetAbsOrigin()
    if not slot and (not battery or battery:GetMoveParent() or
        VectorDistanceSq(battery:GetAbsOrigin(), at) > 30 * 30) then return false end
    if not targeting then
        if not slot then return false end
        trainBatteryHint(player, "Aim at the battery outline, then press [" .. string.upper(DROP_ITEM) .. "].",
            "Ziel auf den Batterie-Umriss und dr\195\188ck [" .. string.upper(DROP_ITEM) .. "].")
        return true
    end
    local recreated = false
    if slot and not battery then
        -- Stock NoVR stores a battery by name and model, not as a live entity.
        local model = Storage:LoadString("pocketslots_slot" .. slot .. "_objmodel")
        if model ~= "models/props_combine/combine_battery/combine_battery_large.vmdl" then return false end
        battery = SpawnEntityFromTableSynchronous("item_hlvr_prop_battery", {
            targetname = "console_battery", model = model,
            origin = string.format("%f %f %f", at.x, at.y, at.z)
        })
        if not battery then return true end
        recreated = true
    end
    local previous, oldAngle = battery:GetAbsOrigin(), battery:GetAngles()
    console:SetContext("ag_train_battery_trying", "1", 3)
    if console:Attribute_GetIntValue("ag_train_battery_hook", 0) == 0 then
        DoEntFireByInstanceHandle(console, "AddOutput",
            "OnBatteryPlaced>!self>RunScriptCode>thisEntity:Attribute_SetIntValue('ag_train_battery_seated',1)>0>1",
            0, player, player)
        console:Attribute_SetIntValue("ag_train_battery_hook", 1)
    end
    battery:StopThink("GrabItem")
    DoEntFireByInstanceHandle(battery, "ForceDrop", "", 0, player, player)
    local angle = ghost:GetAngles()
    battery:SetAbsOrigin(at)
    battery:SetAngles(angle.x, angle.y, angle.z)
    battery:EnableMotion()
    battery:SetVelocity(Vector(0,0,0))
    battery:SetAngularVelocity(0,0,0)
    battery:Attribute_SetIntValue("no_pick_up", 1)
    DoEntFireByInstanceHandle(battery, "Use", "", 0.15, player, player)
    local tries = 0
    player:SetThink(function()
        if not IsValidEntity(console) then return end
        if console:Attribute_GetIntValue("ag_train_battery_seated", 0) == 1 then
            console:SetContext("ag_train_battery_trying", "0", 0)
            if slot then clearSeatedTrainBattery(player, slot) end
            return
        end
        tries = tries + 1
        if tries < 14 then return 0.15 end
        console:SetContext("ag_train_battery_trying", "0", 0)
        if IsValidEntity(battery) and not battery:GetMoveParent() then
            DoEntFireByInstanceHandle(battery, "ForceDrop", "", 0, player, player)
            battery:Attribute_SetIntValue("no_pick_up", 0)
            battery:Attribute_SetIntValue("picked_up", 0)
            if slot then
                if recreated then
                    battery:Kill() -- the reserved inventory slot still owns this battery
                else
                    battery:DisableMotion()
                    battery:SetAbsOrigin(previous)
                    battery:SetAngles(oldAngle.x, oldAngle.y, oldAngle.z)
                end
            elseif WristPockets_PlayerHasFreePocketSlot(player) then
                WristPockets_PickUpValuableItem(player, battery)
            end
        end
        trainBatteryHint(player, "Battery did not click into place. Try again.",
            "Batterie nicht eingerastet. Versuch es noch einmal.")
    end, "WatchTrainBatteryInsertion", 0.15)
    return true
end
'''


def fix_train_battery_wristpockets(content):
    if TRAIN_BATTERY_MARKER in content:
        return content
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    anchor = b'Convars:RegisterCommand("wristpockets_dropitem", function()'
    trace = b'            if traceTable.hit then -- TODO: under certain angle you still can drop item into wall'
    if content.count(anchor) != 1 or content.count(trace) != 1:
        raise ValueError("the mod does not have the expected NoVR pocket drop")
    content = content.replace(anchor, TRAIN_BATTERY_SCRIPT.replace(b'\n', newline) + newline + anchor, 1)
    hook = (
        b'            if itemTypeId == 3 and Storage:LoadString("pocketslots_slot" .. pocketSlotId .. "_objname") == "console_battery" and\n'
        b'                WristPockets_TryTrainBatteryInsert(player, traceTable, pocketSlotId) then return end\n\n'
    ).replace(b'\n', newline)
    return content.replace(trace, hook + trace, 1)


def fix_train_battery_interact(content):
    hook = b'        if WristPockets_TryTrainBatteryInsert(player, scoutTrace(player, 72)) then return end'
    if hook in content:
        return content
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    anchor = b'        if collectLooseBattery(player, findBatteryInReach(player)) then return end'
    if content.count(anchor) != 1:
        raise ValueError("the mod does not have the expected NoVR battery interaction")
    return content.replace(anchor, hook + newline + anchor, 1)


TRAIN_TANK_HINT_MARKER = b'-- AnkerGames train-yard memory tank hint'
TRAIN_TANK_HINT_SCRIPT = br'''
    -- AnkerGames train-yard memory tank hint
    local function maybeShowTrainTankHint(player)
        if GetMapName() ~= "a2_train_yard" then return end
        local console = Entities:FindByName(nil, "5325_3947_combine_console")
        if not console or console:GetContext("ag_train_tank_hint") == "1" then return end

        local sight = scoutTrace(player, 72)
        local target = sight.enthit
        if not target or VectorDistanceSq(target:GetCenter(), console:GetCenter()) > 52 * 52 then return end
        local rackClass = "item_hlvr_combine_console_rack"
        local handlePlate = target:GetModelName() == "models/props_combine/combine_consoles/handle_plate.vmdl"
        if target:GetClassname() ~= rackClass and not handlePlate then return end

        local kind = "item_hlvr_combine_console_tank"
        local tanks = {}
        local entry = Entities:FindByClassname(nil, kind)
        while entry do
            tanks[#tanks + 1] = entry
            entry = Entities:FindByClassname(entry, kind)
        end
        local outline, spare
        for _, tank in ipairs(tanks) do
            if tank:Attribute_GetIntValue("picked_up", 0) ~= 0 then return end
            local parent = tank:GetMoveParent()
            if parent and parent:GetClassname() == rackClass and tank:GetModelName() ==
                "models/props_combine/combine_consoles/glass_tank_holo.vmdl" and
                (parent == target or (handlePlate and VectorDistanceSq(target:GetCenter(), tank:GetCenter()) <= 24 * 24)) then
                outline = tank
            elseif parent and parent:GetClassname() == "item_combine_tank_locker" then
                spare = tank
            end
        end
        if not outline or not spare then return end

        local eye = sight.startpos
        local dir = (sight.endpos - eye):Normalized()
        local surface = (sight.pos - eye):Length()
        for _, tank in ipairs(tanks) do
            local at = tank:GetCenter()
            local rel = at - eye
            local depth = rel.x * dir.x + rel.y * dir.y + rel.z * dir.z
            if not tank:GetMoveParent() and tank:GetMass() > 0 and
                VectorDistanceSq(at, outline:GetCenter()) <= 22 * 22 and
                depth >= surface - 3 and depth <= math.min(surface + 21, 72) and
                VectorDistanceSq(at, eye + dir * depth) <= 11 * 11 then
                local message = "This one doesn't look promising. There must be a spare in storage."
                if GlobalSys:CommandLineCheck("-ankergames-german") then
                    message = "Der hier sieht nicht vielversprechend aus. Im Lager muss noch ein Ersatztank sein."
                end
                if showNoVRHint(player, message, 5) then
                    console:SetContext("ag_train_tank_hint", "1", 10)
                end
                return
            end
        end
    end
'''


TRAIN_LOCKER_TANK_MARKER = b'-- AnkerGames release a train-yard tank from its open locker'
TRAIN_LOCKER_TANK_SCRIPT = br'''
    -- AnkerGames release a train-yard tank from its open locker
    -- AnkerGames arm the native receiver for a held original train spare
    local function armTrainRackForHeldSpare(player)
        if GetMapName() ~= "a2_train_yard" then return end
        local console = Entities:FindByName(nil, "5325_3947_combine_console")
        if not console or VectorDistanceSq(player:EyePosition(), console:GetCenter()) > 96 * 96 then return end
        local trace = scoutTrace(player, 72)
        local hit = trace.enthit
        if not hit then return end
        local kind = "item_hlvr_combine_console_tank"
        local tanks = Entities:FindAllByClassnameWithin(kind, console:GetCenter(), 96)
        local spare, outline, rack
        for _, tank in ipairs(tanks) do
            local parent = tank:GetMoveParent()
            if tank:Attribute_GetIntValue("ag_train_locker_spare", 0) == 1 and
                tank:Attribute_GetIntValue("picked_up", 0) == 1 then
                spare = tank
            elseif parent and parent:GetClassname() == "item_hlvr_combine_console_rack" and
                parent:GetCycle() > 0.95 and tank:GetModelName() ==
                "models/props_combine/combine_consoles/glass_tank_holo.vmdl" and
                VectorDistanceSq(parent:GetCenter(), console:GetCenter()) < 52 * 52 and
                (hit == parent or hit == tank or hit:GetMoveParent() == parent or
                 VectorDistanceSq(trace.pos, tank:GetCenter()) < 12 * 12) then
                if rack and rack ~= parent then return end
                outline, rack = tank, parent
            end
        end
        if not spare or not outline or not rack then return end
        local receiver = Entities:FindByClassnameNearest("hlvr_console_lerp_object", outline:GetCenter(), 14)
        if not receiver or receiver:GetMoveParent() ~= rack or
            VectorDistanceSq(spare:GetCenter(), receiver:GetCenter()) > 34 * 34 then return end
        DoEntFireByInstanceHandle(receiver, "Enable", "", 0, player, player)
        local waits = 0
        spare:SetThink(function()
            if not IsValidEntity(spare) or not IsValidEntity(rack) or not IsValidEntity(outline) or
                not IsValidEntity(receiver) or not IsValidEntity(player) then return end
            if rack:GetCycle() <= 0.95 or outline:GetMoveParent() ~= rack or
                receiver:GetMoveParent() ~= rack or spare:GetMoveParent() or
                spare:GetGraphParameter("bAwake") == true then return end
            if spare:Attribute_GetIntValue("picked_up", 0) ~= 0 then
                waits = waits + 1
                if waits < 18 then return 0.05 end
                return
            end
            -- Only assist after the actual drop callback has cleared the held
            -- marker, not while the native carry controller owns the body.
            local center = receiver:GetCenter()
            local at = spare:GetCenter()
            if VectorDistanceSq(at, center) > 40 * 40 or
                VectorDistanceSq(player:EyePosition(), center) > 72 * 72 then return end
            local above = center + Vector(0,0,8)
            local path = {startpos=at,endpos=above,ignore=spare,mask=33636363}
            TraceLine(path)
            if path.startsolid or (path.hit and path.enthit ~= rack and path.enthit ~= outline and
                path.enthit ~= receiver) then return end
            local angles = outline:GetAngles()
            spare:SetAngles(angles.x, angles.y, angles.z)
            spare:SetOrigin(above - (spare:GetCenter() - spare:GetOrigin()))
            -- Leave velocity and quest state alone. The stock receiver accepts
            -- or rejects this physical body on its own.
        end, "AnkerGamesTrainSpareDropAssist", 0.05)
    end

    local function trainLockerLooseSpare(tank, anchor, player, sight, hit, direction, surface, distance)
        if tank:GetMoveParent() or distance > 36 * 36 or anchor:GetCycle() <= 0.72 then return false end
        if tank:GetModelName() ~= "models/props_combine/combine_consoles/combine_memory_tank_3.vmdl" then return false end
        local center = tank:GetCenter()
        local rel = center - sight.startpos
        local depth = rel.x * direction.x + rel.y * direction.y + rel.z * direction.z
        if depth <= 4 or depth > 72 then return false end
        if hit == tank then return true end
        if depth > surface + 12 or VectorDistanceSq(center, sight.startpos + direction * depth) > 16 * 16 then
            return false
        end
        local visibility = {startpos=sight.startpos,endpos=center,ignore=player,mask=33636363}
        TraceLine(visibility)
        return not visibility.startsolid and (not visibility.hit or visibility.enthit == tank)
    end

    local function findTrainSpareAisle(player, spare, originalLocker)
        local eye = player:EyePosition()
        local yaw = QAngle(0, player:GetAngles().y, 0)
        local function line(a,b)
            local tr = {startpos=a,endpos=b,ignore=player,mask=33636363}
            TraceLine(tr)
            return tr
        end
        local function stableFloor(tr)
            if not tr.hit or tr.startsolid or not tr.pos or
                (tr.normal and tr.normal.z < 0.65) then return false end
            if not tr.enthit then return true end
            local kind = tr.enthit:GetClassname()
            return kind == "worldspawn" or (originalLocker and kind == "worldent") or kind == "prop_static" or kind == "func_brush"
        end
        local footprint = {Vector(7,7,0), Vector(7,-7,0), Vector(-7,7,0), Vector(-7,-7,0)}
        local candidates = {}
        if originalLocker then
            -- Sample the aisle in world space, not relative to the camera pitch or yaw.
            -- This shelf opens directly next to a repeatably clear corridor.
            for _, p in ipairs({Vector(-611,-644,70),Vector(-619,-644,70),
                Vector(-611,-632,70),Vector(-623,-633,70),Vector(-621,-650,70)}) do
                candidates[#candidates+1] = p
            end
        end
        for _, offset in ipairs({
            Vector(22,-26,0), Vector(22,26,0), Vector(0,-32,0), Vector(0,32,0),
            Vector(-28,-20,0), Vector(-28,20,0), Vector(-34,0,0), Vector(33,0,0),
            Vector(-40,-24,0), Vector(-40,24,0), Vector(0,-47,0), Vector(0,47,0)
        }) do
            candidates[#candidates+1] = eye + RotatePosition(Vector(0,0,0),yaw,offset)
        end
        for index, high in ipairs(candidates) do
            local floor = line(high,high-Vector(0,0,128))
            if stableFloor(floor) and eye.z-floor.pos.z >= 18 and eye.z-floor.pos.z <= 105 then
                local point = floor.pos + Vector(0,0,11)
                local view = line(eye,point)
                local aisle = originalLocker and index<=5 and VectorDistanceSq(point,eye)<96*96
                if aisle or (not view.hit and not view.startsolid) then
                    local flat = true
                    for _,corner in ipairs(footprint) do
                        local foot = line(point+corner+Vector(0,0,4), floor.pos+corner-Vector(0,0,4))
                        if not stableFloor(foot) or math.abs(foot.pos.z-floor.pos.z)>3 then
                            flat = false
                            break
                        end
                    end
                    if flat then
                        local room = {startpos=point+Vector(0,0,6),endpos=point,ignore=spare,
                            mask=33636363,min=Vector(-8,-8,-6),max=Vector(8,8,6)}
                        TraceHull(room)
                        if not room.hit and not room.startsolid then return point end
                    end
                end
            end
        end
    end

    local function blockNativeGrabInClosedTrainLocker(player)
        if GetMapName() ~= "a2_train_yard" then return end
        local locker=Entities:FindByName(nil,"console_tank_locker_2")
        if not locker or locker:GetClassname()~="item_combine_tank_locker" or locker:GetCycle()>0.5 then return end
        local spare
        for _, tank in ipairs(locker:GetChildren()) do
            if tank:GetClassname()=="item_hlvr_combine_console_tank" and tank:GetModelName()==
                "models/props_combine/combine_consoles/combine_memory_tank_3.vmdl" then
                if spare then return end
                spare=tank
            end
        end
        if not spare or spare:GetGraphParameter("bAwake")==true or
            spare:Attribute_GetIntValue("picked_up",0)~=0 then return end
        spare:Attribute_SetIntValue("ag_train_wait_for_floor",1)
        DoEntFireByInstanceHandle(spare,"DisablePickup","",0,player,player)
        if GlobalSys:CommandLineCheck("-ankergames-log-locker") then
            print("[AGLOCKER] blocked native pickup in closed locker "..spare:entindex())
        end
    end

    local function openTrainLockerWithoutGrab(player, locker, sight, hit, hitParent)
        if locker:GetCycle()>0.5 or player:Attribute_GetIntValue("picked_up",0)~=0 then return false end
        local opening = locker:GetCenter()+Vector(0,0,12)
        local direction = (sight.endpos-sight.startpos):Normalized()
        local rel = opening-sight.startpos
        local depth=rel.x*direction.x+rel.y*direction.y+rel.z*direction.z
        local surface=((sight.hit and sight.pos or sight.endpos)-sight.startpos):Length()
        local exact = hit == locker or hitParent == locker
        if not exact and (depth <= 4 or depth > math.min(surface+16,72) or
            VectorDistanceSq(opening,sight.startpos+direction*depth)>19*19) then return false end
        if exact then
            DoEntFireByInstanceHandle(locker,"RunScriptFile","useextra",0,player,player)
            return true
        end
        -- Ask the same engine picker that unmodified NoVR uses, rather than
        -- intercepting another locker merely because it is close to this one.
        if locker:GetContext("ag_train_waiting_for_picker")=="1" then return true end
        locker:SetContext("ag_train_waiting_for_picker","1",0.3)
        locker:SetContext("ag_train_picker_exact","",0)
        player:Attribute_SetIntValue("use_released",0)
        DoEntFire("!picker","RunScriptCode",[[
            local target=Entities:FindByName(nil,"console_tank_locker_2")
            if target and (thisEntity==target or thisEntity:GetMoveParent()==target) then
                target:SetContext("ag_train_picker_exact","1",0.3)
            end
        ]],0,player,player)
        player:SetThink(function()
            if not IsValidEntity(locker) or not IsValidEntity(player) or player:GetHealth()<=0 then return end
            locker:SetContext("ag_train_waiting_for_picker","",0)
            if locker:GetContext("ag_train_picker_exact")=="1" and locker:GetCycle()<=0.5 then
                DoEntFireByInstanceHandle(locker,"RunScriptFile","useextra",0,player,player)
            else
                local released=player:Attribute_GetIntValue("use_released",1)==1
                SendToConsole("+use;useextra")
                if released then
                    player:SetThink(function() SendToConsole("-use;useextra_release") end,
                        "AnkerGamesLockerPickerRelease",0.12)
                end
            end
        end,"AnkerGamesLockerReadNativePicker",0.06)
        return true
    end


    local originalTrainCarrier = "ankergames_train_original_tank_holder"
    local function trainCarryPosition(player)
        local tr = scoutTrace(player,36)
        local reach = math.max(12,math.min(30,(tr.pos-tr.startpos):Length()-5))
        return scoutView(player,Vector(reach,7,-14))
    end

    local function trackOriginalTrainCarry(player,holder,tank)
        holder:SetThink(function()
            if not IsValidEntity(tank) or tank:GetMoveParent()~=holder then holder:Kill(); return end
            if not IsValidEntity(player) or player:GetHealth()<=0 then
                local at=tank:GetAbsOrigin()
                tank:SetParent(nil,"")
                tank:SetAbsOrigin(at)
                DoEntFireByInstanceHandle(tank,"EnableMotion","",0,nil,nil)
                holder:Kill()
                return
            end
            holder:SetOrigin(trainCarryPosition(player))
            holder:SetAngles(0,player:GetAngles().y,0)
            return 0.02
        end,"AnkerGamesCarryTrainSpare",0)
    end

    -- AnkerGames exclusive NoVR grab for the grounded original tank
    local function ownedGroundedTrainSpare(tank)
        return tank and tank:GetClassname()=="item_hlvr_combine_console_tank" and
            tank:GetModelName()=="models/props_combine/combine_consoles/combine_memory_tank_3.vmdl" and
            tank:Attribute_GetIntValue("ag_train_spare_grounded",0)==1
    end

    local function findGroundedTrainSpare(player,sight)
        if ownedGroundedTrainSpare(sight.enthit) then return sight.enthit end
        local direction=(sight.endpos-sight.startpos):Normalized()
        local limit=(sight.pos-sight.startpos):Length()
        local best, score=nil, 15*15
        for _, tank in ipairs(Entities:FindAllByClassnameWithin("item_hlvr_combine_console_tank",sight.startpos,76)) do
            if ownedGroundedTrainSpare(tank) and not tank:GetMoveParent() then
                local delta=tank:GetCenter()-sight.startpos
                local depth=delta.x*direction.x+delta.y*direction.y+delta.z*direction.z
                local offset=VectorDistanceSq(delta,direction*depth)
                if depth>0 and depth<limit+5 and depth<=72 and offset<score then
                    local visible={startpos=sight.startpos,endpos=tank:GetCenter(),ignore=player,mask=33636363}
                    TraceLine(visible)
                    if visible.enthit==tank or not visible.hit then
                        best,score=tank,offset
                    end
                end
            end
        end
        return best
    end

    local function interactWithGroundedTrainSpare(player)
        if GetMapName()~="a2_train_yard" then return false end
        local sight=scoutTrace(player,72)
        local holder=Entities:FindByName(nil,originalTrainCarrier)
        local tank=holder and holder:GetChildren()[1] or findGroundedTrainSpare(player,sight)
        if not tank or tank:GetClassname()~="item_hlvr_combine_console_tank" or
            tank:GetModelName()~="models/props_combine/combine_consoles/combine_memory_tank_3.vmdl" or
            tank:Attribute_GetIntValue("ag_train_spare_grounded",0)~=1 or
            tank:GetGraphParameter("bAwake")==true then return false end
        if not holder then
            if tank:GetMoveParent() or tank:Attribute_GetIntValue("picked_up",0)~=0 or
                VectorDistanceSq(tank:GetCenter(),sight.startpos)>72*72 then return false end
            holder=SpawnEntityFromTableSynchronous("info_target",{
                targetname=originalTrainCarrier,origin=scoutOrigin(trainCarryPosition(player))
            })
            if not holder then return false end
            DoEntFireByInstanceHandle(tank,"DisableMotion","",0,player,player)
            tank:SetParent(holder,"")
            tank:SetLocalOrigin(Vector(0,0,0))
            trackOriginalTrainCarry(player,holder,tank)
            if GlobalSys:CommandLineCheck("-ankergames-log-locker") then
                print("[AGLOCKER] carrying tracked original without VR hand "..tank:entindex())
            end
            return true
        end
        if tank:GetMoveParent()~=holder then return false end

        local console=Entities:FindByName(nil,"5325_3947_combine_console")
        local receiver, outline
        if console and VectorDistanceSq(sight.startpos,console:GetCenter())<=96*96 then
            local targets=Entities:FindAllByClassnameWithin("item_hlvr_combine_console_tank",console:GetCenter(),64)
            for _, t in ipairs(targets) do
                local rack=t:GetMoveParent()
                if rack and rack:GetClassname()=="item_hlvr_combine_console_rack" and rack:GetCycle()>0.95 and
                    t:GetModelName()=="models/props_combine/combine_consoles/glass_tank_holo.vmdl" and
                    VectorDistanceSq(rack:GetCenter(),console:GetCenter())<52*52 and
                    VectorDistanceSq(t:GetCenter(),sight.startpos)<68*68 then
                    local hit=sight.enthit
                    local center=t:GetCenter()
                    local ray={startpos=sight.startpos,endpos=center,ignore=player,mask=33636363}
                    TraceLine(ray)
                    local obstruction=ray.enthit
                    local delta=center-sight.startpos
                    local dir=(sight.endpos-sight.startpos):Normalized()
                    local depth=delta.x*dir.x+delta.y*dir.y+delta.z*dir.z
                    local aimed=hit==t or hit==rack or (hit and hit:GetMoveParent()==rack) or
                        (depth>0 and depth<68 and VectorDistanceSq(delta,dir*depth)<12*12)
                    if aimed and not ray.startsolid and (not ray.hit or obstruction==rack or
                        obstruction==t or obstruction==tank or VectorDistanceSq(ray.pos,center)<9*9) then
                        local candidate=Entities:FindByClassnameNearest("hlvr_console_lerp_object",center,14)
                        if candidate and candidate:GetMoveParent()==rack then
                            if receiver and receiver~=candidate then return true end
                            receiver,outline=candidate,t
                        end
                    end
                end
            end
        end
        local point
        if receiver then
            point=receiver:GetCenter()+Vector(0,0,8)
        else
            point=findTrainSpareAisle(player,tank,"carry-drop")
            if not point then
                local de=GlobalSys:CommandLineCheck("-ankergames-german")
                showNoVRHint(player,de and "Kein Platz zum Ablegen. Geh ein St\195\188ck zur Seite." or
                    "No room to put the tank down. Step to one side.",3)
                return true
            end
        end
        local angles=outline and outline:GetAngles() or tank:GetAngles()
        local delta=tank:GetCenter()-tank:GetOrigin()
        -- For the socket use the tank's stock local center after rotation.
        tank:SetParent(nil,"")
        if tank:GetMoveParent()==holder then return true end
        holder:Kill()
        tank:SetAngles(angles.x,angles.y,angles.z)
        delta=tank:GetCenter()-tank:GetOrigin()
        tank:SetAbsOrigin(point-delta)
        if receiver then
            DoEntFireByInstanceHandle(tank,"EnablePickup","",0,player,player)
            DoEntFireByInstanceHandle(receiver,"Enable","",0,player,player)
        end
        DoEntFireByInstanceHandle(tank,"EnableMotion","",0,nil,nil)
        if GlobalSys:CommandLineCheck("-ankergames-log-locker") then
            print("[AGLOCKER] released tracked original "..tank:entindex().." to "..(receiver and "native receiver" or "floor"))
        end
        return true
    end

    local function guardOriginalLockerSpare(anchor, sight, hit, hitParent)
        local id = anchor:Attribute_GetIntValue("ag_train_spare_pending_id", 0)
        if id == 0 then return end
        local spare = Entities:FindByClassname(nil, "item_hlvr_combine_console_tank")
        while spare and spare:entindex() ~= id do
            spare = Entities:FindByClassname(spare, "item_hlvr_combine_console_tank")
        end
        if not spare or spare:GetModelName() ~=
            "models/props_combine/combine_consoles/combine_memory_tank_3.vmdl" or
            spare:Attribute_GetIntValue("ag_train_spare_grounded",0)==1 or
            spare:Attribute_GetIntValue("picked_up",0)~=0 or
            spare:GetGraphParameter("bAwake")==true then return end
        local parent = spare:GetMoveParent()
        if parent and parent ~= anchor then return end
        if hit == spare or hit == anchor or hitParent == anchor then return spare end
        if VectorDistanceSq(anchor:GetCenter(),sight.startpos)>84*84 then return end
        local delta = anchor:GetCenter()+Vector(0,0,12)-sight.startpos
        local ray = (sight.endpos-sight.startpos):Normalized()
        local depth=delta.x*ray.x+delta.y*ray.y+delta.z*ray.z
        local surface=((sight.hit and sight.pos or sight.endpos)-sight.startpos):Length()
        if depth>0 and depth<math.min(74,surface+14) and
            VectorDistanceSq(delta,ray*depth)<19*19 then return spare end
    end

    local function releaseOpenTrainLockerTank(player, openingSpare)
        if GetMapName() ~= "a2_train_yard" then return false end
        local anchor = Entities:FindByName(nil, "console_tank_locker_2")
        if not anchor then return false end
        local sight = scoutTrace(player, 72)
        local hit = sight.enthit
        local hitParent = hit and hit:GetMoveParent()
        if not openingSpare then
            local pending = guardOriginalLockerSpare(anchor,sight,hit,hitParent)
            if pending then
                if anchor:GetCycle()>0.72 and pending:GetContext("ag_train_spare_releasing")~="1" then
                    releaseOpenTrainLockerTank(player,pending)
                end
                if GlobalSys:CommandLineCheck("-ankergames-log-locker") then
                    print("[AGLOCKER] guarded E on original before safe placement "..pending:entindex())
                end
                return true
            end
            if openTrainLockerWithoutGrab(player,anchor,sight,hit,hitParent) then return true end
        end
        -- Once safe placement succeeds, let normal Use collect the grounded
        -- spare. Do not recover and reposition it again on the next E.
        if not openingSpare and hit and not hitParent and hit:GetClassname() == "item_hlvr_combine_console_tank" and
            hit:Attribute_GetIntValue("ag_train_spare_grounded", 0) == 1 then return false end
        local direction = (sight.endpos - sight.startpos):Normalized()
        local surface = ((sight.hit and sight.pos or sight.endpos) - sight.startpos):Length()
        local function openLocker(ent)
            return ent and ent:GetClassname() == "item_combine_tank_locker" and
                string.find(ent:GetName(), "console_tank_locker_", 1, true) == 1 and ent:GetCycle() > 0.72
        end
        local atOpenLocker = openLocker(hit) or openLocker(hitParent)
        -- An open, physically empty locker can have no collider on the ray
        -- through its opening. Target only the known spare's original locker,
        -- only at normal interaction range, and never through a nearer surface.
        local aimAtOriginal = false
        if openLocker(anchor) then
            local opening = anchor:GetCenter() + Vector(0,0,12)
            local rel = opening - sight.startpos
            local depth = rel.x * direction.x + rel.y * direction.y + rel.z * direction.z
            aimAtOriginal = depth > 4 and depth <= math.min(surface + 8, 72) and
                VectorDistanceSq(opening, sight.startpos + direction * depth) <= 16 * 16
        end
        if not openingSpare and not hit and not aimAtOriginal then return false end
        local class = "item_hlvr_combine_console_tank"
        local tank = Entities:FindByClassname(nil, class)
        local chosen, closest = nil, 12 * 12
        local lost, storageSpare, outline = nil, false, false
        while tank do
            local parent = tank:GetMoveParent()
            local at = tank:GetCenter()
            local distanceFromStorage = VectorDistanceSq(at, anchor:GetCenter())
            if tank:GetModelName() == "models/props_combine/combine_consoles/glass_tank_holo.vmdl" and
                parent and parent:GetClassname() == "item_hlvr_combine_console_rack" then
                outline = true
            end
            if tank:GetMass() > 0 and tank:GetGraphParameter("bAwake") ~= true then
                if not openingSpare and tank:Attribute_GetIntValue("picked_up", 0) ~= 0 then return false end
                if distanceFromStorage <= 256 * 256 or (parent and parent:GetClassname() == "item_combine_tank_locker") then
                    storageSpare = true
                end
                if not parent and tank:GetModelName() ==
                    "models/props_combine/combine_consoles/combine_memory_tank_3.vmdl" and
                    distanceFromStorage > 480 * 480 then
                    lost = tank
                elseif trainLockerLooseSpare(tank, anchor, player, sight, hit, direction, surface, distanceFromStorage) then
                    chosen, closest = tank, -1
                elseif openLocker(parent) and
                    (hit == tank or hit == parent or hitParent == parent) then
                    local rel = at - sight.startpos
                    local depth = rel.x * direction.x + rel.y * direction.y + rel.z * direction.z
                    local offset = VectorDistanceSq(at, sight.startpos + direction * depth)
                    if depth > 0 and depth <= math.min(surface + 16, 72) and offset < closest then
                        chosen, closest = tank, offset
                    end
                end
            end
            tank = Entities:FindByClassname(tank, class)
        end
        if openingSpare then
            local parent=openingSpare:GetMoveParent()
            if (parent and parent~=anchor) or openingSpare:GetMass()<=0 or
                openingSpare:Attribute_GetIntValue("picked_up",0)~=0 or
                openingSpare:Attribute_GetIntValue("ag_train_spare_grounded",0)==1 or
                openingSpare:GetGraphParameter("bAwake")==true then return false end
            chosen = openingSpare
        end
        if not chosen and outline and (atOpenLocker or aimAtOriginal) and not storageSpare then chosen = lost end
        if not chosen or chosen:GetContext("ag_train_spare_releasing") == "1" then return false end

        local eye = player:EyePosition()
        local mins, maxs = Vector(-7,-7,-5), Vector(7,7,5)
        local point, aim
        if not openingSpare then
        for _, offset in ipairs({Vector(22,0,0), Vector(19,-13,0), Vector(19,13,0)}) do
            local target = scoutView(player, offset)
            local path = {startpos=eye,endpos=target,ignore=player,mask=33636363,min=mins,max=maxs}
            TraceHull(path)
            if not path.hit and not path.startsolid then
                local support = {startpos=target,endpos=target-Vector(0,0,72),
                    ignore=player,mask=33636363,min=mins,max=maxs}
                TraceHull(support)
                if support.hit and not support.startsolid and target.z-support.pos.z > 2 and
                    (not support.normal or support.normal.z > 0.5) then
                    point, aim = target, offset.y == 0
                    break
                end
            end
        end
        end
        local onFloor = false
        if not point then
            point = findTrainSpareAisle(player, chosen, openingSpare ~= nil)
            onFloor = point ~= nil
        end
        if not point then
            if openingSpare and GlobalSys:CommandLineCheck("-ankergames-log-locker") then
                print("[AGLOCKER] no clear placement for tracked original "..chosen:entindex())
            end
            if player:GetContext("ag_train_spare_no_room") ~= "1" then
                local german = GlobalSys:CommandLineCheck("-ankergames-german")
                if showNoVRHint(player, german and "Der Tank klemmt. Kein freier Boden am Fach gefunden." or
                    "The tank is stuck. No clear floor was found nearby.", 4) then
                    player:SetContext("ag_train_spare_no_room", "1", 4)
                end
            end
            return true
        end

        -- Use the same physical tank and leave its original name intact.
        local german = GlobalSys:CommandLineCheck("-ankergames-german")
        local function stuck()
            showNoVRHint(player, german and "Der Tank klemmt noch." or "The tank is still stuck.", 4)
        end
        local function placeReleasedTank()
            if not openingSpare then DoEntFireByInstanceHandle(chosen,"EnablePickup","",0,player,player) end
            local settleElapsed, quiet, previous = 0, 0, nil
            if openingSpare then
                DoEntFireByInstanceHandle(chosen,"EnableMotion","",0.15,player,player)
            end
            player:SetThink(function()
                if not IsValidEntity(chosen) then return end
                if chosen:GetMoveParent() or chosen:Attribute_GetIntValue("picked_up", 0) ~= 0 then return end
                -- On restored lockers the native physics bookkeeping can reset
                -- the body to the map origin on detachment. Reposition after
                -- pickup is enabled and the detached body has settled.
                if openingSpare then
                    local at=chosen:GetCenter()
                    settleElapsed=settleElapsed+0.12
                    if previous and VectorDistanceSq(at,previous)<0.6*0.6 then quiet=quiet+1 else quiet=0 end
                    previous=at
                    if settleElapsed < 3.8 or quiet < 4 then
                        if settleElapsed < 6 then return 0.12 end
                        stuck()
                        return
                    end
                    -- Finish the validated placement at the locker even if
                    -- the player backs away while the detached body settles.
                end
                local centerOffset = chosen:GetCenter() - chosen:GetOrigin()
                chosen:SetOrigin(point - centerOffset + Vector(0,0,openingSpare and 0 or 1.5))
                player:SetThink(function()
                    if not IsValidEntity(chosen) then return end
                    if VectorDistanceSq(chosen:GetCenter(), point) > 15 * 15 then
                        stuck()
                        return
                    end
                    if onFloor then
                        chosen:Attribute_SetIntValue("ag_train_spare_grounded", 1)
                        chosen:Attribute_SetIntValue("ag_train_wait_for_floor",0)
                        DoEntFireByInstanceHandle(chosen,"DisablePickup","",0,player,player)
                        if openingSpare then
                            anchor:Attribute_SetIntValue("ag_train_spare_pending_id",0)
                            if GlobalSys:CommandLineCheck("-ankergames-log-locker") then
                                print("[AGLOCKER] tracked original safely placed "..chosen:entindex())
                            end
                        end
                        local key = "[" .. string.upper(INTERACT) .. "]"
                        showNoVRHint(player, german and ("Der Tank liegt auf dem Boden neben dir. Aufheben mit " .. key .. ".") or
                            ("The tank is on the floor beside you. Pick it up with " .. key .. "."), 5)
                        return
                    end
                    local useRay = {startpos=player:EyePosition(),endpos=scoutView(player,Vector(64,0,0)),
                        ignore=player,mask=33636363}
                    TraceLine(useRay)
                    if aim and useRay.enthit == chosen then
                        local alreadyReleased = player:Attribute_GetIntValue("use_released", 1) == 1
                        SendToConsole("+use;useextra")
                        if alreadyReleased then
                            -- A short tap may end before the recovered body is
                            -- ready. Pair the deferred press with its own release.
                            player:SetThink(function() SendToConsole("-use;useextra_release") end,
                                "AnkerGamesTrainLockerFinishTap", 0.12)
                        end
                    else
                        local key = "[" .. string.upper(INTERACT) .. "]"
                        showNoVRHint(player, german and ("Der Ersatztank ist frei. Aufheben mit " .. key .. ".") or
                            ("The spare tank is free. Pick it up with " .. key .. "."), 4)
                    end
                end, "AnkerGamesTrainLockerNativeUse", 0.1)
            end, "AnkerGamesTrainLockerSettle", 0.12)
        end
        chosen:SetContext("ag_train_spare_releasing", "1", openingSpare and 7 or 1)
        chosen:Attribute_SetIntValue("ag_train_locker_spare", 1)
        if not openingSpare then player:Attribute_SetIntValue("use_released", 0) end
        if not chosen:GetMoveParent() then
            placeReleasedTank()
            return true
        end

        -- In saved lockers, attempting to move the tank in the same frame
        -- can still hit the old attachment. Wait for the parent to clear.
        if openingSpare then DoEntFireByInstanceHandle(chosen,"DisableMotion","",0,player,player) end
        DoEntFireByInstanceHandle(chosen, "ClearParent", "", openingSpare and 0.1 or 0, player, player)
        local retries = 0
        player:SetThink(function()
            if not IsValidEntity(chosen) then return end
            if not chosen:GetMoveParent() then placeReleasedTank(); return end
            if chosen:GetGraphParameter("bAwake") == true or not openLocker(chosen:GetMoveParent()) then
                return
            end
            if retries >= 4 then stuck(); return end
            retries = retries + 1
            chosen:SetParent(nil, "")
            return 0.05
        end, "AnkerGamesTrainLockerWaitForDetach", openingSpare and 0.15 or 0.05)
        return true
    end

    Convars:RegisterCommand("ankergames_train_native_locker_opened", function()
        if GetMapName() ~= "a2_train_yard" then return end
        local player = Entities:GetLocalPlayer()
        local anchor = Entities:FindByName(nil, "console_tank_locker_2")
        if not player or not anchor then return end
        local id = tonumber(anchor:GetContext("ag_train_native_locker_spare") or "")
        if not id then return end
        anchor:SetContext("ag_train_native_locker_spare", "", 0)
        local kind = "item_hlvr_combine_console_tank"
        local spare = Entities:FindByClassname(nil, kind)
        while spare and spare:entindex() ~= id do spare = Entities:FindByClassname(spare, kind) end
        if not spare or spare:GetModelName() ~=
            "models/props_combine/combine_consoles/combine_memory_tank_3.vmdl" then return end
        anchor:Attribute_SetIntValue("ag_train_spare_pending_id",id)
        spare:Attribute_SetIntValue("ag_train_wait_for_floor",1)
        DoEntFireByInstanceHandle(spare,"DisablePickup","",0,player,player)
        local de=GlobalSys:CommandLineCheck("-ankergames-german")
        if showNoVRHint(player,de and "Tank wird gel\195\182st. Warte kurz." or
            "Releasing the tank. Wait a moment.",5) and
            GlobalSys:CommandLineCheck("-ankergames-log-locker") then
            print("[AGLOCKER] showing release wait hint")
        end
        local remaining = 36
        local dropSent = false
        player:SetThink(function()
            if not IsValidEntity(anchor) or not IsValidEntity(spare) or not IsValidEntity(player) or
                player:GetHealth() <= 0 or GetMapName() ~= "a2_train_yard" or
                VectorDistanceSq(player:EyePosition(),anchor:GetCenter()) > 96 * 96 then return end
            if anchor:GetCycle() > 0.72 then
                local parent = spare:GetMoveParent()
                if (parent and parent ~= anchor) or spare:GetGraphParameter("bAwake") == true then return end
                if spare:Attribute_GetIntValue("picked_up",0) == 0 then
                    if GlobalSys:CommandLineCheck("-ankergames-log-locker") then
                        print("[AGLOCKER] original available for recovery "..id)
                    end
                    releaseOpenTrainLockerTank(player, spare)
                    return
                end
                -- Opening with E may also grab the stock spare before the door
                -- clears. Release only this exact tank and wait for the real
                -- drop handler. Never move a body still owned by the carry controller.
                if not dropSent then
                    dropSent = true
                    if GlobalSys:CommandLineCheck("-ankergames-log-locker") then
                        print("[AGLOCKER] opening grabbed the original; requesting native drop "..id)
                    end
                    DoEntFireByInstanceHandle(spare, "ForceDrop", "", 0, player, player)
                end
            end
            remaining = remaining - 1
            if remaining > 0 then return 0.07 end
        end, "AnkerGamesNativeLockerOpening", 0.07)
    end, "", 0)
'''


TRAIN_TANK_HOLD_MARKER = b'-- AnkerGames track native train tank pickup until native drop'


def fix_train_tank_native_hold(content):
    if TRAIN_TANK_HOLD_MARKER in content:
        return content
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    anchor = (b'            if ent:GetClassname() == "item_hlvr_grenade_frag" or ent:GetClassname() == "item_hlvr_grenade_xen" or '
              b'ent:GetClassname() == "item_hlvr_combine_console_tank" or ent:GetClassname() == "item_healthvial" then')
    if content.count(anchor) != 1:
        raise ValueError("the mod does not have the expected NoVR native tank pickup handler")
    hook = br'''            -- AnkerGames track native train tank pickup until native drop
            if GetMapName() == "a2_train_yard" and ent:GetClassname() == "item_hlvr_combine_console_tank" then
                -- Native E may lift the stock spare before the locker fallback
                -- runs. Identify this known tank by its exact model and locker
                -- location as well as by an explicit locker recovery.
                local originalLocker = Entities:FindByName(nil, "console_tank_locker_2")
                if originalLocker and originalLocker:GetClassname() == "item_combine_tank_locker" and
                    ent:GetModelName() == "models/props_combine/combine_consoles/combine_memory_tank_3.vmdl" and
                    VectorDistanceSq(ent:GetCenter(), originalLocker:GetCenter()) <= 64 * 64 then
                    ent:Attribute_SetIntValue("ag_train_locker_spare", 1)
                end
                -- Native desktop pickup can keep the tank's physical mass.
                -- Do not clear the held state merely because it isn't 1.
                ent:Attribute_SetIntValue("picked_up", 1)
                SendToConsole("r_drawviewmodel 0")
                player:SetThink(function()
                    if IsValidEntity(ent) then
                        if ent:Attribute_GetIntValue("picked_up", 0) == 0 then return end
                        local parent = ent:GetMoveParent()
                        if not parent or parent:GetClassname() ~= "item_hlvr_combine_console_rack" or
                            ent:GetGraphParameter("bAwake") ~= true then return 0.12 end
                        ent:Attribute_SetIntValue("picked_up", 0)
                    end
                    local hud = Convars:GetInt("hidehud")
                    if hud ~= 96 and hud ~= 1 and hud ~= 67 then SendToConsole("r_drawviewmodel 1") end
                end, "AnkerGamesTrainTankHeld", 0.12)
'''.replace(b'\n', newline)
    return content.replace(anchor, hook + anchor.replace(b'            if ', b'            elseif ', 1), 1)


TRAIN_LOCKER_V13_SHA256 = "c12d37200e0b6b04743a28290a4dc749f5aec1d7ddaeb66ced01d9ba250e08fa"
TRAIN_LOCKER_V12_SHA256 = "2a7be8edc6aad02c8cbe9f982618c7ec5a563ceb30d1a6da85f6ef35350e48a3"
TRAIN_LOCKER_V11_SHA256 = "b28b2f0a9bf6df923a357d8e312bf8a9dc2671fe2d485519b82309867b4c174c"
TRAIN_LOCKER_V10_SHA256 = "11b712c7b11f6e84c6d6c36d3904604e86af319f8ad21aa0001daa5b59b5cddb"
TRAIN_LOCKER_V9_SHA256 = "54d8ed786cac098a93a7078855caf047a48e29b0c567a38689f74241b86741a2"
TRAIN_LOCKER_V8_SHA256 = "c7e709c3c23202bfee5e363c310bc3e1082098c5fdc2c31808d6b86039951b61"
TRAIN_LOCKER_V7_SHA256 = "6326f53ac3f2f3883260bb69a6ab2177adfe4231ef7d9a7c89fd81b56649bbd3"
TRAIN_LOCKER_V6_SHA256 = "b79dd817919e34736829bf5d35e4f2fc3e71523d034280c2a33670f36358bcff"
TRAIN_LOCKER_V4_SHA256 = "aa6d564cd76e66269ab97a53c8e62b243fee735d200299134fb2a80f74e64308"
TRAIN_LOCKER_V3_SHA256 = "531fe745acb584b378864abcc568990d5c33286561d622c32e2143470d2c1a8b"
TRAIN_LOCKER_V2_SHA256 = "9b996676a5829bee27fcef0139ee5338aaa676ab505c4d863e80baa9bda11c93"
TRAIN_LOCKER_V1_SHA256 = "b6eede6269a1a41a23e27b00921323fe10921f252524cd67c3029049024bd6a2"


def fix_train_locker_tank(content):
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    registration = b'    Convars:RegisterCommand("ankergames_collect_or_use", function()'
    fallback = b'            maybeShowTrainTankHint(player)'
    script = TRAIN_LOCKER_TANK_SCRIPT.replace(b'\n', newline)
    carry_hook = b'        if interactWithGroundedTrainSpare(player) then return end'
    collect_open = (registration + newline + b'        local player = Entities:GetLocalPlayer()' +
                    newline + b'        if not player or player:GetHealth() <= 0 then return end')
    if carry_hook not in content:
        if content.count(collect_open) != 1:
            raise ValueError("the train carry entry point did not match")
        content = content.replace(collect_open, collect_open + newline + carry_hook, 1)
    restore_marker = b'        -- AnkerGames resume the original train tank carrier'
    if restore_marker in content and b'if ownedGroundedTrainSpare(t) and' not in content:
        first=content.index(restore_marker)
        end=content.index(b'        -- AnkerGames local locker trace',first)
        content=content[:first]+content[end:]
    if restore_marker not in content:
        event = b"    player_spawn_ev = ListenToGameEvent('player_activate', function(info)"
        if content.count(event) != 1:
            raise ValueError("the train carry restore entry point did not match")
        restore = [restore_marker,b'        if GetMapName()=="a2_train_yard" then',
            b'            local pl=Entities:GetLocalPlayer()',
            b'            local carried=Entities:FindByName(nil,originalTrainCarrier)',
            b'            if pl then',
            b'                for _, t in ipairs(Entities:FindAllByClassname("item_hlvr_combine_console_tank")) do',
            b'                    if ownedGroundedTrainSpare(t) and t:GetGraphParameter("bAwake")~=true then',
            b'                        DoEntFireByInstanceHandle(t,"DisablePickup","",0,pl,pl)',
            b'                    end',
            b'                end',
            b'            end',
            b'            local spare=carried and carried:GetChildren()[1]',
            b'            if pl and spare and spare:Attribute_GetIntValue("ag_train_spare_grounded",0)==1 then',
            b'                trackOriginalTrainCarry(pl,carried,spare)',
            b'            end',b'        end']
        content=content.replace(event,event+newline+newline.join(restore),1)
    if TRAIN_LOCKER_TANK_MARKER in content:
        if b'-- AnkerGames exclusive NoVR grab for the grounded original tank' in content:
            return content
        marker_line = b'    ' + TRAIN_LOCKER_TANK_MARKER
        if content.count(marker_line) != 1 or content.count(registration) != 1:
            raise ValueError("the installed train locker patch could not be identified")
        start = content.index(marker_line)
        stop = content.index(registration, start)
        previous = content[start:stop].replace(b'\r\n', b'\n')
        if hashlib.sha256(previous).hexdigest() not in (TRAIN_LOCKER_V1_SHA256, TRAIN_LOCKER_V2_SHA256, TRAIN_LOCKER_V3_SHA256, TRAIN_LOCKER_V4_SHA256, TRAIN_LOCKER_V6_SHA256, TRAIN_LOCKER_V7_SHA256, TRAIN_LOCKER_V8_SHA256, TRAIN_LOCKER_V9_SHA256, TRAIN_LOCKER_V10_SHA256, TRAIN_LOCKER_V11_SHA256, TRAIN_LOCKER_V12_SHA256, TRAIN_LOCKER_V13_SHA256):
            raise ValueError("the installed train locker patch differs from the verified prior version")
        return content[:start] + script.lstrip(b'\r\n') + newline + content[stop:]
    if content.count(registration) != 1 or content.count(fallback) != 1:
        raise ValueError("the mod does not have the expected NoVR train locker hook")
    content = content.replace(registration, script + newline + registration, 1)
    hook = (b'            armTrainRackForHeldSpare(player)' + newline +
            b'            if releaseOpenTrainLockerTank(player) then return end')
    return content.replace(fallback, hook + newline + fallback, 1)


def fix_train_tank_hint(content):
    if TRAIN_TANK_HINT_MARKER in content:
        return content
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    registration = b'    Convars:RegisterCommand("ankergames_collect_or_use", function()'
    fallback = b'            SendToConsole("+use;useextra")'
    if content.count(registration) != 1 or content.count(fallback) != 1:
        raise ValueError("the mod does not have the expected NoVR train tank hint hook")
    content = content.replace(registration, TRAIN_TANK_HINT_SCRIPT.replace(b'\n', newline) + newline + registration, 1)
    return content.replace(fallback, b'            maybeShowTrainTankHint(player)' + newline + fallback, 1)


def fix_hand_attachment(content):
    """Allow player activation to finish while the first-person model is loading."""
    marker = b"-- AnkerGames deferred glove attachment"
    if marker in content:
        return content
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    start = b'            ent = Entities:FindByName(nil, "lefthand")'
    end = b'            ent:SetLocalAngles(0, -90, 0)'
    tick = b'                    local current_vm_model = viewmodel:GetModelName()'
    if any(content.count(anchor) != 1 for anchor in (start, end, tick)):
        raise ValueError("unexpected NoVR glove or viewmodel update code")
    first = content.index(start)
    last = content.index(end, first) + len(end)
    block = content[first:last].splitlines()
    # Keep upstream's model, transform and visibility for newly spawned hands.
    attach = b'                ent:SetParent(viewmodel, "")'
    if attach not in block:
        raise ValueError("unexpected NoVR glove parent code")
    block.remove(attach)
    block[0] = block[0].replace(b'ent =', b'local ent =', 1)
    block[2:2] = [b'            if not viewmodel then return 0.05 end']
    i = block.index(b'            end')
    block[i+1:i+1] = [b'            if ent:GetMoveParent() ~= viewmodel then',
                       attach, b'            end']
    replacement = newline.join([
        b'            ' + marker,
        b'            local function attachMouthCoverHand()',
        *(b'    ' + line for line in block),
        b'            end',
        b'            if attachMouthCoverHand() then',
        b'                Entities:GetLocalPlayer():SetThink(attachMouthCoverHand, "AttachMouthCoverHand", 0.05)',
        b'            end',
    ])
    content = content[:first] + replacement + content[last:]
    return content.replace(tick, b'                    if not viewmodel then return 0.05 end' + newline + tick, 1)


def fix_spare_mask(content):
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    lua = content.replace(b'\r\n', b'\n')
    marker = b'    local function isSpareRespirator(ent)'
    if marker in lua:
        return content

    command = b'        local supply = findSupplyInReach(player)'
    old = b'        -- AnkerGames spare respirator\n'
    if old in lua and command in lua:
        # Upgrade the previous crosshair-only check on installed copies.
        start = lua.index(old)
        lua = lua[:start] + lua[lua.index(command, start):]
    listener = b"    if pickup_ev ~= nil then"
    pickup = b"        local ent = EntIndexToHScript(info.entindex)\n        if ent then"
    if any(lua.count(anchor) != 1 for anchor in (command, listener, pickup)):
        raise ValueError("unexpected NoVR mask pickup code")
    predicate = b'''    local function isSpareRespirator(ent)
        if not ent then return false end
        local model = ent:GetModelName()
        if model ~= "models/props/hazmat/respirator_01a.vmdl" and
            model ~= "models/props/hazmat/respirator_01b.vmdl" then return false end
        local class = ent:GetClassname()
        return (class == "prop_physics" or class == "prop_physics_override") and
            ent:GetName() ~= "respirator" and Entities:FindByName(nil, "respirator_viewmodel") ~= nil
    end

'''
    lua = lua.replace(listener, predicate + listener)
    lua = lua.replace(pickup, pickup.replace(b'        if ent then', b'''        if isSpareRespirator(ent) then
            -- Native Use can pick a nearby prop other than the one under the reticle.
            -- Release only this prop before the normal handler hides the weapon.
            ent:StopThink("DoesEntStillExist")
            ent:Attribute_SetIntValue("picked_up", 0)
            DoEntFireByInstanceHandle(ent, "ForceDrop", "", 0, player, player)
            return
        end
        if ent then'''))
    lua = lua.replace(command, b'''        local target = scoutTrace(player, 1000).enthit
        if isSpareRespirator(target) and not target:GetMoveParent() and
            target:Attribute_GetIntValue("picked_up", 0) == 0 then
            local message = "You are already wearing a respirator."
            if GlobalSys:CommandLineCheck("-ankergames-german") then
                message = "Du tr" .. string.char(195, 164) .. "gst bereits eine Atemschutzmaske."
            end
            showNoVRHint(player, message, 2)
            return
        end
''' + command)
    return lua.replace(b'\n', newline)


def fix_mask_pull(content):
    anchor = b'if traceTable.enthit ~= player then'
    marker = b'-- AnkerGames skip pulling a spare mask'
    if marker in content:
        return content
    if content.count(anchor) != 1:
        raise ValueError("unexpected NoVR gravity glove code")
    block = b'''-- AnkerGames skip pulling a spare mask even when selected by the proximity search.
local targetModel = thisEntity:GetModelName()
if (targetModel == "models/props/hazmat/respirator_01a.vmdl" or
    targetModel == "models/props/hazmat/respirator_01b.vmdl") and
    (class == "prop_physics" or class == "prop_physics_override") and name ~= "respirator" and
    Entities:FindByName(nil, "respirator_viewmodel") then
    return
end

'''
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    return content.replace(anchor, block.replace(b'\n', newline) + anchor)


def restore_native_prop_release(content):
    """Remove the previous release override from already patched installs."""
    marker = b"    local heldPhysicsProp"
    if marker not in content:
        return content

    newline = b'\r\n' if b'\r\n' in content else b'\n'
    blocks = (
        marker + b"\n\n",
        b'''            local class = ent:GetClassname()
            if class == "prop_physics" or class == "prop_physics_override" then
                heldPhysicsProp = ent
            end
''',
        b"        heldPhysicsProp = nil\n",
        b'''        if heldPhysicsProp and IsValidEntity(heldPhysicsProp) and
            heldPhysicsProp:Attribute_GetIntValue("picked_up", 0) == 1 then
            DoEntFireByInstanceHandle(heldPhysicsProp, "ForceDrop", "", 0, player, player)
            return
        end
''',
    )
    for block in blocks:
        expected = block.replace(b'\n', newline)
        if content.count(expected) != 1:
            raise ValueError("unexpected NoVR physics release override")
        content = content.replace(expected, b"", 1)
    return content


def fix_drop_viewmodel(content):
    marker = b'-- AnkerGames stop the deferred viewmodel hide when the prop is released.'
    if marker in content:
        return content
    anchor = b'thisEntity:Attribute_SetIntValue("picked_up", 0)'
    if content.count(anchor) != 1:
        raise ValueError("unexpected NoVR drop script")
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    return content.replace(anchor, newline.join((
        marker, b'thisEntity:StopThink("DoesEntStillExist")', anchor,
    )))


def fix_wearable_pickup_viewmodel(content):
    """Keep the first-person model visible when carrying a prop with a wearable."""
    marker = b'                -- Keep the weapon and worn items visible while carrying a regular prop.'
    if marker in content:
        return content
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    callback = b'''                ent:SetThink(function()
                    local ent2 = Entities:FindByName(nil, "hat_construction_viewmodel")
                    local ent3 = Entities:FindByName(nil, "respirator_viewmodel")
                    if ent2 == nil and ent3 == nil then
                        return
                    end

                    if ent:GetModelName() ~= "models/interaction/anim_interact/hand_crank_wheel/hand_crank_wheel.vmdl" then
                        SendToConsole("r_drawviewmodel 0")
                    end
                end, "DoesEntStillExist", 0.02)'''.replace(b'\n', newline)
    if content.count(callback) != 1:
        raise ValueError("unexpected NoVR wearable pickup callback")
    return content.replace(callback, marker, 1)


def fix_pickup_radius(content):
    """Keep NoVR's reach finite even when the camera pitch is signed zero."""
    old = b'cvar_setf("player_use_radius", min(2200/abs(player:GetAngles().x),60))'
    new = b'cvar_setf("player_use_radius", 2200 / math.max(math.abs(player:GetAngles().x), 2200 / 60))'
    if new in content:
        return content
    if content.count(old) != 1:
        raise ValueError("unexpected NoVR pickup radius calculation")
    return content.replace(old, new)


CANISTER_CARRY_SCRIPT = br'''
    -- Carry the tunnel canister without the VR hand controller.
    local canisterHolderName = "ankergames_tunnel_canister_holder"

    local function canisterCarryPosition(player)
        return scoutView(player, Vector(32, -14, -12))
    end

    local function trackCanister(player, holder)
        holder:SetThink(function()
            local canister = holder:GetChildren()[1]
            if not IsValidEntity(player) or not canister then return end
            holder:SetOrigin(canisterCarryPosition(player))
            return 0.02
        end, "CarryTunnelCanister", 0)
    end

    local function interactWithTunnelCanister(player)
        if GetMapName() ~= "a2_headcrabs_tunnel" then return false end
        local holder = Entities:FindByName(nil, canisterHolderName)
        if holder then
            local canister = holder:GetChildren()[1]
            if canister then
                canister:SetParent(nil, "")
                canister:Attribute_SetIntValue("picked_up", 0)
                DoEntFireByInstanceHandle(canister, "EnableMotion", "", 0, player, player)
            end
            holder:Kill()
            return canister ~= nil
        end

        local target = scoutTrace(player, 72).enthit
        if not target or target:GetClassname() ~= "prop_physics" or target:GetMoveParent() or
            target:GetModelName() ~= "models/props/hazmat/hazmat_plastic_container_1.vmdl" then
            return false
        end
        holder = SpawnEntityFromTableSynchronous("info_target", {
            targetname = canisterHolderName, origin = scoutOrigin(canisterCarryPosition(player))
        })
        if not holder then return false end
        DoEntFireByInstanceHandle(target, "DisableMotion", "", 0, player, player)
        target:SetParent(holder, "")
        target:SetLocalOrigin(Vector(0, 0, 0))
        trackCanister(player, holder)
        return true
    end
'''


def fix_tunnel_canister_carry(content):
    if b'local canisterHolderName = "ankergames_tunnel_canister_holder"' in content:
        return content
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    command = b'    Convars:RegisterCommand("ankergames_collect_or_use", function()'
    alive = b'        if not player or player:GetHealth() <= 0 then return end'
    activation = b'                elseif GetMapName() == "a2_headcrabs_tunnel" then'
    if any(content.count(anchor) != 1 for anchor in (command, alive, activation)):
        raise ValueError("unexpected NoVR tunnel interaction code")
    content = content.replace(command, CANISTER_CARRY_SCRIPT.replace(b'\n', newline) + newline + command)
    content = content.replace(alive, alive + newline + b'        if interactWithTunnelCanister(player) then return end')
    return content.replace(activation, newline.join((
        activation,
        b'                    local holder = Entities:FindByName(nil, canisterHolderName)',
        b'                    if holder then trackCanister(Entities:GetLocalPlayer(), holder) end',
    )))


def fix_pocket_position(content):
    old = b'holdtime 0.11 x 0.162 y -0.030'
    previous = b'holdtime 0.11 x 0.034 y 0.70'
    compact = b'holdtime 0.11 x 0.030 y 0.72'
    prior_v18 = b'holdtime 0.11 x 0.030 y 0.67'
    new = b'holdtime 0.11 x 0.030 y 0.715'
    if new in content:
        return content
    for prior in (prior_v18, compact, previous):
        if content.count(prior) == 1:
            return content.replace(prior, new)
    if content.count(old) != 1:
        raise ValueError("unexpected NoVR pocket display position")
    return content.replace(old, new)


def fix_battery_pickup(content):
    """Put loose batteries in a pocket before native Use can grab them."""
    marker = b'    local function collectLooseBattery(player, target)'
    reach_marker = b'    local function findBatteryInReach(player)'
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    command = b'    Convars:RegisterCommand("ankergames_collect_or_use", function()'
    call = b'        local supply = findSupplyInReach(player)'
    old_call = b'        if collectLooseBattery(player, scoutTrace(player, 72).enthit) then return end'
    new_call = b'        if collectLooseBattery(player, findBatteryInReach(player)) then return end'
    if content.count(command) != 1 or content.count(call) != 1:
        raise ValueError("unexpected NoVR battery interaction code")
    old_hint = b'local function showNoVRHint(player, message, seconds)'
    if old_hint in content:
        content = content.replace(old_hint, b'local function showNoVRHint(player, message, seconds, y)', 1)
        hint_start = content.index(b'local function showNoVRHint(')
        content = content[:hint_start] + content[hint_start:].replace(b'x = -1, y = 0.68', b'x = -1, y = y or 0.68', 1)

    block = br'''    local function findBatteryInReach(player)
        local trace = scoutTrace(player, 72)
        local hit = trace.enthit
        if hit and hit:GetClassname() ~= "worldent" then
            return hit
        end

        -- Battery render and collision meshes differ near walls and crates.
        -- Check nearby sight lines without extending reach through solid geometry.
        for _, offset in ipairs({
            Vector(0, -6, 0), Vector(0, 6, 0), Vector(0, 0, 6), Vector(0, 0, -6),
            Vector(0, -6, 6), Vector(0, 6, 6), Vector(0, -6, -6), Vector(0, 6, -6)
        }) do
            local sample = {
                startpos = trace.startpos, endpos = scoutView(player, Vector(72, 0, 0) + offset),
                ignore = player, mask = -1
            }
            TraceLine(sample)
            if sample.enthit and sample.enthit:GetClassname() == "item_hlvr_prop_battery" then
                return sample.enthit
            end
        end

        -- Old tunnel saves can leave this battery's center inside the wall,
        -- with its visible shell on the room side and no traceable collider.
        if hit and GetMapName() == "a2_headcrabs_tunnel" then
            local stuck = Entities:FindByName(nil, "9658_armored_hc_battery_failsafe")
            if stuck and stuck:Attribute_GetIntValue("picked_up", 0) == 1 and
                VectorDistanceSq(trace.pos, stuck:GetCenter()) <= 8 * 8 and
                VectorDistanceSq(trace.startpos, stuck:GetCenter()) <= 72 * 72 then
                return stuck
            end
        end
    end

    local function showFullBatteryPocketHint(player)
        local key = string.upper(DROP_ITEM)
        local interact = string.upper(INTERACT)
        local message = "Pockets full.\nAim at clear ground and drop an item [" .. key .. "].\nPick up the battery [" .. interact .. "]."
        if GlobalSys:CommandLineCheck("-ankergames-german") then
            message = "Taschen voll. Gegenstand auf freien Boden ablegen [" .. key .. "].\nBatterie aufnehmen [" .. interact .. "]."
        end
        showNoVRHint(player, message, 4, 0.57)
    end

    -- AnkerGames reject a glove pull before moving a loose battery.
    function AnkerGamesBlockFullBatteryPull(player, target)
        if not IsValidEntity(target) or target:GetClassname() ~= "item_hlvr_prop_battery" or
            target:GetMoveParent() or target:Attribute_GetIntValue("no_pick_up", 0) ~= 0 or
            string.find(target:GetModelName(), "hologram", 1, true) or
            WristPockets_PlayerHasFreePocketSlot(player) then return false end
        showFullBatteryPocketHint(player)
        return true
    end

    function AnkerGamesShowBottlePocketHint(player)
        if GetMapName() ~= "a3_distillery" then return end
        local key = string.upper(DROP_ITEM)
        local message = "Bottle stored. Aim at a clear spot and take it out [" .. key .. "]."
        if GlobalSys:CommandLineCheck("-ankergames-german") then
            message = "Flasche eingesteckt. Auf eine freie Stelle zielen und mit [" .. key .. "] herausholen."
        end
        showNoVRHint(player, message, 4, 0.57)
    end

    local function collectLooseBattery(player, target)
        if not target or target:GetClassname() ~= "item_hlvr_prop_battery" or
            target:GetMoveParent() or target:Attribute_GetIntValue("no_pick_up", 0) ~= 0 or
            string.find(target:GetModelName(), "hologram", 1, true) then return false end
        local origin = target:GetOrigin()
        local rack = Entities:FindByClassnameNearest("prop_animinteractable", origin, 70)
        local post = Entities:FindByClassnameNearest("prop_dynamic", origin, 40)
        if rack and string.find(rack:GetModelName(), "vr_console_rack_1", 1, true) then return false end
        if post then
            local model = post:GetModelName()
            if string.find(model, "combine_battery_post", 1, true) or
                string.find(model, "combine_battery_large", 1, true) then return false end
        end
        if not WristPockets_PlayerHasFreePocketSlot(player) then
            showFullBatteryPocketHint(player)
        else
            target:StopThink("GrabItem")
            WristPockets_PickUpValuableItem(player, target)
        end
        return true
    end

'''
    replacement = block.replace(b'\n', newline)
    if marker in content:
        start = content.index(reach_marker if reach_marker in content else marker)
        end = content.index(command, start)
        for boundary in (b'    local function tunnelWinchBar(', b'    local function interactWithTunnelWinch('):
            position = content.find(boundary, start, end)
            if position != -1:
                end = position
        return (content[:start] + replacement + content[end:]).replace(old_call, new_call, 1)
    content = content.replace(command, replacement + command, 1)
    return content.replace(call, new_call + newline + call, 1)


WINCH_BAR_SCRIPT = br'''
    local function interactWithTunnelWinch(player)
        if GetMapName() ~= "a2_headcrabs_tunnel" then return end
        local wheel = Entities:FindByName(nil, "12712_shotgun_wheel")
        if not wheel or wheel:Attribute_GetIntValue("used", 0) ~= 0 then return end
        local bar = Entities:FindByNameNearest("12712_shotgun_bar_for_wheel", wheel:GetCenter(), 20)
        if not bar or bar:GetClassname() ~= "prop_physics" then return false end
        local trace = scoutTrace(player, 72)
        local hit = trace.enthit
        if not hit then return end
        local rim = hit:GetModelName() == "models/props_vehicles/generatortrailer01_wheel_rim.vmdl" and
            VectorDistanceSq(trace.pos, wheel:GetCenter()) <= 34 * 34
        local model = hit:GetModelName() or ""
        local hand = hit:GetClassname() == "prop_dynamic" and
            string.find(model, "models/hands/alyx_hand_", 1, true) == 1
        local barEdge = (hit:GetClassname() == "worldent" or hand) and
            VectorDistanceSq(trace.pos, bar:GetCenter()) <= 10 * 10
        if hit ~= bar and hit ~= wheel and not rim and not barEdge then return end

        -- The narrow slot can stop a physics impulse. Put the original bar
        -- on the clear side of the player's trace and let it fall.
        local offset = trace.pos - trace.startpos
        local distance = math.min(18, offset:Length() - 8)
        local destination = distance > 0 and trace.startpos + offset:Normalized() * distance
        if not destination or VectorDistanceSq(destination, wheel:GetCenter()) <= 20 * 20 then
            local message = "Step back and aim at the winch rod."
            if GlobalSys:CommandLineCheck("-ankergames-german") then
                message = "Geh einen Schritt zur\195\188ck und ziel auf die Stange."
            end
            showNoVRHint(player, message, 3, 0.57)
            return true
        end
        bar:StopThink("GrabItem")
        bar:Attribute_SetIntValue("picked_up", 0)
        bar:SetOrigin(bar:GetOrigin() + destination - bar:GetCenter())
        bar:EnableMotion()
        local message = "Winch rod released."
        if GlobalSys:CommandLineCheck("-ankergames-german") then
            message = "Stange der Winde gel\195\182st."
        end
        showNoVRHint(player, message, 4, 0.57)
        return true
    end
'''


def fix_winch_bar(content):
    marker = b'    local function interactWithTunnelWinch(player)'
    old_marker = b'    local function tunnelWinchBar(player)'
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    command = b'    Convars:RegisterCommand("ankergames_collect_or_use", function()'
    collect = b'        if collectLooseBattery(player, findBatteryInReach(player)) then return end'
    activation = b'                elseif GetMapName() == "a2_headcrabs_tunnel" then'
    if any(content.count(anchor) != 1 for anchor in (command, collect, activation)):
        raise ValueError("unexpected NoVR winch interaction code")
    disable_pickup = newline.join((
        b'                    SendToConsole("ent_fire 12712_shotgun_bar_for_wheel DisablePickup")',
        b'                    SendToConsole("ent_fire 12712_shotgun_bar_for_wheel_extra DisablePickup")',
    ))
    if disable_pickup not in content:
        content = content.replace(activation, activation + newline + disable_pickup, 1)
    call = b'        if interactWithTunnelWinch(player) then return end'
    old_call = b'        if releaseTunnelWinchBar(player) then return end'
    content = content.replace(old_call + newline, b'')
    block = WINCH_BAR_SCRIPT.replace(b'\n', newline)
    if marker in content or old_marker in content:
        start = content.index(marker if marker in content else old_marker)
        # Later interaction helpers share this region ahead of the Use command.
        # Replacing the whole region would erase them on every subsequent start.
        end = content.index(command, start)
        for marker in (DRAINAGE_BAR_MARKER, DRAINAGE_WHEEL_CARRY_MARKER):
            following = content.find(b'    ' + marker, start, end)
            if following != -1:
                end = following
        content = content[:start] + block.lstrip(b'\r\n') + newline + content[end:]
    else:
        start = content.index(command)
        content = (content[:start].rstrip(b'\r\n') + newline + newline +
                   block.lstrip(b'\r\n') + newline + content[start:])
    if content.count(call) == 1:
        return content
    return content.replace(call + newline, b'').replace(collect, call + newline + collect, 1)


def fix_winch_glove_pull(content):
    marker = b'-- The NoVR winch script removes these rods without attaching a hand.'
    if marker in content:
        return content
    anchor = b'local name = thisEntity:GetName()'
    if content.count(anchor) != 1:
        raise ValueError("unexpected NoVR gravity glove target")
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    return content.replace(anchor, newline.join((
        anchor, marker,
        b'if GetMapName() == "a2_headcrabs_tunnel" and',
        b'    (name == "12712_shotgun_bar_for_wheel" or name == "12712_shotgun_bar_for_wheel_extra") then return end',
    )), 1)


def fix_pocket_display(content):
    marker = b'    -- AnkerGames readable pocket contents'
    anchor = b'"" .. pocketSlot1Msg .. pocketSlot2Msg .. ""'
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    block = br'''    -- AnkerGames readable pocket contents
    local message = pocketSlot1Msg .. pocketSlot2Msg
    if STEAM_DECK then
        local german = GlobalSys:CommandLineCheck("-ankergames-german")
        local names = {
            HP = german and "Heilspritze" or "Health pen",
            BA = german and "Batterie" or "Battery",
            KC = german and "Schl\195\188sselkarte" or "Keycard",
            GR = german and "Granate" or "Grenade",
            XG = german and "Xen-Granate" or "Xen grenade",
            HV = german and "Heilkapsel" or "Health vial",
            RH = german and "Blitzhundherz" or "Reviver heart",
            BO = german and "Flasche" or "Bottle"
        }
        if pocketSlot1Msg == "HP" and pocketSlot2Msg == "HP" then
            message = german and "2 Heilspritzen" or "2 health pens"
        else
            local slots = {}
            for _, item in ipairs({pocketSlot1Msg, pocketSlot2Msg}) do
                if item ~= " " then table.insert(slots, names[item] or item) end
            end
            message = table.concat(slots, "\n")
            if message == "" then message = " " end
        end
    end
'''
    if content.count(marker) == 1:
        start = content.index(marker)
        display = b'    DoEntFireByInstanceHandle(textEntity, "SetText", message, 0, nil, nil)'
        end = content.find(display, start)
        if end == -1:
            raise ValueError("unexpected patched NoVR wrist pocket display")
        return content[:start] + block.replace(b'\n', newline) + content[end:]
    if content.count(anchor) != 1:
        raise ValueError("unexpected NoVR wrist pocket display")
    line = content.rindex(newline, 0, content.index(anchor)) + len(newline)
    return content[:line] + block.replace(b'\n', newline) + content[line:].replace(anchor, b'message', 1)


def fix_multitool_attack_release(content):
    # Dispatch tool interaction only on press. The engine can then release
    # the same native attack action even if the player changes weapons.
    reset_alias = br'SendToConsole("alias -customattack \"alias -customattack -iv_attack\"")'
    tool = b'if viewmodel and string.match(viewmodel:GetModelName(), "v_multitool") then'
    content = re.sub(rb"^[ \t]*" + re.escape(reset_alias) + rb"\r?\n", b"", content, flags=re.M)
    content = re.sub(re.escape(tool) + rb'(\r?\n)[ \t]*SendToConsole\("-iv_attack"\)\r?\n',
                     lambda match: tool + match[1], content)
    return (content.replace(b"alias -customattack -iv_attack", b"alias -customattack -attack")
            .replace(b"+iv_attack;usemultitool", b"+attack;usemultitool;viewmodel_update")
            .replace(b"+customattack;viewmodel_update", b"+customattack"))


def fix_duplicate_resin_pickup_notice(content):
    """Hide the pickup count when the restored spectator HUD shows polymer."""
    guard = b'if not GlobalSys:CommandLineCheck("-ankergames-polymer-hud") or'
    if guard in content:
        return content

    pickup = b'elseif vlua.find(class, "item_hlvr_crafting_currency_") then'
    start = content.find(pickup)
    if start == -1:
        return content
    end = content.find(b'elseif class == "item_hlvr_clip_energygun"', start)
    if end == -1:
        return content
    block = content[start:end]
    notice = re.search(rb'^    -- Show resin count(\r?\n)    player:SetThink\(function\(\).*?'
                       rb'^    end, "", 0\.02\)(?=\r?$)', block, re.M | re.S)
    if notice is None:
        return content
    newline = notice[1]
    wrapped = newline.join((
        b'    ' + guard,
        b'       Convars:GetInt("hlvr_spectator_hud_size") == 0 then',
        *(b'    ' + line for line in notice[0].split(newline)),
        b'    end',
    ))
    return content[:start] + block[:notice.start()] + wrapped + block[notice.end():] + content[end:]



ACTIVE_WEAPON_HUD_MARKER = b'-- AnkerGames desktop active weapon indicator'
ACTIVE_WEAPON_HUD_SCRIPT = br'''
    -- AnkerGames desktop active weapon indicator
    -- AnkerGames desktop HUD with mode feedback
    -- AnkerGames configurable cheat shortcuts
    -- AnkerGames managed key transfers v4
    local function watchDesktopWeapon(player)
        local used = {}
        for _, name in ipairs({
            "PRIMARY_ATTACK", "SECONDARY_ATTACK", "TERTIARY_ATTACK", "GRENADE",
            "RELOAD", "QUICK_SWAP", "MOVE_FORWARD", "MOVE_BACK", "MOVE_LEFT", "MOVE_RIGHT",
            "JUMP", "CONSOLE", "CROUCH", "SPRINT", "INTERACT", "FLASHLIGHT", "COVER_MOUTH",
            "QUICK_SAVE", "QUICK_LOAD", "MAIN_MENU", "PAUSE", "NOCLIP", "VIEWM_INSPECT",
            "ZOOM", "USE_HEALTHPEN", "DROP_ITEM", "UNEQUIP_WEARABLE"
        }) do
            local binding = _G[name]
            if type(binding) == "string" and _G["ANKER_DISABLED_" .. name] ~= "1" then
                used[string.upper(binding)] = true
            end
        end
        local shortcuts = {}
        local german = GlobalSys:CommandLineCheck("-ankergames-german")
        local function configuredShortcut(value, default)
            if type(value) ~= "string" then return default end
            value = string.upper(value)
            if string.match(value, "^[A-Z0-9]+$") and #value <= 10 then return value end
            return default
        end
        local function shortcut(preferred, legacy, command, label)
            local shown
            for _, key in ipairs({preferred, legacy}) do
                if not used[key] then
                    SendToConsole("bind " .. key .. " \"" .. command .. "\"")
                    used[key] = true
                    shown = shown or key
                end
            end
            if shown then shortcuts[#shortcuts + 1] = "[" .. shown .. "] " .. label end
        end
        local godLabel = german and "Gottmodus" or "God mode"
        local godNoticeUntil = 0
        local godNotice
        Convars:RegisterCommand("ankergames_toggle_god", function()
            if not IsValidEntity(player) or player:GetHealth() <= 0 then return end
            local turnOn = player:Attribute_GetIntValue("ag_hotkey_god", 0) == 0
            SendToConsole(turnOn and "sv_cheats 1;god 1" or "sv_cheats 1;god 0")
            player:Attribute_SetIntValue("ag_hotkey_god", turnOn and 1 or 0)
            godNotice = godLabel .. ": " .. (german and (turnOn and "An" or "Aus") or
                (turnOn and "On" or "Off"))
            godNoticeUntil = Time() + 3
        end, "", 0)
        if ANKER_DISABLED_ANKER_IMPULSE_101 ~= "1" then
            shortcut(configuredShortcut(ANKER_IMPULSE_101, "I"), "F8", "sv_cheats 1;impulse 101", "Impulse 101")
        elseif not used["F8"] then
            SendToConsole("unbind F8")
        end
        if ANKER_DISABLED_ANKER_GOD_MODE ~= "1" then
            shortcut(configuredShortcut(ANKER_GOD_MODE, "O"), "F7", "ankergames_toggle_god", godLabel)
        elseif not used["F7"] then
            SendToConsole("unbind F7")
        end
        local volumeKeys = {}
        local function volumeAction(name, fallback, command, delta, label)
            if _G["ANKER_DISABLED_"..name] == "1" then return end
            local k = configuredShortcut(_G[name], fallback)
            if used[k] then return end
            used[k] = true
            Convars:RegisterCommand(command, function()
                local current = Convars:GetFloat("volume")
                if not current then return end
                local value = math.max(0, math.min(100, math.floor(current * 100 + 0.5) + delta))
                SendToConsole("volume "..tostring(value/100))
                godNotice = (german and "Lautst" .. string.char(195,164) .. "rke" or "Volume") .. ": "..value.."%"
                godNoticeUntil = Time() + 2
            end, "", 0)
            SendToConsole("bind "..k.." "..command)
            volumeKeys[#volumeKeys+1] = "["..k.."] "..label
        end
        volumeAction("ANKER_VOLUME_UP","PGUP","ag_volume_up",5,german and "Lauter" or "Louder")
        volumeAction("ANKER_VOLUME_DOWN","PGDN","ag_volume_down",-5,german and "Leiser" or "Quieter")
        local weaponOverlay = GlobalSys:CommandLineCheck("-ankergames-desktop-active-hud")
        local labels = {
            {"/v_pistol", german and "Pistole" or "Pistol", 0.884},
            {"/v_shotgun", german and "Schrotflinte" or "Shotgun", 0.919},
            {"/v_smg1", german and "Schnellfeuer" or "Rapidfire", 0.955},
        }
        local function key(k) return "["..string.upper(k).."]" end
        local rows = {}
        local function row(first, left, second, right)
            local labels = {}
            for _, item in ipairs({{first,left},{second,right}}) do
                local action = item[1]
                local value = _G[action]
                if _G["ANKER_DISABLED_"..action] ~= "1" and type(value) == "string" and value ~= "" then
                    labels[#labels+1] = key(value) .. " " .. item[2]
                end
            end
            if #labels > 0 then rows[#rows+1] = table.concat(labels,"   ") end
        end
        row("INTERACT", german and "Benutzen" or "Interact", "RELOAD", german and "Nachladen" or "Reload")
        row("FLASHLIGHT", german and "Licht" or "Light", "USE_HEALTHPEN", german and "Heilen" or "Heal")
        row("QUICK_SAVE", german and "Speichern" or "Save", "QUICK_LOAD", german and "Laden" or "Load")
        if #shortcuts > 0 then rows[#rows+1] = table.concat(shortcuts, "   ") end
        if #volumeKeys > 0 then rows[#rows+1] = table.concat(volumeKeys, "   ") end
        local controls = table.concat(rows,"\n")
        local noclipKey = ANKER_DISABLED_NOCLIP ~= "1" and type(NOCLIP) == "string" and NOCLIP ~= "" and key(NOCLIP)
        local consoleKey = ANKER_DISABLED_CONSOLE ~= "1" and type(CONSOLE) == "string" and CONSOLE ~= "" and key(CONSOLE)
        local guide, guideText, label, underline, current
        local function textPanel(name,channel,x,y,color,message)
            local stale=Entities:FindByName(nil,name)
            if stale then stale:Kill() end
            return SpawnEntityFromTableSynchronous("game_text",{
                targetname=name, spawnflags="1", channel=channel,x=x,y=y,
                effect=0,color=color,fadein=0,fadeout=0,holdtime=0.35,message=message
            })
        end
        player:SetThink(function()
            local hide=Convars:GetInt("hidehud")
            if player:GetHealth()<=0 or math.floor(hide/4)%2==1 or math.floor(hide/32)%2==1 or
                Convars:GetBool("vr_enable_fake_vr") then return 0.20 end
            local message = controls
            if GetMapName() == "a4_c17_parking_garage" then
                local seat = Entities:FindByName(nil,"combine_gun_interact")
                if IsValidEntity(seat) and seat:Attribute_GetIntValue("active",0) == 1 then
                    local exits = {}
                    if ANKER_DISABLED_INTERACT ~= "1" then exits[#exits+1] = key(INTERACT) end
                    if seat:Attribute_GetIntValue("ag_exit_j",0) == 1 then exits[#exits+1] = "[J]" end
                    message = table.concat(exits, " / ") .. (german and " Aussteigen" or " Exit") .. "\n" .. controls
                end
            end
            if consoleKey then
                message = message .. "\n" .. consoleKey .. (german and " Konsole" or " Console")
            end
            if noclipKey then
                local flying = player:IsNoclipping()
                local state = german and (flying and "An" or "Aus") or (flying and "On" or "Off")
                message = message .. "\n" .. noclipKey .. " Noclip: " .. state
            end
            if Time() < godNoticeUntil then message = message .. "\n" .. godNotice end
            if not guide or not IsValidEntity(guide) then
                guide = textPanel("ag_controls_guide", 1, 0.775, 0.046, "185 192 197", message)
                guideText = message
            elseif guideText ~= message then
                DoEntFireByInstanceHandle(guide, "SetText", message, 0, player, player)
                guideText = message
            end
            if guide then DoEntFireByInstanceHandle(guide,"Display","",0,player,player) end
            local vm = Entities:FindByClassname(nil, "viewmodel")
            local model = vm and vm:GetModelName() or ""
            local selected
            if weaponOverlay and Convars:GetInt("hlvr_spectator_hud_size") > 0 then
                for _, entry in ipairs(labels) do
                    if string.find(model, entry[1], 1, true) then selected = entry; break end
                end
            end
            if not selected then return 0.20 end
            if selected~=current or not label or not IsValidEntity(label) or not underline or not IsValidEntity(underline) then
                label=textPanel("ankergames_desktop_weapon_text",3,0.880,0.839,"246 196 31",selected[2])
                underline=textPanel("ag_active_weapon_tick",6,selected[3],0.805,"246 196 31","-")
                current=selected
            end
            if label then DoEntFireByInstanceHandle(label,"Display","",0,player,player) end
            if underline then DoEntFireByInstanceHandle(underline,"Display","",0,player,player) end
            return 0.20
        end, "WatchDesktopWeapon", 0.20)
    end
'''


def fix_desktop_weapon_hud(content):
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    if ACTIVE_WEAPON_HUD_MARKER in content:
        if b'-- AnkerGames managed key transfers v4' in content and b'ag_volume_up' in content:
            return content
        start = content.index(b'    ' + ACTIVE_WEAPON_HUD_MARKER)
        stop = content.index(b'    ' + TRAIN_BAR_HINT_MARKER, start)
        if b'local function watchDesktopWeapon(player)' not in content[start:stop]:
            raise ValueError("the installed active weapon HUD could not be identified")
        return content[:start] + ACTIVE_WEAPON_HUD_SCRIPT.strip(b'\r\n').replace(b'\n',newline) + newline + newline + content[stop:]
    anchor = b'    ' + TRAIN_BAR_HINT_MARKER
    setup = b'            WristPockets_CheckPocketItemsOnLoading(Entities:GetLocalPlayer(), loading_save_file)'
    if content.count(anchor) != 1 or content.count(setup) != 1:
        raise ValueError("the mod does not have the expected active weapon HUD setup")
    script = ACTIVE_WEAPON_HUD_SCRIPT.replace(b'\n', newline)
    content = content.replace(anchor, script + newline + anchor, 1)
    start = b'            watchDesktopWeapon(Entities:GetLocalPlayer())'
    return content.replace(setup, setup + newline + start, 1)



def fix_pause_and_credits(content):
    """Keep the launcher dispatch key separate from the player's pause action."""
    content = content.replace(b'.. PAUSE .. " main_menu_exec"', b'.. PAUSE .. " pause"')
    content = content.replace(b'SendToConsole("bind PAUSE main_menu_exec")',
                              b'SendToConsole(DEFAULT_MENU and "bind PAUSE pause" or "bind PAUSE main_menu_exec")')
    if b"ag_quit_from_menu" not in content:
        nl = b"\r\n" if b"\r\n" in content else b"\n"
        cmd = b'    Convars:RegisterCommand("main_menu_exec", function()'
        startup = b'            SendToConsole("addon_enable novr")'
        if content.count(cmd) == 1 and content.count(startup) == 1:
            guard = b'''    Convars:RegisterCommand("ag_quit_from_menu", function()
        if DEFAULT_MENU and GetMapName() == "startup" then SendToConsole("quit") end
    end, "", 0)
'''
            menu = b'''            if DEFAULT_MENU then
                SendToConsole("mouse_disableinput 0")
                SendToConsole("bind F10 ag_quit_from_menu")
            end'''
            content = content.replace(cmd, guard.replace(b"\n", nl) + cmd)
            content = content.replace(startup, startup + nl + menu.replace(b"\n", nl))
    if b'novr_skip_requested' in content:
        return content
    anchor = b'        if clearHotelElevatorPicture(player) then return end'
    if content.count(anchor) != 1:
        return content
    nl = b"\r\n" if b"\r\n" in content else b"\n"
    skip = b'''        -- Use the map's own credits transition, including its post-credits sequence.
        if GetMapName() == "a5_ending" and IsValidEntity(Entities:FindByName(nil, "credits_panel_middle")) then
            local skip = Entities:FindByName(nil, "@relay_credits_skip")
            if IsValidEntity(skip) and skip:GetClassname() == "logic_relay" then
                if skip:Attribute_GetIntValue("novr_skip_requested", 0) == 0 then
                    skip:Attribute_SetIntValue("novr_skip_requested", 1)
                    DoEntFireByInstanceHandle(skip, "Trigger", "", 0, player, player)
                end
                return
            end
        end
'''
    return content.replace(anchor, anchor + nl + skip.rstrip().replace(b"\n", nl), 1)


def fix_parking_exit(content):
    if b'-- NoVR parking exit via Interact' in content:
        return content
    nl = b"\r\n" if b"\r\n" in content else b"\n"
    hook = b"        if clearHotelElevatorPicture(player) then return end"
    exit_hook = b'                            Convars:RegisterCommand("novr_leavecombinegun", function()'
    if content.count(hook) != 1 or content.count(exit_hook) != 1:
        raise ValueError("Unexpected parking garage interaction hooks")
    intercept = b'''        -- NoVR parking exit via Interact
        if GetMapName() == "a4_c17_parking_garage" then
            local seat = Entities:FindByName(nil, "combine_gun_interact")
            if IsValidEntity(seat) and seat:Attribute_GetIntValue("active", 0) == 1 then
                SendToConsole("novr_leavecombinegun")
                return
            end
        end'''
    content = content.replace(hook, hook + nl + intercept.replace(b"\n", nl))
    start = content.index(exit_hook)
    end = content.index(b'                            end, "", 0)', start) + len(b'                            end, "", 0)')
    block = content[start:end].replace(b'ent = Entities:FindByName', b'local ent = Entities:FindByName')
    block = block.replace(b'if ent:Attribute_GetIntValue("active"', b'if IsValidEntity(ent) and ent:Attribute_GetIntValue("active"')
    block = block.replace(b'ent:SetAngles(gunAngle.x,gunAngle.y,gunAngle.z)', b'if gunAngle then ent:SetAngles(gunAngle.x,gunAngle.y,gunAngle.z) end')
    block = block.replace(b'SendToConsole("unbind J")',b'if ent:Attribute_GetIntValue("ag_exit_j", 0) == 1 then SendToConsole("unbind J") end')
    load = b'                                SendToConsole("novr_leavecombinegun") -- avoid softlock'
    if content.count(load) != 1:
        raise ValueError("Unexpected parking garage restore hook")
    # Register first, then recover a save made while attached.
    content = content[:start] + block + nl + b'                            if loading_save_file then SendToConsole("novr_leavecombinegun") end' + content[end:]
    content = content.replace(b'                            if loading_save_file then'+nl+load+nl+b'                            else', b'                            if not loading_save_file then')
    anchor = b'            if ANKER_DISABLED_INTERACT ~= "1" then SendToConsole("bind " .. INTERACT .. " +useextra") end'
    if content.count(anchor) != 1:
        raise ValueError("Unexpected managed interact bind")
    content = content.replace(anchor, anchor + nl + b'            if ANKER_DISABLED_PAUSE ~= "1" then SendToConsole("bind " .. PAUSE .. " pause") end', 1)
    return content


def fix_parking_hint(content):
    if b'-- NoVR parking exit shortcut' in content:
        return content
    nl = b"\r\n" if b"\r\n" in content else b"\n"
    start = content.index(b'    SendToConsole("bind J novr_leavecombinegun")')
    end = content.index(b'        ent:Attribute_SetIntValue("ready", 1)',start)
    setup = b'''    -- NoVR parking exit shortcut
    local ent = Entities:FindByName(nil, "combine_gun_interact")
    if not IsValidEntity(ent) or ent:Attribute_GetIntValue("active", 0) == 1 then return end
    local free = true
    for name,value in pairs(_G) do
        if value == "J" and type(name) == "string" and _G["ANKER_DISABLED_"..name] ~= "1" then free = false end
    end
    if not free and ANKER_DISABLED_INTERACT == "1" then return end
    ent:Attribute_SetIntValue("ag_exit_j", free and 1 or 0)
    if free then SendToConsole("bind J novr_leavecombinegun") end
    if thisEntity:Attribute_GetIntValue("used", 0) == 0 then
'''
    return content[:start]+setup.replace(b"\n", nl)+content[end:]


def guard_managed_bindings(content):
    # Cover activation, temporary map bindings and the post-death rebind.
    pattern = rb'(?m)^([ \t]*)(SendToConsole\("bind "\s*\.\.\s*([A-Z_0-9]+)\s*\.\.[^\r\n]*?\))([ \t]*(?:--[^\r\n]*)?\r?)$'
    def guard(match):
        indent, command, action, tail = match.groups()
        if action == b"CONSOLE":  # Already guarded in transfer v3.
            return match.group()
        return indent + b'if ANKER_DISABLED_' + action + b' ~= "1" then ' + command + b' end' + tail
    return re.sub(pattern, guard, content)


def fix_managed_control_transfers(content):
    # Guard the native console hook and clear validated abandoned keys.
    marker = b"            -- AnkerGames clear abandoned managed bindings"
    if marker in content:
        return guard_managed_bindings(content)
    newline = b"\r\n" if b"\r\n" in content else b"\n"
    originals = (
        b'        SendToConsole("bind " .. CONSOLE .. " +toggleconsole")',
        b'        SendToConsole("bind ".. CONSOLE          .." ".. keyBind)',
    )
    anchor = b'            SendToConsole("bind " .. INTERACT .. " +useextra")'
    if any(content.count(part) != 1 for part in originals + (anchor,)):
        raise ValueError("the NoVR managed key transfer hooks could not be located")
    for line in originals:
        guard = b'        if ANKER_DISABLED_CONSOLE ~= "1" then' + newline
        content = content.replace(line, guard + b"    " + line + newline + b"        end", 1)
    lua = b'''            -- AnkerGames clear abandoned managed bindings
            if type(ANKER_MANAGED_CLEAR_KEYS) == "string" then
                for token in string.gmatch(ANKER_MANAGED_CLEAR_KEYS, "[^,]+") do
                    if #token <= 10 and string.match(token, "^[A-Z0-9]+$") and token ~= "F7" and token ~= "F8" then
                        SendToConsole("unbind " .. token)
                    end
                end
            end
'''
    return guard_managed_bindings(content.replace(anchor, lua.replace(b"\n", newline) + anchor, 1))



def fix_impulse_101_loadout(content):
    """Supply desktop equivalents when the native all-weapons loadout exists."""
    if IMPULSE_101_MARKER in content:
        return content

    anchor = b"            WristPockets_CheckPocketItemsOnLoading(Entities:GetLocalPlayer(), loading_save_file)"
    if content.count(anchor) != 1:
        raise ValueError("the mod does not have the expected NoVR player setup")
    newline = b"\r\n" if b"\r\n" in content else b"\n"
    recovery = br"""
            -- AnkerGames desktop loadout after the native all-weapons cheat
            if GlobalSys:CommandLineCheck("-ankergames-desktop-cheat-loadout") then
                local desktopPlayer = Entities:GetLocalPlayer()
                local pairsByClass = {
                    {"hlvr_weapon_energygun", "weapon_pistol"},
                    {"hlvr_weapon_shotgun", "weapon_shotgun"},
                    {"hlvr_weapon_rapidfire", "weapon_ar2"}
                }
                local function ownsDesktopWeapon(class)
                    local ent = Entities:FindByClassname(nil, class)
                    while ent do
                        if ent:GetOwner() == desktopPlayer then return true end
                        ent = Entities:FindByClassname(ent, class)
                    end
                    return false
                end
                local retries = 0
                desktopPlayer:SetThink(function()
                    -- Map pickups use item_hlvr_weapon_*, not this complete
                    -- set of native inventory weapons granted by the cheat.
                    for _, classes in ipairs(pairsByClass) do
                        if not Entities:FindByClassname(nil, classes[1]) then
                            return 0.5
                        end
                    end
                    local granted = false
                    for _, classes in ipairs(pairsByClass) do
                        if not ownsDesktopWeapon(classes[2]) then
                            SendToConsole("give " .. classes[2])
                            print("[AnkerGames] Restoring desktop cheat weapon: " .. classes[2])
                            granted = true
                        end
                    end
                    if granted and retries < 2 then
                        retries = retries + 1
                        return 1
                    end
                end, "AnkerGamesDesktopCheatLoadout", 1)
            end"""
    return content.replace(anchor, anchor + recovery.replace(b"\n", newline), 1)



def add_local_tank_trace(content):
    marker = b"-- AnkerGames local locker trace"
    if marker in content:
        return content
    anchor = b"    player_spawn_ev = ListenToGameEvent('player_activate', function(info)"
    if content.count(anchor) != 1:
        raise ValueError("the NoVR character activation hook could not be located")
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    block = br'''
        -- AnkerGames local locker trace
        if GetMapName() == "a2_train_yard" and GlobalSys:CommandLineCheck("-ankergames-log-locker") then
            local subject = Entities:GetLocalPlayer()
            if subject then
                local previous, activeTicks, samples = {}, 0, 0
                print("[AGLOCKER] observer ready")
                subject:SetThink(function()
                    if not IsValidEntity(subject) or GetMapName() ~= "a2_train_yard" then return end
                    local main = Entities:FindByName(nil,"console_tank_locker_2")
                    if not main or VectorDistanceSq(subject:EyePosition(),main:GetCenter()) > 180 * 180 then
                        return 0.5
                    end
                    local function changed(key, value)
                        if previous[key] ~= value then
                            previous[key]=value
                            if samples < 125 then samples=samples+1;print("[AGLOCKER] "..key.." "..value) end
                        end
                    end
                    for i=1,5 do
                        local name="console_tank_locker_"..i
                        local locker=Entities:FindByName(nil,name)
                        if locker then
                            changed(name,string.format("cycle=%.1f",locker:GetCycle())..
                                " native="..tostring(locker:GetContext("ag_train_native_locker_spare")))
                        end
                    end
                    local kind="item_hlvr_combine_console_tank"
                    local tank=Entities:FindByClassname(nil,kind)
                    while tank do
                        if string.find(tank:GetModelName(),"combine_memory_tank_3",1,true) then
                            local at=tank:GetCenter()
                            local parent=tank:GetMoveParent()
                            changed("tank "..tank:entindex(),string.format("xyz=%.0f %.0f %.0f",at.x,at.y,at.z)..
                                " parent="..(parent and parent:GetName() or "-")..
                                " holding="..tank:Attribute_GetIntValue("picked_up",0)..
                                " recovery="..tostring(tank:GetContext("ag_train_spare_releasing")))
                        end
                        tank=Entities:FindByClassname(tank,kind)
                    end
                    local vm=Entities:FindByClassname(nil,"viewmodel")
                    changed("hud","model="..(vm and vm:GetModelName() or "-")..
                        " overlay="..tostring(GlobalSys:CommandLineCheck("-ankergames-desktop-active-hud"))..
                        " hidehud="..tostring(Convars:GetInt("hidehud")))
                    activeTicks=activeTicks+1
                    if activeTicks < 900 and samples < 125 then return 0.12 end
                end,"AnkerGamesLocalTrainLockerTrace",0.15)
            end
        end
'''
    return content.replace(anchor, anchor + block.replace(b'\n', newline), 1)

def fix_station_card_reader(content):
    name = b"-- AnkerGames station card reader"
    if name in content: return content
    nl = b"\r\n" if b"\r\n" in content else b"\n"
    command = b'Convars:RegisterCommand("wristpockets_dropitem", function()'
    if content.count(command) != 1: raise ValueError("unexpected pocket command")
    head, tail = content.split(command, 1)
    def once(old,new):
        nonlocal tail
        old=old.replace(b"\n",nl)
        if tail.count(old)!=1: raise ValueError("unexpected station pocket hook")
        tail=tail.replace(old,new.replace(b"\n",nl),1)
    old=b"        if pocketSlotId ~= 0 then"
    once(old,br"""        local wantedCard, cardPosition = stationCardReader(player)
        if wantedCard then
            local match
            for slot=1,2 do
                local prefix="pocketslots_slot"..slot
                if player:Attribute_GetIntValue(prefix,0)==4 and
                    Storage:LoadString(prefix.."_objname")==wantedCard and
                    Storage:LoadString(prefix.."_objmodel")=="models/props/misc/keycard_001.vmdl" then
                    match=slot
                    break
                end
            end
            if not match then
                StartSoundEventFromPosition("Keycard.Fail",player:EyePosition())
                return
            end
            pocketSlotId=match
        end
""" + old)
    old=b"            if traceTable.hit then -- TODO: under certain angle you still can drop item into wall"
    once(old,b"            if cardPosition then\n                traceTable.pos=cardPosition\n            elseif"+old.lstrip()[2:])
    old=b"                    -- special treatment for the materials of keycards in chapter 4"
    once(old,b"                    if not IsValidEntity(ent) then return end\n"+old)
    old=b'                DoEntFireByInstanceHandle(ent, "Use", "", 0, player, player) -- pickup quest item'
    once(old,br"""                if not cardPosition then
                    DoEntFireByInstanceHandle(ent, "Use", "", 0, player, player)
                else
                    print("[AGKEYCARD] Placed "..wantedCard.." at native sensor")
                end""")
    lua=br"""
-- AnkerGames station card reader
local function stationCardReader(player)
    if GetMapName() ~= "a3_station_street" then return nil end
    local eye=player:EyePosition()
    local trace={startpos=eye,endpos=eye+RotatePosition(Vector(0,0,0),player:EyeAngles(),Vector(64,0,0)),
        ignore=player,mask=33636363}
    TraceLine(trace)
    local reader=trace.enthit
    if not trace.hit or not reader or reader:GetModelName()~="models/props/misc/keycard_reader_001.vmdl" then return nil end
    local door=string.match(reader:GetName(),"^(control_door_[12])_lock_light$")
    if not door then return nil end
    local sensor=Entities:FindByName(nil,door.."_lock_trigger")
    if not sensor or sensor:GetClassname()~="trigger_multiple" then return nil end
    local position=sensor:GetOrigin()
    if VectorDistanceSq(position,trace.pos)>24*24 then return nil end
    return door.."_key_prop",position
end

"""
    return head+lua.replace(b"\n",nl)+command+tail


def fix_hotel_elevator_picture(content):
    """Clear the picture and its backing at the Hotel elevator."""
    newline = b"\r\n" if b"\r\n" in content else b"\n"
    command = newline.join((
        b'    Convars:RegisterCommand("ankergames_collect_or_use", function()',
        b"        local player = Entities:GetLocalPlayer()",
        b"        if not player or player:GetHealth() <= 0 then return end",
    ))
    call = newline + b"        if clearHotelElevatorPicture(player) then return end"
    if content.count(command) != 1:
        raise ValueError("the NoVR interaction command could not be located")

    helper = b'''    -- AnkerGames Hotel elevator picture and backing
    local hotelPictureModel = "models/props/interior_deco/interior_picture_medium_landscape_002a_break.vmdl"
    local hotelBackingModel = "models/props/interior_deco/interior_picture_medium_landscape_002a_break/back_10.vmdl"

    local function interactWithHotelControlRoom(player)
        -- Older NoVR pickups may have removed the gun without telling the map.
        local target = scoutTrace(player, 72).enthit
        if not IsValidEntity(target) then return false end
        local name = target:GetName()
        local prefix = name:match("^(.*)controlroom_table_blockbrush$") or
            name:match("^(.*)controlroom_table$") or name:match("^(.*)controlroom_guncrate$")
        if not prefix then return false end

        local block = Entities:FindByName(nil, prefix .. "controlroom_table_blockbrush")
        local tray = Entities:FindByName(nil, prefix .. "rapidfire_crate_ammogone_trigger")
        local relay = Entities:FindByName(nil, prefix .. "rapidfiregun1_pickup_relay")
        if not tray or not relay or
            Entities:FindByName(nil, prefix .. "rapidfiregun1") then return false end
        for _, clip in ipairs(Entities:FindAllByClassnameWithin("item_hlvr_clip_rapidfire", tray:GetCenter(), 18)) do
            if clip:GetName() == prefix .. "controlroom_smg_clips" then return false end
        end

        if block then
            DoEntFireByInstanceHandle(relay, "Trigger", "", 0, player, player)
            return true
        end

        local direction = player:EyeAngles():Forward()
        local push = Vector(direction.x, direction.y, 0):Normalized() * 180 + Vector(0, 0, 35)
        local moved = false
        for _, suffix in ipairs({"controlroom_table", "controlroom_guncrate"}) do
            local prop = Entities:FindByName(nil, prefix .. suffix)
            if prop and prop:GetClassname() == "prop_physics" and not prop:GetMoveParent() and
                VectorDistanceSq(prop:GetCenter(), target:GetCenter()) <= 48 * 48 then
                prop:EnableMotion()
                prop:ApplyAbsVelocityImpulse(push)
                moved = true
            end
        end
        return moved
    end

    local function clearHotelElevatorPicture(player)
        if GetMapName() == "a3_hotel_interior_rooftop" then
            return interactWithHotelControlRoom(player)
        end
        if GetMapName() ~= "a3_hotel_lobby_basement" then return false end

        local panel = Entities:FindByName(nil, "electrical_panel_2_door")
        if not IsValidEntity(panel) then return false end

        local target = scoutTrace(player, 72).enthit
        if not IsValidEntity(target) then return false end

        local function isBacking(entity)
            return entity:GetClassname() == "prop_physics" and
                entity:GetModelName() == hotelBackingModel and
                VectorDistanceSq(entity:GetCenter(), panel:GetOrigin()) < 72 * 72
        end

        if isBacking(target) then
            DoEntFireByInstanceHandle(target, "Kill", "", 0, player, player)
            return true
        end

        if target:GetName() ~= "hidden_panel_painting_prop" or
            target:GetClassname() ~= "prop_physics" or target:GetModelName() ~= hotelPictureModel then
            return false
        end

        DoEntFireByInstanceHandle(target, "Break", "", 0, player, player)
        player:SetThink(function()
            if not IsValidEntity(panel) then return end
            -- Break creates a full-size wooden back in addition to the visual shards.
            for _, entity in ipairs(Entities:FindAllByClassnameWithin("prop_physics", panel:GetOrigin(), 72)) do
                if isBacking(entity) then
                    DoEntFireByInstanceHandle(entity, "Kill", "", 0, player, player)
                end
            end
        end, "AnkerGamesClearHotelElevatorBacking", 0.12)
        return true
    end

'''.replace(b"\n", newline)

    command_start = content.index(command)
    previous = b"    local function clearHotelElevatorPicture(player)"
    marker = b"    -- AnkerGames Hotel elevator picture and backing"
    helper_start = command_start
    for anchor in (marker, previous):
        start = content.find(anchor)
        if start != -1 and start < command_start:
            helper_start = start
            break
    guard_end = command_start + len(command)
    tail = content[guard_end:]
    if tail.startswith(call):
        tail = tail[len(call):]
    quest_pickup = content.find(b"    -- AnkerGames pocket items without a native grip",
                                helper_start, command_start)
    interaction_helpers = content[quest_pickup:command_start] if quest_pickup != -1 else b""
    return content[:helper_start] + helper + interaction_helpers + command + call + tail


def fix_hotel_rapidfire_pickup(content):
    """Preserve the original Hotel rooftop weapon pickup output."""
    output = b'        thisEntity:FireOutput("OnPlayerPickup", player, thisEntity, nil, 0)'
    if output in content:
        return content

    newline = b"\r\n" if b"\r\n" in content else b"\n"
    branch = newline.join((
        b'elseif class == "item_hlvr_weapon_rapidfire" and not vlua.find(name, "weapon_in_fabricator") then',
        b'    SendToConsole("give weapon_ar2")',
        b'    if map == "a3_hotel_interior_rooftop" then',
    ))
    if content.count(branch) != 1:
        raise ValueError("the Hotel rapidfire pickup branch could not be located")
    return content.replace(branch, branch + newline + output, 1)


def fix_quest_pocket_grip(content):
    """Resolve Xen grenades and Reviver hearts before native E can grab."""
    marker = b"    -- AnkerGames pocket items without a native grip"
    newline = b"\r\n" if b"\r\n" in content else b"\n"
    command = b'    Convars:RegisterCommand("ankergames_collect_or_use", function()'
    fallback = b"        if collectLooseBattery(player, findBatteryInReach(player)) then return end"
    call = b"        if AnkerGamesTryQuestPocketPickup(player, scoutTrace(player, 72).enthit) then return end"
    if any(content.count(part) != 1 for part in (command, fallback)):
        raise ValueError("the NoVR pocket interaction hooks could not be located")

    # Older helpers inserted another call each time the Hotel block removed
    # the pickup helper. Rebuild that single hook for existing installations.
    content = content.replace(newline + call, b"")
    content = content.replace(fallback, fallback + newline + call, 1)
    if marker in content:
        return (content.replace(
            b"Pockets full. Aim at clear ground and drop an item [",
            br"Pockets full.\nAim at clear ground and drop an item [",
        ).replace(
            b"Taschen voll. Auf freien Boden zielen und mit [",
            br"Taschen voll.\nAuf freien Boden zielen und mit [",
        ))

    lua = br'''    -- AnkerGames pocket items without a native grip
    function AnkerGamesTryQuestPocketPickup(player, target)
        if not IsValidEntity(target) then return false end

        local class = target:GetClassname()
        if class == "prop_dynamic" then
            local model = target:GetModelName() or ""
            if string.find(model, "models/hands/alyx_hand_", 1, true) == 1 then
                target = target:GetMoveParent()
                if not IsValidEntity(target) then return false end
                class = target:GetClassname()
            end
        end
        if class ~= "item_hlvr_grenade_xen" and class ~= "prop_reviver_heart" then
            return false
        end
        if target:Attribute_GetIntValue("no_pick_up", 0) ~= 0 then return false end

        local full = not WristPockets_PlayerHasFreePocketSlot(player)
        if full then
            local key = string.upper(DROP_ITEM)
            local message = "Pockets full.\nAim at clear ground and drop an item [" .. key .. "]."
            if GlobalSys:CommandLineCheck("-ankergames-german") then
                message = "Taschen voll.\nAuf freien Boden zielen und mit [" .. key .. "] einen Gegenstand ablegen."
            end
            showNoVRHint(player, message, 4, 0.57)
        end
        if target:Attribute_GetIntValue("picked_up", 0) ~= 0 then
            -- Let the native drop handler clear the grip before another pickup.
            DoEntFireByInstanceHandle(target, "ForceDrop", "", 0, player, player)
            return true
        end
        if full then return true end
        if target:GetMoveParent() then return false end

        DoEntFireByInstanceHandle(target, "RunScriptFile", "useextra", 0, player, player)
        return true
    end

'''.replace(b"\n", newline)

    return content.replace(command, lua + command, 1)


def fix_quest_pocket_gloves(content):
    """Pocket the pulled item before the gravity glove requests a native grip."""
    marker = b"            -- AnkerGames pocket a pulled quest item without native Use"
    if marker in content:
        return content
    newline = b"\r\n" if b"\r\n" in content else b"\n"
    anchor = b"        if vlua.find(ents, thisEntity) then"
    if content.count(anchor) != 1:
        raise ValueError("the NoVR gravity glove arrival hook could not be located")
    block = newline.join((
        marker,
        b"            if AnkerGamesTryQuestPocketPickup and AnkerGamesTryQuestPocketPickup(player, thisEntity) then",
        b"                return nil",
        b"            end",
    ))
    return content.replace(anchor, anchor + newline + block, 1)


def fix_full_battery_pull(content):
    """Keep the original battery in place when the pockets are full."""
    marker = b"    -- AnkerGames full battery pocket preflight"
    if marker in content:
        return content
    newline = b"\r\n" if b"\r\n" in content else b"\n"
    anchor = b"    local parent = thisEntity:GetMoveParent()"
    if content.count(anchor) != 1:
        raise ValueError("the NoVR pre-pull battery hook could not be located")
    block = newline.join((
        marker,
        b'    if class == "item_hlvr_prop_battery" and AnkerGamesBlockFullBatteryPull and',
        b"        AnkerGamesBlockFullBatteryPull(player, thisEntity) then return end",
        b"",
        anchor,
    ))
    return content.replace(anchor, block, 1)


def fix_bottle_pocket_hint(content):
    """Tell the player how to retrieve the pocketed bottle, on successful pickup only."""
    marker = b"            -- AnkerGames bottle pickup feedback"
    if marker in content:
        return content
    newline = b"\r\n" if b"\r\n" in content else b"\n"
    anchor = b'            print("[WristPockets] Item ID " .. itemId .. " acquired on slot #" .. pocketSlotId .. ".")'
    if content.count(anchor) != 1:
        raise ValueError("the NoVR bottle pickup feedback hook could not be located")
    block = newline.join((
        anchor,
        marker,
        b'            if itemModel == "models/props/distillery/bottle_vodka.vmdl" and AnkerGamesShowBottlePocketHint then',
        b"                AnkerGamesShowBottlePocketHint(playerEnt)",
        b"            end",
    ))
    return content.replace(anchor, block, 1)


def fix_hotel_heart_socket(content):
    """Place the Hotel basement heart inside the map's own socket sensor."""
    marker = b"-- AnkerGames Hotel basement heart socket"
    if marker in content:
        return content
    newline = b"\r\n" if b"\r\n" in content else b"\n"
    command = b'Convars:RegisterCommand("wristpockets_dropitem", function()'
    player = b"    local player = Entities:GetLocalPlayer()"
    anchor = command + newline + player
    if content.count(anchor) != 1:
        raise ValueError("the NoVR pocket drop hook could not be located")

    lua = br'''-- AnkerGames Hotel basement heart socket
local pendingHotelHeart
local function tryHotelHeartSocket(player)
    if GetMapName() ~= "a3_hotel_lobby_basement" then return false end
    if IsValidEntity(pendingHotelHeart) then return true end
    local slot
    for index = 1, 2 do
        if player:Attribute_GetIntValue("pocketslots_slot" .. index, 0) == 6 then
            slot = "pocketslots_slot" .. index
            break
        end
    end
    if not slot then return false end

    local post = Entities:FindByName(nil, "12_3451_mesh_power_unit")
    local seat = Entities:FindByName(nil, "12_3451_powerunit_teleport_point_reviver")
    if not post or not seat then return false end
    local eye = player:EyePosition()
    local position = seat:GetOrigin()
    if VectorDistanceSq(eye, position) > 64 * 64 then return false end
    local trace = {
        startpos = eye,
        endpos = eye + RotatePosition(Vector(0, 0, 0), player:EyeAngles(), Vector(64, 0, 0)),
        ignore = player, mask = 33636363
    }
    TraceLine(trace)
    if trace.enthit ~= post then return false end

    if not post:GetGraphParameter("bPlayerNear") or post:GetGraphParameter("bGrabReviver") then
        StartSoundEventFromPosition("PlayerTeleport.Fail", eye)
        return true
    end

    -- Native Use would pick the heart up again. Let the proximity sensor
    -- deliver the actual heart as activator to the stock insertion relay.
    local angle = seat:GetAngles()
    local heart = SpawnEntityFromTableSynchronous("prop_reviver_heart", {
        targetname = Storage:LoadString(slot .. "_objname"),
        model = Storage:LoadString(slot .. "_objmodel"),
        origin = string.format("%f %f %f", position.x, position.y, position.z),
        angles = string.format("%f %f %f", angle.x, angle.y, angle.z)
    })
    if not IsValidEntity(heart) then return true end
    heart:Attribute_SetIntValue("no_pick_up", 1)
    pendingHotelHeart = heart
    local checks = 0
    player:SetThink(function()
        if IsValidEntity(heart) and IsValidEntity(post) and heart:GetMoveParent() == post then
            player:Attribute_SetIntValue(slot, 0)
            Storage:SaveString(slot .. "_objname", "")
            Storage:SaveString(slot .. "_objmodel", "")
            Storage:SaveString(slot .. "_materialgrouphash", "")
            Storage:SaveBoolean(slot .. "_keepacrossmaps", false)
            Storage:SaveBoolean(slot .. "_keepiteminstance", false)
            pendingHotelHeart = nil
            print("[WristPockets] Heart seated in the Hotel basement socket.")
            return
        end
        checks = checks + 1
        if checks < 10 then return 0.05 end
        if IsValidEntity(heart) then heart:Kill() end
        pendingHotelHeart = nil
        StartSoundEventFromPosition("PlayerTeleport.Fail", eye)
    end, "WatchHotelHeartInsertion", 0.05)
    return true
end

'''.replace(b"\n", newline)

    call = b"    if tryHotelHeartSocket(player) then return end"
    return content.replace(anchor, lua + anchor + newline + call, 1)


def insert_use_handler(content, marker, handler):
    if marker in content:
        return content
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    entry = b'    Convars:RegisterCommand("useextra", function()'
    anchor = b'        player:Attribute_SetIntValue("used_gravity_gloves", 0)'
    start = content.find(entry)
    pos = content.find(anchor, start) if start >= 0 else -1
    if pos < 0 or b'Convars:RegisterCommand(' in content[start + len(entry):pos]:
        return content
    return content[:pos] + handler.replace(b'\n', newline) + content[pos:]


def fix_door_handle_target(content):
    """Use the attached door before falling back to the closest hinge."""
    old = b'''    local door = Entities:FindByClassnameNearest("prop_door_rotating_physics", thisEntity:GetOrigin(), 60)'''
    new = b'''    -- A nearby door's hinge can be closer to the handle than its own hinge.
    local door = thisEntity:GetMoveParent()
    if not IsValidEntity(door) or door:GetClassname() ~= "prop_door_rotating_physics" then
        door = Entities:FindByClassnameNearest("prop_door_rotating_physics", thisEntity:GetOrigin(), 60)
    end
    if not IsValidEntity(door) then return end'''
    nl = b"\r\n" if b"\r\n" in content else b"\n"
    new = new.replace(b"\n", nl)
    if new in content:
        return content
    if content.count(old) != 1:
        raise ValueError("Unexpected door handle lookup")
    return content.replace(old, new)


def fix_processing_plant_gate(content):
    return insert_use_handler(content, b'NoVRMineRoomGate', b'''        -- The chain-link gate above the mine room can ignore native +use.
        if GetMapName() == "a3_c17_processing_plant" and player:GetHealth() > 0 then
            local eye = player:EyePosition()
            local trace = {startpos = eye, endpos = eye + player:EyeAngles():Forward() * 72, ignore = player, mask = -1}
            TraceLine(trace)
            local gate = trace.enthit
            if trace.hit and gate and gate:GetClassname() == "prop_door_rotating_physics"
                and math.abs(gate:GetAngles().y) > 179.9
                and gate:GetModelName() == "models/props/chainlink_fence/chainlink_fence_gate_001_64_door.vmdl"
                and (gate:GetOrigin() - Vector(-1364, -3938, 280)):Length() < 2 then
                -- Let native Use move it first. Never toggle an already opening gate.
                gate:SetThink(function()
                    if IsValidEntity(player) and player:GetHealth() > 0 and math.abs(gate:GetAngles().y) > 179.9 then
                        DoEntFireByInstanceHandle(gate, "Use", "", 0, player, player)
                    end
                end, "NoVRMineRoomGate", 0.15)
                return
            end
        end

''')


def fix_water_tower_transition(content):
    # A restored hoist cable can outlive its target during client teardown.
    # Retire only the outgoing map's effect once the level change is active.
    hook = b"    changelevel_ev = ListenToGameEvent('change_level_activated', function(info)"
    marker = b"        -- AnkerGames Water Tower cable teardown"
    if marker in content or content.count(hook) != 1:
        return content
    newline = b"\r\n" if b"\r\n" in content else b"\n"
    cleanup = b'''        -- AnkerGames Water Tower cable teardown
        if GetMapName() == "a4_c17_water_tower" then
            local function retireCablePart(name, class)
                local part = Entities:FindByName(nil, name)
                if IsValidEntity(part) and part:GetClassname() == class then
                    part:Kill()
                end
            end
            retireCablePart("lift_button_box_cable", "info_particle_system")
            retireCablePart("lift_button_box_cable_target", "info_particle_target")
        end'''
    return content.replace(hook, hook + newline + cleanup.replace(b"\n", newline), 1)


def fix_water_tower_intro_gate(content):
    newline = b"\r\n" if b"\r\n" in content else b"\n"
    handler = b'''        -- Retry native Use only for proven, visible Water Tower physics gates.
        if GetMapName() == "a4_c17_water_tower" and IsValidEntity(player) and player:GetHealth() > 0 then
            local eye = player:EyePosition()
            local trace = {startpos = eye, endpos = eye + player:EyeAngles():Forward() * 112, ignore = player, mask = -1}
            TraceLine(trace)
            local gate = trace.enthit
            if trace.hit and IsValidEntity(gate) and gate:GetClassname() == "prop_door_rotating_physics" and
                gate:GetModelName() == "models/props/chainlink_fence/chainlink_fence_gate_001_64_door.vmdl" then
                local name = gate:GetName()
                local entry
                if name == "intro_zombie_door" then
                    entry = {Vector(3156, 6082, 128), 15}
                elseif name == "procedural_door_name_0" then
                    entry = {Vector(3020, 6082, 128), 45}
                end
                if entry and (gate:GetOrigin() - entry[1]):Length() < 2 and
                    math.abs(gate:GetAngles().y - entry[2]) < 0.5 then
                    gate:SetThink(function()
                        if IsValidEntity(gate) and IsValidEntity(player) and player:GetHealth() > 0 and
                            (gate:GetCenter() - player:EyePosition()):Length() < 128 and
                            math.abs(gate:GetAngles().y - entry[2]) < 0.5 then
                            DoEntFireByInstanceHandle(gate, "Use", "", 0, player, player)
                            print("[AnkerGames] Retried native Use for Water Tower gate: " .. name)
                        end
                    end, "NoVRWaterTowerPhysicsGates", 0.18)
                    return
                end
            end
        end

'''
    old_handler = b'''        -- Retry the authored gate Use when desktop +use leaves it shut.
        if GetMapName() == "a4_c17_water_tower" and IsValidEntity(player) and player:GetHealth() > 0 then
            local eye = player:EyePosition()
            local trace = {startpos = eye, endpos = eye + player:EyeAngles():Forward() * 112, ignore = player, mask = -1}
            TraceLine(trace)
            local gate = trace.enthit
            if trace.hit and IsValidEntity(gate) and gate:GetName() == "intro_zombie_door" and
                gate:GetClassname() == "prop_door_rotating_physics" and
                (gate:GetOrigin() - Vector(3156, 6082, 128)):Length() < 2 and
                math.abs(gate:GetAngles().y - 15) < 0.5 then
                gate:SetThink(function()
                    if IsValidEntity(gate) and IsValidEntity(player) and player:GetHealth() > 0 and
                        (gate:GetCenter() - player:EyePosition()):Length() < 128 and
                        math.abs(gate:GetAngles().y - 15) < 0.5 then
                        DoEntFireByInstanceHandle(gate, "Use", "", 0, player, player)
                        print("[AnkerGames] Retried native Use for Water Tower gate 4.")
                    end
                end, "NoVRWaterTowerGate4", 0.18)
                return
            end
        end

'''.replace(b"\n", newline)
    if b"NoVRWaterTowerGate4" in content:
        if content.count(old_handler) != 1:
            raise ValueError("unexpected installed Water Tower gate handler")
        return content.replace(old_handler, handler.replace(b"\n", newline), 1)
    return insert_use_handler(content, b"NoVRWaterTowerPhysicsGates", handler)


def fix_distillery_latch(content):
    return insert_use_handler(content, b'5628_2901_door_frame_mesh_handle', b'''        -- The introductory sliding door and its frame can hide the small red latch.
        if GetMapName() == "a3_distillery" and player:GetHealth() > 0 then
            local eye = player:EyePosition()
            local trace = {startpos = eye, endpos = eye + player:EyeAngles():Forward() * 60, ignore = player, mask = -1}
            TraceLine(trace)
            local target = trace.hit and trace.enthit and trace.enthit:GetName()
            if target == "5628_2901_barricade_door" or target == "5628_2901_door_frame_mesh_handle" then
                local latch = Entities:FindByName(nil, "5628_2901_barricade_door_hook")
                if latch and latch:Attribute_GetIntValue("used", 0) == 0 and latch:GetCycle() > 0.99 then
                    DoEntFireByInstanceHandle(latch, "RunScriptFile", "useextra", 0, player, player)
                    return
                end
            end
        end

''')


def fix_distillery_elevator_return_gate(content):
    # Reopen only the wheel-operated return gate, not the elevator doors.
    if b"NoVRKeepJeffReturnGateOpen" in content:
        return content
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    relay = b'''    function EnableJeffElevatorDoorToner()
        local ent = Entities:FindByName(nil, "freezer_toner_outlet_1")
        ent:Attribute_SetIntValue("used", 0)
    end'''.replace(b'\n', newline)
    restore = b'''                    elseif GetMapName() == "a3_distillery" then
                        ent = Entities:FindByName(nil, "exit_counter")'''.replace(b'\n', newline)
    if content.count(relay) != 1 or content.count(restore) != 1:
        return content
    helper = b'''    function NoVRKeepJeffReturnGateOpen()
        if GetMapName() ~= "a3_distillery" then return end
        local player = Entities:GetLocalPlayer()
        local port = Entities:FindByName(nil, "freezer_toner_outlet_1")
        if not player or not port
            or player:Attribute_GetIntValue("circuit_a3_distillery_freezer_toner_junction_1_completed", 0) ~= 0
            or (port:Attribute_GetIntValue("disabled", 1) ~= 0 and port:Attribute_GetIntValue("used", 1) ~= 0) then
            return
        end
        local gate = Entities:FindByName(nil, "@verticaldoor")
        if gate and gate:GetClassname() == "func_movelinear" then
            DoEntFireByInstanceHandle(gate, "SetSpeed", "100", 0, player, player)
            DoEntFireByInstanceHandle(gate, "Open", "", 0.02, player, player)
        end
    end

'''.replace(b'\n', newline)
    relay_call = newline + b'        NoVRKeepJeffReturnGateOpen()' + newline + b'    end'
    restore_call = newline.join((b'                        if loading_save_file then NoVRKeepJeffReturnGateOpen() end',
                                 b'                        ent = Entities:FindByName(nil, "exit_counter")'))
    return (content.replace(relay, helper + relay.rsplit(newline, 1)[0] + relay_call)
                   .replace(restore, restore.split(newline, 1)[0] + newline + restore_call))


def fix_distillery_elevator_cabin(content):
    # The lower cabin can accept the button but stall before Jeff's scripted mark.
    if b"NoVRResumeJeffCabin" in content:
        return content
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    anchor = b'''    if name == "11479_2386_button_pusher_prop" then
        SendToConsole("ent_fire_output 11479_2386_button_center_pusher onin")
    end'''.replace(b'\n', newline)
    if content.count(anchor) != 1:
        return content
    extra = b'''
        -- Let native Use and a moving Jeff finish normally before retrying.
        if player:Attribute_GetIntValue("circuit_a3_distillery_freezer_toner_junction_1_completed", 0) == 1
            and player:Attribute_GetIntValue("circuit_a3_distillery_freezer_toner_junction_7_completed", 0) == 1 then
            local jeff = Entities:FindByName(nil, "@blind_zombie")
            local mark = Entities:FindByName(nil, "elevator_bz_ss_1")
            if jeff and mark then
                local previous = jeff:GetOrigin()
                thisEntity:SetThink(function()
                    if not IsValidEntity(player) or not IsValidEntity(jeff) or not IsValidEntity(mark)
                        or player:GetHealth() <= 0 or (player:GetOrigin() - mark:GetOrigin()):Length() > 84
                        or mark:Attribute_GetIntValue("NoVRResumeJeffCabin", 0) ~= 0
                        or jeff:GetSequence() ~= "blind_zombie_wander_walk_n_base"
                        or (jeff:GetOrigin() - previous):Length() > 2
                        or jeff:GetVelocity():Length() > 3 then return end
                    local distance = (jeff:GetOrigin() - mark:GetOrigin()):Length()
                    if distance >= 20 and distance <= 65 then
                        mark:Attribute_SetIntValue("NoVRResumeJeffCabin", 1)
                        DoEntFireByInstanceHandle(mark, "BeginSequence", "", 0, player, player)
                    end
                end, "NoVRResumeJeffCabin", 3)
            end
        end'''.replace(b'\n', newline)
    return content.replace(anchor, anchor.rsplit(newline, 1)[0] + extra + newline + b'    end')


def fix_shack_wiring(content):
    # Only modify the known NoVR script, preserving custom and updated builds.
    if hashlib.sha256(content).hexdigest() != 'ecc1406ef27d3d55cd807446c7060fb5327cbdac602fda8fdc72ed836b39836a':
        return content
    anchor = b'if class == "info_hlvr_toner_port" and ('
    return content.replace(anchor, b'''-- The first shack circuit schedules a global clear three seconds later.
-- Keep it from erasing a newer drawing when the second puzzle starts.
if map == "a3_c17_processing_plant" and toner_start_junction == "shack_path_1_junction_1"
    and player:Attribute_GetIntValue("circuit_" .. map .. "_" .. toner_start_junction .. "_completed", 0) == 0 then
    if class == "info_hlvr_toner_junction" and toner_junctions[name] then
        player:StopThink("TonerComplete")
    elseif class == "info_hlvr_toner_port" and name == "shack_path_1_port_1"
        and thisEntity:Attribute_GetIntValue("disabled", 0) == 0 then
        player:StopThink("TonerComplete")
        -- This port starts marked used. A repeat scan should only draw the circuit.
        if thisEntity:Attribute_GetIntValue("used", 0) == 1 and thisEntity:Attribute_GetIntValue("redraw_toner", 0) == 0 then
            DebugDrawClear()
            for id, junction in pairs(toner_junctions) do
                local ent = Entities:FindByName(nil, id)
                if ent then
                    local angles = ent:GetAngles()
                    DrawTonerJunction(junction, junction[2], QAngle(angles.x, angles.y, ent:Attribute_GetIntValue("junction_rotation", 0) * 90))
                end
            end
            for id, path in pairs(toner_paths) do
                local ent = Entities:FindByName(nil, id)
                if ent then DrawTonerPath(path, id == "shack_path_1" or ent:Attribute_GetIntValue("toner_path_powered", 0) == 1) end
            end
            return
        end
    end
end

''' + anchor, 1)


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
        patched = fix_quarantine_window_hint(patched)
        patched = fix_quarantine_multitool(patched)
        patched = fix_supply_pickup(patched)
        patched = fix_loose_supply_reach(patched)
        patched = fix_train_bar_hint(patched)
        patched = fix_health_station_hint(patched)
        patched = fix_drainage_wheel_hints(patched)
        patched = fix_hand_attachment(patched)
        patched = fix_spare_mask(patched)
        patched = restore_native_prop_release(patched)
        patched = fix_wearable_pickup_viewmodel(patched)
        patched = fix_pickup_radius(patched)
        patched = fix_tunnel_canister_carry(patched)
        patched = fix_battery_pickup(patched)
        patched = fix_winch_bar(patched)
        patched = fix_drainage_gate_bar(patched)
        patched = fix_drainage_wheel_carry(patched)
        patched = fix_both_drainage_wheels(patched)
        patched = fix_drainage_wheel_drop(patched)
        patched = fix_drainage_barnacle_wheel(patched)
        patched = fix_train_battery_interact(patched)
        patched = fix_train_tank_hint(patched)
        patched = fix_train_desk_brake(fix_train_reload_controls(fix_train_locker_tank(patched)))
        patched = fix_train_tank_native_hold(patched)
        patched = add_local_tank_trace(patched)
        patched = fix_multitool_attack_release(patched)
        patched = fix_impulse_101_loadout(patched)
        patched = fix_desktop_weapon_hud(patched)
        patched = fix_managed_control_transfers(patched)
        patched = fix_hotel_elevator_picture(patched)
        patched = fix_parking_exit(patched)
        patched = fix_pause_and_credits(patched)
        patched = fix_quest_pocket_grip(patched)
        patched = fix_processing_plant_gate(patched)
        patched = fix_water_tower_intro_gate(patched)
        patched = fix_water_tower_transition(patched)
        patched = fix_distillery_latch(patched)
        patched = fix_distillery_elevator_return_gate(patched)
    except ValueError as error:
        raise ValueError(f"{script}: {error}") from error
    pockets = script.with_name("wristpockets.lua")
    pocket_content = pockets.read_bytes()
    pocket_patch = fix_station_card_reader(fix_train_battery_wristpockets(fix_pocket_position(fix_pocket_display(pocket_content))))
    pocket_patch = fix_bottle_pocket_hint(fix_hotel_heart_socket(pocket_patch))
    gloves = script.with_name("gravity_gloves.lua")
    glove_content = gloves.read_bytes()
    glove_patch = fix_winch_glove_pull(fix_mask_pull(glove_content))
    glove_patch = fix_full_battery_pull(fix_quest_pocket_gloves(glove_patch))
    drop = script.with_name("drop_object.lua")
    drop_content = drop.read_bytes()
    drop_patch = fix_drop_viewmodel(drop_content)
    use = script.with_name("useextra.lua")
    if use.is_file():
        use_content = use.read_bytes()
        use_patch = fix_first_health_pen_pickup(fix_duplicate_resin_pickup_notice(use_content))
        use_patch = fix_hotel_rapidfire_pickup(use_patch)
        use_patch = guard_managed_bindings(fix_distillery_elevator_cabin(use_patch))
        use_patch = fix_door_handle_target(fix_parking_hint(use_patch))
        write_script_if_changed(use, use_content, guard_native_train_locker_pickup(fix_native_train_locker_open(use_patch)))
    write_script_if_changed(drop, drop_content, drop_patch)
    write_script_if_changed(gloves, glove_content, glove_patch)
    write_script_if_changed(pockets, pocket_content, guard_managed_bindings(pocket_patch))
    tool = script.with_name("multitool.lua")
    if tool.is_file():
        data = tool.read_bytes()
        write_script_if_changed(tool, data, fix_shack_wiring(data))
    write_script_if_changed(script, content, patched)


def fix_train_desk_brake(content):
    mark = b"-- AnkerGames train desk brake physical grip"
    if mark in content:
        return content
    nl = b'\r\n' if b'\r\n' in content else b'\n'
    entry = b'    Convars:RegisterCommand("ankergames_collect_or_use", function()'
    hook = b'        if interactWithGroundedTrainSpare(player) then return end'
    if content.count(entry) != 1 or content.count(hook) != 1:
        raise ValueError("the train desk brake interaction hook could not be located")
    block = br'''
    -- AnkerGames train desk brake physical grip
    local function pullTrainDeskBrake(player)
        if GetMapName() ~= "a2_train_yard" then return false end
        local handle=Entities:FindByName(nil,"combine_console_handle")
        local body=Entities:FindByName(nil,"combine_console_lever")
        local plug=Entities:FindByName(nil,"5325_3947_console_hacking_plug")
        if not handle or not body or not plug or
            handle:GetClassname()~="prop_physics_override" or
            handle:GetModelName()~="models/props_combine/combine_consoles/lever_main_slide.vmdl" or
            handle:GetMoveParent()~=body or body:GetSequence()~="lever_deploy" or
            plug:Attribute_GetIntValue("used",0)~=1 then return false end
        local sight=scoutTrace(player,76)
        local at=handle:GetCenter()
        if VectorDistanceSq(at,sight.startpos)>72*72 then return false end
        if sight.enthit~=handle then
            local delta=at-sight.startpos
            local direction=(sight.endpos-sight.startpos):Normalized()
            local depth=delta.x*direction.x+delta.y*direction.y+delta.z*direction.z
            if depth<=0 or depth>72 or VectorDistanceSq(delta,direction*depth)>12*12 or
                (sight.hit and depth>(sight.pos-sight.startpos):Length()+10) then return false end
            local vis={startpos=sight.startpos,endpos=at,ignore=player,mask=33636363}
            TraceLine(vis)
            if vis.startsolid or (vis.hit and vis.enthit~=handle and vis.enthit~=body) then return false end
        end
        if handle:GetContext("ag_train_brake_pull")=="1" then return true end
        handle:SetContext("ag_train_brake_pull","1",2)
        -- The map connects this specific grab output to detaching the grip
        -- and its own brake-failure sequence. Do not trigger the next quest step.
        handle:FireOutput("OnPhysGunPickup",player,handle,nil,0)
        if GlobalSys:CommandLineCheck("-ankergames-log-locker") then
            print("[AGLOCKER] train desk brake normal E forwarded to native grip")
        end
        return true
    end

'''.lstrip(b'\r\n').replace(b'\n',nl)
    content=content.replace(entry,block+entry,1)
    return content.replace(hook,hook+nl+b'        if pullTrainDeskBrake(player) then return end',1)


def fix_train_reload_controls(content):
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    mouse_mark = b'                -- AnkerGames restore Train Yard mouse after hiding reload menu'
    if mouse_mark not in content:
        at = b'                SendToConsole("gameui_allowescape;gameui_preventescapetoshow;gameui_hide")'
        if content.count(at)!=1:
            raise ValueError("the NoVR reload menu could not be located")
        patch = newline.join((mouse_mark,
            b'                if GetMapName()=="a2_train_yard" and loading_save_file and',
            b'                    not Convars:GetBool("vr_enable_fake_vr") then',
            b'                    SendToConsole("mouse_disableinput 0")',
            b'                end'))
        content = content.replace(at,at+newline+patch,1)
    guard_mark = b'        -- AnkerGames suppress closed locker native pickup after entity restore'
    if guard_mark not in content:
        at = b'        SendToConsole("mouse_pitchyaw_sensitivity " .. MOUSE_SENSITIVITY)'
        if content.count(at)!=1:
            raise ValueError("the NoVR restore input hook could not be located")
        patch = newline.join((guard_mark,
            b'        if GetMapName()=="a2_train_yard" then',
            b'            local pl=Entities:GetLocalPlayer()',
            b'            if pl then',
            b'                blockNativeGrabInClosedTrainLocker(pl)',
            b'                pl:SetThink(function() blockNativeGrabInClosedTrainLocker(pl) end,',
            b'                    "AnkerGamesTrainRestoredLockerPickupGuard",0.15)',
            b'            end',b'        end'))
        content = content.replace(at,patch+newline+at,1)
    return content


def guard_native_train_locker_pickup(content):
    mark = b'        -- AnkerGames do not re-enable the closed original train tank'
    if mark in content:
        return content
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    start=content.index(b'        -- AnkerGames match native train locker opening')
    end=content.index(b'if class == "item_healthcharger_reservoir"',start)
    body=content[start:end]
    pickup=b'                DoEntFireByInstanceHandle(ent, "EnablePickup", "", 0, nil, nil)'
    if body.count(pickup)!=1:
        raise ValueError("the native locker pickup toggle could not be located")
    body=body.replace(pickup,newline.join((mark,
        b'                if not (map=="a2_train_yard" and',
        b'                    (ent:Attribute_GetIntValue("ag_train_wait_for_floor",0)==1 or',
        b'                     (ent:GetMoveParent():GetName()=="console_tank_locker_2" and',
        b'                      ent:GetModelName()=="models/props_combine/combine_consoles/combine_memory_tank_3.vmdl"))) then',
        pickup,
        b'                end')),1)
    return content[:start]+body+content[end:]


def fix_native_train_locker_open(content):
    marker = b"-- AnkerGames match native train locker opening"
    if marker in content:
        return content
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    anchor = newline.join((
        b'if class == "item_combine_tank_locker" then',
        b'    if thisEntity:GetCycle() <= 0.5 then',
    ))
    if content.count(anchor) != 1:
        raise ValueError("the NoVR native tank locker opening could not be located")
    body = newline.join((
        b'        ' + marker,
        b'        if map == "a2_train_yard" and name == "console_tank_locker_2" then',
        b'            local spare',
        b'            for _, child in ipairs(thisEntity:GetChildren()) do',
        b'                if child:GetClassname() == "item_hlvr_combine_console_tank" and child:GetModelName() ==',
        b'                    "models/props_combine/combine_consoles/combine_memory_tank_3.vmdl" then',
        b'                    if spare then spare = nil; break end',
        b'                    spare = child',
        b'                end',
        b'            end',
        b'            if spare then',
        b'                thisEntity:SetContext("ag_train_native_locker_spare", tostring(spare:entindex()), 3)',
        b'                SendToConsole("ankergames_train_native_locker_opened")',
        b'            end',
        b'        end',
    ))
    return content.replace(anchor, anchor + newline + body, 1)


def write_script_if_changed(script, content, patched):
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


def restore_suppressor_entry(content):
    """Keep NoVR's nine entries and the stock Suppressor asset reference."""
    # Only rewrite the exact manifest from the affected NoVR archive.
    if hashlib.sha256(content).hexdigest() != "d333f1ee19073eb186bccabc466fd45909c12c3e03189f1b693c177794864faa":
        return content
    paths = re.findall(rb'"file"\s+"([^"]+)"', content)
    paths.append(b"scripts/weapon_heavymg.txt")
    lines = b"".join(b'\t"file"\t"' + path + b'"\r\n' for path in paths)
    return (b"weapon_manifest\r\n{\r\n" + lines + b"}\r\n").ljust(len(content))


def fix_weapon_icon_entry(folder, name, extension, content):
    if (folder, name, extension) == (b"scripts", b"weapon_manifest", b"txt"):
        return restore_suppressor_entry(content)
    glyph = WEAPON_ICON_GLYPHS.get(name)
    if glyph and folder == b"scripts" and extension == b"txt":
        # Remove one indentation byte per restored glyph. This keeps
        # the entry at its original size and offset.
        return re.sub(
            rb'("font"[ \t]+"WeaponIcons(?:Selected|Small)?"[^\r\n]*\r?\n)'
            rb'[ \t]([ \t]+"character"[ \t]+)""(?= //\s*"' + glyph + rb'")',
            rb'\1\2"' + glyph + b'"',
            content,
        )
    if (folder, name, extension) == (b"resource", b"clientscheme", b"res"):
        # Match only known size/weight pairs, including previously patched packs.
        def compact_text(match):
            if (match[2], match[4]) in {(b"20", b"900"), (b"13", b"700"), (b"12", b"600")}:
                return match[1] + b"10" + match[3] + b"500"
            return match[0]

        content = re.sub(
            rb'(^[ \t]*CenterPrintText[ \t]*\r?\n[ \t]*\{[^}]*?"tall"[ \t]+")(\d+)'
            rb'("[^}]*?"weight"[ \t]+")(\d+)(?=")',
            compact_text, content, count=1, flags=re.M,
        )
        # The basic HUD uses 38-unit selection slots. Fit the glyphs above
        # the label and preserve the separate small icon font.
        return re.sub(
            rb'(^[ \t]*WeaponIcons(?:Selected)?[ \t]*\r?\n[ \t]*\{[^}]*?)'
            rb'("tall"[ \t]+)"64"([^}]*?"tall_hidef"[ \t]+)"58"',
            rb'\1\2"30"\3"30"',
            content,
            flags=re.M,
        )
    if (folder, name, extension) == (b"scripts", b"hudlayout", b"res"):
        return re.sub(
            rb'(^[ \t]*HudWeaponSelection[ \t]*\r?\n[ \t]*\{[^}]*?'
            rb'"TextYPos"[ \t]+)"16"',
            rb'\1"35"',
            content,
            flags=re.M,
        )
    return content


def fix_weapon_icon_pack(pack):
    """Update known NoVR HUD and manifest entries without moving other files."""
    data = bytearray(pack.read_bytes())
    header = struct.Struct("<7I")
    entry = struct.Struct("<IHHIIH")
    if len(data) < header.size:
        raise ValueError(f"{pack}: incomplete VPK header")
    signature, version, tree_size, file_size, chunk_md5, other_md5, signed = header.unpack_from(data)
    tree_end = header.size + tree_size
    files_end = tree_end + file_size
    if (signature, version, chunk_md5, other_md5, signed) != (0x55AA1234, 2, 0, 48, 0) or (
        len(data) != files_end + other_md5
    ):
        # Leave other archive layouts and signed archives to upstream.
        return
    if hashlib.md5(memoryview(data)[:-16]).digest() != data[-16:]:
        raise ValueError(f"{pack}: VPK checksum does not match")

    cursor = header.size
    changed = False

    def tree_string():
        nonlocal cursor
        end = data.index(0, cursor, tree_end)
        value = bytes(data[cursor:end])
        cursor = end + 1
        return value

    while extension := tree_string():
        while folder := tree_string():
            while name := tree_string():
                entry_start = cursor
                if cursor + entry.size > tree_end:
                    raise ValueError(f"{pack}: incomplete VPK entry")
                crc, preload, archive, offset, length, terminator = entry.unpack_from(data, cursor)
                cursor += entry.size + preload
                if cursor > tree_end or terminator != 0xFFFF:
                    raise ValueError(f"{pack}: invalid VPK entry")
                if (folder, name, extension) not in HUD_PACK_FILES or preload or archive != 0x7FFF:
                    continue
                start = tree_end + offset
                end = start + length
                if end > files_end:
                    raise ValueError(f"{pack}: file extends outside the VPK")
                original = data[start:end]
                patched = fix_weapon_icon_entry(folder, name, extension, original)
                if patched != original:
                    if len(patched) != length or zlib.crc32(original) != crc:
                        raise ValueError(f"{pack}: invalid HUD patch entry")
                    data[start:end] = patched
                    struct.pack_into("<I", data, entry_start, zlib.crc32(patched))
                    changed = True
    if cursor != tree_end:
        raise ValueError(f"{pack}: invalid VPK directory length")
    if not changed:
        return

    # NoVR's pack can omit both section digests by writing zeroes.
    if any(data[files_end:files_end + 16]):
        data[files_end:files_end + 16] = hashlib.md5(memoryview(data)[header.size:tree_end]).digest()
    data[-16:] = hashlib.md5(memoryview(data)[:-16]).digest()
    with tempfile.NamedTemporaryFile(dir=pack.parent, delete=False) as output:
        temporary = Path(output.name)
        try:
            output.write(data)
            output.flush()
            temporary.chmod(stat.S_IMODE(pack.stat().st_mode))
            os.replace(temporary, pack)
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


class PatchRollbackError(RuntimeError):
    """The owned game cannot resume after an unverified instruction rollback."""


def write_novr_patches(fd, base, patches):
    pending = []
    for rva, original, replacement in patches:
        location = base + rva
        instruction = os.pread(fd, len(original), location)
        if instruction == original:
            pending.append((location, original, replacement))
        elif instruction != replacement:
            return False
    applied = []
    try:
        for location, original, replacement in pending:
            changed = [i for i, (old, new) in enumerate(zip(original, replacement)) if old != new]
            first, last = changed[0], changed[-1] + 1
            payload = replacement[first:last]
            applied.append((location + first, original[first:last]))
            written = os.pwrite(fd, payload, location + first)
            if written != len(payload) or os.pread(fd, len(original), location) != replacement:
                raise OSError("the NoVR instruction replacement could not be verified")
    except OSError as error:
        rollback_ok = True
        for location, original in reversed(applied):
            try:
                if os.pwrite(fd, original, location) != len(original) or os.pread(fd, len(original), location) != original:
                    rollback_ok = False
            except OSError:
                rollback_ok = False
        if not rollback_ok:
            raise PatchRollbackError("NoVR patch rollback could not be verified") from error
        raise
    return True


def fix_novr_process(proc, module, identity, patches):
    """Apply a group of checked instruction replacements to an owned NoVR game."""
    if (proc / "comm").read_text().strip() != "hlvr.exe":
        return False
    arguments = (proc / "cmdline").read_bytes().split(b'\0')
    if b'-novr' not in arguments:
        return False

    for line in (proc / "maps").read_text().splitlines():
        address, _permissions, offset, device, inode, *path = line.split(maxsplit=5)
        major, minor = (int(value, 16) for value in device.split(":"))
        if offset != "00000000" or (major, minor, int(inode)) != identity or not path:
            continue
        if Path(path[0]) != module:
            continue
        base = int(address.split("-", 1)[0], 16)
        with (proc / "mem").open("r+b", buffering=0) as memory:
            pid = int(proc.name)
            if (proc / "stat").read_text().rsplit(")", 1)[1].split()[0] in ("T", "t"):
                return False
            resume = True
            os.kill(pid, signal.SIGSTOP)
            try:
                deadline = time.monotonic() + 0.25
                while time.monotonic() < deadline:
                    threads = list((proc / "task").glob("*/stat"))
                    if threads and all(thread.read_text().rsplit(")", 1)[1].split()[0] in ("T", "t", "Z")
                                       for thread in threads):
                        return write_novr_patches(memory.fileno(), base, patches)
                    time.sleep(0.002)
            except PatchRollbackError:
                resume = False
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                raise
            finally:
                if resume:
                    os.kill(pid, signal.SIGCONT)
            return False
    return False


def hide_spectator_ammo_style(style):
    """Hide the duplicate panel without collapsing its layout."""
    if len(style) < 4 or struct.unpack_from("<I", style)[0] != len(style):
        raise ValueError("unexpected compiled Panorama resource length")
    panels = list(re.finditer(rb"(?m)^\.Container_Ammo[ \t]*\{[^}]+\}", style))
    if len(panels) != 1:
        raise ValueError("unexpected spectator ammo styles")
    panel = panels[0]
    old = b"background-color: #00000099;"
    replacement = b"opacity: 0;".ljust(len(old))
    block = panel.group()
    if block.count(old) != 1 or b"opacity:" in block:
        raise ValueError("unexpected spectator ammo panel")
    return style[:panel.start()] + block.replace(old, replacement, 1) + style[panel.end():]



def neutralize_spectator_weapon_markers(style):
    # The VR-only active class tracks the last native weapon, not the NoVR weapon.
    for name in (b"Pistol", b"Shotgun", b"Rapid_Fire"):
        rule = rb"(?m)^[ \t]*\.Icon_Gun_" + name + rb"\.active[ \t]*\{[^}]+\}"
        matches = list(re.finditer(rule, style))
        if len(matches) != 1:
            raise ValueError("unexpected spectator active weapon selector")
        block = matches[0]
        body = block.group()
        if body.count(b"100% 0%;") != 1 or body.count(b"opacity: 1;") != 1:
            raise ValueError("unexpected spectator active weapon style")
        updated = body.replace(b"100% 0%;", b"0%   0%;").replace(b"opacity: 1;", b"opacity:.4;")
        style = style[:block.start()] + updated + style[block.end():]
    return style


def prepare_spectator_ammo_overlay(hlvr, scratch, *, neutral_weapons=False):
    """Make read-only mount sources for the one affected stock HUD resource.

    Do not replace the game archives or affect VR launches. Only unsigned
    VPK v2 directory layouts matching the tested build are supported.
    """
    header = struct.Struct("<7I")
    entry = struct.Struct("<IHHIIH")
    original_index = hlvr / "pak01_dir.vpk"
    if original_index.stat().st_size > 16 * 1024 * 1024:
        raise ValueError("VPK index is too large")
    index = bytearray(original_index.read_bytes())
    if len(index) < header.size:
        raise ValueError("incomplete VPK index")
    signature, version, tree_size, data_size, archive_md5, other_md5, signed = header.unpack_from(index)
    if (signature, version, data_size, archive_md5, other_md5, signed) != (0x55AA1234, 2, 0, 0, 48, 0):
        raise ValueError("unsupported VPK index layout")
    tree_end = header.size + tree_size
    if tree_end + 48 != len(index) or hashlib.md5(memoryview(index)[:-16]).digest() != index[-16:]:
        raise ValueError("VPK index checksum did not match")

    cursor = header.size
    found = []

    def tree_string():
        nonlocal cursor
        end = index.index(0, cursor, tree_end)
        part = bytes(index[cursor:end])
        cursor = end + 1
        return part

    while extension := tree_string():
        while folder := tree_string():
            while name := tree_string():
                start = cursor
                if cursor + entry.size > tree_end:
                    raise ValueError("truncated VPK entry")
                crc, preload, archive, offset, length, terminator = entry.unpack_from(index, cursor)
                cursor += entry.size + preload
                if terminator != 0xFFFF or cursor > tree_end:
                    raise ValueError("invalid VPK directory entry")
                if (folder, name, extension) == (b"panorama/styles", b"hud", b"vcss_c"):
                    found.append((start, crc, preload, archive, offset, length))
    if cursor != tree_end or len(found) != 1:
        raise ValueError("spectator HUD resource missing or ambiguous")
    start, crc, preload, archive, offset, length = found[0]
    if preload or archive == 0x7FFF or not 0 < length <= 128 * 1024:
        raise ValueError("unsupported spectator HUD resource layout")
    original_chunk = hlvr / f"pak01_{archive:03d}.vpk"
    if original_chunk.stat().st_size > 256 * 1024 * 1024:
        raise ValueError("VPK archive is too large")
    chunk = bytearray(original_chunk.read_bytes())
    resource = chunk[offset:offset + length]
    if len(resource) != length or zlib.crc32(resource) != crc:
        raise ValueError("spectator HUD resource checksum did not match")
    patched = hide_spectator_ammo_style(resource)
    if neutral_weapons:
        patched = neutralize_spectator_weapon_markers(patched)
    if len(patched) != length:
        raise ValueError("spectator HUD fix changed the archive layout")
    chunk[offset:offset + length] = patched
    struct.pack_into("<I", index, start, zlib.crc32(patched))
    if any(index[tree_end:tree_end + 16]):
        index[tree_end:tree_end + 16] = hashlib.md5(memoryview(index)[header.size:tree_end]).digest()
    index[-16:] = hashlib.md5(memoryview(index)[:-16]).digest()

    mounts = []
    for original, content in ((original_index, index), (original_chunk, chunk)):
        replacement = scratch / original.name
        replacement.write_bytes(content)
        mounts.append((replacement, original))
    return mounts


def upright_german_radio_caption(content):
    """Use upright bold for the affected cyan radio caption; preserve VCCD offsets."""
    if len(content) < 24 or content[:8] != b"VCCD\x02\0\0\0":
        return content
    encode = lambda value: value.encode("utf-16le")
    anchor = encode("Code: Angreifen, isolieren, neutralisieren.")
    if content.count(anchor) != 1:
        return content
    position = content.index(anchor)
    opening = encode("<clr:166,242,255><I>")
    closing = encode("<I>")
    start = content.rfind(opening, max(24, position - 768), position)
    end = position + len(anchor)
    if start < 0 or position % 2 != start % 2 or content[end:end + len(closing)] != closing:
        return content
    if b"\0\0" in content[start:position:2] or content[end + len(closing):end + len(closing) + 2] != b"\0\0":
        return content
    bold = encode("<B>")
    return (content[:start + len(opening) - len(closing)] + bold
            + content[start + len(opening):end] + bold + content[end + len(closing):])


def prepare_german_radio_caption_overlay(hlvr, scratch):
    original = hlvr / "resource/subtitles/closecaption_german.dat"
    if not original.is_file() or original.stat().st_size > 16 * 1024 * 1024:
        return []
    content = original.read_bytes()
    candidate = upright_german_radio_caption(content)
    if candidate == content:
        return []
    replacement = scratch / original.name
    replacement.write_bytes(candidate)
    return [(replacement, original)]


def gamemode_safe_mount_command(mount_command):
    """Keep the GameMode client out of bwrap, but pass it to the game."""
    preload = os.environ.get("LD_PRELOAD", "")
    libraries = re.split(r"[:\s]+", preload)
    kept = [entry for entry in libraries if entry and not
            re.fullmatch(r"libgamemodeauto\.so(?:\.\d+)*", os.path.basename(entry))]
    if len(kept) == sum(bool(entry) for entry in libraries):
        return mount_command, []
    env = shutil.which("env")
    if not env:
        raise ValueError("env is unavailable for isolating the GameMode preload")
    return [env, "LD_PRELOAD=" + ":".join(kept), *mount_command], [env, "LD_PRELOAD=" + preload]


def spectator_ammo_command(game, command, scratch):
    """Mount generated HUD and caption resources for this NoVR process only."""
    bwrap = shutil.which("bwrap")
    true = shutil.which("true")
    if not bwrap or not true:
        return command
    try:
        lua = game / "hlvr/scripts/vscripts/novr.lua"
        desktop_indicator = lua.is_file() and ACTIVE_WEAPON_HUD_MARKER in lua.read_bytes()
        try:
            mounts = prepare_spectator_ammo_overlay(game / "hlvr", scratch, neutral_weapons=desktop_indicator)
        except ValueError:
            if not desktop_indicator:
                raise
            desktop_indicator = False
            mounts = prepare_spectator_ammo_overlay(game / "hlvr", scratch)
            print("[half-life-alyx-starter] NoVR active weapon indicator not supported by this HUD",
                  file=sys.stderr, flush=True)
        if "-ankergames-german" in command:
            mounts.extend(prepare_german_radio_caption_overlay(game / "hlvr", scratch))
        mount_command = [bwrap, "--die-with-parent", "--bind", "/", "/", "--dev-bind", "/dev", "/dev"]
        for replacement, original in mounts:
            mount_command.extend(("--ro-bind", str(replacement), str(original)))
        # Check mount support before starting the game; never retry a game launch.
        mount_command, child_env = gamemode_safe_mount_command(mount_command)
        subprocess.run([*mount_command, "--", true], check=True, timeout=4, capture_output=True)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        detail = getattr(error, "stderr", None)
        reason = detail.decode(errors="replace").strip().splitlines()[-1] if detail and detail.strip() else str(error)
        print(f"[half-life-alyx-starter] NoVR spectator ammo overlay skipped: {reason}",
              file=sys.stderr, flush=True)
        return command
    print("[half-life-alyx-starter] NoVR spectator ammo overlay enabled",
          file=sys.stderr, flush=True)
    if desktop_indicator:
        command = [*command, "-ankergames-desktop-active-hud"]
    return [*mount_command, "--", *child_env, *command]


def launch_with_novr_fixes(game, command):
    command = [*command, "-ankergames-log-locker"]
    if "-condebug" not in command:
        command.append("-condebug")
    modules = game / "hlvr/bin/win64"
    fixes = (
        ("weapon origins", modules / "server.dll", WEAPON_SERVER_HASH, WEAPON_ORIGIN_PATCHES),
        ("empty weapon switching", modules / "server.dll", WEAPON_SERVER_HASH,
         (EMPTY_WEAPON_SWITCH_PATCH,)),
        ("empty weapon selection", modules / "client.dll", HUD_CLIENT_HASH,
         (EMPTY_WEAPON_SELECTION_PATCH,)),
        ("gameplay HUD", modules / "client.dll", HUD_CLIENT_HASH, HUD_PATCHES),
    )
    pending = {}
    identities = {}
    for label, module, expected, patches in fixes:
        if module not in identities:
            identities[module] = None
            try:
                with module.open("rb") as file:
                    file_stat = os.fstat(file.fileno())
                    if hashlib.sha256(file.read()).hexdigest() == expected:
                        identities[module] = (os.major(file_stat.st_dev), os.minor(file_stat.st_dev), file_stat.st_ino)
            except OSError:
                continue
        if (identity := identities[module]) is not None:
            pending[label] = (module, identity, patches)
    if not pending:
        os.execvpe(command[0], command, os.environ)

    if "weapon origins" in pending:
        command = [*command, "-ankergames-desktop-cheat-loadout"]
    with ExitStack() as lifetime:
        if "gameplay HUD" in pending:
            command = [*command, "-ankergames-polymer-hud"]
            scratch = lifetime.enter_context(tempfile.TemporaryDirectory(prefix="alyx-spectator-ammo-"))
            command = spectator_ammo_command(game, command, Path(scratch))
        return run_novr_patched_process(command, pending)


def run_novr_patched_process(command, pending):
    child = subprocess.Popen(command)

    def forward(signum, _frame):
        if child.poll() is None:
            child.send_signal(signum)

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, forward)

    # UMU can spend over a minute refreshing the Wine prefix before Alyx starts.
    deadline = time.monotonic() + 180
    while pending and child.poll() is None and time.monotonic() < deadline:
        for proc in launcher_processes(child.pid):
            for label, (module, identity, patches) in list(pending.items()):
                try:
                    applied = fix_novr_process(proc, module, identity, patches)
                except OSError:
                    continue
                if applied:
                    print(f"[half-life-alyx-starter] NoVR {label} fix applied", file=sys.stderr, flush=True)
                    del pending[label]
            if not pending:
                break
        if pending:
            time.sleep(0.1)
    if child.poll() is None:
        for label in pending:
            print(f"[half-life-alyx-starter] could not apply the NoVR {label} fix", file=sys.stderr, flush=True)
    status = child.wait()
    return status if status >= 0 else 128 - status


def release_version(tag):
    match = FIX_TAG.fullmatch(tag)
    return int(match[1]) if match else 0


def download_fix_file(url, seconds, limit):
    return subprocess.check_output(
        ["curl", "-q", "-fsSL", "--proto", "=https", "--proto-redir", "=https",
         "--connect-timeout", "2", "--max-time", str(seconds), "--max-filesize", str(limit),
         url], stderr=subprocess.DEVNULL)


def fix_asset_url(tag):
    return f"https://github.com/{FIX_REPO}/releases/download/{tag}/{FIX_ARCHIVE}"


def select_fix_release(releases, installed):
    candidates = []
    for release in releases:
        tag = release["tag_name"]
        version = release_version(tag)
        if version <= installed or release["draft"] or release["prerelease"]:
            continue
        for asset in release["assets"]:
            digest = asset.get("digest") or ""
            if (asset["name"] == FIX_ARCHIVE and asset["browser_download_url"] == fix_asset_url(tag)
                    and re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
                    and 0 < asset["size"] <= FIX_MAX_BYTES):
                candidates.append((version, tag, digest[7:], asset["size"]))
    return max(candidates, default=None)


def check_fix_update(cache, installed):
    cache.mkdir(parents=True, exist_ok=True)
    with (cache / "half-life-alyx-release-check").open("a+") as check:
        try:
            fcntl.flock(check, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        stat_result = os.fstat(check.fileno())
        now = time.time()
        if stat_result.st_size and 0 <= now - stat_result.st_mtime < FIX_CHECK_INTERVAL:
            return
        check.seek(0)
        check.truncate()
        check.write("checked\n")
        check.flush()
        releases = json.loads(download_fix_file(
            f"https://api.github.com/repos/{FIX_REPO}/releases?per_page=50", 3, FIX_MAX_BYTES))
        update = select_fix_release(releases, installed)
        if update:
            print(*update[1:])


def active_fix_starter(root, installed):
    releases = root / "alyx-releases"
    candidates = [p for p in releases.glob("alyx-linux-v*")
                  if release_version(p.name) > installed and (p / STARTER).is_file()
                  and all((p / name).is_file() for name in FIX_FILES)]
    if candidates:
        print(max(candidates, key=lambda p: release_version(p.name)) / STARTER)


def install_fix_update(root, tag, digest, size):
    version = release_version(tag)
    if not version or not re.fullmatch(r"[0-9a-f]{64}", digest) or not 0 < size <= FIX_MAX_BYTES:
        raise ValueError("invalid fix release metadata")
    package = download_fix_file(fix_asset_url(tag), 20, FIX_MAX_BYTES)
    if len(package) != size or hashlib.sha256(package).hexdigest() != digest:
        raise ValueError("the fix archive does not match the GitHub release")

    releases = root / "alyx-releases"
    releases.mkdir(parents=True, exist_ok=True)
    destination = releases / tag
    with tempfile.TemporaryDirectory(prefix=".alyx-update-", dir=releases) as work:
        staged = Path(work) / tag
        staged.mkdir()
        with zipfile.ZipFile(io.BytesIO(package)) as archive:
            members = [item for item in archive.infolist() if not item.is_dir()]
            expected = {f"scripts/{name}" for name in FIX_FILES}
            if len(members) != len(expected) or {item.filename for item in members} != expected:
                raise ValueError("the fix archive has an unexpected file list")
            if sum(item.file_size for item in members) > FIX_MAX_BYTES:
                raise ValueError("the expanded fix archive is too large")
            for item in members:
                target = staged / Path(item.filename).name
                target.write_bytes(archive.read(item))
                target.chmod(0o755)
        starter = (staged / STARTER).read_bytes()
        if re.search(rb"^FIX_RELEASE=" + str(version).encode() + rb"$", starter, re.M) is None:
            raise ValueError("the starter version does not match the GitHub tag")
        for name in FIX_FILES:
            if name.endswith(".sh"):
                subprocess.run(["sh", "-n", str(staged / name)], check=True)
        helper = staged / FIX_HELPER
        compile(helper.read_bytes(), str(helper), "exec")
        try:
            staged.rename(destination)
        except OSError as error:
            if error.errno not in (errno.EEXIST, errno.ENOTEMPTY) or any(
                (staged / name).read_bytes() != (destination / name).read_bytes()
                for name in FIX_FILES
            ):
                raise
    print(destination / STARTER)


if __name__ == "__main__":
    try:
        operation = sys.argv[1]
        if operation in ("--launch-pistol-origin", "--launch-novr"):
            sys.exit(launch_with_novr_fixes(Path(sys.argv[2]).resolve(), sys.argv[3:]))
        if operation == "--check-fix-update":
            check_fix_update(Path(sys.argv[2]), int(sys.argv[3]))
        elif operation == "--active-fix-starter":
            active_fix_starter(Path(sys.argv[2]), int(sys.argv[3]))
        elif operation == "--install-fix-update":
            install_fix_update(Path(sys.argv[2]), sys.argv[3], sys.argv[4], int(sys.argv[5]))
        else:
            game = Path(operation)
            fix_scripts(game)
            pack = game / "novr/pak01_dir.vpk"
            if pack.is_file():
                fix_weapon_icon_pack(pack)
    except (OSError, ValueError, KeyError, TypeError, SyntaxError, PatchRollbackError,
            subprocess.CalledProcessError, zipfile.BadZipFile) as error:
        sys.exit(f"[half-life-alyx-novr-subtitles] {error}")
