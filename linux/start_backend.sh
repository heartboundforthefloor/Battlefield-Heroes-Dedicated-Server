#!/bin/bash
# Start Blaze and Magma (from the Blaze/Magma repo, BFH_BACKEND) natively with Linux python3, in the background.
# BFH_PUBLIC_HOST: address the redirector gives clients for Blaze and the game server (default 127.0.0.1 = this PC only;
# set it to this machine's LAN or public IP for clients on other PCs). MAGMA_PORT (default 8080: port 80 needs root). Logs: $BFH_HOME/logs/blaze.log, magma.log.
# Stop: pkill -f bfh_blaze_server.py; pkill -f magma_server.py
. "$(dirname "$0")/bfhenv.sh"
if [ -z "$BFH_BACKEND" ]; then
  echo "Blaze/Magma repo not found. Clone it next to this repo, or set BFH_BACKEND=/path/to/it"; exit 1
fi
L=$BFH_HOME/logs
pkill -f bfh_blaze_server.py; pkill -f magma_server.py; sleep 1
cd "$BFH_BACKEND/blaze" || exit 1
[ -f bfh_accounts.json ] || cp bfh_accounts.example.json bfh_accounts.json
setsid nohup python3 -u bfh_blaze_server.py --host "${BFH_PUBLIC_HOST:-127.0.0.1}" --config bfh_accounts.json > "$L/blaze.log" 2>&1 < /dev/null &
cd "$BFH_BACKEND/magma" || exit 1
# Extra game server addresses allowed to credit wallets / send end-of-round reports, e.g.
# export BFH_MAGMA_SERVER_IPS=203.0.113.5,203.0.113.6
setsid nohup python3 -u magma_server.py --port "${MAGMA_PORT:-8080}" --accounts ../blaze/bfh_accounts.json > "$L/magma.log" 2>&1 < /dev/null &
sleep 3
ss -tlnp | grep -E 'python' | cut -c1-150
tail -n 3 "$L/blaze.log" "$L/magma.log"
