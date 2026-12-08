import os
from pathlib import Path
import subprocess
import tempfile
import unittest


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


if __name__ == "__main__":
    unittest.main()
