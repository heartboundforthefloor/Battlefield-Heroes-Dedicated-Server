# Running the dedicated server on Linux

Step by step, from nothing to a running server. Run every command from a terminal; lines starting with `#` are comments.
The game server runs under Proton (through umu-run); Blaze and Magma run natively with Linux python3.

You need: python3 (3.10+), git, curl, unzip, wget, and about 3 GB free (game ~1.5 GB, Proton + Steam runtime ~1 GB).

## 1. Get the three repos and the game

```
cd ~
git clone https://github.com/heartboundforthefloor/Battlefield-Heroes-Downloader
git clone https://github.com/heartboundforthefloor/Battlefield-Heroes-Blaze-and-Magma-Server
git clone <this repo's URL> "battlefield heroes dedicated server"

# download and install the game to ~/bfh (checks every file)
python3 Battlefield-Heroes-Downloader/bfhinstaller.py --install-dir ~/bfh --verify
```

The scripts find the game in `~/bfh` or `~/bfh/install` (or wherever `BFH_GAME` points), and the Blaze/Magma repo when it
sits next to this repo (or wherever `BFH_BACKEND` points).

## 2. Install umu-run

```
mkdir -p ~/bfh/tools && cd ~/bfh/tools
curl -LO https://github.com/Open-Wine-Components/umu-launcher/releases/download/1.4.4/umu-launcher-1.4.4-zipapp.tar
tar -xf umu-launcher-1.4.4-zipapp.tar      # gives ~/bfh/tools/umu/umu-run (the scripts look there)
```

Or use your distro's package (Arch `sudo pacman -S umu-launcher`, Fedora `sudo dnf install umu-launcher`, or the `.deb` on the
[releases page](https://github.com/Open-Wine-Components/umu-launcher/releases)).

## 3. Set up Windows Python in the Proton prefix (once)

```
cd ~/"battlefield heroes dedicated server"
bash linux/setup_winpython32.sh
```

This makes the prefix `~/bfh/prefix`, installs 32-bit Windows Python 3.11 at `C:\Python311-32` and frida 16.7.19
(frida 17 does not work with the 32-bit game). The first run also downloads the Steam runtime and GE-Proton, which takes a
few minutes. It should end with a `FRIDA_OK 16.7.19 ... 32 bit` line.

## 4. Copy the server scripts into the game

```
cp -r server_python/* ~/bfh/python/
cp -r server_mods/*   ~/bfh/mods/
```

(Use `~/bfh/install/...` instead if the game is in `~/bfh/install`.)

## 5. Point the EA host names at this machine

```
echo "127.0.0.1 gosredirector.ea.com demangler.ea.com" | sudo tee -a /etc/hosts
```

Wine ignores the prefix's own hosts file, so this has to be `/etc/hosts`.

## 6. Make accounts and map session ids (Blaze and Magma stopped)

```
cd ~/Battlefield-Heroes-Blaze-and-Magma-Server
python3 blaze/manage_players.py add-session server1 --account 22    # the dedicated server's own login
python3 blaze/manage_players.py add-account --session player1       # one per player; prints the account id
python3 blaze/manage_players.py add PlayerName --team 1 --kit 0 --account ACCOUNT_ID
cd ~/"battlefield heroes dedicated server"
```

Team 1 National, 2 Royal; kit 0 Commando, 1 Soldier, 2 Gunner. For a quick local test you can skip this step and start the
backend with `BFH_UNKNOWN_SESSION=first` in front (every unknown session id goes to the first account).

## 7. Start Blaze and Magma

```
BFH_PUBLIC_HOST=192.168.1.50 bash linux/start_backend.sh
```

`BFH_PUBLIC_HOST` is the address the redirector gives clients for Blaze and the game server: this machine's LAN IP (or
public IP for players on the internet). Leave it out only if every client runs on this machine. You should see ports 42127,
10041, 8080 and 3658 listening, and `redirector -> <your IP>:10041` in the log. Magma is on port 8080 (port 80 needs root;
`MAGMA_PORT` changes it).

## 8. Start the dedicated server

```
BFH_MAP=village BFH_GAMEMODE=gpm_tdm bash linux/run_dedi.sh
bash linux/status.sh
```

`status.sh` shows the game process, its UDP port (18568) and the end of `~/bfh/logs/dedi_frida.log` and
`bindhook/dedi_crash_log.txt`. Give it 20-30 seconds to load the map. Other modes: `gpm_ctf`, `gpm_hoth`, `gpm_cdm` (see the
map list in `bindhook/README.md`). `BFH_MAPLIST="map:mode map:mode ..."` rotates maps.

## 9. Connect a client

On each player's PC: hosts-file lines pointing `gosredirector.ea.com` and `demangler.ea.com` at the server's IP, then

```
BFHeroes.exe +sessionId player1 +magma 1 +magmaHost SERVER_IP:8080 +magmaProtocol http +webBrowser 1 +lang en +soldierName "PlayerName" +multi 1
```

and PLAY NOW. Full details and the Frida launcher are in the main README ("Connecting a game client").

Firewall: open TCP 42127, 10041, 8080, 3658 and UDP 18568 on the server (plus TCP 80 for store pictures, see below).

## Store pictures (Hot Deals) with Magma on 8080

The stock client always loads the store's Hot Deals pictures from **port 80** of the `+magmaHost` address, even when
`+magmaHost` has `:8080` (the picture URLs can't carry a port). With Magma on 8080 the pictures stay blank. Forward port 80
to 8080 and tell Magma the address to put in the picture URLs:

```
# forward TCP 80 -> 8080 (clients on other PCs, and on this machine)
sudo iptables -t nat -A PREROUTING -p tcp --dport 80 -j REDIRECT --to-ports 8080
sudo iptables -t nat -A OUTPUT -o lo -p tcp --dport 80 -j REDIRECT --to-ports 8080

# start the backend with the image base (this machine's IP, no port)
BFH_PUBLIC_HOST=192.168.1.50 BFH_MAGMA_IMAGE_BASE=http://192.168.1.50 bash linux/start_backend.sh
```

Open TCP 80 in your firewall too (e.g. `sudo ufw allow 80/tcp`). The forward is gone after a reboot; to keep it, save it
with your distro's tool (`sudo apt install iptables-persistent` then `sudo netfilter-persistent save` on Debian/Ubuntu).
To remove it: run the same two `iptables` lines with `-D` instead of `-A`. Set `BFH_MAGMA_IMAGE_BASE` only while the
forward is in place.

## Control and stop

```
python3 linux/rcon.py --help       # admin console (map, nextmap, restart, ...)
bash linux/kill_bfh.sh             # stop the game server and Windows python
pkill -f bfh_blaze_server.py; pkill -f magma_server.py    # stop Blaze and Magma
```

## Settings

| Setting | Default |
|---|---|
| `BFH_HOME` | `~/bfh`: holds `prefix/` (Wine prefix), `logs/`, `dl/`, `tools/umu/` |
| `BFH_GAME` | folder with `BFHeroes.exe`: `~/bfh/install` if it's there, else `~/bfh` |
| `BFH_BACKEND` | Blaze/Magma repo: next to this repo, else `~/bfh/bfhdedi` |
| `BFH_PUBLIC_HOST` | `127.0.0.1` (this machine only) |
| `MAGMA_PORT` | `8080` |
| `PROTONPATH` | `GE-Proton` (umu downloads it); set a folder to use your own Proton build |

## Troubleshooting

- **`umu-run not found`**: step 2.
- **`Blaze/Magma repo not found`**: clone it next to this repo, or `export BFH_BACKEND=/path/to/it`.
- **`game not found`**: set `BFH_GAME` to the folder with `BFHeroes.exe`.
- **Game crashes at start with a DXVK error** (no Vulkan): `export PROTON_USE_WINED3D=1` and start again.
- **The server's login is refused (403 in the Magma log)**: `server1` isn't mapped; step 6.
- **Store Hot Deals pictures are blank**: see "Store pictures (Hot Deals) with Magma on 8080".
- **Clients on other PCs can't connect**: `BFH_PUBLIC_HOST` (step 7), the firewall ports, and their hosts file.
