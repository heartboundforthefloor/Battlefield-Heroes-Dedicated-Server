#!/bin/bash
# Container start: virtual display, first-run setup (prefix, Windows Python + frida, server scripts), Blaze/Magma, dedi.
# Then follow the logs; the container stops when the game server exits.
set -u
cd /srv/dedi
. linux/bfhenv.sh

[ -f "$BFH/BFHeroes.exe" ] || { echo "No BFHeroes.exe in $BFH: mount the game folder at /game (see docker/README.md)"; exit 1; }
[ -d "$BFH_BACKEND/blaze" ] || { echo "No Blaze/Magma repo at $BFH_BACKEND: mount it at /backend"; exit 1; }

Xvfb :99 -screen 0 1024x768x24 -nolisten tcp >/dev/null 2>&1 &
sleep 1

# first run: prefix + 32-bit Windows Python + frida (kept in the bfh-data volume)
if [ ! -f "$WINEPREFIX/drive_c/Python311-32/python.exe" ] || [ ! -d "$WINEPREFIX/drive_c/Python311-32/Lib/site-packages/frida" ]; then
  echo "[docker] first run: setting up the Proton prefix and Windows Python (a few minutes)"
  bash linux/setup_winpython32.sh || { echo "[docker] setup_winpython32.sh failed"; exit 1; }
fi

# server python + game mode into the game (skip with BFH_COPY_SERVER_SCRIPTS=0, e.g. for a read-only /game)
if [ "${BFH_COPY_SERVER_SCRIPTS:-1}" = 1 ]; then
  cp -r server_python/. "$BFH/python/" && cp -r server_mods/. "$BFH/mods/" || echo "[docker] could not copy server scripts into $BFH"
fi

# session id the dedi logs in with: map it once (needs Blaze/Magma stopped, which they are here)
if [ -n "${BFH_SERVER_ACCOUNT:-}" ]; then
  (cd "$BFH_BACKEND" && python3 blaze/manage_players.py add-session server1 --account "$BFH_SERVER_ACCOUNT") || true
fi

bash linux/start_backend.sh
bash linux/run_dedi.sh
sleep 5
touch "$BFH_HOME/logs/dedi_frida.log" "$BFH_HOME/logs/blaze.log" "$BFH_HOME/logs/magma.log"
tail -F "$BFH_HOME/logs/dedi_frida.log" "$BFH_HOME/logs/blaze.log" "$BFH_HOME/logs/magma.log" &
TAIL=$!
trap 'bash linux/kill_bfh.sh; pkill -f bfh_blaze_server.py; pkill -f magma_server.py; kill $TAIL; exit 0' TERM INT
# keep running while the game server (or its Windows python launcher) lives
sleep 60
while pgrep -f 'dedi_crash.py|BFHeroes.exe' >/dev/null; do sleep 10; done
echo "[docker] game server exited"; kill $TAIL
