import hashlib
import importlib.util
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest import mock
import zlib


STARTER = Path(__file__).resolve().parents[1] / "scripts/half-life-alyx-starter.sh"


class AlyxStarterTest(unittest.TestCase):
    def test_wayland_fullscreen_uses_desktop_size(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            game = root / "game"
            exe = game / "bin/win64/hlvr.exe"
            exe.parent.mkdir(parents=True)
            exe.touch()
            (game / "novr").mkdir()
            (game / "novr/pak01_dir.vpk").touch()
            video = game / "hlvr/cfg/video.txt"
            video.parent.mkdir(parents=True)
            xrandr = root / "xrandr"
            xrandr.write_text('#!/bin/sh\nprintf "%s\\n" "$MONITORS"\n')
            xrandr.chmod(0o755)
            outputs = "Monitors: 1\n 0: +*DP-3 1920/598x1080/336+0+0 DP-3"
            native = "[-windowed] [-noborder] [-w] [1920] [-h] [1080]"
            for session, fullscreen, monitors, args, expected in (
                ("wayland", 1, outputs, [], native),
                ("wayland", 1, outputs, ["-w", "1280", "-h", "720"], None),
                ("wayland", 1, outputs, ["-fullscreen"], None),
                ("wayland", 0, outputs, [], None),
                ("x11", 1, outputs, [], None),
                ("wayland", 1, "", [], "[-coop_fullscreen]"),
                ("wayland", 1, outputs.replace("Monitors: 1", "Monitors: 2"), [],
                 "[-coop_fullscreen]"),
            ):
                with self.subTest(session=session, fullscreen=fullscreen,
                                  monitors=monitors, args=args):
                    video.write_text(f'"setting.fullscreen" "{fullscreen}"\n')
                    env = {
                        "PATH": f"{root}:{os.defpath}", "HOME": str(root),
                        "MONITORS": monitors, "XDG_SESSION_TYPE": session,
                        "HLA_STARTER_MODE": "novr", "HLA_STARTER_LANGUAGE": "german",
                        "HLA_STARTER_DRY_RUN": "1",
                    }
                    result = subprocess.run(
                        ["sh", STARTER, "/usr/bin/umu-run", exe, *args], env=env,
                        check=True, capture_output=True, text=True, timeout=10,
                    )
                    self.assertEqual(native in result.stdout, expected == native)
                    self.assertEqual("[-coop_fullscreen]" in result.stdout,
                                     expected == "[-coop_fullscreen]")
                    if args:
                        self.assertIn(" ".join(f"[{arg}]" for arg in args), result.stdout)

    def test_dialogs_with_anker_appimage_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            host = root / "host bin"
            host.mkdir()
            app = root / ".mount_AnkerTest"
            stale = root / ".mount_AnkerOld"
            for mount in (app, stale):
                (mount / "bin").mkdir(parents=True)
                shadow = mount / "bin/kdialog"
                shadow.write_text("#!/bin/sh\nexit 99\n")
                shadow.chmod(0o755)
            kdialog = host / "kdialog"
            kdialog.write_text(
                '#!/bin/sh\n'
                'set -eu\n'
                'case "$PATH:${LD_LIBRARY_PATH:-}:${PYTHONPATH:-}:${QT_PLUGIN_PATH:-}:" in\n'
                '  */.mount_Anker*) exit 92 ;;\n'
                'esac\n'
                'test "$LD_LIBRARY_PATH" = "$TEST_CUSTOM_PATH"\n'
                'test "$PYTHONPATH" = "$TEST_CUSTOM_PATH"\n'
                'test "$DISPLAY" = :42\n'
                'test "$WINEPREFIX" = "$TEST_PREFIX"\n'
                'case "$*" in\n'
                '  *"Language of the game"*) echo german ;;\n'
                '  *"How do you want to start?"*"language: Deutsch"*) echo novr ;;\n'
                '  *) exit 93 ;;\n'
                'esac\n'
            )
            kdialog.chmod(0o755)
            game = root / "Alyx game"
            exe = game / "bin/win64/hlvr.exe"
            exe.parent.mkdir(parents=True)
            exe.touch()
            pack = game / "novr/pak01_dir.vpk"
            pack.parent.mkdir()
            pack.touch()
            original = {
                "APPDIR": str(app),
                "PATH": f"{app / 'bin'}:{stale / 'bin'}:{host}:{os.defpath}",
                "LD_LIBRARY_PATH": f"{stale / 'lib'}:{host}",
                "PYTHONPATH": f"{app / 'python'}:{host}",
                "QT_PLUGIN_PATH": str(app / "plugins"),
                "DISPLAY": ":42",
                "WINEPREFIX": str(root / "prefix"),
                "TEST_PREFIX": str(root / "prefix"),
                "TEST_CUSTOM_PATH": str(host),
                "HOME": str(root),
                "HLA_STARTER_DRY_RUN": "1",
                "HLA_STARTER_NO_GAMEMODE": "1",
            }
            result = subprocess.run(
                ["sh", STARTER, "/usr/bin/umu-run", exe, "-fullscreen"],
                env=original, capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn("mode=novr", result.stderr)
            self.assertIn("lang=german", result.stderr)
            self.assertIn("[-fullscreen]", result.stdout)
            self.assertIn("[-ankergames-german]", result.stdout)
            self.assertIn("[-console] [+con_enable] [1]", result.stdout)

            other = subprocess.run(
                ["sh", STARTER, "/bin/sh", "-c", 'printf "%s" "$LD_LIBRARY_PATH"'],
                env=original, capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(other.returncode, 0, other.stderr)
            self.assertEqual(other.stdout, original["LD_LIBRARY_PATH"])


    def test_save_classification_prefers_novr_stamp_and_quicksave(self):
        avatar = b"\0prop_hmd_avatar\0hl_prop_vr_hand\0point_hmd_anchor\0"
        novr = avatar + b"novr_precachemodels\0"
        for quick, auto, expected in (
            (novr, avatar, "novr:quick.sav"),
            (avatar, novr, "vr:quick.sav"),
            (None, novr, "novr:autosave.sav"),
            (b"unrecognized\0", None, "unknown:quick.sav"),
            (None, None, "none"),
        ):
            with self.subTest(expected=expected), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                game = root / "game"
                exe = game / "bin/win64/hlvr.exe"
                exe.parent.mkdir(parents=True)
                exe.touch()
                save_dir = game / "hlvr/save"
                save_dir.mkdir(parents=True)
                for name, payload in (("quick.sav", quick), ("autosave.sav", auto)):
                    if payload is not None:
                        (save_dir / name).write_bytes(payload)
                env = {
                    "PATH": os.defpath, "HOME": str(root),
                    "HLA_STARTER_MODE": "novr", "HLA_STARTER_DRY_RUN": "1",
                }
                result = subprocess.run(
                    ["sh", STARTER, "/usr/bin/umu-run", exe], env=env,
                    check=True, capture_output=True, text=True, timeout=10,
                )
                self.assertIn(f" save={expected}\n", result.stderr)
                start_log = root / ".cache/ankergames-linux/starter.log"
                self.assertIn(f" save={expected} ", start_log.read_text())

    def test_vr_does_not_inherit_the_novr_launch_arguments(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            exe = root / "game/bin/win64/hlvr.exe"
            exe.parent.mkdir(parents=True)
            exe.touch()
            env = {"PATH": os.defpath, "HOME": str(root), "HLA_STARTER_DRY_RUN": "1"}
            command = [
                "sh", STARTER, "/usr/bin/umu-run", exe, "-condebug",
                "-novr", "-vsync", "+vr_enable_fake_vr", "0",
            ]
            vr = subprocess.run(
                command, env={**env, "HLA_STARTER_MODE": "vr"},
                check=True, capture_output=True, text=True, timeout=10,
            )
            self.assertEqual(vr.stdout, f"command: [/usr/bin/umu-run] [{exe}] [-condebug]\n")

            novr = subprocess.run(
                command, env={**env, "HLA_STARTER_MODE": "novr"},
                check=True, capture_output=True, text=True, timeout=10,
            )
            self.assertIn("[--launch-novr]", novr.stdout)
            self.assertEqual(novr.stdout.count("[-novr]"), 1)
            self.assertEqual(novr.stdout.count("[+vr_enable_fake_vr]"), 1)
            self.assertIn("[+vr_enable_fake_vr] [1]", novr.stdout)


class SpectatorAmmoOverlayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = STARTER.with_name("half-life-alyx-novr-subtitles.py")
        spec = importlib.util.spec_from_file_location("alyx_novr_helper", source)
        cls.helper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.helper)

    def test_mine_room_gate_is_scoped_and_repeatable(self):
        patch = self.helper.fix_processing_plant_gate
        entry = b'    Convars:RegisterCommand("useextra", function()'
        anchor = b'        player:Attribute_SetIntValue("used_gravity_gloves", 0)'
        for nl in (b'\n', b'\r\n'):
            original = nl.join((entry, b'        local player = Entities:GetLocalPlayer()', anchor))
            patched = patch(original)
            self.assertEqual(patched.count(b'NoVRMineRoomGate'), 1)
            self.assertEqual(patched, patch(patched))
            self.assertNotIn(b'\n', patched.replace(nl, b''))
            self.assertEqual(patch(anchor), anchor)
            unrelated = nl.join((entry, b'    Convars:RegisterCommand("other", function()', anchor))
            self.assertEqual(patch(unrelated), unrelated)

    def test_distillery_and_gate_coexist(self):
        h = self.helper
        original = (b'    Convars:RegisterCommand("useextra", function()\n'
                    b'        local player = Entities:GetLocalPlayer()\n'
                    b'        player:Attribute_SetIntValue("used_gravity_gloves", 0)')
        upgraded = h.fix_distillery_latch(h.fix_processing_plant_gate(original))
        self.assertEqual(upgraded.count(b"5628_2901_door_frame_mesh_handle"), 1)
        self.assertEqual(upgraded.count(b"NoVRMineRoomGate"), 1)
        self.assertEqual(h.fix_processing_plant_gate(h.fix_distillery_latch(upgraded)), upgraded)
        self.assertEqual(h.fix_shack_wiring(b"custom multitool"), b"custom multitool")

    def test_jeff_return_gate_requires_both_hooks_and_is_idempotent(self):
        patch = self.helper.fix_distillery_elevator_return_gate
        fixture = b'''                    elseif GetMapName() == "a3_distillery" then
                        ent = Entities:FindByName(nil, "exit_counter")
    function EnableJeffElevatorDoorToner()
        local ent = Entities:FindByName(nil, "freezer_toner_outlet_1")
        ent:Attribute_SetIntValue("used", 0)
    end'''
        for newline in (b'\n', b'\r\n'):
            original = fixture.replace(b'\n', newline)
            changed = patch(original)
            self.assertEqual(changed.count(b'NoVRKeepJeffReturnGateOpen()'), 3)
            self.assertEqual(changed.count(b'FindByName(nil, "@verticaldoor")'), 1)
            self.assertIn(b'if loading_save_file then', changed)
            self.assertIn(b'circuit_a3_distillery_freezer_toner_junction_1_completed', changed)
            self.assertEqual(patch(changed), changed)
            self.assertNotIn(b'\n', changed.replace(newline, b''))
            unsupported = original.replace(b'exit_counter', b'other_counter')
            self.assertEqual(patch(unsupported), unsupported)

    def test_jeff_cabin_patch_preserves_native_use_and_is_idempotent(self):
        patch = self.helper.fix_distillery_elevator_cabin
        original = (b'    if name == "11479_2386_button_pusher_prop" then\n'
                    b'        SendToConsole("ent_fire_output 11479_2386_button_center_pusher onin")\n'
                    b'    end')
        changed = patch(original)
        self.assertIn(b'FindByName(nil, "elevator_bz_ss_1")', changed)
        self.assertIn(b'"BeginSequence"', changed)
        self.assertIn(b'"NoVRResumeJeffCabin", 3', changed)
        self.assertIn(b'freezer_toner_junction_7_completed', changed)
        self.assertIn(b'SendToConsole("ent_fire_output 11479_2386_button_center_pusher onin")', changed)
        self.assertEqual(patch(changed), changed)
        other = original.replace(b'2386', b'2385')
        self.assertEqual(patch(other), other)

    def test_suppressor_manifest_is_narrow_and_repeatable(self):
        names = "alyxgun ar2 frag shotgun smg1 pistol bugbait crowbar physcannon".split()
        lines = ['weapon_manifest', '{']
        for name in names:
            prefix = '\t"file"\t\t' if name == 'crowbar' else '    "file"      '
            lines.append(prefix + '"scripts/weapon_' + name + '.txt"')
        original = '\r\n'.join(lines + ['}', '']).encode()
        key = (b"scripts", b"weapon_manifest", b"txt")
        self.assertIn(key, self.helper.HUD_PACK_FILES)
        patch = self.helper.fix_weapon_icon_entry
        result = patch(*key, original)
        self.assertEqual(len(result), len(original))
        self.assertEqual(result.count(b'"file"'), 10)
        for name in names + ["heavymg"]:
            self.assertEqual(result.count(f'"scripts/weapon_{name}.txt"'.encode()), 1)
        self.assertEqual(patch(*key, result), result)
        custom = original.replace(b"smg1", b"test")
        self.assertEqual(patch(*key, custom), custom)

    def test_compact_novr_text_upgrades_known_sizes_only(self):
        def patch(data):
            return self.helper.fix_weapon_icon_entry(b"resource", b"clientscheme", b"res", data)

        def sample(size, weight):
            return (b'CenterPrintText\r\n{ "1" { "tall" "%d" "weight" "%d" } }\n'
                    b'CloseCaption\n{ "tall" "20" "weight" "900" }' % (size, weight))

        for pair in [(20, 900), (13, 700), (12, 600), (10, 500)]:
            data = sample(*pair)
            self.assertEqual(patch(data), sample(10, 500))
            self.assertEqual(len(patch(data)), len(data))
        self.assertEqual(patch(sample(12, 900)), sample(12, 900))

    def test_desktop_shortcuts_update_already_patched_hud(self):
        helper = self.helper
        for nl in (b"\n", b"\r\n"):
            previous = helper.ACTIVE_WEAPON_HUD_SCRIPT.replace(
                b"AnkerGames desktop HUD with mode feedback",
                b"AnkerGames compact desktop HUD v19",
            ).replace(b"    -- AnkerGames configurable cheat shortcuts\n", b"").strip(b"\r\n").replace(b"\n", nl)
            source = b"    " + previous + nl + b"    " + helper.TRAIN_BAR_HINT_MARKER + nl
            result = helper.fix_desktop_weapon_hud(source)
            self.assertIn(b'shortcut(configuredShortcut(ANKER_IMPULSE_101, "I"), "F8", "sv_cheats 1;impulse 101"', result)
            self.assertIn(b'shortcut(configuredShortcut(ANKER_GOD_MODE, "O"), "F7", "ankergames_toggle_god"', result)
            self.assertIn(b"if not used[key] then", result)
            self.assertEqual(helper.fix_desktop_weapon_hud(result), result)

    def test_targeted_german_radio_caption_overlay_keeps_layout(self):
        encode = lambda s: s.encode("utf-16le")
        first = '<clr:166,242,255><I>Radio.<cr>Code: Angreifen, isolieren, neutralisieren.<I>'
        other = '<clr:166,242,255><I>Andere Zeile<I>'
        head = b"VCCD\x02\0\0\0" + bytes(16)
        source = head + encode(first + "\0" + other + "\0")
        expected = head + encode(first.replace("<I>", "<B>") + "\0" + other + "\0")
        self.assertEqual(self.helper.upright_german_radio_caption(source), expected)
        self.assertEqual(self.helper.upright_german_radio_caption(expected), expected)
        self.assertEqual(self.helper.upright_german_radio_caption(source[:8]), source[:8])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            path = root / "hlvr/resource/subtitles/closecaption_german.dat"
            path.parent.mkdir(parents=True)
            path.write_bytes(source)
            scratch = root / "scratch"
            scratch.mkdir()
            mounts = self.helper.prepare_german_radio_caption_overlay(root / "hlvr", scratch)
            self.assertEqual(mounts, [(scratch / path.name, path)])
            self.assertEqual(mounts[0][0].read_bytes(), expected)
            self.assertEqual(path.read_bytes(), source)

    def test_desktop_loadout_hook_is_flagged_and_idempotent(self):
        anchor = (b'            WristPockets_CheckPocketItemsOnLoading('
                  b'Entities:GetLocalPlayer(), loading_save_file)')
        for newline in (b"\n", b"\r\n"):
            source = b'if GlobalSys:CommandLineCheck("-novr") then' + newline + anchor + newline
            patch = self.helper.fix_impulse_101_loadout(source)
            self.assertTrue(patch.startswith(source))
            self.assertIn(b'CommandLineCheck("-ankergames-desktop-cheat-loadout")', patch)
            self.assertIn(b'{"hlvr_weapon_rapidfire", "weapon_ar2"}', patch)
            self.assertIn(b'ent:GetOwner() == desktopPlayer', patch)
            self.assertEqual(self.helper.fix_impulse_101_loadout(patch), patch)
            if newline == b"\r\n":
                self.assertNotIn(b"\n", patch.replace(newline, b""))
        with self.assertRaises(ValueError):
            self.helper.fix_impulse_101_loadout(b"unexpected NoVR layout")
        with self.assertRaises(ValueError):
            self.helper.fix_impulse_101_loadout(anchor + b"\n" + anchor)

    def test_water_tower_transition_keeps_existing_listener(self):
        fix = self.helper.fix_water_tower_transition
        for nl in (b"\n", b"\r\n"):
            hook = b"    changelevel_ev = ListenToGameEvent('change_level_activated', function(info)"
            body = b'        SendToConsole("r_drawvgui 0")'
            src = nl.join((hook, body, b"    end, nil)", b""))
            patched = fix(src)
            self.assertEqual(fix(patched), patched)
            self.assertTrue(patched.startswith(hook + nl))
            self.assertTrue(patched.endswith(nl + body + nl + b"    end, nil)" + nl))
            self.assertIn(b'GetMapName() == "a4_c17_water_tower"', patched)
            self.assertIn(b'part:GetClassname() == class', patched)
            self.assertLess(patched.index(b'"lift_button_box_cable"'),
                            patched.index(b'"lift_button_box_cable_target"'))
            self.assertNotIn(b"\n", patched.replace(nl, b""))
            self.assertEqual(fix(src + src), src + src)
            self.assertEqual(fix(body), body)

    def test_hotel_and_quest_pickup_upgrades_keep_one_interaction_hook(self):
        for newline in (b"\n", b"\r\n"):
            with self.subTest(newline=newline):
                fallback = b"        if collectLooseBattery(player, findBatteryInReach(player)) then return end"
                pickup = b"        if AnkerGamesTryQuestPocketPickup(player, scoutTrace(player, 72).enthit) then return end"
                source = newline.join((
                    b'    Convars:RegisterCommand("ankergames_collect_or_use", function()',
                    b"        local player = Entities:GetLocalPlayer()",
                    b"        if not player or player:GetHealth() <= 0 then return end",
                    fallback,
                    b"    end)",
                ))
                hotel = self.helper.fix_hotel_elevator_picture
                quest_items = self.helper.fix_quest_pocket_grip
                fresh = quest_items(hotel(source))
                older = fresh.replace(pickup, pickup + newline + pickup)
                self.assertEqual(quest_items(hotel(older)), fresh)
                self.assertEqual(fresh.count(pickup), 1)
                self.assertEqual(fresh.count(b"function AnkerGamesTryQuestPocketPickup("), 1)
                self.assertEqual(quest_items(hotel(fresh)), fresh)

    def test_bubblewrap_does_not_inherit_the_gamemode_preload(self):
        mount = ["/usr/bin/bwrap", "--bind", "/", "/"]
        plain = "libmangohud.so /overrides/libother.so"
        mixed = "libgamemodeauto.so.0:" + plain + ":/host/libgamemodeauto.so.1.2"
        with mock.patch.dict(os.environ, {"LD_PRELOAD": mixed}), \
                mock.patch.object(self.helper.shutil, "which", return_value="/usr/bin/env"):
            clean, restore = self.helper.gamemode_safe_mount_command(mount)
        self.assertEqual(clean, ["/usr/bin/env",
                                "LD_PRELOAD=libmangohud.so:/overrides/libother.so", *mount])
        self.assertEqual(restore, ["/usr/bin/env", "LD_PRELOAD=" + mixed])
        with mock.patch.dict(os.environ, {"LD_PRELOAD": plain}):
            self.assertEqual(self.helper.gamemode_safe_mount_command(mount), (mount, []))

    def test_spectator_selection_style_is_neutralized_without_layout_changes(self):
        names = (b"Pistol", b"Shotgun", b"Rapid_Fire")
        css = b"\n".join(
            b".Icon_Gun_" + name + b".active { background-position: 100% 0%; opacity: 1; }"
            for name in names
        ) + b"\n.Icon_Hand.active { background-position: 100% 0%; opacity: 1; }"
        result = self.helper.neutralize_spectator_weapon_markers(css)
        self.assertEqual(len(result), len(css))
        self.assertEqual(result.count(b"opacity:.4;"), 3)
        self.assertIn(b".Icon_Hand.active { background-position: 100% 0%; opacity: 1; }", result)
        with self.assertRaises(ValueError):
            self.helper.neutralize_spectator_weapon_markers(css.replace(b"Rapid_Fire", b"other"))

    def test_drainage_patches_install_at_expected_hooks(self):
        start = (b"                    if GetMapName() == \"a2_drainage\" then\n"
                 b"                        if not loading_save_file then\n"
                 b"                            Entities:FindByName(nil, \"wheel2_physics\"):SetOrigin(Vector(208, -2581, 420))")
        source = b"\n".join((
            b"    " + self.helper.TRAIN_BAR_HINT_MARKER,
            b'    Convars:RegisterCommand("ankergames_collect_or_use", function()',
            b'        if interactWithTunnelWinch(player) then return end',
            start,
        ))
        def patched(content):
            content = self.helper.fix_drainage_wheel_hints(content)
            content = self.helper.fix_drainage_gate_bar(content)
            return self.helper.fix_drainage_wheel_carry(content)
        actual = patched(source)
        self.assertEqual(patched(actual), actual)
        self.assertIn(b'watchDrainageWheels(Entities:GetLocalPlayer())', actual)
        self.assertIn(b'if interactWithDrainageGate(player) then return end', actual)

    def test_patch_hides_only_spectator_ammo_without_layout_changes(self):
        css = (b"\n.Container_Ammo { width: 230px; background-color: #00000099; }\n"
               b".Container_Guns { background-color: #00000099; }\n")
        resource = struct.pack("<I", len(css) + 4) + css
        updated = self.helper.hide_spectator_ammo_style(resource)
        self.assertEqual(len(updated), len(resource))
        self.assertIn(b"\n.Container_Ammo { width: 230px; opacity: 0;", updated)
        self.assertIn(b".Container_Guns { background-color: #00000099; }", updated)
        with self.assertRaises(ValueError):
            self.helper.hide_spectator_ammo_style(resource[:-1])

    def test_overlay_builds_copies_and_rejects_bad_resource_crc(self):
        css = b"\n.Container_Ammo { background-color: #00000099; }"
        resource = struct.pack("<I", len(css) + 4) + css
        prefix, suffix = b"unrelated before", b"unrelated after"
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            hlvr, cache = root / "hlvr", root / "private"
            hlvr.mkdir()
            cache.mkdir()
            index, chunk = hlvr / "pak01_dir.vpk", hlvr / "pak01_017.vpk"
            prefix_tree = b"vcss_c\0panorama/styles\0hud\0"
            entry = struct.pack("<IHHIIH", zlib.crc32(resource), 0, 17,
                                len(prefix), len(resource), 0xFFFF)
            tree = prefix_tree + entry + b"\0\0\0"
            header = struct.pack("<7I", 0x55AA1234, 2, len(tree), 0, 0, 48, 0)
            original_index = header + tree + hashlib.md5(tree).digest() + bytes(16)
            original_index += hashlib.md5(original_index).digest()
            original_chunk = prefix + resource + suffix
            index.write_bytes(original_index)
            chunk.write_bytes(original_chunk)

            mounts = self.helper.prepare_spectator_ammo_overlay(hlvr, cache)
            self.assertEqual(mounts, [(cache / index.name, index), (cache / chunk.name, chunk)])
            self.assertEqual(index.read_bytes(), original_index)
            self.assertEqual(chunk.read_bytes(), original_chunk)
            output = (cache / chunk.name).read_bytes()
            updated = output[len(prefix):-len(suffix)]
            self.assertEqual(output, prefix + updated + suffix)
            self.assertIn(b"opacity: 0;", updated)
            updated_index = (cache / index.name).read_bytes()
            crc = struct.unpack_from("<I", updated_index, len(header) + len(prefix_tree))[0]
            self.assertEqual(crc, zlib.crc32(updated))
            self.assertEqual(updated_index[-16:], hashlib.md5(updated_index[:-16]).digest())

            chunk.write_bytes(original_chunk.replace(b"#00000099", b"#00000098"))
            with self.assertRaisesRegex(ValueError, "resource checksum"):
                self.helper.prepare_spectator_ammo_overlay(hlvr, cache)


if __name__ == "__main__":
    unittest.main()
