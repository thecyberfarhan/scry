#!/usr/bin/env sh
# kiddekit mobile/desktop bootstrap.
# Installs the only two things it needs (python3 + tmux), so you can run the
# whole control panel from a phone in Termux with no computer. The toolkit
# itself is pure standard-library Python and runs straight from this clone,
# so there is nothing to pip-install and no PEP 668 / externally-managed pain.
#
# Usage:  sh scripts/mobile-setup.sh   (then: sh scripts/mobile-up.sh)
set -eu

say() { printf '\033[1;33m[kiddekit]\033[0m %s\n' "$1"; }
err() { printf '\033[1;31m[kiddekit]\033[0m %s\n' "$1" >&2; }

# ---- pick a package manager -------------------------------------------------
if [ -n "${PREFIX:-}" ] && command -v pkg >/dev/null 2>&1; then
  PM="termux"; INSTALL="pkg install -y"
elif command -v pacman >/dev/null 2>&1; then
  PM="pacman"; INSTALL="sudo pacman -S --needed --noconfirm"
elif command -v apt-get >/dev/null 2>&1; then
  PM="apt";    INSTALL="sudo apt-get install -y"
elif command -v brew >/dev/null 2>&1; then
  PM="brew";   INSTALL="brew install"
else
  PM="none";   INSTALL=""
fi
say "package manager: $PM"

ensure() { # ensure <command> <package>
  if command -v "$1" >/dev/null 2>&1; then
    say "$1 already present"
    return 0
  fi
  if [ "$PM" = none ]; then
    err "could not detect a package manager; please install '$2' yourself"
    return 1
  fi
  say "installing $2"
  # shellcheck disable=SC2086
  $INSTALL "$2"
}

ensure python3 python || ensure python python
ensure tmux tmux
command -v git >/dev/null 2>&1 || ensure git git

PYV="$(python3 -c 'import sys;print("%d.%d"%sys.version_info[:2])' 2>/dev/null || echo "?")"
say "python $PYV, tmux $(tmux -V 2>/dev/null | awk '{print $2}')"

case "$PYV" in
  3.1[0-9]|3.[2-9][0-9]) : ;;
  *) err "kiddekit needs Python 3.10+. Found $PYV. Update python and re-run." ;;
esac

say "ready. start the control panel with:  sh scripts/mobile-up.sh"
