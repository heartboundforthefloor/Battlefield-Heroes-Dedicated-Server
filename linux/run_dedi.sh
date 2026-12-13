#!/bin/bash
# Run bindhook/dedi_crash.py (from this repo) under the prefix's 32-bit Windows Python + frida 16.
# Output: bindhook/dedi_crash_log.txt (the script's own log) and $BFH_HOME/logs/dedi_frida.log (console).
# Env passed through as usual: BFH_MAP, BFH_GAMEMODE, BFH_DEBUG, BFH_TDM_TICKETS (our gpm_tdm.py: start tickets per team), BFH_MINPLAYERS, BFH_MIN_PER_TEAM (unset = stock check: sv.numPlayersNeededToStart per team, applied by the dedi from ServerSettings.con or BFH_PLAYERS_NEEDED; N = our patch: N per team; 0 = both teams counted together, for single-team bot tests).
. "$(dirname "$0")/bfhenv.sh"
command -v umu-run >/dev/null || { echo "umu-run not found: install umu-launcher first (linux/README.md, Installing umu-run)"; exit 1; }
[ -f "$BFH/BFHeroes.exe" ] || { echo "game not found at $BFH (set BFH_HOME)"; exit 1; }
# Map list = the map we start on, so the server stays on it. Otherwise the engine moves to the next maplist.con entry
# (stock: Village gpm_tdm) at a round end or when the server empties (human test 20261205: CTF -> TDM at 17:49:52).
# BFH_MAPLIST="map:mode map:mode ..." = rotate through these maps. The engine puts the +loadLevel map (BFH_MAP) in the
# list itself as entry 0, so BFH_MAP:BFH_GAMEMODE is left out of the file (it would be played twice in a row) and the
# others are written in order, starting after it.
# Only when both BFH_MAP and BFH_GAMEMODE are set; the original file is kept once as maplist.con.orig.
ML=$BFH/mods/bfheroes/Settings/maplist.con
if [ -n "${BFH_MAP:-}" ] && [ -n "${BFH_GAMEMODE:-}" ] && [ -f "$ML" ]; then
  [ -f "$ML.orig" ] || cp "$ML" "$ML.orig"
  PRE=; POST=; SEEN=
  for e in ${BFH_MAPLIST:-}; do
    case $e in ?*:gpm_?*) ;; *) echo "BFH_MAPLIST: bad entry '$e', want map:gpm_mode"; exit 1;; esac
    if [ "${e,,}" = "${BFH_MAP,,}:${BFH_GAMEMODE,,}" ]; then SEEN=1; elif [ -n "$SEEN" ]; then POST="$POST $e"; else PRE="$PRE $e"; fi
  done
  LIST="$POST$PRE"; [ -n "$LIST" ] || LIST="$BFH_MAP:$BFH_GAMEMODE"
  for e in $LIST; do printf 'maplist.append "%s" "%s" 16\r\n' "${e%%:*}" "${e#*:}"; done > "$ML"
  echo "maplist.con: $LIST (start map $BFH_MAP $BFH_GAMEMODE)"
fi
cd "$REPO/bindhook"
setsid nohup umu-run "$WINPY" -u "$WREPO\\bindhook\\dedi_crash.py" \
  "$BFH_EXE" "$@" > "$BFH_HOME/logs/dedi_frida.log" 2>&1 < /dev/null &
echo "started launcher pid $!"
