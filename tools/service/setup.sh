#!/usr/bin/env bash
# B-37: run on the body, with sudo, by tools/install.sh once the repository is copied to ~/daemons-embodied. Run again
# at any time: every step is made true, not repeated.
#   sudo bash setup.sh <user> <wrapper> <host> <port> <tailscale: 0|1> [--option K=V ...]
# It makes the body's state folder (owner only), writes what the service runs into it, installs daemons-body@ and
# daemons-turn@, starts the body program and waits for its door. With tailscale=1 it installs the developer's
# Tailscale, capped and OFF.
set -euo pipefail
[[ $EUID == 0 ]] || { echo "run it with sudo" >&2; exit 1; }
(( $# >= 5 )) || { echo "usage: sudo bash setup.sh <user> <wrapper> <host> <port> <0|1> [--option K=V ...]" >&2; exit 2; }
user=$1 wrapper=$2 host=$3 port=$4 tailscale=$5; shift 5
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/../.." && pwd)
home=$(getent passwd "$user" | cut -d: -f6)
[[ -n $home ]] || { echo "no user $user here" >&2; exit 1; }
[[ $repo == "$home/daemons-embodied" ]] || { echo "the repository belongs at $home/daemons-embodied, not $repo" >&2; exit 1; }
[[ -f $repo/wrappers/$wrapper/sheet.yaml ]] || { echo "no wrapper $wrapper here" >&2; exit 1; }
[[ $wrapper =~ ^[a-z0-9_-]+$ && $port =~ ^[0-9]+$ ]] || { echo "a wrapper is a folder's name and a port a number" >&2; exit 2; }
[[ $host == 127.0.0.1 || $host == 0.0.0.0 ]] || { echo "the door listens on this body alone (127.0.0.1) or the house too (0.0.0.0)" >&2; exit 2; }
options=""
for o in "$@"; do
  [[ $o == --option || $o =~ ^[A-Za-z0-9_]+=[A-Za-z0-9_.:/-]*$ ]] || { echo "not an option: $o" >&2; exit 2; }
  options+="$o "
done

# what the body program needs that the system may not have: Python 3.11 or later and PyYAML
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || { echo "the body program needs Python 3.11 or later" >&2; exit 1; }
python3 -c 'import yaml' 2>/dev/null || { apt-get update -qq && apt-get install -y -qq python3-yaml; }

# the pins, the buses, the speaker and the camera, as an ordinary user (SunFounder's own pages run everything as root)
for g in gpio i2c spi audio video; do getent group "$g" >/dev/null && usermod -aG "$g" "$user"; done

# the body's own folder: its ledger, the gate's log, its key, and what the service runs. Readable by it alone.
state=$home/.config/daemons-body
install -d -m 0700 -o "$user" -g "$user" "$home/.config" "$state"
env=$state/service.env
umask 077
cat > "$env.new" <<ENV
# Written by tools/service/setup.sh (B-37): what daemons-body@$user runs. Run install again to change it.
WRAPPER=$wrapper
HOST=$host
PORT=$port
OPTIONS=${options% }
ENV
chown "$user:" "$env.new"; mv "$env.new" "$env"
umask 022
echo "the body: wrapper $wrapper, its door on $host:$port${options:+, options ${options% }}"

install -m 0644 "$here/daemons-body@.service" /etc/systemd/system/daemons-body@.service
install -m 0644 "$here/daemons-turn@.service" /etc/systemd/system/daemons-turn@.service
systemctl daemon-reload
systemctl enable "daemons-body@$user.service" >/dev/null
systemctl restart "daemons-body@$user.service"
if [[ -f $repo/turn/__main__.py ]]; then
  systemctl enable "daemons-turn@$user.service" >/dev/null
  systemctl restart "daemons-turn@$user.service"
  echo "the turn: started (daemons-turn@$user)"
else
  systemctl disable "daemons-turn@$user.service" >/dev/null 2>&1 || true
  echo "the turn: installed, not started -- it is phase D (B-17), and has nothing to start yet"
fi

if [[ $tailscale == 1 ]]; then
  if ! command -v tailscale >/dev/null; then
    echo "installing the developer's Tailscale (tailscale.com's own installer)"
    curl -fsSL https://tailscale.com/install.sh | sh
  fi
  install -d /etc/systemd/system/tailscaled.service.d
  install -m 0644 "$here/tailscaled-cap.conf" /etc/systemd/system/tailscaled.service.d/daemons-cap.conf
  install -m 0755 "$here/daemons-tailscale" /usr/local/bin/daemons-tailscale
  systemctl daemon-reload
  systemctl disable --now tailscaled >/dev/null 2>&1 || true
  echo "Tailscale: installed, capped and off. 'daemons-tailscale on' starts it; 'daemons-tailscale off' stops it."
fi

# the door answers once the body is settled; the body program starts settled whatever it was doing
local_host=127.0.0.1
for _ in $(seq 1 40); do
  if status=$(curl -fsS "http://$local_host:$port/body/status" 2>/dev/null); then
    echo "the door answers: $status"
    echo "read it with: journalctl -u daemons-body@$user -f"
    exit 0
  fi
  sleep 0.5
done
echo "the body program has not opened its door in 20 seconds. What it said:" >&2
journalctl -u "daemons-body@$user" -n 30 --no-pager >&2 || true
exit 1
