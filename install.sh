#!/bin/sh
# Install Voice Companion for your user, or remove it again.
#
#   ./install.sh                     install; asks before it adds the Quick Action
#   ./install.sh --quick-action      install and add the Quick Action
#   ./install.sh --no-quick-action   install without it
#   ./install.sh --uninstall         remove what this script installed
#   ./install.sh --uninstall --keep-data
#                                    remove it but keep your settings and any
#                                    voices you downloaded
#
# It copies the engine to ~/.voice-companion/engine and writes the `vc` command
# at ~/.voice-companion/bin/vc. It changes no setting of your Mac, adds nothing
# to your PATH and makes no sound. Set VC_HOME to use another folder.
set -eu

SRC=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
OS=$(uname -s)
if [ -z "${VC_HOME:-}" ]; then
    [ -n "${HOME:-}" ] || { echo "Neither VC_HOME nor HOME is set." >&2; exit 1; }
    VC_HOME="$HOME/.voice-companion"
fi
export VC_HOME
ENGINE="$VC_HOME/engine"

MODE=install
QUICK=ask
KEEP=no

usage() {
    cat <<'TEXT'
Install Voice Companion for your user, or remove it again.

  ./install.sh                     install; asks before it adds the Quick Action
  ./install.sh --quick-action      install and add the Quick Action
  ./install.sh --no-quick-action   install without it
  ./install.sh --uninstall         remove what this script installed
  ./install.sh --uninstall --keep-data
                                   remove it but keep your settings and any
                                   voices you downloaded

It copies the engine to ~/.voice-companion/engine and writes the `vc` command at
~/.voice-companion/bin/vc. It changes no setting of your Mac, adds nothing to
your PATH and makes no sound. Set VC_HOME to use another folder.
TEXT
}

note() {
    printf '%s\n' "$*"
}

fail() {
    printf '%s\n' "$*" >&2
    exit 1
}

while [ $# -gt 0 ]; do
    case "$1" in
        --uninstall) MODE=uninstall ;;
        --quick-action) QUICK=yes ;;
        --no-quick-action) QUICK=no ;;
        --keep-data) KEEP=yes ;;
        -h|--help) usage; exit 0 ;;
        *) printf 'Unknown option: %s\n\n' "$1" >&2; usage >&2; exit 2 ;;
    esac
    shift
done

# Run something of the installed engine. A failure is not the end of the job.
vc() {
    sh "$ENGINE/bin/vc" "$@"
}

# The folder of a plugin that carries its own copy and says it is installed.
plugin_folder() {
    folder=$(cat "$VC_HOME/plugin-root" 2>/dev/null || true)
    if [ -n "$folder" ] && [ -f "$folder/bin/vc" ]; then
        printf '%s' "$folder"
    fi
}

install() {
    case "$OS" in
        Darwin|Linux) ;;
        *) fail "Voice Companion runs on macOS and Linux." ;;
    esac
    [ -f "$SRC/voice_companion/state.py" ] && [ -f "$SRC/bin/vc" ] && [ -d "$SRC/native" ] \
        || fail "Run this script from the Voice Companion folder, next to voice_companion/ and bin/."
    [ "$SRC" != "$ENGINE" ] || fail "This is the installed copy. Run install.sh from the folder you downloaded."
    ok=$(sh "$SRC/bin/vc-python" -c 'import sys; print(sys.version_info >= (3, 8))' 2>/dev/null || true)
    if [ "$OS" = Darwin ]; then
        [ "$ok" = True ] || fail "Python 3.8 or newer is needed. Install the Command Line Tools with: xcode-select --install"
    else
        [ "$ok" = True ] || fail "Python 3.8 or newer is needed. Install it with your package manager (for example, the python3 package)."
    fi

    mkdir -p "$VC_HOME"
    chmod 700 "$VC_HOME"
    stage="$ENGINE.new"
    rm -rf "$stage"
    mkdir -p "$stage"
    tar -C "$SRC" --exclude __pycache__ --exclude '*.pyc' --exclude .DS_Store \
        -cf - voice_companion bin native LICENSE | tar -C "$stage" -xf -
    [ -f "$stage/voice_companion/state.py" ] && [ -f "$stage/bin/vc" ] || { rm -rf "$stage"; fail "Copying the engine failed."; }

    if [ -f "$ENGINE/bin/vc" ]; then
        # An update. What runs the old code finishes its reading and leaves; the
        # next reading starts on the new code. Helpers of other copies stay.
        vc helpers retire --root "$ENGINE" >/dev/null 2>&1 || true
        rm -rf "$ENGINE.old"
        mv "$ENGINE" "$ENGINE.old"
    fi
    mv "$stage" "$ENGINE"
    rm -rf "$ENGINE.old"

    sh "$ENGINE/bin/vc-python" -c '
import sys
sys.path.insert(0, sys.argv[1])
from voice_companion import state
state.ensure_cli_shim()
' "$ENGINE"
    version=$(sh "$ENGINE/bin/vc-python" -c '
import sys
sys.path.insert(0, sys.argv[1])
import voice_companion
print(voice_companion.__version__)
' "$ENGINE")
    note "Installed Voice Companion $version in $ENGINE."
    note "The command is $VC_HOME/bin/vc. Try: $VC_HOME/bin/vc help"

    if [ "$QUICK" = ask ]; then
        QUICK=no
        if [ "$OS" = Darwin ] && [ -t 0 ] && [ -t 1 ]; then
            printf 'Add "Read with Voice Companion" to the Services menu of every app? [y/N] '
            read -r answer || answer=n
            case "$answer" in [yY]*) QUICK=yes ;; esac
        fi
    fi
    if [ "$QUICK" = yes ]; then
        vc setup quick-action || note "The Quick Action could not be added."
        note ""
        note "To give it a key: open System Settings, Keyboard, Keyboard Shortcuts, Services,"
        note "then Text, and set a key for \"Read with Voice Companion\". This script never"
        note "changes a keyboard setting for you."
    elif [ "$OS" = Darwin ]; then
        note ""
        note "To read selected text in any app, add the Quick Action later:"
        note "  $VC_HOME/bin/vc setup quick-action"
    fi
    note ""
    note "To type just vc, add this line to your shell profile; this script leaves your PATH alone:"
    note "  export PATH=\"$VC_HOME/bin:\$PATH\""
    if [ "$OS" = Darwin ]; then
        note "Siri voices and the media keys: $VC_HOME/bin/vc setup. A neural voice: $VC_HOME/bin/vc setup kokoro."
    else
        note "Nothing is heard until a voice is installed. Choose one:"
        note "  $VC_HOME/bin/vc setup piper     (neural, fast)"
        note "  $VC_HOME/bin/vc setup kokoro    (neural, larger)"
        note "  $VC_HOME/bin/vc setup espeak    (small, robotic; needs the espeak-ng program)"
    fi
    note "To remove it again: ./install.sh --uninstall"
}

uninstall() {
    if [ ! -f "$ENGINE/voice_companion/state.py" ]; then
        note "No standalone Voice Companion is installed in $VC_HOME."
        exit 0
    fi
    case "$VC_HOME" in
        ""|/|"${HOME:-/}"|"${HOME:-/}/") fail "Refusing to remove $VC_HOME." ;;
    esac
    plugin=$(plugin_folder)

    # What runs stops, so nothing is left running from files that go. While a plugin's copy is there, only what
    # runs this copy stops. With none, everything that runs stops, whichever copy started it: a plugin that was
    # removed first leaves its controllers and a voice server behind, and once the folder is gone nothing can
    # reach them any more.
    if [ -n "$plugin" ]; then
        vc helpers stop --root "$ENGINE" >/dev/null 2>&1 || true
    else
        vc helpers stop || true
        vc setup quick-action --remove >/dev/null 2>&1 || true
    fi
    rm -rf "$ENGINE" "$ENGINE.new" "$ENGINE.old"

    if [ -n "$plugin" ]; then
        note "Removed the standalone reader from $VC_HOME."
        note "A plugin that carries its own copy of Voice Companion still uses that folder, in $plugin."
        note "So the \`vc\` command and the Quick Action, if you added it, stay and are answered by"
        note "that copy, and your settings and downloads stay too."
        note "Remove the Quick Action with: $VC_HOME/bin/vc setup quick-action --remove"
        exit 0
    fi
    if [ "$KEEP" = yes ]; then
        for entry in "$VC_HOME"/* "$VC_HOME"/.[!.]*; do
            [ -e "$entry" ] || continue
            case "${entry##*/}" in
                config.json|venv|engines) ;;
                *) rm -rf "$entry" ;;
            esac
        done
        note "Removed Voice Companion. Kept $VC_HOME/config.json and any voices and Python"
        note "environment in $VC_HOME. Delete that folder when you do not need them."
    else
        rm -rf "$VC_HOME"
        note "Removed Voice Companion and $VC_HOME, with your settings and any voices you downloaded."
    fi
    if [ "$OS" = Darwin ]; then
        note "No setting of your Mac was changed, keyboard shortcuts included."
    else
        note "No setting of your machine was changed, keyboard shortcuts included."
    fi
}

if [ "$MODE" = uninstall ]; then
    uninstall
else
    install
fi
