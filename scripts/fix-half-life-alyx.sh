#!/bin/sh
# ---------------------------------------------------------------------------
# fix-half-life-alyx.sh - Steam fix for the AnkerGames Half-Life: Alyx build
#
# Symptom
#   CNetworkSystem::InitSteamNetworking(): Need Steam Networking sockets
#   available to connect locally. Is Steam running?
#   The dialog appears on the Valve logo and the game never reaches the menu,
#   even though Steam is running and logged in.
#
# Cause
#   The build ships Valve's real Windows steamclient64.dll next to
#   steamclient_loader_x64.exe (ColdClientLoader) and expects the Windows Steam
#   client. Under Proton there is no Windows Steam client: Wine's Steam bridge
#   forwards the calls to the native Linux client, and that client refuses
#   AppID 546560 unless the account owns Half-Life: Alyx. SteamAPI_Init fails,
#   ISteamNetworkingSockets() stays NULL, and the engine aborts.
#
# What this does (game files only, no launcher changes)
#   1. replaces bin/win64/steam_api64.dll with the Goldberg emulator from
#      gbe_fork, which implements SteamAPI_Init, ISteamApps, ISteamUtils,
#      ISteamUser, ISteamRemoteStorage and SteamNetworkingSockets013 locally;
#   2. moves the bundled steamclient64.dll and steamclient.dll aside, so the
#      engine cannot load them as a fallback;
#   3. writes bin/win64/steam_settings/steam_appid.txt and steam_appid.txt.
#
#   No game content is modified. Every replaced file is kept as
#   *.anker-linux.orig, and --restore puts the build back to stock.
#
# Language
#   --language <code> tells the emulator which language to report. It writes
#   bin/win64/steam_settings/configs.user.ini ([user::general] language=...)
#   and supported_languages.txt (the emulator ignores a language that is not
#   listed there). The game asks Steam for its language before it loads UI,
#   subtitles and audio.
#   Codes are the Steam API names of the languages this build ships
#   (hlvr/resource/subtitles/closecaption_<code>.dat):
#     brazilian bulgarian czech danish dutch english finnish french german
#     greek hungarian italian japanese koreana latam norwegian polish
#     portuguese romanian russian schinese spanish swedish tchinese thai
#     turkish ukrainian vietnamese
#   The UI language was verified with german; the other codes are offered
#   because the build ships their subtitle data.
#
# Usage:
#   ./fix-half-life-alyx.sh <game dir> [--restore] [--cache <dir>]
#                                      [--language <code>]
#
#   <game dir>  the folder that contains bin/win64, for example
#               "/mnt/daten/Games/AnkerGames/Games/Half-Life  Alyx-265/Half-Life Alyx/game"
#   --cache     where the emulator archive is downloaded (default
#               ${XDG_CACHE_HOME:-~/.cache}/ankergames-linux)
#   --language  language the emulator reports to the game
# ---------------------------------------------------------------------------
set -eu

GBE_TAG=release-2026_09_27
GBE_URL="https://github.com/Detanup01/gbe_fork/releases/download/$GBE_TAG/emu-win-release-vs22.7z"
GBE_ARCHIVE_SHA256=300186c34f49a9ea75b33ce2af299267cc1dad0225cf45e81a229578d4e11c85
GBE_DLL_SHA256=70d9826a402d3a78b0c07e9f7ea7c6832468a1113013f31ea570fccaa5445ea9
APPID=546560

LANGUAGES="brazilian bulgarian czech danish dutch english finnish french german
greek hungarian italian japanese koreana latam norwegian polish portuguese
romanian russian schinese spanish swedish tchinese thai turkish ukrainian
vietnamese"

die() { printf 'error: %s\n' "$*" >&2; exit 1; }

is_language() {
  [ -n "$1" ] || return 1
  for code in $LANGUAGES; do
    [ "$code" = "$1" ] && return 0
  done
  return 1
}
usage() { sed -n '3,/^# ---------------------------------------------------------------------------$/p' "$0"; }

game=
restore=0
language=
cache="${XDG_CACHE_HOME:-$HOME/.cache}/ankergames-linux"

while [ $# -gt 0 ]; do
  case "$1" in
    --restore) restore=1; shift ;;
    --cache) [ $# -ge 2 ] || die "--cache needs a path"; cache=$2; shift 2 ;;
    --language) [ $# -ge 2 ] || die "--language needs a code"; language=$2; shift 2 ;;
    -h|--help) usage; exit 0 ;;
    -*) die "unknown option: $1" ;;
    *) [ -z "$game" ] || die "unexpected argument: $1"; game=$1; shift ;;
  esac
done
[ -n "$game" ] || { usage; exit 2; }
if [ -n "$language" ] && ! is_language "$language"; then
  die "unsupported language: $language (Steam API code, see --help)"
fi
[ -d "$game" ] || die "no such directory: $game"
g=$(cd "$game" && pwd)
bin="$g/bin/win64"
[ -f "$bin/hlvr.exe" ] || die "not a Half-Life: Alyx game folder (no bin/win64/hlvr.exe): $g"

# --- restore -------------------------------------------------------------
if [ "$restore" -eq 1 ]; then
  for f in steam_api64.dll steamclient64.dll steamclient.dll steam_appid.txt; do
    [ -f "$bin/$f.anker-linux.orig" ] || continue
    mv -f "$bin/$f.anker-linux.orig" "$bin/$f"
    printf 'restored %s\n' "$f"
  done
  if [ -f "$bin/steam_settings/configs.user.ini.anker-linux.orig" ]; then
    mv -f "$bin/steam_settings/configs.user.ini.anker-linux.orig" \
          "$bin/steam_settings/configs.user.ini"
    printf 'restored steam_settings/configs.user.ini\n'
  else
    rm -f "$bin/steam_settings/configs.user.ini"
  fi
  rm -f "$bin/steam_settings/steam_appid.txt"
  rm -f "$bin/steam_settings/supported_languages.txt"
  rm -f "$bin/steam_settings/language.txt"
  rmdir "$bin/steam_settings" 2>/dev/null || true
  exit 0
fi

# --- emulator ------------------------------------------------------------
case "$(uname -m)" in
  x86_64) ;;
  *) die "this build of the guide is for x86_64" ;;
esac

unpack() {
  archive=$1
  dest=$2
  for tool in 7z 7za 7zr; do
    command -v "$tool" >/dev/null 2>&1 || continue
    "$tool" x -y -o"$dest" "$archive" >/dev/null && return 0
  done
  command -v bsdtar >/dev/null 2>&1 && bsdtar -xf "$archive" -C "$dest" && return 0
  return 1
}

sum() { sha256sum "$1" | cut -d' ' -f1; }

archive="$cache/emu-win-release-vs22.7z"
dll="$cache/emu-$GBE_TAG/release/regular/x64/steam_api64.dll"
if [ ! -f "$dll" ]; then
  mkdir -p "$cache/emu-$GBE_TAG"
  if [ ! -f "$archive" ] || [ "$(sum "$archive")" != "$GBE_ARCHIVE_SHA256" ]; then
    printf 'downloading gbe_fork %s\n' "$GBE_TAG"
    command -v curl >/dev/null 2>&1 || die "curl is required to download the emulator"
    curl -fL --retry 2 -o "$archive.part" "$GBE_URL" || die "download failed: $GBE_URL"
    mv -f "$archive.part" "$archive"
  fi
  [ "$(sum "$archive")" = "$GBE_ARCHIVE_SHA256" ] || die "checksum mismatch: $archive"
  unpack "$archive" "$cache/emu-$GBE_TAG" || die "cannot unpack $archive (install 7z or bsdtar)"
fi
[ -f "$dll" ] || die "emulator DLL not found in $cache/emu-$GBE_TAG"
[ "$(sum "$dll")" = "$GBE_DLL_SHA256" ] || die "unexpected steam_api64.dll in $cache/emu-$GBE_TAG"

# --- install -------------------------------------------------------------
# Back up once. A second run must never overwrite the stock file with ours.
backup() {
  [ -f "$1" ] || return 0
  [ -f "$1.anker-linux.orig" ] && return 0
  cp -p "$1" "$1.anker-linux.orig"
}

backup "$bin/steam_api64.dll"
cp -p "$dll" "$bin/steam_api64.dll"

# The bundled Windows client must not stay loadable. The ColdClientLoader
# points at these names, so move them; --restore moves them back.
for f in steamclient64.dll steamclient.dll; do
  [ -f "$bin/$f" ] || continue
  [ -f "$bin/$f.anker-linux.orig" ] && { rm -f "$bin/$f"; continue; }
  mv -f "$bin/$f" "$bin/$f.anker-linux.orig"
done

backup "$bin/steam_appid.txt"
printf '%s\n' "$APPID" > "$bin/steam_appid.txt"
mkdir -p "$bin/steam_settings"
printf '%s\n' "$APPID" > "$bin/steam_settings/steam_appid.txt"
# The emulator only reports a language that is listed in
# supported_languages.txt, and it reads the selection from configs.user.ini.
printf '%s\n' $LANGUAGES > "$bin/steam_settings/supported_languages.txt"
if [ -n "$language" ]; then
  backup "$bin/steam_settings/configs.user.ini"
  {
    printf '[user::general]\n'
    printf 'language=%s\n' "$language"
  } > "$bin/steam_settings/configs.user.ini"
fi
rm -f "$bin/steam_settings/language.txt"

printf 'Half-Life: Alyx Steam fix installed in %s\n' "$bin"
printf '  steam_api64.dll      gbe_fork %s (%s bytes)\n' "$GBE_TAG" "$(wc -c < "$bin/steam_api64.dll")"
printf '  steamclient64.dll    moved aside\n'
printf '  appid                %s\n' "$APPID"
[ -n "$language" ] && printf '  language             %s (steam_settings/configs.user.ini)\n' "$language"
printf 'Start the game with ./half-life-alyx-play.sh "%s"\n' "$g"
