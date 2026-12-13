# Sourced by the other scripts here (or by hand: . linux/bfhenv.sh). Works from wherever the repo is checked out.
#   BFH_HOME     Proton prefix, logs, downloads (default ~/bfh): $BFH_HOME/prefix, logs, dl
#   BFH_GAME     game folder with BFHeroes.exe (default $BFH_HOME/install, or $BFH_HOME if the game is right there)
#   BFH_BACKEND  Blaze/Magma repo checkout (default: next to this repo, else ~/bfh/bfhdedi)
#   PROTONPATH   Proton build for umu-run (default GE-Proton: umu downloads the latest)
REPO=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
export BFH_HOME=${BFH_HOME:-$HOME/bfh}
if [ -z "${BFH_BACKEND:-}" ]; then
  for d in "$REPO/../Battlefield-Heroes-Blaze-and-Magma-Server" "$REPO/../Battlefield Heroes Blaze and Magma Server" "$BFH_HOME/bfhdedi"; do
    [ -d "$d/blaze" ] && { BFH_BACKEND=$(cd "$d" && pwd); break; }
  done
fi
export BFH_BACKEND
export WINEPREFIX=${WINEPREFIX:-$BFH_HOME/prefix}
export PROTONPATH=${PROTONPATH:-GE-Proton}
export GAMEID=${GAMEID:-umu-0}
export STORE=${STORE:-none}
export DISPLAY=${DISPLAY:-:0}
export PATH=$BFH_HOME/tools/umu:$HOME/.local/bin:$PATH
# Game folder: BFH_GAME, else $BFH_HOME/install, else $BFH_HOME itself (game installed straight into ~/bfh)
if [ -n "${BFH_GAME:-}" ]; then export BFH=$BFH_GAME
elif [ -f "$BFH_HOME/install/BFHeroes.exe" ]; then export BFH=$BFH_HOME/install
else export BFH=$BFH_HOME; fi
# Wine (Z:) form of a Linux path
winpath() { printf 'Z:%s' "$1" | tr / '\\'; }
export WREPO=$(winpath "$REPO")
export BFH_EXE="${BFH_EXE:-$(winpath "$BFH/BFHeroes.exe")}"
export WINPY=${WINPY:-C:\\Python311-32\\python.exe}
mkdir -p "$BFH_HOME/logs"
# PROTON_USE_WINED3D=1 uses the OpenGL d3d9 path instead of DXVK (for GPUs without Vulkan)
