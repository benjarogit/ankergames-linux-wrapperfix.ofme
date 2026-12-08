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
    new = b'holdtime 0.11 x 0.030 y 0.72'
    if new in content:
        return content
    if content.count(previous) == 1:
        return content.replace(previous, new)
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
            local key = string.upper(DROP_ITEM)
            local interact = string.upper(INTERACT)
            local message = "Pockets full. Aim at clear ground and drop an item [" .. key .. "].\nPick up the battery [" .. interact .. "]."
            if GlobalSys:CommandLineCheck("-ankergames-german") then
                message = "Taschen voll. Gegenstand auf freien Boden ablegen [" .. key .. "].\nBatterie aufnehmen [" .. interact .. "]."
            end
            showNoVRHint(player, message, 4, 0.57)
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
    for previous in (b'        if releaseTunnelWinchBar(player) then return end', call):
        content = content.replace(previous + newline, b'')
    block = WINCH_BAR_SCRIPT.replace(b'\n', newline)
    if marker in content or old_marker in content:
        start = content.index(marker if marker in content else old_marker)
        updated = content[:start] + block.lstrip(b'\r\n') + newline + content[content.index(command, start):]
        content = updated
    else:
        start = content.index(command)
        content = (content[:start].rstrip(b'\r\n') + newline + newline +
                   block.lstrip(b'\r\n') + newline + content[start:])
    return content.replace(collect, call + newline + collect, 1)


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
            BA = german and "Batterie" or "Battery"
        }
        if pocketSlot1Msg == "HP" and pocketSlot2Msg == "HP" then
            message = german and "2 Heilspritzen" or "2 health pens"
        else
            local slots = {}
            for _, item in ipairs({pocketSlot1Msg, pocketSlot2Msg}) do
                if item ~= " " then table.insert(slots, names[item] or item) end
            end
            message = table.concat(slots, " \194\183 ")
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
    local function watchDesktopWeapon(player)
        if not GlobalSys:CommandLineCheck("-ankergames-desktop-active-hud") then return end
        local german = GlobalSys:CommandLineCheck("-ankergames-german")
        local labels = {
            {"/v_pistol", german and "Pistole" or "Pistol"},
            {"/v_shotgun", german and "Schrotflinte" or "Shotgun"},
            {"/v_smg1", german and "Schnellfeuer" or "Rapidfire"},
        }
        local panel, current
        player:SetThink(function()
            local vm = Entities:FindByClassname(nil, "viewmodel")
            local model = vm and vm:GetModelName() or ""
            local selected
            if player:GetHealth() > 0 and Convars:GetInt("hlvr_spectator_hud_size") > 0 then
                for _, entry in ipairs(labels) do
                    if string.find(model, entry[1], 1, true) then selected = entry[2]; break end
                end
            end
            if not selected then return 0.25 end
            if not panel or not IsValidEntity(panel) then
                panel = SpawnEntityFromTableSynchronous("game_text", {
                    targetname = "ankergames_desktop_weapon_text", spawnflags = "1", channel = 3,
                    x = 0.88, y = 0.831, effect = 0, color = "246 196 31",
                    fadein = 0, fadeout = 0, holdtime = 0.60
                })
                current = nil
            end
            if panel then
                if current ~= selected then
                    DoEntFireByInstanceHandle(panel, "SetText", selected, 0, player, player)
                    current = selected
                end
                DoEntFireByInstanceHandle(panel, "Display", "", 0.02, player, player)
            end
            return 0.25
        end, "WatchDesktopWeapon", 0.25)
    end
'''


def fix_desktop_weapon_hud(content):
    if ACTIVE_WEAPON_HUD_MARKER in content:
        return content
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    anchor = b'    ' + TRAIN_BAR_HINT_MARKER
    setup = b'            WristPockets_CheckPocketItemsOnLoading(Entities:GetLocalPlayer(), loading_save_file)'
    if content.count(anchor) != 1 or content.count(setup) != 1:
        raise ValueError("the mod does not have the expected active weapon HUD setup")
    script = ACTIVE_WEAPON_HUD_SCRIPT.replace(b'\n', newline)
    content = content.replace(anchor, script + newline + anchor, 1)
    start = b'            watchDesktopWeapon(Entities:GetLocalPlayer())'
    return content.replace(setup, setup + newline + start, 1)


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
        patched = fix_multitool_attack_release(patched)
        patched = fix_impulse_101_loadout(patched)
        patched = fix_desktop_weapon_hud(patched)
    except ValueError as error:
        raise ValueError(f"{script}: {error}") from error
    pockets = script.with_name("wristpockets.lua")
    pocket_content = pockets.read_bytes()
    pocket_patch = fix_pocket_position(fix_pocket_display(pocket_content))
    gloves = script.with_name("gravity_gloves.lua")
    glove_content = gloves.read_bytes()
    glove_patch = fix_winch_glove_pull(fix_mask_pull(glove_content))
    drop = script.with_name("drop_object.lua")
    drop_content = drop.read_bytes()
    drop_patch = fix_drop_viewmodel(drop_content)
    use = script.with_name("useextra.lua")
    if use.is_file():
        use_content = use.read_bytes()
        write_script_if_changed(use, use_content, fix_duplicate_resin_pickup_notice(use_content))
    write_script_if_changed(drop, drop_content, drop_patch)
    write_script_if_changed(gloves, glove_content, glove_patch)
    write_script_if_changed(pockets, pocket_content, pocket_patch)
    write_script_if_changed(script, content, patched)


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


def fix_weapon_icon_entry(folder, name, extension, content):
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
        # Size the dedicated game_text font to match the lower HUD labels.
        content = re.sub(
            rb'(^[ \t]*CenterPrintText[ \t]*\r?\n[ \t]*\{[^}]*?)'
            rb'("tall"[ \t]+)"20"([^}]*?"weight"[ \t]+)"900"',
            rb'\1\2"13"\3"700"',
            content,
            count=1,
            flags=re.M,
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
    """Adjust the NoVR weapon icons and message font in its embedded HUD files."""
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
    """Mount only the two generated archives for this NoVR process."""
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
