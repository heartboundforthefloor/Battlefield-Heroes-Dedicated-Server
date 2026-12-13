#!/bin/bash
# Install 32-bit Windows Python 3.11 (embeddable) + frida into the prefix at C:\Python311-32.
set -e
. "$(dirname "$0")/bfhenv.sh"
command -v umu-run >/dev/null || { echo "umu-run not found: install umu-launcher first (linux/README.md, Installing umu-run)"; exit 1; }
FRIDA_VER=${FRIDA_VER:-16.7.19}  # frida 17 does not work with the 32-bit game here
D=$WINEPREFIX/drive_c/Python311-32
mkdir -p "$BFH_HOME/dl"; cd "$BFH_HOME/dl"
[ -f get-pip.py ] || wget -q https://bootstrap.pypa.io/get-pip.py
[ -f python-3.11.9-embed-win32.zip ] || wget -q https://www.python.org/ftp/python/3.11.9/python-3.11.9-embed-win32.zip
rm -rf "$D"; mkdir -p "$D"; unzip -q python-3.11.9-embed-win32.zip -d "$D"
sed -i 's/^#import site/import site/' "$D/python311._pth"
printf 'Lib\\site-packages\r\n' >> "$D/python311._pth"
cp get-pip.py "$D/"
F='ProtonFixes|pressure-vessel|INFO:|Proton:|fsync'
umu-run 'C:\Python311-32\python.exe' 'C:\Python311-32\get-pip.py' --no-warn-script-location --progress-bar off 2>&1 | grep -vE "$F" | tail -3
umu-run 'C:\Python311-32\python.exe' -m pip install --progress-bar off --no-warn-script-location "frida==$FRIDA_VER" 2>&1 | grep -vE "$F" | tail -5
umu-run 'C:\Python311-32\python.exe' -c "import frida, sys, struct; print('FRIDA_OK', frida.__version__, sys.version, struct.calcsize('P')*8, 'bit')" 2>&1 | grep -vE "$F" | tail -3
