#!/bin/sh
# ---------------------------------------------------------------------------
# install-half-life-alyx-novr.sh - HLA-NoVR mod for the AnkerGames build
#
# The mod is the "game" folder of the HLA-NoVR Steam Deck/Linux archive
# (https://github.com/HLANoVR/HLA-NoVR-Launcher -> Steam Deck/Linux). It is
# copied over the game folder; nothing else in the install is changed.
#
# It adds
#   novr/                 gameplay, weapons and UI without VR
#   novr_viewmodels/      flat-screen viewmodels
#   hlvr_addons/novr/     addon manifest
#   hlvr/scripts, hlvr/cfg/skill_manifest.cfg
# and two search paths in hlvr/gameinfo.gi.
#
# Launch it with
#   -novr -vsync +vr_enable_fake_vr 1
# half-life-alyx-play.sh adds these automatically once novr/ is present.
#
# Usage:
#   ./install-half-life-alyx-novr.sh <game dir> <mod source> [--restore]
#
#   <game dir>    folder that contains bin/win64
#   <mod source>  the archive's "game" folder, or the .zip itself
#                 (HLA-NoVR-steam_deck.zip / ...-master.zip)
# ---------------------------------------------------------------------------
set -eu

die() { printf 'error: %s\n' "$*" >&2; exit 1; }
usage() { sed -n '2,26p' "$0"; }

game=
src=
restore=0

while [ $# -gt 0 ]; do
  case "$1" in
    --restore) restore=1; shift ;;
    -h|--help) usage; exit 0 ;;
    -*) die "unknown option: $1" ;;
    *) if [ -z "$game" ]; then game=$1
       elif [ -z "$src" ]; then src=$1
       else die "unexpected argument: $1"; fi
       shift ;;
  esac
done
[ -n "$game" ] || { usage; exit 2; }
[ -d "$game" ] || die "no such directory: $game"
g=$(cd "$game" && pwd)
[ -f "$g/bin/win64/hlvr.exe" ] || die "not a Half-Life: Alyx game folder: $g"

if [ "$restore" -eq 1 ]; then
  for f in hlvr/gameinfo.gi hlvr/cfg/skill_manifest.cfg; do
    [ -f "$g/$f.before-novr" ] && mv -f "$g/$f.before-novr" "$g/$f" && printf 'restored %s\n' "$f"
  done
  if [ -f "$g/.novr-files" ]; then
    while IFS= read -r f; do
      rm -f "$g/$f"
    done < "$g/.novr-files"
    rm -f "$g/.novr-files"
  fi
  for d in novr novr_viewmodels hlvr_addons/novr; do
    rmdir "$g/$d" 2>/dev/null || true
  done
  printf 'HLA-NoVR removed from %s\n' "$g"
  exit 0
fi

[ -n "$src" ] || { usage; exit 2; }
[ -e "$src" ] || die "no such file or folder: $src"

tmp=
cleanup() { [ -n "$tmp" ] && rm -rf "$tmp"; }
trap cleanup EXIT INT TERM

case "$src" in
  *.zip)
    command -v bsdtar >/dev/null 2>&1 || die "bsdtar (libarchive) is required for the .zip"
    tmp=$(mktemp -d "${TMPDIR:-/tmp}/hla-novr.XXXXXX")
    bsdtar -xf "$src" -C "$tmp" || die "cannot unpack $src"
    # the archive wraps everything in HLA-NoVR-<branch>/
    src=$(find "$tmp" -type f -path '*/game/hlvr/gameinfo.gi' -print -quit | sed 's|/hlvr/gameinfo.gi$||')
    [ -n "$src" ] || die "no game/hlvr/gameinfo.gi in $1"
    ;;
  *) src=$(cd "$src" && pwd) ;;
esac

[ -f "$src/hlvr/gameinfo.gi" ] || die "no hlvr/gameinfo.gi in $src - pass the archive's game folder"
[ -f "$src/novr/pak01_dir.vpk" ] || die "no novr/pak01_dir.vpk in $src - this is not the NoVR build"
grep -q 'novr' "$src/hlvr/gameinfo.gi" || die "hlvr/gameinfo.gi does not add the novr search paths"

# Back up the two files the mod overwrites, once.
for f in hlvr/gameinfo.gi hlvr/cfg/skill_manifest.cfg; do
  [ -f "$g/$f" ] || continue
  [ -f "$g/$f.before-novr" ] && continue
  cp -p "$g/$f" "$g/$f.before-novr"
done

# Keep tracking files added by every installed revision for --restore.
manifest=$(mktemp "$g/.novr-files.XXXXXX")
(
  if [ -f "$g/.novr-files" ]; then cat "$g/.novr-files"; fi
  cd "$src"
  find . -type f ! -path './hlvr/gameinfo.gi' ! -path './hlvr/cfg/skill_manifest.cfg'
) | LC_ALL=C sort -u > "$manifest"
mv -f "$manifest" "$g/.novr-files"

cp -a "$src/." "$g/"
script_dir=$(cd "$(dirname "$0")" && pwd)
python3 "$script_dir/half-life-alyx-novr-subtitles.py" "$g" ||
  printf '%s\n' 'warning: could not apply the NoVR subtitle fix' >&2

printf 'HLA-NoVR installed in %s\n' "$g"
printf '  files added         %s\n' "$(wc -l < "$g/.novr-files")"
printf '  novr pak            %s MB\n' "$(( $(wc -c < "$g/novr/pak01_dir.vpk") / 1024 / 1024 ))"
printf 'Start the game with ./half-life-alyx-play.sh "%s"\n' "$g"
