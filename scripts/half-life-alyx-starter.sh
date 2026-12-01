#!/bin/sh
# ---------------------------------------------------------------------------
# half-life-alyx-starter.sh - start dialog for Half-Life: Alyx in AnkerGames
#
# The launcher calls a "Wrapper command" with the complete start command:
#
#   <wrapper> <umu-run> <game>/bin/win64/hlvr.exe [arguments...]
#
# so this script runs before umu-run and can ask what to start. It offers
#
#   VR start          the Steam fix, no NoVR flags        (needs a headset)
#   NoVR start        adds -novr -vsync +vr_enable_fake_vr 1
#   Language          changes the language the emulator reports, then asks again
#   Install NoVR      downloads and installs HLA-NoVR, then asks again
#   Apply Steam fix   runs the fix if steam_api64.dll is still Valve's
#
# The question is a kdialog or zenity dialog. Without either, the last used
# mode is read from ~/.config/ankergames-linux/half-life-alyx-mode, so Play
# still starts the game (default: NoVR if the mod is installed).
#
# Only hlvr.exe gets the dialog. Other programs from the "Launch into" menu
# (hlvrcfg.exe, resourcecompiler.exe, ...) are passed through unchanged.
#
# Environment (all optional):
#   HLA_STARTER_MODE=vr|novr|install|fix|none   skip the dialog
#   HLA_STARTER_DRY_RUN=1                       print the command, do not start
#   HLA_STARTER_NOVR_FLAGS="..."                override the NoVR arguments
#   HLA_STARTER_ZIP=/path/to/HLA-NoVR.zip       use a local mod archive
#   HLA_STARTER_NO_GAMEMODE=1                   do not wrap with gamemoderun
#
# Install the wrapper with
#   ./prepare-half-life-alyx-launcher.sh --starter
# ---------------------------------------------------------------------------
set -eu

GBE_DLL_SHA256=70d9826a402d3a78b0c07e9f7ea7c6832468a1113013f31ea570fccaa5445ea9
NOVR_URL="https://github.com/bfeber/HLA-NoVR/archive/refs/heads/steam_deck.zip"
NOVR_FLAGS=${HLA_STARTER_NOVR_FLAGS:--novr -vsync +vr_enable_fake_vr 1}
cache="${XDG_CACHE_HOME:-$HOME/.cache}/ankergames-linux"
mode_file="${XDG_CONFIG_HOME:-$HOME/.config}/ankergames-linux/half-life-alyx-mode"
script_dir=$(cd "$(dirname "$0")" && pwd)

log() { printf '[half-life-alyx-starter] %s\n' "$*" >&2; }
die() { log "error: $*"; exit 1; }

remember() {
  mkdir -p "${mode_file%/*}" 2>/dev/null || true
  printf '%s\n' "$1" > "$mode_file" 2>/dev/null || true
}

say() {
  if command -v kdialog >/dev/null 2>&1; then
    kdialog --title "Half-Life: Alyx" --msgbox "$1" 2>/dev/null
  elif command -v zenity >/dev/null 2>&1; then
    zenity --info --title="Half-Life: Alyx" --text="$1" --width=440 2>/dev/null
  else
    log "$1"
  fi
}

confirm() {
  if command -v kdialog >/dev/null 2>&1; then
    kdialog --title "Half-Life: Alyx" --yesno "$1" 2>/dev/null
  elif command -v zenity >/dev/null 2>&1; then
    zenity --question --title="Half-Life: Alyx" --text="$1" --width=440 2>/dev/null
  else
    return 1
  fi
}

# print the chosen tag, fail when the dialog is cancelled or unavailable
menu() {
  question=$1
  shift
  if command -v kdialog >/dev/null 2>&1; then
    kdialog --title "Half-Life: Alyx" --menu "$question" "$@" 2>/dev/null
    return
  fi
  if command -v zenity >/dev/null 2>&1; then
    zenity --list --title="Half-Life: Alyx" --text="$question" \
      --column=Action --column=Start --hide-header --print-column=1 \
      --width=460 --height=300 "$@" 2>/dev/null
    return
  fi
  return 1
}

LANGUAGES="english german french spanish schinese russian japanese latam"

lang_name() {
  case "$1" in
    english) printf 'English' ;;
    german)  printf 'Deutsch' ;;
    french)  printf 'Français' ;;
    spanish) printf 'Español' ;;
    schinese) printf '简体中文' ;;
    russian) printf 'Русский' ;;
    japanese) printf '日本語' ;;
    latam)   printf 'Español (Latinoamérica)' ;;
    *)       printf '%s' "$1" ;;
  esac
}

sum() { sha256sum "$1" 2>/dev/null | cut -d' ' -f1; }

# --- the command the launcher prepared ------------------------------------
[ $# -ge 2 ] || { log "unexpected call with $# arguments"; exit 2; }
cmd=$1
exe=$2
case "$(basename "$exe")" in
  hlvr.exe|HLVR.EXE) ;;
  *) shift 2; exec "$cmd" "$exe" "$@" ;;
esac
shift 2

# keep the original arguments: the dialogs below use "$@" themselves
args=$(mktemp) || die "cannot create a temporary file"
trap 'rm -f "$args"' EXIT
if [ $# -gt 0 ]; then
  printf '%s\n' "$@" >> "$args"
fi

exe_dir=$(cd "$(dirname "$exe")" 2>/dev/null && pwd) || die "cannot find $exe"
game=$(cd "$exe_dir/../.." && pwd)
bin="$game/bin/win64"
[ -f "$bin/hlvr.exe" ] || die "not a Half-Life: Alyx game folder: $game"

fix_ok=0
[ "$(sum "$bin/steam_api64.dll")" = "$GBE_DLL_SHA256" ] && fix_ok=1
novr_ok=0
[ -f "$game/novr/pak01_dir.vpk" ] && novr_ok=1

# --- language -------------------------------------------------------------
# gbe_fork reads [user::general] language from configs.user.ini and only
# reports a language that is listed in supported_languages.txt.
cfg="$bin/steam_settings/configs.user.ini"
lang=$(sed -n 's/^language=//p' "$cfg" 2>/dev/null | tail -1)
case "$lang" in
  english|german|french|spanish|schinese|russian|japanese|latam) ;;
  *) lang=english ;;
esac

write_language() {
  mkdir -p "$bin/steam_settings" || return 1
  if [ -f "$cfg" ] && [ ! -f "$cfg.anker-linux.orig" ]; then
    cp -p "$cfg" "$cfg.anker-linux.orig" || return 1
  fi
  printf '%s\n' $LANGUAGES > "$bin/steam_settings/supported_languages.txt" || return 1
  {
    printf '[user::general]\n'
    printf 'language=%s\n' "$1"
  } > "$cfg" || return 1
  rm -f "$bin/steam_settings/language.txt"
}

run_fix() {
  if [ -f "$script_dir/fix-half-life-alyx.sh" ]; then
    sh "$script_dir/fix-half-life-alyx.sh" "$game" || return 1
  else
    say "The Steam fix script is not next to this starter:
$script_dir/fix-half-life-alyx.sh

Run it once:
  ./scripts/fix-half-life-alyx.sh \"$game\""
    return 1
  fi
}

run_install() {
  zip=${HLA_STARTER_ZIP:-}
  if [ -z "$zip" ]; then
    for f in "$HOME/Downloads/HLA-NoVR-steam_deck.zip" \
             "$cache/HLA-NoVR-steam_deck.zip"; do
      [ -f "$f" ] && { zip=$f; break; }
    done
  fi
  if [ -z "$zip" ]; then
    confirm "HLA-NoVR is not installed. Download the mod from GitHub now?
About 130 MB, saved to $cache." || return 1
    mkdir -p "$cache"
    command -v curl >/dev/null 2>&1 || { say "curl is required to download the mod."; return 1; }
    zip="$cache/HLA-NoVR-steam_deck.zip"
    curl -fL --retry 2 -o "$zip.part" "$NOVR_URL" || { say "Download failed: $NOVR_URL"; return 1; }
    mv -f "$zip.part" "$zip"
  fi
  if [ -f "$script_dir/install-half-life-alyx-novr.sh" ]; then
    sh "$script_dir/install-half-life-alyx-novr.sh" "$game" "$zip" || return 1
  else
    say "The mod installer is not next to this starter:
$script_dir/install-half-life-alyx-novr.sh

Run it once:
  ./scripts/install-half-life-alyx-novr.sh \"$game\" \"$zip\""
    return 1
  fi
  [ -f "$game/novr/pak01_dir.vpk" ] || { say "The installer finished, but novr/pak01_dir.vpk is still missing."; return 1; }
  novr_ok=1
  return 0
}

# --- choose ---------------------------------------------------------------
choice=${HLA_STARTER_MODE:-}
if [ -z "$choice" ] && ! command -v kdialog >/dev/null 2>&1 \
   && ! command -v zenity >/dev/null 2>&1; then
  choice=$(cat "$mode_file" 2>/dev/null || true)
  case "$choice" in
    vr|novr) log "no dialog tool; using saved mode $choice" ;;
    *)
      if [ "$novr_ok" -eq 1 ]; then choice=novr; else choice=vr; fi
      log "no dialog tool; using default mode $choice"
      ;;
  esac
fi
while [ -z "$choice" ]; do
  set -- vr "Start in VR (needs a headset)"
  if [ "$novr_ok" -eq 1 ]; then
    set -- "$@" novr "Start without VR (HLA-NoVR)"
  else
    set -- "$@" install "Install HLA-NoVR first"
  fi
  [ "$fix_ok" -eq 1 ] || set -- "$@" fix "Apply the Steam fix (game stops on the Valve logo)"
  set -- "$@" lang "Language: $(lang_name "$lang")"
  set -- "$@" quit "Do not start"
  answer=$(menu "How do you want to start?" "$@") || { log "cancelled"; exit 0; }
  case "$answer" in
    vr|novr|install|fix|quit) choice=$answer ;;
    lang)
      set --
      for code in $LANGUAGES; do
        label=$(lang_name "$code")
        [ "$code" = "$lang" ] && label="* $label"
        set -- "$@" "$code" "$label"
      done
      picked=$(menu "Language the game should use:" "$@") || continue
      case " $LANGUAGES " in
        *" $picked "*) ;;
        *) continue ;;
      esac
      if write_language "$picked"; then
        lang=$picked
        log "language=$lang"
      else
        say "Could not write the language setting to
$bin/steam_settings/configs.user.ini"
      fi
      ;;
    *) log "unexpected selection: $answer"; exit 0 ;;
  esac
done
case "$choice" in vr|novr) remember "$choice" ;; esac

# start over with the same command; the state (fix/mod/language) is read
# again, so the menu after "install" or "fix" shows the new options
restart_with() {
  set -- "$cmd" "$exe"
  while IFS= read -r a; do
    set -- "$@" "$a"
  done < "$args"
  rm -f "$args"
  trap - EXIT
  exec "$0" "$@"
}

case "$choice" in
  none|quit) log "cancelled"; exit 0 ;;
  fix)
    say "The Steam fix is missing. This replaces steam_api64.dll with the local
Steam API emulator. The original file is kept next to it."
    run_fix || { say "The Steam fix did not finish. See the launcher log at
$HOME/.local/share/net.ankergames.launcher/logs/games/prefix-265.log"; exit 1; }
    restart_with
    ;;
  install)
    run_install || exit 1
    restart_with
    ;;
esac

# --- rebuild the argument list --------------------------------------------
# Drop the NoVR flags the launcher may still have in its arguments field, so
# VR and NoVR never mix. Everything else (-windowed, -condebug, ...) stays.
kept=$(mktemp) || die "cannot create a temporary file"
trap 'rm -f "$args" "$kept"' EXIT
skip_value=0
while IFS= read -r a; do
  if [ "$skip_value" -eq 1 ]; then
    skip_value=0
    case "$a" in
      0|1) continue ;;
    esac
  fi
  case "$a" in
    +vr_enable_fake_vr) skip_value=1; continue ;;
    +vr_enable_fake_vr*) continue ;;
    -novr|-vsync) continue ;;
  esac
  printf '%s\n' "$a" >> "$kept"
done < "$args"

set -- "$cmd" "$exe"
while IFS= read -r a; do
  set -- "$@" "$a"
done < "$kept"
rm -f "$kept" "$args"
trap - EXIT
if [ "$choice" = novr ]; then
  # shellcheck disable=SC2086
  set -- "$@" $NOVR_FLAGS
fi

# --- keep the launcher's GameMode/MangoHud toggles ------------------------
# The launcher puts gamemoderun/mangohud in front of the wrapper itself when
# the switches are on, so do not stack a second copy on top of that.
prefs="${XDG_CONFIG_HOME:-$HOME/.config}/net.ankergames.launcher/preferences.json"
gamemode=0
mangohud=0
if [ -r "$prefs" ]; then
  block=$(sed -n '/^    "265": {/,/^    }/p' "$prefs" 2>/dev/null || true)
  printf '%s\n' "$block" | grep -q '"gamemode": true' && gamemode=1
  printf '%s\n' "$block" | grep -q '"mangohud": true' && mangohud=1
fi
case "${LD_PRELOAD:-}" in
  *gamemode*) gamemode=0 ;;
esac
[ "${MANGOHUD:-0}" = 1 ] && mangohud=0
[ "${HLA_STARTER_NO_GAMEMODE:-0}" = 1 ] && gamemode=0

prefix=
if [ "$mangohud" -eq 1 ] && command -v mangohud >/dev/null 2>&1; then
  prefix="mangohud${prefix:+ $prefix}"
fi
if [ "$gamemode" -eq 1 ] && command -v gamemoderun >/dev/null 2>&1; then
  prefix="gamemoderun${prefix:+ $prefix}"
fi

log "mode=$choice novr=$novr_ok fix=$fix_ok"
if [ "${HLA_STARTER_DRY_RUN:-0}" = 1 ]; then
  if [ -n "$prefix" ]; then
    # shellcheck disable=SC2086
    set -- $prefix "$@"
  fi
  printf 'command:'
  for a in "$@"; do printf ' [%s]' "$a"; done
  printf '\n'
  exit 0
fi
if [ -n "$prefix" ]; then
  # shellcheck disable=SC2086
  exec $prefix "$@"
fi
exec "$@"
