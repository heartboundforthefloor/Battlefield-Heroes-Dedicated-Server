#!/bin/bash
# Show BFH/wine processes, UDP sockets in the 185xx range and log tails.
echo "== processes"; pgrep -af '_BFHeroes|BFHeroes.exe|python.exe|frida' | grep -v pgrep | cut -c1-200
echo "== udp"; ss -uapn 2>/dev/null | grep -E ':185[0-9][0-9]|wine|BFH|preloader' | cut -c1-200
. "$(dirname "$0")/bfhenv.sh"
[ $# -gt 0 ] || set -- "$BFH_HOME/logs/dedi_frida.log" "$REPO/bindhook/dedi_crash_log.txt"
for f in "$@"; do echo "== tail $f"; tail -n 30 "$f"; done
