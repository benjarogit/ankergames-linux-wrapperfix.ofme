#!/bin/sh
# ---------------------------------------------------------------------------
# prepare-half-life-alyx-launcher.sh - give AnkerGames the right launch
# arguments for Half-Life: Alyx, so Play starts the game the way it needs
#
# AnkerGames stores per-game launch settings in preferences.json:
#   "game_launch": { "265": { "arguments": "...", "environment": [...],
#                             "wrapper": "...", "gamemode": true, ... } }
# The same values are editable in the launcher: Manage -> General ->
# "Launch arguments" and "Wrapper command".
#
#   --starter  install the start dialog: Play asks "VR" / "NoVR" / install,
#              and the wrapper (not the arguments field) decides the flags
#   --novr     "-novr -vsync +vr_enable_fake_vr 1"   (HLA-NoVR installed)
#   --vr       ""                                     (VR build, headset)
#
# Existing launch arguments are merged: -novr, -vsync and
# +vr_enable_fake_vr 1 are set or removed, everything else stays.
# Environment, GameMode and Gamescope settings are kept. --starter replaces
# the wrapper with the dialog and clears the NoVR flags from the arguments;
# --vr/--novr remove that wrapper again and set the field directly.
# The launcher must be closed: it rewrites preferences.json on exit.
#
# Usage:
#   ./prepare-half-life-alyx-launcher.sh --starter|--novr|--vr
#                                        [--game-id 265] [--config <dir>]
#                                        [--dry-run]
#
#   --config  the launcher config folder, default
#             ~/.config/net.ankergames.launcher
# ---------------------------------------------------------------------------
set -eu

die() { printf 'error: %s\n' "$*" >&2; exit 1; }
usage() { sed -n '3,/^# ---------------------------------------------------------------------------$/p' "$0"; }

mode=
game_id=265
config="${XDG_CONFIG_HOME:-$HOME/.config}/net.ankergames.launcher"
data_dir="${XDG_DATA_HOME:-$HOME/.local/share}/ankergames-linux"
script_dir=$(cd "$(dirname "$0")" && pwd)
dry=0

while [ $# -gt 0 ]; do
  case "$1" in
    --starter) mode=starter; shift ;;
    --novr) mode=novr; shift ;;
    --vr) mode=vr; shift ;;
    --game-id) [ $# -ge 2 ] || die "--game-id needs a value"; game_id=$2; shift 2 ;;
    --config) [ $# -ge 2 ] || die "--config needs a path"; config=$2; shift 2 ;;
    --dry-run) dry=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die "unknown option: $1" ;;
  esac
done
[ -n "$mode" ] || { usage; exit 2; }

starter_path="$data_dir/half-life-alyx-starter.sh"
case "$mode" in
  starter)
    for f in half-life-alyx-starter.sh fix-half-life-alyx.sh \
      install-half-life-alyx-novr.sh half-life-alyx-novr-subtitles.py; do
      [ -f "$script_dir/$f" ] || die "missing $script_dir/$f"
    done
    ;;
  novr) args='-novr -vsync +vr_enable_fake_vr 1 +cc_subtitles 1 +closecaption 1 +hlvr_closed_caption_type 1 +cc_spectator_only 1' ;;
  vr) args='' ;;
esac
[ -f "$config/preferences.json" ] || die "no preferences.json in $config"
[ -f "$config/library.json" ] || die "no library.json in $config"

if pgrep -x anker-launcher >/dev/null 2>&1 \
   || pgrep -f 'AnkerLauncher[^ ]*\.AppImage$' >/dev/null 2>&1; then
  die "AnkerGames is running - quit it first, it rewrites preferences.json on exit"
fi

if [ "$dry" -eq 1 ]; then
  if [ "$mode" = starter ]; then
    printf 'would install the start dialog in %s and set game_launch.%s.wrapper = "%s"\n' \
      "$data_dir" "$game_id" "$starter_path"
  else
    printf 'would set game_launch.%s.arguments = "%s" in %s/preferences.json\n' "$game_id" "$args" "$config"
  fi
  exit 0
fi

# The dialogs use the launcher's own icon. Take it from an installed AppImage
# (extraction works without FUSE) or from a running mount, so no vendor file
# has to live in this repository.
find_icon() {
  out=$1
  for f in "$script_dir/anker-launcher.png" \
           /tmp/.mount_Anker*/anker-launcher.png \
           /tmp/.mount_Anker*/usr/share/icons/hicolor/*/apps/anker-launcher.png; do
    [ -f "$f" ] && { cp -f "$f" "$out" && return 0; }
  done
  for app in "$HOME"/Applications/AnkerLauncher-*.AppImage; do
    [ -f "$app" ] || continue
    tmp=$(mktemp -d) || continue
    ( cd "$tmp" && "$app" --appimage-extract \
        'usr/share/icons/hicolor/*/apps/anker-launcher.png' >/dev/null 2>&1 ) || true
    png=$(ls -S "$tmp"/squashfs-root/usr/share/icons/hicolor/*/apps/anker-launcher.png \
          2>/dev/null | head -1 || true)
    if [ -n "$png" ] && cp -f "$png" "$out"; then
      rm -rf "$tmp"
      return 0
    fi
    rm -rf "$tmp"
  done
  return 1
}

if [ "$mode" = starter ]; then
  mkdir -p "$data_dir"
  if [ -f "$script_dir/HLA-NoVR-Launcher-Linux" ]; then
    [ -f "$script_dir/half-life-alyx-managed-settings.py" ] || die "missing managed settings helper"
    install -m 644 "$script_dir/half-life-alyx-managed-settings.py" "$data_dir/"
    install -m 755 "$script_dir/HLA-NoVR-Launcher-Linux" "$data_dir/"
  fi
  for f in half-life-alyx-starter.sh fix-half-life-alyx.sh \
    install-half-life-alyx-novr.sh half-life-alyx-novr-subtitles.py; do
    cp -f "$script_dir/$f" "$data_dir/$f"
    chmod 755 "$data_dir/$f"
  done
  printf 'installed start dialog in %s\n' "$data_dir"
  if find_icon "$data_dir/anker-launcher.png"; then
    printf 'installed the AnkerGames icon for the dialog\n'
  else
    printf 'note: no AnkerGames icon found, the dialog uses the theme icon\n'
  fi
fi

python3 - "$config" "$game_id" "$mode" "$starter_path" <<'PY'
import json, os, shlex, shutil, sys, time

config, game_id, mode, starter_path = sys.argv[1:5]

NOVR_FLAGS = [
    "-novr", "-vsync", "+vr_enable_fake_vr", "1",
    "+cc_subtitles", "1", "+closecaption", "1",
    "+hlvr_closed_caption_type", "1", "+cc_spectator_only", "1",
]

# Flags that carry the flat-screen picture and the subtitles. They are dropped
# from the stored arguments and appended once, so a repeated run cannot end up
# with two sets.
NOVR_VALUE_FLAGS = ("+vr_enable_fake_vr", "+cc_subtitles", "+closecaption",
                    "+hlvr_closed_caption_type", "+cc_spectator_only")
NOVR_BARE_FLAGS = ("-novr", "-vsync")


def without_novr(tokens):
    """Drop the NoVR flags so they can be re-added in one place."""
    kept = []
    skip_value = False
    for token in tokens:
        if skip_value:
            skip_value = False
            continue
        if token in NOVR_VALUE_FLAGS:
            skip_value = True
            continue
        if token in NOVR_BARE_FLAGS:
            continue
        kept.append(token)
    return kept

lib_path = os.path.join(config, "library.json")
lib = json.load(open(lib_path, encoding="utf-8"))
game = lib.get("games", {}).get(game_id)
if game is None:
    sys.exit(f"game {game_id} is not in the library")

path = os.path.join(config, "preferences.json")
prefs = json.load(open(path, encoding="utf-8"))
launch = prefs.setdefault("game_launch", {})
entry = launch.setdefault(game_id, {
    "arguments": "",
    "environment": [],
    "wrapper": "",
    "mangohud": False,
    "gamemode": True,
    "gamescope": {"enabled": False, "width": None, "height": None, "fps": None},
    "run_as_admin": False,
})

base = without_novr(shlex.split(entry.get("arguments") or ""))
args = " ".join(base + (NOVR_FLAGS if mode == "novr" else []))

wrapper = entry.get("wrapper") or ""
if mode == "starter":
    new_wrapper = starter_path
elif wrapper.endswith("half-life-alyx-starter.sh"):
    new_wrapper = ""
else:
    new_wrapper = wrapper

if entry.get("arguments") == args and wrapper == new_wrapper:
    print(f"ok: game {game_id} is already set up (arguments: {args or '(none)'}; wrapper: {wrapper or '(none)'})")
else:
    backup = f"{path}.bak-{time.strftime('%Y%m%d-%H%M%S')}"
    shutil.copy2(path, backup)
    entry["arguments"] = args
    entry["wrapper"] = new_wrapper
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(prefs, fh, ensure_ascii=False, indent=2)
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)
    print(f"set: game {game_id} arguments = {args or '(none)'}  (backup {os.path.basename(backup)})")
    print(f"set: game {game_id} wrapper = {new_wrapper or '(none)'}")
    if mode == "starter" and entry.get("gamescope", {}).get("enabled"):
        print("note: Gamescope is enabled for this game. The start dialog does not")
        print("      add gamescope; turn it off or start the game manually.")

root = game.get("root", "")
kept = {}
data_home = os.environ.get("XDG_DATA_HOME", os.path.expanduser("~/.local/share"))
choices_path = os.path.join(data_home, "net.ankergames.launcher", "launch-choices.json")
try:
    choices = json.load(open(choices_path, encoding="utf-8"))
except Exception:
    choices = {}
if choices.get("games", {}).get(game_id, {}).get("kept_files", {}).get("paths"):
    kept = choices["games"][game_id]["kept_files"]

want = ["game/bin/win64/steam_api64.dll", "game/bin/win64/steamclient64.dll"]
kept_norm = {p.split("/", 1)[-1] for p in kept.get("paths", [])}
missing = [w for w in want if w not in kept_norm]
if missing:
    print("note: AnkerGames does not know these files as kept yet:")
    for m in missing:
        print(f"  {m}")
    print("      When Play asks about modified files, choose 'Keep my files'.")
else:
    print("ok: AnkerGames already keeps the replaced Steam files")
PY
