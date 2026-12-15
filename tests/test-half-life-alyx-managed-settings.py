import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

CANDIDATE = Path(__file__).resolve().parents[1] / "scripts/half-life-alyx-managed-settings.py"
spec = importlib.util.spec_from_file_location("settings", CANDIDATE)
settings = importlib.util.module_from_spec(spec)
spec.loader.exec_module(settings)


class ManagedSettings(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.game = self.root / "game"
        self.path = self.game / "hlvr/scripts/vscripts/bindings.lua"
        self.path.parent.mkdir(parents=True)
        (self.game / ".novr-files").touch()
        (self.game / "novr").mkdir()
        (self.game / "novr/pak01_dir.vpk").touch()
        self.original = b'MOVE_FORWARD = "W" -- keep me\r\nCROUCH = "CTRL"\r\nSPRINT = "SHIFT"\r\nZOOM = "Z"\r\n-- eof'
        self.path.write_bytes(self.original)

    def apply(self, **kw):
        settings.apply(self.game, json.dumps(kw))

    def test_append_missing_and_change_existing_preserves_bytes_and_backup(self):
        self.apply(ANKER_GOD_MODE="Y", ANKER_IMPULSE_101="F10", CONSOLE="K", NOCLIP="N", CROUCH="F2", SPRINT="F3", ZOOM="F4")
        expected = self.original.replace(b'"CTRL"', b'"F2"').replace(b'"SHIFT"', b'"F3"').replace(b'"Z"', b'"F4"')
        expected += b'\r\nCONSOLE = "K"\r\nNOCLIP = "N"\r\nANKER_GOD_MODE = "Y"\r\nANKER_IMPULSE_101 = "F10"\r\n'
        self.assertEqual(self.path.read_bytes(), expected)
        backup = self.path.with_suffix(".lua.before-ankergames-managed")
        self.assertEqual(backup.read_bytes(), self.original)
        self.apply(ANKER_GOD_MODE="O", ANKER_IMPULSE_101="I", CONSOLE="C", NOCLIP="L", ZOOM="Z")
        after = self.path.read_bytes()
        self.assertEqual(after.count(b"ANKER_GOD_MODE = "), 1)
        self.assertIn(b'ANKER_GOD_MODE = "O"\r\n', after)
        self.assertIn(b'ANKER_IMPULSE_101 = "I"\r\n', after)
        self.assertEqual(backup.read_bytes(), self.original)

    def test_empty_staging_does_not_write(self):
        self.apply()
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_reject_untouched_virtual_default_conflict_and_reserved_fallbacks(self):
        for attempted in ("O", "I", "F7", "F8", "W"):
            with self.subTest(attempted=attempted), self.assertRaises(ValueError):
                self.apply(CROUCH=attempted)
        self.assertEqual(self.path.read_bytes(), self.original)

    def test_allow_i_and_o_after_user_reassigns_them_to_other_keys(self):
        self.apply(ANKER_GOD_MODE="N", ANKER_IMPULSE_101="K", CROUCH="O", SPRINT="I")
        self.assertIn(b'CROUCH = "O"', self.path.read_bytes())
        self.assertIn(b'SPRINT = "I"', self.path.read_bytes())

    def test_block_nonstandard_duplicate_or_missing_action_without_damage(self):
        for suffix, payload in [(b'\r\nANKER_GOD_MODE = 42\r\n', {"ANKER_GOD_MODE": "K"}),
                                (b'\r\nCROUCH = "F2"\r\n', {"CROUCH": "K"}),
                                (b'', {"PRIMARY_ATTACK": "K"}),
                                (b'', {"UNKOWN": "O"}),
                                (b'', {"CROUCH": 'A"; os.execute("X")'})]:
            original = self.original + suffix
            self.path.write_bytes(original)
            with self.assertRaises(ValueError):
                self.apply(**payload)
            self.assertEqual(self.path.read_bytes(), original)

    def test_refuse_symlink_to_outside_root(self):
        outside = self.root / "outside.lua"
        outside.write_bytes(self.original)
        self.path.unlink()
        self.path.symlink_to(outside)
        with self.assertRaises(ValueError):
            self.apply(CROUCH="F2")
        self.assertEqual(outside.read_bytes(), self.original)

    def test_refuse_unmarked_game_even_if_bindings_exist(self):
        (self.game / ".novr-files").unlink()
        with self.assertRaises(ValueError):
            self.apply(CROUCH="F2")
        self.assertEqual(self.path.read_bytes(), self.original)

    def with_transfer_runtime(self):
        self.path.with_name("novr.lua").write_bytes(settings.RUNTIME_MARKER + b"\n")

    def test_confirmed_transfer_keeps_original_binding_string_and_tracks_retired_key(self):
        self.path.write_bytes(self.original + b'\r\nCONSOLE = "C"\r\n')
        original = self.path.read_bytes()
        self.with_transfer_runtime()
        self.apply(CROUCH="C", CONSOLE=None)
        result = self.path.read_bytes()
        self.assertIn(b'CROUCH = "C"\r\n', result)
        self.assertIn(b'CONSOLE = "C"\r\n', result)
        self.assertIn(b'ANKER_DISABLED_CONSOLE = "1"\r\n', result)
        self.assertIn(b'ANKER_MANAGED_CLEAR_KEYS = "CTRL"\r\n', result)
        self.assertEqual(self.path.with_suffix(".lua.before-ankergames-managed").read_bytes(), original)
        self.apply(CONSOLE="K")
        result = self.path.read_bytes()
        self.assertIn(b'CONSOLE = "K"\r\n', result)
        self.assertIn(b'ANKER_DISABLED_CONSOLE = "0"\r\n', result)
        self.assertIn(b'ANKER_MANAGED_CLEAR_KEYS = "CTRL"\r\n', result)
        self.apply(CROUCH="CTRL")
        self.assertIn(b'ANKER_MANAGED_CLEAR_KEYS = "C"\r\n', self.path.read_bytes())

    def test_transfer_synthetic_cheat_key_without_writing_blank_or_dummy_native_key(self):
        self.with_transfer_runtime()
        self.apply(SPRINT="I", ANKER_IMPULSE_101=None)
        result = self.path.read_bytes()
        self.assertIn(b'SPRINT = "I"\r\n', result)
        self.assertIn(b'ANKER_DISABLED_ANKER_IMPULSE_101 = "1"\r\n', result)
        self.assertNotIn(b'ANKER_IMPULSE_101 = ""', result)
        self.assertIn(b'ANKER_MANAGED_CLEAR_KEYS = "SHIFT"\r\n', result)

    def test_reject_unsafe_owner_or_missing_runtime_without_changing_original(self):
        self.path.with_name("novr.lua").write_bytes(b"-- older helper\n")
        with self.assertRaises(ValueError):
            self.apply(CROUCH="C", CONSOLE=None)
        self.with_transfer_runtime()
        for unsafe in ("GRENADE", "UNKNOWN"):
            with self.subTest(unsafe=unsafe), self.assertRaises(ValueError):
                self.apply(**{unsafe: None})
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertFalse(self.path.with_suffix(".lua.before-ankergames-managed").exists())

    def test_all_owners(self):
        self.with_transfer_runtime()
        for owner in settings.ACTIONS:
            target = "CROUCH" if owner != "CROUCH" else "JUMP"
            with self.subTest(owner=owner):
                self.path.write_bytes(f'{owner} = "X"\n{target} = "Y"\n'.encode())
                self.apply(**{owner: None, target: "X"})
                self.assertIn(f'ANKER_DISABLED_{owner} = "1"'.encode(), self.path.read_bytes())
                self.assertIn(b'ANKER_MANAGED_CLEAR_KEYS = "Y"', self.path.read_bytes())
                self.apply(**{owner: "Y"})
                self.assertIn(f'ANKER_DISABLED_{owner} = "0"'.encode(), self.path.read_bytes())

    def test_failure_is_atomic_if_managed_marker_is_malformed(self):
        self.with_transfer_runtime()
        original = self.original + b'\r\nANKER_DISABLED_CONSOLE = "2"\r\n'
        self.path.write_bytes(original)
        with self.assertRaises(ValueError):
            self.apply(CROUCH="C", CONSOLE=None)
        self.assertEqual(self.path.read_bytes(), original)


if __name__ == "__main__":
    unittest.main(verbosity=2)
