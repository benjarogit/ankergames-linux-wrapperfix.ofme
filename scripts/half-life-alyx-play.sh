#!/bin/sh
# ---------------------------------------------------------------------------
# half-life-alyx-play.sh - start the AnkerGames Half-Life: Alyx build under
# Proton with the game's own AnkerGames Wine prefix
#
# Anker Launcher starts hlvr.exe in Prefixes/265. This wrapper does the same
# from a terminal, so the Steam fix and the NoVR mod can be used before the
# launcher gets a Linux launch-option field. It does not change the prefix.
#
# When the NoVR mod is installed (game/novr/pak01_dir.vpk) the NoVR launch
# options are added automatically:
#   -novr -vsync +vr_enable_fake_vr 1
# Without the mod the game starts in VR mode and needs a headset.
#
# Usage:
#   ./half-life-alyx-play.sh <game dir> [--prefix <prefix>] [--proton <path>]
#                            [-- <extra game arguments>]
#
#   <game dir>  folder that contains bin/win64, or the bin/win64 folder itself
#   --prefix    Wine prefix; default <games dir>/Prefixes/265 next to the
#               install, so "/mnt/daten/Games/AnkerGames/Games/Prefixes/265"
#   --proton    the Proton "proton" script; default umu-run when it is
#               installed (the launcher uses it too), else the newest Proton
#               under ~/.local/share/Steam/steamapps/common
# ---------------------------------------------------------------------------
set -eu

die() { printf 'error: %s\n' "$*" >&2; exit 1; }
usage() { sed -n '2,30p' "$0"; }

game=
prefix=
proton=
extra=

while [ $# -gt 0 ]; do
  case "$1" in
    --prefix) [ $# -ge 2 ] || die "--prefix needs a path"; prefix=$2; shift 2 ;;
    --proton) [ $# -ge 2 ] || die "--proton needs a path"; proton=$2; shift 2 ;;
    --) shift; extra=$*; break ;;
    -h|--help) usage; exit 0 ;;
    -*) die "unknown option: $1" ;;
    *) [ -z "$game" ] || die "unexpected argument: $1"; game=$1; shift ;;
  esac
done
[ -n "$game" ] || { usage; exit 2; }
[ -d "$game" ] || die "no such directory: $game"

g=$(cd "$game" && pwd)
[ -d "$g/bin/win64" ] || {
  [ "$(basename "$g")" = win64 ] && [ -f "$g/hlvr.exe" ] || die "cannot find bin/win64/hlvr.exe in $g"
  g=$(dirname "$(dirname "$g")")
}
exe="$g/bin/win64/hlvr.exe"
[ -f "$exe" ] || die "missing $exe"

if [ -z "$prefix" ]; then
  # AnkerGames keeps prefixes next to the installs: <games>/Prefixes/<id>
  d=$g
  while [ "$d" != "/" ] && [ -n "$d" ]; do
    if [ -d "$d/Prefixes/265" ]; then prefix="$d/Prefixes/265"; break; fi
    d=$(dirname "$d")
  done
fi
[ -d "$prefix" ] || die "Wine prefix not found: $prefix (pass --prefix)"
prefix=$(cd "$prefix" && pwd)

if [ -z "$proton" ]; then
  # AnkerGames starts games with umu-run. Prefer it here as well: the prefix
  # was created by UMU's Proton, and running another Proton against it makes
  # Proton "upgrade" the prefix on every start.
  if command -v umu-run >/dev/null 2>&1; then
    proton=umu-run
  fi
fi
if [ -z "$proton" ]; then
  steam_root="${STEAM_ROOT:-$HOME/.local/share/Steam}"
  for candidate in "$steam_root/steamapps/common/Proton - Experimental/proton" \
                   "$steam_root/steamapps/common/Proton 10.0/proton" \
                   "$steam_root/steamapps/common/Proton 9.0/proton"; do
    [ -x "$candidate" ] && { proton=$candidate; break; }
  done
  if [ -z "$proton" ] && [ -d "$steam_root/steamapps/common" ]; then
    for candidate in "$steam_root"/steamapps/common/Proton*/proton; do
      [ -x "$candidate" ] && { proton=$candidate; break; }
    done
  fi
  [ -n "$proton" ] || proton=umu-run
fi

# Steam must not see app 546560 from this session: the game gets its Steam
# API from the emulator installed by fix-half-life-alyx.sh. SteamGameId only
# names the Proton log file.
unset SteamAppId STEAM_COMPAT_APP_ID
export SteamGameId=546560
# Same GAMEID as AnkerGames, so umu-run picks the same protonfix and runtime.
export GAMEID="${GAMEID:-umu-546560}"
export WINEPREFIX="$prefix"
export STEAM_COMPAT_DATA_PATH="$prefix"
export STEAM_COMPAT_CLIENT_INSTALL_PATH="${STEAM_COMPAT_CLIENT_INSTALL_PATH:-$HOME/.local/share/Steam}"

set -- "$exe"
if [ -f "$g/novr/pak01_dir.vpk" ]; then
  script_dir=$(cd "$(dirname "$0")" && pwd)
  python3 "$script_dir/half-life-alyx-novr-subtitles.py" "$g" ||
    printf '%s\n' 'warning: could not apply the NoVR subtitle fix' >&2
  set -- "$@" -novr -vsync +vr_enable_fake_vr 1 \
    +cc_subtitles 1 +closecaption 1 +hlvr_closed_caption_type 1 +cc_spectator_only 1
fi
# shellcheck disable=SC2086
[ -n "$extra" ] && set -- "$@" $extra

case "$proton" in
  *umu-run) exec "$proton" "$@" ;;
  *) exec "$proton" waitforexitandrun "$@" ;;
esac
