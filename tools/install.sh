#!/usr/bin/env bash
# B-37: the body program onto a body over SSH, from this computer, as the companion's Pi devices are installed.
#   tools/install.sh <user>@<body> <wrapper>                   its door for this body alone
#   tools/install.sh <user>@<body> <wrapper> --house           its door for the house too, with the body's key
#   tools/install.sh <user>@<body> <wrapper> --option K=V      an option of the body's own driver
#   tools/install.sh <user>@<body> <wrapper> --tailscale       and the developer's Tailscale, installed capped and off
#   tools/install.sh <user>@<body> <wrapper> --dry-run         say what it would do, and do nothing
# <wrapper> is a folder in wrappers/ (the PiDog's is pidog).
# The user and the body's name are the ones set when its card was made; they are given here and written nowhere.
# Only what git tracks is copied, so nothing personal or untracked reaches the body. Then tools/service/setup.sh runs
# there with sudo (it asks for the password if it needs one): the state folder, the services, the door.
set -euo pipefail
usage() { sed -n '2,11p' "$0" | sed 's/^# \{0,1\}//'; exit 2; }
[[ $# -ge 2 && $1 != -* && $2 != -* ]] || usage
target=$1 wrapper=$2; shift 2
host=127.0.0.1 port=4780 tailscale=0 dry=0 options=()
while (( $# )); do
  case $1 in
    --house) host=0.0.0.0 ;;
    --port) port=${2:?}; shift ;;
    --option) options+=(--option "${2:?}"); shift ;;
    --tailscale) tailscale=1 ;;
    --dry-run) dry=1 ;;
    *) usage ;;
  esac
  shift
done
here=$(cd "$(dirname "$0")/.." && pwd)
[[ -f $here/wrappers/$wrapper/sheet.yaml ]] || { echo "no wrapper $wrapper in $here/wrappers" >&2; exit 1; }

files=$(cd "$here" && git ls-files | wc -l | tr -d ' ')
setup=(sudo bash daemons-embodied/tools/service/setup.sh "\$USER" "$wrapper" "$host" "$port" "$tailscale" ${options[@]+"${options[@]}"})
if (( dry )); then
  echo "would copy $files tracked files to $target:daemons-embodied"
  echo "would run there: ${setup[*]}"
  exit 0
fi

stage=$(mktemp -d)
trap 'rm -rf "$stage"' EXIT
(cd "$here" && git ls-files -z | tar --null -T - -cf -) | tar -xf - -C "$stage"
echo "copying $files tracked files to $target:daemons-embodied"
ssh "$target" 'mkdir -p ~/daemons-embodied'
rsync -rlc --delete --exclude __pycache__ "$stage/" "$target:daemons-embodied/"
# -t: sudo may ask for the password on the body
ssh -t -o ServerAliveInterval=30 -o ServerAliveCountMax=4 "$target" "${setup[*]}"
