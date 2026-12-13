# Docker

One container runs Blaze, Magma and the dedicated server (under Proton via umu-run, on a virtual X display). The image has
no game files: you mount the game and the Blaze/Magma repo.

## Setup

1. Install the game with [Battlefield-Heroes-Downloader](https://github.com/heartboundforthefloor/Battlefield-Heroes-Downloader), e.g. to `~/bfh` (see `docs/GETTING_THE_GAME.md`).
2. Clone [Battlefield-Heroes-Blaze-and-Magma-Server](https://github.com/heartboundforthefloor/Battlefield-Heroes-Blaze-and-Magma-Server) next to this repo.
3. Make player accounts in the Blaze/Magma repo (on the host, before starting the container):
   `python3 blaze/manage_players.py add-account --session player1`, then `add PlayerName --team 1 --kit 0 --account ID`.
4. Make a `.env` file next to `docker-compose.yml`:
   ```
   BFH_PUBLIC_HOST=192.168.1.50        # this machine's LAN or public IP
   BFH_GAME_DIR=/home/you/bfh          # folder with BFHeroes.exe
   BFH_BACKEND_DIR=../Battlefield-Heroes-Blaze-and-Magma-Server
   BFH_MAP=village
   BFH_GAMEMODE=gpm_tdm
   ```

## Run

```
docker compose up -d --build
docker compose logs -f
```

The first start sets up the Proton prefix and Windows Python with frida 16 and downloads GE-Proton and the Steam runtime
(a few minutes, about 1 GB). They are kept in the `bfh-data` volume, so later starts are quick. The container also copies
`server_python/` and `server_mods/` into the mounted game folder (`BFH_COPY_SERVER_SCRIPTS=0` to skip) and maps the
dedi's session id `server1` to account `BFH_SERVER_ACCOUNT` (default 22).

Stop: `docker compose down`. rcon: `docker compose exec bfh python3 linux/rcon.py`. Status: `docker compose exec bfh bash linux/status.sh`.

## Ports

TCP 42127, 10041, 8080, 3658 and UDP 18568. Clients use `+magmaHost SERVER_IP:8080` and hosts-file entries for
`gosredirector.ea.com` and `demangler.ea.com` pointing at the server (main README, "Connecting a game client").

## Notes

- The container runs as uid 1000. The mounted game and Blaze/Magma folders must be writable by it (the game folder gets the
  server scripts and map list, the Blaze/Magma folder holds the accounts and saves).
- Rendering is software (Xvfb + `PROTON_USE_WINED3D=1`); no GPU is needed.
- `security_opt: seccomp/apparmor unconfined` is for umu's pressure-vessel runtime, which uses user namespaces. If your host
  still refuses it, try `privileged: true`.
- Untested so far: built from the Linux scripts in this repo, not yet run in a container.
