#!/bin/sh
# vibegamepadctl installer.
#
# Installs the package into its own virtual environment and links the command
# into a bin directory on PATH. No root, no system Python packages touched.
#
#   ./install.sh                install or upgrade
#   ./install.sh --add-to-path  add the bin directory to ~/.bashrc PATH
#   ./install.sh --uninstall    remove the venv and the command
#
# Environment:
#   VIBEGAMEPADCTL_BIN_DIR   where to create the command link  (default: ~/.local/bin)
#   XDG_DATA_HOME            where to keep the venv           (default: ~/.local/share)

set -eu

PROG=vibegamepadctl
SRC_DIR=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
DATA_HOME=${XDG_DATA_HOME:-$HOME/.local/share}
APP_DIR=$DATA_HOME/$PROG
VENV=$APP_DIR/venv
BIN_DIR=${VIBEGAMEPADCTL_BIN_DIR:-$HOME/.local/bin}
LINK=$BIN_DIR/$PROG
RC_FILE=${VIBEGAMEPADCTL_RC_FILE:-$HOME/.bashrc}
RC_MARKER="# $PROG: local bin on PATH"

say() { printf '%s\n' "$*"; }
die() { printf '%s: %s\n' "$PROG" "$*" >&2; exit 1; }

usage() {
    cat <<'EOF'
Usage: ./install.sh [--add-to-path | --uninstall]

  (no option)   install or upgrade vibegamepadctl into an isolated venv and
                link the command into ~/.local/bin
  --add-to-path add BIN_DIR to PATH in ~/.bashrc (idempotent, guarded); use this
                when a new terminal says the command was not found
  --uninstall   remove the venv and the command link
  -h, --help    this help

Paths:
  venv     $XDG_DATA_HOME/vibegamepadctl/venv   (default ~/.local/share/vibegamepadctl/venv)
  command  $VIBEGAMEPADCTL_BIN_DIR/vibegamepadctl (default ~/.local/bin/vibegamepadctl)
  rc file  $VIBEGAMEPADCTL_RC_FILE               (default ~/.bashrc)

Device access is separate; see "Permissions" in README.md.
EOF
}

do_uninstall() {
    removed=0
    if [ -L "$LINK" ]; then
        target=$(readlink "$LINK" || true)
        case $target in
            "$VENV"/*)
                rm -f "$LINK"
                say "removed $LINK"
                removed=1
                ;;
            *)
                say "kept $LINK (it does not point into $VENV)"
                ;;
        esac
    elif [ -e "$LINK" ]; then
        say "kept $LINK (not a symlink)"
    fi

    if [ -d "$VENV" ]; then
        rm -rf "$VENV"
        say "removed $VENV"
        removed=1
    fi

    rmdir "$APP_DIR" 2>/dev/null || true

    if [ "$removed" -eq 0 ]; then
        say "nothing to uninstall"
    fi
    say "note: a udev rule you added under /etc/udev/rules.d is left in place."
}

add_to_path() {
    if grep -qF "$RC_MARKER" "$RC_FILE" 2>/dev/null; then
        say "PATH already configured in $RC_FILE"
        return 0
    fi
    [ -e "$RC_FILE" ] || : > "$RC_FILE"

    # Write $HOME/... when possible so the line survives a moved home directory.
    shown=$BIN_DIR
    case $shown in
        "$HOME"/*) shown='$HOME'"${shown#"$HOME"}" ;;
    esac

    {
        printf '\n%s\n' "$RC_MARKER"
        printf 'case ":$PATH:" in *":%s:"*) ;; *) export PATH="%s:$PATH" ;; esac\n' \
            "$shown" "$shown"
    } >> "$RC_FILE"
    say "added $BIN_DIR to PATH in $RC_FILE"
    say "open a new terminal (or run: . $RC_FILE) to pick it up"
}

do_install() {
    [ -f "$SRC_DIR/pyproject.toml" ] ||
        die "run this from the source checkout (no pyproject.toml next to $0)"
    command -v python3 >/dev/null 2>&1 || die "python3 is required"
    python3 -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 8) else 1)' ||
        die "python3 3.8 or newer is required"

    mkdir -p "$APP_DIR" "$BIN_DIR"

    if [ ! -x "$VENV/bin/python" ]; then
        say "creating virtual environment: $VENV"
        python3 -m venv "$VENV" ||
            die "could not create a venv (on Arch/Fedora the venv module may need installing)"
    fi

    say "installing from $SRC_DIR"
    "$VENV/bin/python" -m pip install --quiet --disable-pip-version-check \
        --no-input --upgrade --force-reinstall --no-deps "$SRC_DIR" ||
        die "pip install failed; if you are offline, retry when the package index is reachable"

    ln -sfn "$VENV/bin/$PROG" "$LINK"
    installed=$("$LINK" --version 2>/dev/null || echo "$PROG")
    say "installed $installed"
    say "  command  $LINK"
    say "  venv     $VENV"

    case ":$PATH:" in
        *":$BIN_DIR:"*) ;;
        *)
            say ""
            say "$BIN_DIR is not on this shell's PATH. Either add this to your shell profile:"
            say "    export PATH=\"$BIN_DIR:\$PATH\""
            say "or let the installer do it: ./install.sh --add-to-path"
            ;;
    esac

    say ""
    say "next:  $PROG list"
    say "If a device shows [no read permission], either run"
    say "    sudo usermod -aG input \"\$USER\"    # then log out and back in"
    say "or add the udev rule from README.md (Permissions) and reload udev."
}

case ${1:-} in
    "")             do_install ;;
    --add-to-path)  add_to_path ;;
    --uninstall)    do_uninstall ;;
    -h|--help)      usage ;;
    *)              usage >&2; exit 2 ;;
esac
