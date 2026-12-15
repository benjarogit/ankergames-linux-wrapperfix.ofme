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
#        NoVR start    adds -novr -vsync +vr_enable_fake_vr 1 and applies the
#                      NoVR patches
#        Install NoVR  installs the current Steam Deck/Linux branch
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

log() { printf '[half-life-alyx-starter] %s\n' "$*" >&2; }
die() { log "error: $*"; exit 1; }

# The launcher supplies the runner and executable before the game arguments.
[ $# -ge 2 ] || { log "unexpected call with $# arguments"; exit 2; }
cmd=$1
exe=$2
case "${exe##*/}" in
  hlvr.exe|HLVR.EXE) ;;
  *) shift 2; exec "$cmd" "$exe" "$@" ;;
esac

strip_anker_appimage_paths() {
  rest=$1
  paths=
  while [ -n "$rest" ]; do
    entry=${rest%%:*}
    case "$entry" in
      ''|*/.mount_Anker*) ;;
      *) paths="${paths:+$paths:}$entry" ;;
    esac
    [ "$entry" != "$rest" ] || break
    rest=${rest#*:}
  done
  printf '%s' "$paths"
}

# Keep host dialog tools, Python and UMU off the AppImage's bundled libraries.
# Other search paths and the desktop session are passed through as supplied.
case "${APPDIR:-}:${LD_LIBRARY_PATH:-}:${PATH:-}" in
  */.mount_Anker*)
    for path_var in PATH LD_LIBRARY_PATH PYTHONPATH PYTHONHOME PERLLIB \
                    QT_PLUGIN_PATH QT_QPA_PLATFORM_PLUGIN_PATH GTK_PATH GTK_DATA_PREFIX \
                    GTK_EXE_PREFIX GIO_MODULE_DIR GIO_EXTRA_MODULES GSETTINGS_SCHEMA_DIR \
                    XDG_DATA_DIRS XDG_CONFIG_DIRS; do
      # The variable name comes from the fixed list above.
      eval 'path_value=${'"$path_var"'-}'
      case "$path_value" in
        */.mount_Anker*)
          clean_path=$(strip_anker_appimage_paths "$path_value")
          if [ -n "$clean_path" ]; then
            export "$path_var=$clean_path"
          else
            unset "$path_var"
          fi
          ;;
      esac
    done
    export PATH="${PATH:-/usr/local/bin:/usr/bin:/bin}"
    case "${APPDIR:-}" in */.mount_Anker*) unset APPDIR APPIMAGE ;; esac
    ;;
esac

GBE_DLL_SHA256=70d9826a402d3a78b0c07e9f7ea7c6832468a1113013f31ea570fccaa5445ea9
FIX_RELEASE=20
NOVR_REPO="HLANoVR/HLA-NoVR"
NOVR_BRANCH="steam_deck"
# Enable captions on startup. The patched NoVR script positions the extra
# world-space panel offscreen when it initializes each map.
NOVR_FLAGS=${HLA_STARTER_NOVR_FLAGS:--novr -vsync -console +con_enable 1 +vr_enable_fake_vr 1 +cc_subtitles 1 +closecaption 1 +hlvr_closed_caption_type 1 +cc_spectator_only 1}
cache="${XDG_CACHE_HOME:-$HOME/.cache}/ankergames-linux"
mode_file="${XDG_CONFIG_HOME:-$HOME/.config}/ankergames-linux/half-life-alyx-mode"
update_root="${XDG_DATA_HOME:-$HOME/.local/share}/ankergames-linux"
script_dir=$(cd "$(dirname "$0")" && pwd)
starter_helper="$script_dir/half-life-alyx-novr-subtitles.py"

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
[ -f "$icon" ] || icon="$update_root/anker-launcher.png"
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

check_updates=0
case "$script_dir" in
  "$update_root"|"$update_root"/alyx-releases/alyx-linux-v*)
    check_updates=1
    active_starter=$(python3 "$starter_helper" --active-fix-starter "$update_root" "$FIX_RELEASE") || active_starter=
    if [ -n "$active_starter" ]; then exec "$active_starter" "$@"; fi
    ;;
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

mod_text() {
  if [ "$lang" = german ]; then printf '%s' "$1"; else printf '%s' "$2"; fi
}

close_progress() {
  if [ -n "$progress_service" ]; then
    "$dbus" "$progress_service" "$progress_object" close >/dev/null 2>&1 || true
    progress_service=
  elif [ -n "$progress_pid" ]; then
    exec 3>&-
    kill "$progress_pid" 2>/dev/null || true
    wait "$progress_pid" 2>/dev/null || true
    progress_pid=
  fi
}

start_progress() {
  [ "$interactive" -eq 1 ] || return 0
  dbus=$(command -v qdbus6 || command -v qdbus || command -v qdbus-qt5 || true)
  if [ -n "$dbus" ] && command -v kdialog >/dev/null 2>&1; then
    if progress_ref=$(kdialog_dialog --progressbar "$1" 0 2>/dev/null); then
      read -r progress_service progress_object <<EOF
$progress_ref
EOF
      [ -n "$progress_object" ] && return 0
      progress_service=
    fi
  fi
  if command -v zenity >/dev/null 2>&1 && mkfifo "$work/progress"; then
    exec 3<>"$work/progress"
    zenity --progress --title="Half-Life: Alyx" --text="$1" \
      --pulsate --no-cancel --width=440 <"$work/progress" 3>&- >/dev/null 2>&1 &
    progress_pid=$!
  elif command -v kdialog >/dev/null 2>&1; then
    kdialog_dialog --passivepopup "$1" 8 >/dev/null 2>&1 || true
  fi
}

progress() {
  log "$1"
  if [ -n "$progress_service" ]; then
    "$dbus" "$progress_service" "$progress_object" setLabelText "$1" >/dev/null 2>&1 || true
  elif [ -n "$progress_pid" ]; then
    printf '# %s\n' "$1" >&3
  fi
}

run_install() (
  installer="$script_dir/install-half-life-alyx-novr.sh"
  if [ ! -f "$installer" ]; then
    say "$(mod_text 'Der HLA-NoVR-Installer fehlt.' 'The HLA-NoVR installer is missing.')
$installer"
    return 1
  fi

  interactive=1
  [ "${HLA_STARTER_MODE:-}" != install ] || interactive=0
  zip=${HLA_STARTER_ZIP:-}
  if [ "$interactive" -eq 1 ] && [ -z "$zip" ]; then
    confirm "$(mod_text 'Aktuellen HLA-NoVR-Build für Linux von GitHub herunterladen und installieren?' \
      'Download and install the current HLA-NoVR Linux build from GitHub?')" || return 2
  fi

  work=$(mktemp -d "${TMPDIR:-/tmp}/hla-novr-download.XXXXXX") || {
    say "$(mod_text 'Der temporäre Ordner für HLA-NoVR konnte nicht erstellt werden.' \
      'Could not create a temporary folder for HLA-NoVR.')"
    return 1
  }
  progress_service=
  progress_object=
  progress_pid=

  cleanup_install() {
    close_progress
    rm -rf -- "$work"
  }
  trap cleanup_install EXIT
  trap 'exit 1' HUP INT TERM

  install_error() {
    close_progress
    say "$1"
    return 1
  }

  revision=
  if [ -z "$zip" ]; then
    checking=$(mod_text 'Aktuellen HLA-NoVR-Build prüfen …' 'Checking the current HLA-NoVR build…')
    start_progress "$checking"
    progress "$checking"
    command -v curl >/dev/null 2>&1 || {
      install_error "$(mod_text 'Für den Mod-Download wird curl benötigt.' 'curl is required to download the mod.')"
      return 1
    }
    if ! branch=$(curl -fsSL --connect-timeout 10 --max-time 30 --retry 2 -H 'Cache-Control: no-cache' \
      "https://api.github.com/repos/$NOVR_REPO/branches/$NOVR_BRANCH"); then
      install_error "$(mod_text 'Der aktuelle HLA-NoVR-Build konnte auf GitHub nicht abgefragt werden.' \
        'Could not check the current HLA-NoVR build on GitHub.')"
      return 1
    fi
    if ! revision=$(printf '%s' "$branch" | python3 -c '
import json, re, sys
revision = json.load(sys.stdin)["commit"]["sha"]
if not re.fullmatch(r"[0-9a-f]{40}", revision):
    sys.exit("Invalid HLA-NoVR revision")
print(revision)
'); then
      install_error "$(mod_text 'GitHub hat keine gültige HLA-NoVR-Version zurückgegeben.' \
        'GitHub did not return a valid HLA-NoVR revision.')"
      return 1
    fi
    zip="$work/HLA-NoVR-$revision.zip"
    url="https://codeload.github.com/$NOVR_REPO/zip/$revision"
    log "downloading HLA-NoVR $NOVR_BRANCH at $revision"
    progress "$(mod_text 'HLA-NoVR von GitHub herunterladen …' 'Downloading HLA-NoVR from GitHub…')"
    if ! curl -fsSL --connect-timeout 10 --max-time 240 --retry 2 -o "$zip" "$url"; then
      install_error "$(mod_text 'Der HLA-NoVR-Download ist fehlgeschlagen.' 'The HLA-NoVR download failed.')
$url"
      return 1
    fi
  else
    start_progress "$(mod_text 'HLA-NoVR aus dem gewählten Archiv installieren …' 'Installing HLA-NoVR from the selected archive…')"
  fi

  progress "$(mod_text 'HLA-NoVR entpacken und installieren …' 'Extracting and installing HLA-NoVR…')"
  if ! sh "$installer" "$game" "$zip" || [ ! -f "$game/novr/pak01_dir.vpk" ]; then
    install_error "$(mod_text 'HLA-NoVR konnte nicht installiert werden. Prüfe das AnkerGames-Startprotokoll.' \
      'HLA-NoVR could not be installed. Check the AnkerGames launch log.')"
    return 1
  fi
  close_progress
  [ -z "$revision" ] || log "installed HLA-NoVR $NOVR_BRANCH at $revision"
  if [ "$interactive" -eq 1 ]; then
    say "$(mod_text 'HLA-NoVR ist installiert. Wähle jetzt „Start without VR (HLA-NoVR)“.' \
      'HLA-NoVR is installed. Choose “Start without VR (HLA-NoVR)” to play.')"
  fi
)

# start over with the same command; the state (fix/mod) is read again, so the
# menu after "install" or "fix" shows the new options. The language was
# already answered, so it is not asked a second time.
restart_with() {
  next_starter=${1:-$0}
  set -- "$cmd" "$exe"
  while IFS= read -r a; do
    set -- "$@" "$a"
  done < "$args"
  rm -f "$args"
  trap - EXIT
  HLA_STARTER_LANGUAGE_ASKED=1
  export HLA_STARTER_LANGUAGE_ASKED
  exec "$next_starter" "$@"
}

run_fix_update() (
  work=$(mktemp -d "${TMPDIR:-/tmp}/hla-fix-update.XXXXXX") || return 1
  interactive=1
  progress_service=
  progress_object=
  progress_pid=
  trap 'close_progress; rm -rf -- "$work"' EXIT
  trap 'exit 1' HUP INT TERM
  message=$(mod_text "Linux-Fix $1 wird heruntergeladen und geprüft …" \
    "Downloading and verifying Linux fix $1…")
  start_progress "$message"
  progress "$message"
  python3 "$starter_helper" --install-fix-update "$update_root" "$@"
)

offer_fix_update() {
  candidate=$(python3 "$starter_helper" --check-fix-update "$cache" "$FIX_RELEASE" 2>/dev/null) || return 0
  [ -n "$candidate" ] || return 0
  IFS=' ' read -r tag checksum size <<EOF
$candidate
EOF
  label="v${tag#alyx-linux-v}"
  confirm "$(mod_text \
    "Linux-Fix $label ist verfügbar. Du verwendest v$FIX_RELEASE. Update installieren?" \
    "Linux fix $label is available. You are using v$FIX_RELEASE. Install the update?")" || return 0
  if updated_starter=$(run_fix_update "$tag" "$checksum" "$size"); then
    say "$(mod_text "Linux-Fix $label ist installiert." "Linux fix $label is installed.")" || true
    restart_with "$updated_starter"
  fi
  say "$(mod_text \
    "Das Update konnte nicht installiert werden. Du kannst mit v$FIX_RELEASE weiterspielen." \
    "The update could not be installed. You can continue with v$FIX_RELEASE.")" || true
}

# --- choose ---------------------------------------------------------------
# The managed NoVR launcher owns its language selector. Other launch modes
# keep the original language dialog and native starter behavior.
community_launcher=${HLA_ANKER_LAUNCHER-"$script_dir/HLA-NoVR-Launcher-Linux"}
managed_settings="$script_dir/half-life-alyx-managed-settings.py"
# Script-only automatic updates reuse the installed launcher pair.
if [ "$script_dir" != "$update_root" ] && [ -z "${HLA_ANKER_LAUNCHER+x}" ] \
  && [ ! -f "$managed_settings" ] && [ -x "$update_root/HLA-NoVR-Launcher-Linux" ] \
  && [ -f "$update_root/half-life-alyx-managed-settings.py" ]; then
  community_launcher="$update_root/HLA-NoVR-Launcher-Linux"
  managed_settings="$update_root/half-life-alyx-managed-settings.py"
fi
defer_language=0
case "$community_launcher" in
  /*)
    if [ "$novr_ok" -eq 1 ] && [ -f "$community_launcher" ] && [ -x "$community_launcher" ] \
      && [ -f "$managed_settings" ] && [ "${HLA_ANKER_LAUNCHER_CHILD:-0}" != 1 ] \
      && [ "${HLA_STARTER_DRY_RUN:-0}" != 1 ]; then
      defer_language=1
    fi
    ;;
esac
choice=${HLA_STARTER_MODE:-}
original_language_prompt=0
if [ -z "$choice" ] && [ "${HLA_STARTER_LANGUAGE_ASKED:-0}" != 1 ]; then
  original_language_prompt=1
fi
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
if [ -z "$choice" ] && [ "$original_language_prompt" -eq 1 ] && [ "$defer_language" -eq 0 ]; then
  ask_language || { log "cancelled"; exit 0; }
fi
if [ "$check_updates" -eq 1 ] && [ -z "$choice" ] && [ "${HLA_STARTER_DRY_RUN:-0}" != 1 ]; then
  offer_fix_update
fi
# The last choice comes first: kdialog pre-selects the first row, and its OK
# button sits where the language dialog had one, so a second Enter would
# otherwise start the other mode by accident. Without a remembered choice the
# mode that fits the installation is first (NoVR when the mod is there).
last=$(cat "$mode_file" 2>/dev/null || true)
[ "$last" = vr ] || last=novr
[ "$novr_ok" -eq 1 ] || last=vr

if [ "$original_language_prompt" -eq 1 ] && [ "$defer_language" -eq 1 ] && [ "$fix_ok" -eq 1 ]; then
  choice=novr
  export HLA_ANKER_LAST_MODE="$last"
fi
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
  if [ "$novr_ok" -eq 1 ] && [ -n "$community_launcher" ] && [ -x "$community_launcher" ]; then
    set -- "$@" novr-direct "$(mod_text 'Ohne VR direkt starten (ohne NoVR-Launcher)' 'Start without VR directly (without NoVR Launcher)')"
  fi
  [ "$fix_ok" -eq 1 ] || set -- "$@" fix "Apply the Steam fix (game stops on the Valve logo)"
  set -- "$@" quit "Do not start"
  answer=$(menu "How do you want to start? (language: $(lang_name "$lang"))" "$@") \
    || { log "cancelled"; exit 0; }
  case "$answer" in
    novr-direct) choice=novr; HLA_ANKER_LAUNCHER_CHILD=1 ;;
    vr|novr|install|fix|quit) choice=$answer ;;
    *) log "unexpected selection: $answer"; exit 0 ;;
  esac
done
if [ "$defer_language" -eq 1 ] && [ "$original_language_prompt" -eq 1 ]; then
  case "$choice:${HLA_ANKER_LAUNCHER_CHILD:-0}" in
    novr:0|none:*|quit:*) ;;
    *) ask_language || { log "cancelled"; exit 0; } ;;
  esac
fi
case "$choice:$defer_language:${HLA_ANKER_LAUNCHER_CHILD:-0}" in
  vr:*|novr:0:*|novr:*:1) remember "$choice" ;;
esac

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
    install_status=0
    run_install || install_status=$?
    if [ "${HLA_STARTER_MODE:-}" = install ]; then exit "$install_status"; fi
    restart_with
    ;;
esac

# Optional managed NoVR UI: hand back the original runner, executable and
# arguments; this starter remains the only component applying Anker patches.
if [ "$choice" = novr ] && [ "$novr_ok" -eq 1 ] \
  && [ "${HLA_ANKER_LAUNCHER_CHILD:-0}" != 1 ] \
  && [ "${HLA_STARTER_DRY_RUN:-0}" != 1 ]; then
  case "$community_launcher" in
    /*)
      if [ -f "$community_launcher" ] && [ -x "$community_launcher" ]; then
        set -- "$cmd" "$exe"
        while IFS= read -r a; do
          set -- "$@" "$a"
        done < "$args"
        rm -f "$args"
        trap - EXIT
        exec "$community_launcher" -- --ankergames "$script_dir/${0##*/}" "$@"
      fi
      log "managed NoVR launcher unavailable; using the existing starter"
      ;;
  esac
fi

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
    python3 "$starter_helper" "$game" ||
      log "could not apply the NoVR patches"
  fi
fi
if [ "${HLA_ANKER_MANAGED_SETTINGS:-0}" = 1 ] \
  && [ "${HLA_ANKER_LAUNCHER_CHILD:-0}" = 1 ] \
  && [ "${HLA_STARTER_DRY_RUN:-0}" != 1 ]; then
  picked=${HLA_ANKER_GAME_LANGUAGE:-}
  if [ -n "$picked" ]; then
    is_language "$picked" || die "unsupported managed game language"
  fi
  if [ "$choice" = novr ] && [ -n "${HLA_ANKER_BINDINGS_JSON:-}" ] && [ "$HLA_ANKER_BINDINGS_JSON" != '{}' ]; then
    [ -f "$managed_settings" ] || die "managed NoVR settings helper is missing"
    python3 "$managed_settings" "$game" || die "NoVR key settings were not applied"
  fi
  if [ -n "$picked" ] && [ "$picked" != "$lang" ]; then
    write_language "$picked" || die "could not set game language"
    lang=$picked
  fi
fi
if [ "$choice" = novr ]; then
  # shellcheck disable=SC2086
  set -- "$@" $NOVR_FLAGS
  # Let the compositor keep the desktop mode across Show Desktop / restore.
  # Respect explicit launch options and players using a window.
  if [ "${XDG_SESSION_TYPE:-}" = wayland ] && grep -Eq \
      '"setting\.fullscreen"[[:space:]]+"1"' "$game/hlvr/cfg/video.txt" 2>/dev/null; then
    explicit_display=0
    for argument do
      case "$argument" in
        -fullscreen|-full|-windowed|-window|-sw|-startwindowed|-coop_fullscreen|-noborder|-border|-w|-width|-h|-height|-sdl_displayindex)
          explicit_display=1; break ;;
      esac
    done
    if [ "$explicit_display" -eq 0 ]; then
      # Use the dimensions Wine sees in XWayland. A stale exclusive
      # resolution otherwise leaves a smaller surface on desktop restore.
      monitor=$(LC_ALL=C xrandr --listactivemonitors 2>/dev/null | awk '
        $1 == "Monitors:" { count = $2 }
        $1 ~ /^[0-9]+:$/ && count == 1 {
          if (split($3, d, /[x\/+-]/) >= 4 &&
              d[1] ~ /^[1-9][0-9]*$/ && d[3] ~ /^[1-9][0-9]*$/)
            print d[1] "x" d[3]
          exit
        }')
      if [ -n "$monitor" ]; then
        set -- "$@" -windowed -noborder -w "${monitor%x*}" -h "${monitor#*x}"
      else
        set -- "$@" -coop_fullscreen
      fi
      # KWin already handles Show Desktop. Avoid an additional SDL minimize
      # while Wine releases and reacquires relative mouse input on focus.
      : "${SDL_VIDEO_MINIMIZE_ON_FOCUS_LOSS=0}"
      export SDL_VIDEO_MINIMIZE_ON_FOCUS_LOSS
    fi
  fi
  # VScript can read command-line switches without altering the game's language.
  [ "$lang" != german ] || set -- "$@" -ankergames-german

  hud_size=$(cat "${mode_file%/*}/half-life-alyx-hud-size" 2>/dev/null || true)
  case "$hud_size" in
    [5-9][0-9]|1[0-4][0-9]|150)
      for argument do
        if [ "$argument" = +hlvr_spectator_hud_size ]; then
          hud_size=
          break
        fi
      done
      [ -z "$hud_size" ] || set -- "$@" +hlvr_spectator_hud_size "$hud_size"
      ;;
  esac

  # Some Linux audio setups need SDL. Keep this opt-in and honor any audio
  # backend already selected in AnkerGames or HLA_STARTER_NOVR_FLAGS.
  if [ "$(cat "${mode_file%/*}/half-life-alyx-audio" 2>/dev/null || true)" = sdl ]; then
    audio_selected=0
    for argument do
      case "$argument" in
        -sdlaudio|-directsound|-windowsaudio|-xaudio|-nosound) audio_selected=1; break ;;
      esac
    done
    [ "$audio_selected" -eq 1 ] || set -- "$@" -sdlaudio
  fi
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

if [ -n "$prefix" ]; then
  # shellcheck disable=SC2086
  set -- $prefix "$@"
fi
if [ "$choice" = novr ]; then
  set -- python3 "$starter_helper" --launch-novr "$game" "$@"
fi
if [ "${HLA_STARTER_DRY_RUN:-0}" = 1 ]; then
  printf 'command:'
  for a in "$@"; do printf ' [%s]' "$a"; done
  printf '\n'
  exit 0
fi
exec "$@"
