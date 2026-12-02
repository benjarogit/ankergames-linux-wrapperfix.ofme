#!/bin/sh
# ---------------------------------------------------------------------------
# half-life-alyx-starter.sh - start dialog for Half-Life: Alyx in AnkerGames
#
# The launcher calls a "Wrapper command" with the complete start command:
#
#   <wrapper> <umu-run> <game>/bin/win64/hlvr.exe [arguments...]
#
# so this script runs before umu-run and can ask what to start. It asks twice:
#
#   1. the language the emulator reports (the languages this build ships)
#   2. what to start:
#        VR start      the Steam fix, no NoVR flags        (needs a headset)
#        NoVR start    adds -novr -vsync +vr_enable_fake_vr 1, switches the
#                      subtitles on before the caption panel exists and keeps
#                      fake VR on after a quickload
#        Install/Update NoVR  installs the current Steam Deck/Linux branch
#        Apply fix     runs the Steam fix if steam_api64.dll is still Valve's
#
# The dialogs are kdialog or zenity. Without either, the game starts with the
# language from steam_settings/configs.user.ini and the last used mode from
# ~/.config/ankergames-linux/half-life-alyx-mode (default: NoVR if installed).
#
# Only hlvr.exe gets the dialogs. Other programs from the "Launch into" menu
# (hlvrcfg.exe, resourcecompiler.exe, ...) are passed through unchanged.
#
# Environment (all optional):
#   HLA_STARTER_MODE=vr|novr|install|fix|none   skip the dialogs
#   HLA_STARTER_LANGUAGE=<code>                 skip the language dialog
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
NOVR_REPO="HLANoVR/HLA-NoVR"
NOVR_BRANCH="steam_deck"
# Enable captions on startup. The patched NoVR script positions the extra
# world-space panel offscreen when it initializes each map.
NOVR_FLAGS=${HLA_STARTER_NOVR_FLAGS:--novr -vsync +vr_enable_fake_vr 1 +cc_subtitles 1 +closecaption 1 +hlvr_closed_caption_type 1 +cc_spectator_only 1}
cache="${XDG_CACHE_HOME:-$HOME/.cache}/ankergames-linux"
mode_file="${XDG_CONFIG_HOME:-$HOME/.config}/ankergames-linux/half-life-alyx-mode"
script_dir=$(cd "$(dirname "$0")" && pwd)

log() { printf '[half-life-alyx-starter] %s\n' "$*" >&2; }
die() { log "error: $*"; exit 1; }

remember() {
  mkdir -p "${mode_file%/*}" 2>/dev/null || true
  printf '%s\n' "$1" > "$mode_file" 2>/dev/null || true
}

# Steam "API language codes" whose subtitles ship with this build
# (game/hlvr/resource/subtitles/closecaption_<code>.dat).
LANGUAGES="brazilian bulgarian czech danish dutch english finnish french german
greek hungarian italian japanese koreana latam norwegian polish portuguese
romanian russian schinese spanish swedish tchinese thai turkish ukrainian
vietnamese"

lang_name() {
  case "$1" in
    ar|arabic)    printf 'العربية' ;;
    brazilian)    printf 'Português (Brasil)' ;;
    bulgarian)    printf 'Български' ;;
    czech)        printf 'Čeština' ;;
    danish)       printf 'Dansk' ;;
    dutch)        printf 'Nederlands' ;;
    english)      printf 'English' ;;
    finnish)      printf 'Suomi' ;;
    french)       printf 'Français' ;;
    german)       printf 'Deutsch' ;;
    greek)        printf 'Ελληνικά' ;;
    hungarian)    printf 'Magyar' ;;
    italian)      printf 'Italiano' ;;
    japanese)     printf '日本語' ;;
    koreana)      printf '한국어' ;;
    latam)        printf 'Español (Latinoamérica)' ;;
    norwegian)    printf 'Norsk' ;;
    polish)       printf 'Polski' ;;
    portuguese)   printf 'Português' ;;
    romanian)     printf 'Română' ;;
    russian)      printf 'Русский' ;;
    schinese)     printf '简体中文' ;;
    spanish)      printf 'Español' ;;
    swedish)      printf 'Svenska' ;;
    tchinese)     printf '繁體中文' ;;
    thai)         printf 'ไทย' ;;
    turkish)      printf 'Türkçe' ;;
    ukrainian)    printf 'Українська' ;;
    vietnamese)   printf 'Tiếng Việt' ;;
    *)            printf '%s' "$1" ;;
  esac
}

# English first, the rest alphabetically - the menu keeps its order between
# starts, which matters for keyboard users.
is_language() {
  [ -n "$1" ] || return 1
  for code in $LANGUAGES; do
    [ "$code" = "$1" ] && return 0
  done
  return 1
}

# The current language first, the rest alphabetically. kdialog menus are small
# and scroll, so the active entry has to be visible without scrolling.
lang_order() {
  printf '%s\n' "$lang"
  printf '%s\n' $LANGUAGES | grep -v "^$lang\$" | sort
}

# the launcher's own icon, copied next to the script by prepare-…; optional
icon="$script_dir/anker-launcher.png"
[ -f "$icon" ] || icon=

kdialog_dialog() {
  type=$1
  shift
  if [ -n "$icon" ]; then
    kdialog --title "Half-Life: Alyx" --icon "$icon" "$type" "$@"
  else
    kdialog --title "Half-Life: Alyx" "$type" "$@"
  fi
}

say() {
  if command -v kdialog >/dev/null 2>&1; then
    kdialog_dialog --msgbox "$1" 2>/dev/null
  elif command -v zenity >/dev/null 2>&1; then
    zenity --info --title="Half-Life: Alyx" \
      ${icon:+--window-icon="$icon"} --text="$1" --width=440 2>/dev/null
  else
    log "$1"
  fi
}

confirm() {
  if command -v kdialog >/dev/null 2>&1; then
    kdialog_dialog --yesno "$1" 2>/dev/null
  elif command -v zenity >/dev/null 2>&1; then
    zenity --question --title="Half-Life: Alyx" \
      ${icon:+--window-icon="$icon"} --text="$1" --width=440 2>/dev/null
  else
    return 1
  fi
}

# print the chosen tag, fail when the dialog is cancelled or unavailable
menu() {
  question=$1
  shift
  if command -v kdialog >/dev/null 2>&1; then
    kdialog_dialog --menu "$question" "$@" 2>/dev/null
    return
  fi
  if command -v zenity >/dev/null 2>&1; then
    zenity --list --title="Half-Life: Alyx" \
      ${icon:+--window-icon="$icon"} --text="$question" \
      --column=Action --column=Start --hide-header --print-column=1 \
      --width=460 --height=420 "$@" 2>/dev/null
    return
  fi
  return 1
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

# --- save mode ------------------------------------------------------------
# A save that NoVR wrote contains novr_precachemodels, which the mod spawns on
# every map. Checking prop_hmd_avatar instead would mark every NoVR save as VR:
# with -novr +vr_enable_fake_vr 1 the engine creates that avatar and the VR
# hands on every map, and the next save stores them. Recorded in the start log
# so a report shows which progress the player will load.
save=none
for candidate in "$game/hlvr/save/quick.sav" "$game/hlvr/save/autosave.sav"; do
  [ -f "$candidate" ] || continue
  if LC_ALL=C grep -aq novr_precachemodels "$candidate"; then
    save="novr:${candidate##*/}"
  elif LC_ALL=C grep -aq prop_hmd_avatar "$candidate"; then
    save="vr:${candidate##*/}"
  else
    save="unknown:${candidate##*/}"
  fi
  break
done

# --- language -------------------------------------------------------------
# gbe_fork reads [user::general] language from configs.user.ini and only
# reports a language that is listed in supported_languages.txt.
cfg="$bin/steam_settings/configs.user.ini"
lang=$(sed -n 's/^language=//p' "$cfg" 2>/dev/null | tail -1)
is_language "$lang" || lang=english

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

ask_language() {
  set --
  for code in $(lang_order); do
    label=$(lang_name "$code")
    [ "$code" = "$lang" ] && label="* $label"
    set -- "$@" "$code" "$label"
  done
  picked=$(menu "Language of the game (current: $(lang_name "$lang")):" "$@") \
    || return 1
  is_language "$picked" || return 1
  [ "$picked" = "$lang" ] && return 0
  if ! write_language "$picked"; then
    say "Could not write the language setting to
$bin/steam_settings/configs.user.ini"
    return 1
  fi
  lang=$picked
  log "language=$lang"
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

run_install() (
  installer="$script_dir/install-half-life-alyx-novr.sh"
  if [ ! -f "$installer" ]; then
    say "The mod installer is missing: $installer"
    return 1
  fi

  zip=${HLA_STARTER_ZIP:-}
  if [ -z "$zip" ]; then
    if [ "${HLA_STARTER_MODE:-}" != install ]; then
      confirm "Download and install the current HLA-NoVR Steam Deck/Linux build from GitHub?" ||
        return 1
    fi
    command -v curl >/dev/null 2>&1 || { say "curl is required to download the mod."; return 1; }
    if ! branch=$(curl -fsSL --retry 2 -H 'Cache-Control: no-cache' \
      "https://api.github.com/repos/$NOVR_REPO/branches/$NOVR_BRANCH"); then
      say "Could not check the current HLA-NoVR revision on GitHub."
      return 1
    fi
    if ! revision=$(printf '%s' "$branch" | python3 -c '
import json, re, sys
revision = json.load(sys.stdin)["commit"]["sha"]
if not re.fullmatch(r"[0-9a-f]{40}", revision):
    sys.exit("Invalid HLA-NoVR revision")
print(revision)
'); then
      say "GitHub did not return a valid HLA-NoVR revision."
      return 1
    fi
    download_dir=$(mktemp -d "${TMPDIR:-/tmp}/hla-novr-download.XXXXXX") || return 1
    trap 'rm -rf -- "$download_dir"' EXIT
    zip="$download_dir/HLA-NoVR-$revision.zip"
    url="https://codeload.github.com/$NOVR_REPO/zip/$revision"
    log "downloading HLA-NoVR $NOVR_BRANCH at $revision"
    curl -fL --retry 2 -o "$zip" "$url" || { say "Download failed: $url"; return 1; }
  fi

  sh "$installer" "$game" "$zip" || return 1
  [ -f "$game/novr/pak01_dir.vpk" ] || {
    say "The installer finished, but novr/pak01_dir.vpk is still missing."
    return 1
  }
  if [ -n "${revision:-}" ]; then
    log "installed HLA-NoVR $NOVR_BRANCH at $revision"
  fi
)

# --- choose ---------------------------------------------------------------
# 1. language, 2. what to start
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
if [ -z "$choice" ] && [ "${HLA_STARTER_LANGUAGE_ASKED:-0}" != 1 ]; then
  ask_language || { log "cancelled"; exit 0; }
fi
# The last choice comes first: kdialog pre-selects the first row, and its OK
# button sits where the language dialog had one, so a second Enter would
# otherwise start the other mode by accident. Without a remembered choice the
# mode that fits the installation is first (NoVR when the mod is there).
last=$(cat "$mode_file" 2>/dev/null || true)
[ "$last" = vr ] || last=novr
[ "$novr_ok" -eq 1 ] || last=vr

while [ -z "$choice" ]; do
  if [ "$novr_ok" -eq 1 ] && [ "$last" = novr ]; then
    set -- novr "Start without VR (HLA-NoVR)" vr "Start in VR (needs a headset)"
  else
    set -- vr "Start in VR (needs a headset)"
    if [ "$novr_ok" -eq 1 ]; then
      set -- "$@" novr "Start without VR (HLA-NoVR)"
    else
      set -- "$@" install "Install HLA-NoVR first"
    fi
  fi
  [ "$novr_ok" -eq 0 ] || set -- "$@" install "Update HLA-NoVR"
  [ "$fix_ok" -eq 1 ] || set -- "$@" fix "Apply the Steam fix (game stops on the Valve logo)"
  set -- "$@" quit "Do not start"
  answer=$(menu "How do you want to start? (language: $(lang_name "$lang"))" "$@") \
    || { log "cancelled"; exit 0; }
  case "$answer" in
    vr|novr|install|fix|quit) choice=$answer ;;
    *) log "unexpected selection: $answer"; exit 0 ;;
  esac
done
case "$choice" in vr|novr) remember "$choice" ;; esac

# start over with the same command; the state (fix/mod) is read again, so the
# menu after "install" or "fix" shows the new options. The language was
# already answered, so it is not asked a second time.
restart_with() {
  set -- "$cmd" "$exe"
  while IFS= read -r a; do
    set -- "$@" "$a"
  done < "$args"
  rm -f "$args"
  trap - EXIT
  HLA_STARTER_LANGUAGE_ASKED=1
  export HLA_STARTER_LANGUAGE_ASKED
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
    if [ "${HLA_STARTER_MODE:-}" = install ]; then exit 0; fi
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
  if [ "${HLA_STARTER_DRY_RUN:-0}" != 1 ]; then
    python3 "$script_dir/half-life-alyx-novr-subtitles.py" "$game" ||
      log "could not apply the NoVR patches"
  fi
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

log "mode=$choice novr=$novr_ok fix=$fix_ok lang=$lang save=$save"

# One line per start in a file of its own: the launcher's game log is
# overwritten by the next Play, and a report like "NoVR started the VR build"
# needs the command line that was really passed.
state_log="${XDG_CACHE_HOME:-$HOME/.cache}/ankergames-linux/starter.log"
if mkdir -p "${state_log%/*}" 2>/dev/null; then
  {
    printf '%s mode=%s lang=%s fix=%s novr=%s save=%s gameid=%s cmd=' \
      "$(date '+%Y-%m-%d %H:%M:%S')" "$choice" "$lang" "$fix_ok" "$novr_ok" \
      "$save" "${GAMEID:-}"
    for a in "$@"; do printf ' %s' "$a"; done
    printf '\n'
  } >> "$state_log" 2>/dev/null || true
fi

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
