#!/usr/bin/env sh
# Launch the kiddekit control panel inside a detached tmux session, so it keeps
# running when you switch apps on your phone. The dashboard binds loopback only;
# open it in this device's own browser. Attacks you launch from it can bind the
# LAN (host = lan) so another device on the same network can reach the lure.
#
# Usage:  sh scripts/mobile-up.sh [port]      (default port 8787)
set -eu

HERE="$(cd "$(dirname "$0")/.." && pwd)"
PORT="${1:-8787}"
WS="$HERE/kiddekit-workspace"

command -v tmux >/dev/null 2>&1 || { echo "tmux not found; run: sh scripts/mobile-setup.sh" >&2; exit 1; }
command -v python3 >/dev/null 2>&1 || { echo "python3 not found; run: sh scripts/mobile-setup.sh" >&2; exit 1; }

cd "$HERE"

# One-time terms acceptance, in the foreground, so the detached session does not
# block waiting on the prompt. Mirrors the notice the CLI shows on first run.
if [ ! -f "$WS/.terms-accepted" ]; then
  mkdir -p "$WS"
  cat <<'EOF'

kiddekit - terms of use
-----------------------
This toolkit captures location, device, camera, microphone, and credentials
from a browser, for AUTHORIZED security testing and training only. It binds to
loopback/LAN and does not tunnel. By continuing you confirm you will use it
only against systems and people you are authorized to test.

EOF
  printf "Type 'y' to accept and continue: "
  read -r ans
  case "$ans" in
    y|Y) echo accepted > "$WS/.terms-accepted" ;;
    *) echo "not accepted; exiting."; exit 1 ;;
  esac
fi

# (Re)start the session.
tmux kill-session -t kiddekit 2>/dev/null || true
tmux new-session -d -s kiddekit \
  "cd '$HERE' && python3 -m kiddekit --workspace '$WS' dashboard --port '$PORT'"

# Wait for it to answer.
i=0
while [ "$i" -lt 20 ]; do
  if python3 -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:$PORT/',timeout=1)" 2>/dev/null; then
    break
  fi
  i=$((i+1)); sleep 0.25
done

printf '\n\033[1;33m[kiddekit]\033[0m control panel is up.\n'
echo "  open on THIS device : http://127.0.0.1:$PORT   (set your mobile browser to 'Desktop site')"
echo "  attach to the logs  : tmux attach -t kiddekit   (detach again: Ctrl-b then d)"
echo "  stop everything     : tmux kill-session -t kiddekit"
