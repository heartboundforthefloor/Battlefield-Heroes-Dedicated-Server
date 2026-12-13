#!/bin/bash
# Stop every game / Windows-python process in the prefix (matches process names, not command lines).
. "$(dirname "$0")/bfhenv.sh"
pkill -x BFHeroes.exe; pkill -x _BFHeroes.exe; pkill -x 'python.exe'; pkill -x 'frida-helper-32'; pkill -x 'frida-helper-64'; sleep 2
"$PROTONPATH/files/bin/wineserver" -k 2>/dev/null
sleep 1; pgrep -x '_?BFHeroes.exe' || echo "all stopped"
