# Battlefield Heroes dedicated server

Runs the Battlefield Heroes client (1.126.254667.0) as a dedicated game server under Frida, plus the modified server python, a TDM game mode, a test client launcher and the client SSL patch.

**Blaze and Magma (login, store, stats) are a separate repo:** [Battlefield-Heroes-Blaze-and-Magma-Server](https://github.com/heartboundforthefloor/Battlefield-Heroes-Blaze-and-Magma-Server). Start those first; this repo only covers the game server and clients.

Fan project, not affiliated with or endorsed by EA or DICE. No game files are included: you need your own copy of the game.

## Requirements

- A Battlefield Heroes install from [Battlefield-Heroes-Downloader](https://github.com/heartboundforthefloor/Battlefield-Heroes-Downloader). Step by step: [docs/GETTING_THE_GAME.md](docs/GETTING_THE_GAME.md)
- Python 3.9+ with `pip install frida` (Windows: your normal 64-bit Python works. Linux/Proton: 32-bit Windows Python with frida 16.7.19, see `linux/README.md`)
- Blaze and Magma running from the other repo, with `gosredirector.ea.com` and `demangler.ea.com` pointed at them in the hosts file

## Quick start (Windows)

0. Download the game: [docs/GETTING_THE_GAME.md](docs/GETTING_THE_GAME.md).
1. Copy `server_python/` into `<install>/python/` and `server_mods/` into `<install>/mods/`.
2. Start Blaze and Magma (other repo).
3. Start the dedicated server:
   ```
   set BFH_EXE=C:\path\to\Battlefield Heroes\BFHeroes.exe
   python bindhook\dedi_crash.py
   ```
   Map and mode: `BFH_MAP=village BFH_GAMEMODE=gpm_tdm`. More settings below.
4. Connect a game client: see [Connecting a game client](#connecting-a-game-client).

## Quick start (Linux, Proton/umu)

Step by step in [linux/README.md](linux/README.md): get the game, install umu-run, set up Windows Python in the prefix, copy the server scripts, `/etc/hosts`, accounts, then `start_backend.sh` and `run_dedi.sh`.

## Docker

`docker compose up -d --build` runs Blaze, Magma and the dedicated server in one container, with the game and the Blaze/Magma repo mounted in. See [docker/README.md](docker/README.md).

## Connecting a game client

Do this on each player's PC.

1. **Hosts file.** As administrator, add these lines to `C:\Windows\System32\drivers\etc\hosts`, using the IP of the PC running Blaze and Magma (`127.0.0.1` on the same PC):
   ```
   SERVER_IP  gosredirector.ea.com
   SERVER_IP  demangler.ea.com
   ```
   Remove them again when you want the client to use other servers.
2. **Account.** On the server PC, with Blaze and Magma stopped, make an account and hero for the player (Blaze/Magma repo, `blaze\manage_players.py`):
   ```
   python blaze\manage_players.py add-account --session player1
   python blaze\manage_players.py add PlayerName --team 1 --kit 0 --account ACCOUNT_ID
   ```
   Team 1 National, 2 Royal; kit 0 Commando, 1 Soldier, 2 Gunner. Treat the session id like a password.
3. **Launch the game** from its install folder:
   ```
   BFHeroes.exe +sessionId player1 +magma 1 +magmaHost SERVER_IP +magmaProtocol http +webBrowser 1 +lang en +soldierName "PlayerName"
   ```
   If Magma isn't on port 80 (Linux default 8080), use `+magmaHost SERVER_IP:8080`.
4. **Join** with PLAY NOW, or add `+joinServer SERVER_IP:18568` to go straight to the dedicated server. Open UDP 18568 (game) plus the Blaze/Magma ports (TCP 42127, 10041, 80 or 8080, 3658) on the server's firewall.

### Frida client launcher (`bindhook/join_client.py`)

Instead of steps 3 and 4 you can start a client with `join_client.py`. It launches the game under Frida, logs in and joins the dedicated server directly, and logs the game traffic. Install frida first (`pip install frida`), then:

```
set BFH_EXE=C:\Games\Battlefield Heroes\BFHeroes.exe
set BFH_JOIN_SERVER=SERVER_IP:18568
python bindhook\join_client.py --soldier PlayerName
```

- `--soldier NAME`: the hero to log in as (default `Example`). Only used when you pass no game arguments; otherwise `+soldierName` decides.
- `--client N`: client number (default 1). Names the log files (`join_client_log.txt`, `join_clientN_log.txt` for N > 1); use `--client 2` for a second client on the same PC. Without your own game arguments it also sets the session id `clientN` (map it with `manage_players.py add-account --session clientN`).
- `+magmaHost` is `127.0.0.1` by default; pass your own arguments after the exe path to change any of them, e.g. `python bindhook\join_client.py "C:\Games\Battlefield Heroes\BFHeroes.exe" +sessionId player1 +magma 1 +magmaHost SERVER_IP +magmaProtocol http +webBrowser 0 +soldierName PlayerName +multi 1 +joinServer SERVER_IP:18568`.
- Two clients on one PC work: the launcher skips the game's single-instance check.

## Layout

| Folder | Contents |
|---|---|
| `bindhook/` | `dedi_crash.py` (dedicated server), `py_cmd.py` (server python console), `join_client.py` (Frida client launcher). See `bindhook/README.md`. |
| `server_python/` | Modified server python: copy into `install/python/`. |
| `server_mods/` | `gpm_tdm.py` game mode: copy into `install/mods/`. |
| `linux/` | Launch scripts for Linux (Proton/umu). |
| `docs/` | Changes from the stock game, test plan, notes. |

## Server settings

### ServerSettings.con (game server, `install/mods/bfheroes/Settings/`)

The dedi (`bindhook/dedi_crash.py`) reads these at start-up and makes the game apply them, because the game itself ignores them otherwise. Restart the LAN stack after a change.

| Line | Default | Effect |
|---|---|---|
| `sv.ranked 1` / `0` | `1` | Ranked: XP, level-ups, Hero Points and stats count. Unranked: rounds play normally, no game report goes to Blaze, so nobody's XP, level, Hero Points or stats change. Only the **first** `sv.ranked` line counts. |
| `sv.numPlayersNeededToStart N` | `1` | Players needed on **each** team before a round goes live. 2 on one team stay in warmup. The game would use 2 while ranked; the dedi applies the file's value. |

### Server python (`server_python/`, copy into `install/python/`)

The client install lacks the game server's `bf2/stats/rank.py`; the game imports it at start-up ("failed to load rank.py module" when missing). Ours handles the engine's `PlayerXP` event: it adds each player's XP to the round's totals (the end-of-round personal stats page: XP earned, bonus, Hero Points) and levels players up during the round (level-up message, HUD ring). Copy `server_python/bf2/stats/rank.py` to `install/python/bf2/stats/rank.py` on the game server. It logs to `rank_xp.log` in the game folder, also the missions each player has at join and every mission completion or failure.

`server_python/bf2/stats/endofround.py` is our own minimal version, written for this project (no code from the original game server). The game's stats script calls `bf2.stats.endofround.invoke()` when a round ends (it sends the clients the end-of-round data block, `host.gl_sendEndOfRoundData`); without the file that call raises an error and the rest of the stats script's end-of-round step is skipped (in unranked rounds: clearing the players' stats tables). Copy it to `install/python/bf2/stats/endofround.py`.

`server_python/bf2/killargs.py` is our own (no code from the original game), loaded by our `rank.py` at start-up; copy it to `install/python/bf2/killargs.py` with `rank.py`. The game sends the `PlayerKilled` event with 6 values (an attacker's active ability was added), but the game's own CTF script (`gpm_ctf.py`) still registers a kill handler that takes 5, so every CTF kill stopped there with an error and the Conquest kill step it hands kills to never ran: no defend score or "defend" event for killing an enemy inside a flag your team holds, and no flag-defense mission progress. When the game imports `gpm_ctf.py`, `killargs.py` swaps that handler for one that takes either form and passes the 5 values on; the game's file is not changed. On village CTF only the middle flag (fountain) can give a defend: the two team bases cannot change team, and Conquest gives no defend there. The game's `gpm_hoth.py` (Hero of the Hill) kill handler has the same 5-value form and is adapted the same way; `gpm_cq.py` (Conquest, not used by any installed map) is not changed (one line in `killargs.py`). The install folder's `killargs.log` shows `killargs: ... now takes the 6-value kill event` when it is active.

`server_python/bf2/hothmissions.py` is our own too, loaded by `rank.py`; copy it to `install/python/bf2/hothmissions.py` with `rank.py`. The game's Hero of the Hill script (`gpm_hoth.py`) scores a rocket capture but never tells the mission system, so flag-capture missions (Conquest I-IV, any game mode) could not move in HotH. When the game imports `gpm_hoth.py`, `hothmissions.py` wraps its capture scoring to also call `bf2.Missions.onFlagCapture` for each capturing player; the game's file is not changed. `hothmissions.log` in the install folder shows `hothmissions: ... rocket captures now count` when it is active. This is our own rule: neither the client's `gpm_hoth.py` nor the original 1.42 server's credits missions; the assumptions (who counts, captures not assists, neutralizes excluded) are listed in `docs/CHANGES_FROM_STOCK.md`. TDM flag captures count without it, as on the original server.

`server_python/admin/default.py` (with an empty `admin/__init__.py`) is our own remote admin console (rcon), no code from the original game; copy the `admin` folder into the install folder (`install/admin/`, not `install/python/`). The game loads it because `ServerSettings.con` has `sv.adminScript "default"`. It stays off until a password is set: `BFH_RCON_PASSWORD` (dedi_crash.py writes it, with `BFH_RCON_PORT` and `BFH_RCON_BIND`, to `bfh_rcon.cfg` in the install folder; without a password that file is removed), or `password=` in `install/admin/default.cfg` for a server started without dedi_crash.py. It listens on 127.0.0.1:4711 unless `BFH_RCON_BIND` / `bind=` says otherwise. Same protocol as the old Battlefield admin tools: the server sends a seed, the client logs in with `login <md5(seed + password)>`, so the password never crosses the network; in the game console an admin types `rcon login <password>`, then `rcon <command>` (the retail client does not open its console, so in practice rcon is used from `rcon.py`). Commands: `players`, `kick <id|name> [reason]`, `ban <id|name> [reason]` (permanent; bans the player's whole user account, every hero on it, as the original game did), `banhero <id|name> [reason]` (permanent; that hero only), `unban <hero id|hero name|account id>`, `banlist`, `say <text>`, `map <map> <gamemode>`, `nextmap`, `restart`, `exec <console command>`, `users`, `logout`, `help`. After 5 failed logins from one address (or one in-game player) it refuses that address for 10 minutes (`max_failed=`, `lockout=` in the cfg). Every login and admin command goes to `rcon.log` in the install folder. Client: `python linux/rcon.py --port 4711 players "say hello"` (Python 3, Windows or Linux; password from `--password`, `BFH_RCON_PASSWORD` or a prompt). Bans are checked when a player joins (a banned player is kicked 2 s later with a message), whether rcon is on or not: account bans are kept in `bfh_accountbans.txt` and hero bans in `bfh_herobans.txt`, both in the install folder; the account id is looked up from the hero in `bfh_heroaccounts.txt` (hero id, account id, name; dedi_crash.py writes it next to the exe from `bfh_accounts.json`). The game's own ban commands are not used: `admin.banplayer` bans the account id slot, which holds the hero id here, while a client connects with its user account id, so it let the player back in, and `admin.addaccountidtobanlist` added nothing. Account ids already on the game's own list (`Settings/banlist.con`) are still honoured. The same join check refuses a second copy of a hero that is already playing (the same hero started on two clients): the newcomer is kicked with "<name> is already playing on this server" and the first one stays. The old admin folder's team balance, team-kill punishment and rank checks are not included: they need server functions this game doesn't have.

### Server game modes (`server_mods/`, copy into `install/mods/`)

The client install also lacks the game server's Team Deathmatch script. Without it the game runs TDM maps with the Conquest script (`gpm_cq.py`): every death costs 1 ticket and holding flags changes nothing. `server_mods/bfheroes/python/game/gamemodes/gpm_tdm.py` is our own TDM script, written for this project (no code from the original game server). It reuses the game's `gpm_cq.py` for flags, scoring and the round end, and changes only the tickets, following the rules the original game server's TDM played by: a kill by another player takes the killer's team's ticket multiplier off the victim's team, from the `ticketMultiplyer` of the flags that team holds (village TDM: bases 0.5, other flags 0.25; river TDM: bases 1, other flags 0). The game keeps whole tickets and drops the fraction, so a multiplier up to 1 costs 1 ticket, above 1 costs 2, and 0 costs nothing. Suicides and falls cost nothing, and holding flags never drains tickets over time. (This game has no revive, so there is no revive refund.) One optional setting, `BFH_TDM_TICKETS=N`, gives each team N start tickets instead of the map's number (ranked too). Set it as an environment variable for `bindhook/dedi_crash.py`: the game's own Python cannot read the environment, so dedi_crash.py writes it to `bfh_tdm_settings.txt` in the install folder, which the script reads at each round start (without dedi_crash.py, write that file by hand as a `BFH_TDM_TICKETS=N` line). Copy it to `install/mods/bfheroes/python/game/gamemodes/gpm_tdm.py` on the game server.

### Environment variables (`BFH_*`)

"0 = off" means the feature is on unless the variable is set to 0.

**Game server (`bindhook/dedi_crash.py`)**

| Variable | Default | Effect |
|---|---|---|
| `BFH_WARMUP_EOR_SECONDS` | `3` | Wait after the warmup round ends, before the round countdown (stock 30 s). 0 = stock. |
| `BFH_PLAYERS_NEEDED` | file value | Overrides `sv.numPlayersNeededToStart`. 0 = leave the game's own 2. |
| `BFH_ROUNDS_PER_MAP` | unset | Rounds before the next map in the list. Unset = the game's own 3 (it ignores `sv.roundsPerMap` while ranked). With 1, the end of warmup already changes the map. |
| `BFH_MIN_PER_TEAM` | unset | Unset = the game's own start check. N = our replacement check: N per team plus `BFH_MINPLAYERS` in total. 0 = both teams counted together (single-team bot tests). |
| `BFH_MINPLAYERS` | `2` | Total players needed; only used with `BFH_MIN_PER_TEAM` set. |
| `BFH_GAME_XP` | on | Puts the game's own XP (boosters included) into the end-of-round report. 0 = off; Blaze then estimates XP from score. |
| `BFH_REPORT` | on | Sends the end-of-round game report to Blaze. 0 = no reports. |
| `BFH_GEAR` | off | 1 = dedi applies workshop gear itself (fallback; Magma entitlements already do it natively). `BFH_GEAR_POLL` (10 s) and `BFH_GEAR_HEROES` (23,339,340) tune it. |
| `BFH_DEAD_TIMEOUT` | `20` | Seconds before a silent connection is dropped. 0 = off. Use 60 if you switch maps with players connected (slow map loads). |
| `BFH_MIN_GAME_SECONDS` | `30` | Blaze server: a shorter game with nothing earned is not saved as a game. 0 = count them all. |
| `BFH_UNKNOWN_HERO` | kick | A client whose hero no Blaze login matches (it joined the game port without logging in to Blaze) is kicked about 2 s after joining, with "Log in through Blaze to join this server" (log line `UNKNOWN-HERO:`). `fallback` = the old behaviour for offline tests: it plays as Example/CoolerExample. |
| `BFH_CTF_DROPFIX` | on | Dropped CTF flag can be picked up and returns after 45 s. 0 = off. |
| `BFH_CTF_RETURNMSG` | on | Single-flag "returned" message. 0 = old "Both flags returned". |
| `BFH_CTF_RETURN_ASSIST` | on | Players of a dropped flag's own team standing near it (alive, on foot, up to 4) bring it home faster: with N near it the return timer runs (1 + N) times as fast. Only the server's timer speeds up; clients' on-screen countdown keeps the normal rate until the flag is sent home. 0 = off. |
| `BFH_CTF_ASSIST_RADIUS` | `5` | Distance in metres for `BFH_CTF_RETURN_ASSIST`. |
| `BFH_CTF_STALEMATE_FIX` | on | A flag dropped while no stalemate is running no longer pauses the stalemate timer. The game paused it anyway and never cleared it, so the next time both flags were carried they went home at once. 0 = off. The dedi log shows `CTFSTALE:` lines (start, pause, resume, both flags sent home). |
| `BFH_EOR_PATCH` | off | 1 = skip the end-of-round backend wait (fallback). |
| `BFH_SERVER_SOLDIER` | `GameServer` | Persona the server logs in to Blaze as. Blaze reads the same variable: it accepts end-of-round reports only from this persona, so if you change it, set it for Blaze too (a comma list allows several game servers). |
| `BFH_ACCOUNTS`, `BFH_STAT_GROUPS` | `blaze/` files | Where the dedi finds `bfh_accounts.json` / `bfh_stat_groups.json`. Unset = `bfh_accounts.json` in `$BFH_BACKEND/blaze`, then `../blaze`, then the Blaze/Magma repo checked out next to this repo; `bfh_stat_groups.json` is read from the same folder. |
| `BFH_BACKEND` | Blaze/Magma repo next to this repo | Blaze/Magma repo checkout. The dedi looks for its accounts file in `blaze/` there, and the Linux scripts start Blaze/Magma from it. |
| `BFH_DEBUG` | off | 1 = verbose probe logging. |
| `BFH_TDM_TICKETS` | map | Passed to our `gpm_tdm.py` (via `bfh_tdm_settings.txt`): each team starts a TDM round with N tickets (ranked too). Unset or 0 = the map's number. |
| `BFH_RCON_PASSWORD` | off | Turns on our admin console (rcon, `install/admin/default.py`) with this password. Unset = off. Never logged. |
| `BFH_RCON_PORT`, `BFH_RCON_BIND` | `4711`, `127.0.0.1` | Admin console port and listen address. `0.0.0.0` opens it on every interface: only do that behind a firewall that limits who can reach it. |
| `BFH_END_ROUND_AT` | `0` | Test only: end each live round after N s. |
| `BFH_TEST_GIVEXP` | `0` | Test only: give every player N XP every 5 s through the game's own XP call. |
| `BFH_MISSION_STATUS` | on | Load each hero's completed missions (`timesCompleted_mission<id>`) into the game server's mission check when they join. Without it the stock load reads none, so a mission whose prerequisite was completed (Combat Mastery II) is dropped from its slot, and a completed one-time mission is kept. 0 = off. The dedi log shows `missions: …` lines (load, and any mission refused with its code). |

**Blaze (`blaze/bfh_blaze_server.py`)**

| Variable | Default | Effect |
|---|---|---|
| `BFH_LEVELUP` | on | Level-ups from report XP. 0 = off. |
| `BFH_LEVELUP_HEROPOINTS` | on | +1 Hero Point (Magma `_DH`) per even level. 0 = off. |
| `BFH_XP_BOOSTERS` | on | XP Booster multiplier for the score-based estimate (only when the report has no XP). 0 = off. |
| `BFH_GETSTATS` | on | War Room `getStats` reply. 0 = old empty reply. |
| `BFH_WARROOM_VERSION` | `0` | Version value in the War Room reply. |
| `BFH_WARROOM_TERRITORIES` | off | Magma's War Room territory list (`api/warRoom/getAllTerritories`). Off = the live server's empty reply; `1` = 26 test territories (Alpha..Zulu, ids 101..126); or a JSON file with the whole reply. Experiment for the end-of-round war stats page. |
| `BFH_MAGMA_URL` | local Magma | Where Blaze credits Hero Points and reads boosters. |
| `BFH_TUNNEL_PROXY` | off | 1 = advertise the tunnel proxy (same as `--tunnel-proxy`). |
| `BFH_MESH_LOST_REMOVES` | off | 1 = remove a player from the Blaze game when its client reports the game connection lost (the live server's behaviour). Off by default: a `join_client.py` client that joined via PLAY NOW reports it about 15 s in while still on the server, and removing it made it leave ("Connection to server was lost (3)"). |
| `BFH_MISSION_SAVE` | on | Save the round report's mission progress (`MSLT`: mission per slot, criteria values) into the persona's MissionStats/MissionSlotStats so it survives a relog, and add completed missions (`MDAT` TC) to `timesCompleted_mission<id>`. 0 = log only. |
| `BFH_MISSION_PICKS` | on | Blaze: apply missions picked in the game's menu. The client never sends a pick to the game server, so `bindhook/join_client.py` posts it to Magma (`POST /bfh/missionpick/<persona>/<slot>/<id>`, kept in `mission_picks/<persona>.json` next to the accounts file); Blaze sets `activeMissionId_missionslot<slot>` (and zeroes that slot's criteria when the mission changes) the next time the persona's mission stats are downloaded, i.e. at join, then deletes the file. The game server still refuses a mission the hero may not have (level, prerequisite, one-time). 0 = leave picks pending. On the client side `BFH_MISSION_PICK=0` logs picks without sending them. |
| `BFH_CHEST_PRIZES` | `magma/chest_prizes.json` | Magma: what a treasure chest can give. The list (built by `magma/make_chest_prizes.py` from the client's files) holds permanent items that have a chest reveal picture and a name, plus consumables such as bandages, given with their catalogue count (not the event-themed or never-sold ones: festive eggs, fireworks, cake, crude bandage, ...). A chest gives only prizes for the opening hero's side (CoreStats team) or for both sides; side unknown = the whole list. `all` = any catalogue item (the old behaviour, which gave time-limited copies and items with no picture). Removing a mission from a slot in the menu is now also passed on (`join_client.py`, `MISSIONPICK: menu removed`). |
| `BFH_SERVER_SOLDIER` | `GameServer` | The game server's persona(s), comma list. GameReporting (end-of-round reports: XP, levels, stats, missions) is accepted only from a connection logged in as one of these; any other login gets an error and a `REFUSED` log line. These personas are also left out of the hero list Blaze sends players, and logging in as one is refused except from the game server's addresses (see `BFH_BLAZE_SERVER_IPS`). |
| `BFH_BLAZE_SERVER_IPS` | none | Blaze: extra game server addresses (comma list), on top of loopback and Blaze's `--host`, that are shown the `BFH_SERVER_SOLDIER` persona and may log in as it. Set it for a game server on another machine. |
| `BFH_BLAZE_CONFIG`, `BFH_ACCOUNTS`, `BFH_STAT_GROUPS` | `blaze/` files | Config and data files. |

**Magma (`magma/magma_server.py`)**

| Variable | Default | Effect |
|---|---|---|
| `BFH_REFUND_ABILITIES` | on | Refund abilities gives the Hero Points back. 0 = old reply (nothing changes). |
| `BFH_MAGMA_LOCAL_IMAGES` | on | Serve the store's Hot Deals pictures from `magma/static/hotdeals/` (list in `static/manifest.json`). The catalogue (`catalog/bundles.xml`) writes them as `{MAGMA_IMAGES}/<name>` and Magma always fills in its own address, so the client asks no other server. 0 = don't serve them (empty picture slots). The pictures only show when the client reaches Magma on port 80: the Windows client stores each picture under a file name made from its URL, and a `:port` makes that an NTFS alternate data stream, so the address never carries a port. |
| `BFH_MAGMA_IMAGE_BASE` | (Host header, port dropped) | Base URL for those pictures, without a port, e.g. `http://192.168.1.50` when port 80 on that host forwards to Magma. Set it only while that forward exists (the box's `lan_start.sh` sets it when `/dev/shm/bfh_port80` exists, which a reboot clears). |
| `BFH_MAGMA_SERVER_IPS` | none | Allowlist: extra game server addresses (comma list, names resolved at start-up) that may call the game-server-only routes, on top of loopback and the `--peer` IP. Same as `--server-ips` or `"server_ips"` in `server_config.json`. See "Hosting for other people". |
| `BFH_MAGMA_CONFIG` | `magma/` file | Config file. |

`bindhook/join_client.py` takes more `BFH_*` variables (`BFH_XP_PROBE` logs the HUD XP ring's inputs, `BFH_JOIN_HOST` is the game server host a `join_client.py` client joins on PLAY NOW (default: the `+joinServer`, else the `+magmaHost` host), `BFH_MAP`, `BFH_GAMEMODE`, `BFH_CLIENTS`, `BFH_REJOIN_*`, `BFH_PLAIN_*`, `BFH_WARROOM_CLICK*`, `BFH_EOR_HOLD`, `BFH_DNS_HOOK`, `BFH_EA_IP`, `BFH_CDM_SHOWALL`, `BFH_SSH_*`); see the comments at the top of each script.


## Privacy

Run output (`bindhook/runs/`, `*_log.txt`, `*_packets.txt`, `py_out.txt`) and packet captures are in `.gitignore`. Don't commit them: they hold player names and session data.

## Known bugs

**Looks and cosmetics**
- **Remote heroes in the default look.** A player who joined *earlier* can see a later joiner in the default soldier look (and a floating name tag in CDM) until their own next death or a round restart. The client only redraws other heroes in one pass after joining and then while its own player is dead. `dedi_crash.py` sends existing players' looks inside the join (`JOINLOOK`), so a new joiner sees everyone correctly; the other direction is left as stock. Resending looks later does not help.
- **A client that can't reach this Magma saves default equipment.** If a client logs in to Blaze without `+magmaHost` pointing at this Magma, it saves its look and loadout as defaults on logout. The items stay owned and can be re-equipped in the menu.
- **A hero saved without a shirt or pants wears the starter ones in a round.** Stock game behaviour (the client fills empty jacket/legs slots from `DefaultCustomization.xml`).

**Progression and rounds**
- **XP bar on the end-of-round screen can show 1000 short** for some heroes. No XP is actually lost (seen in a CDM test, cause unknown).
- **VP earned before an rcon `restart` is added to the next round's save.**
- **The game server resends a Valor Points credit about once a minute** with the same transaction id. Magma credits it once and ignores the repeats, so nothing is doubled.
- **Conquest missions can't complete their capture goal**: no installed map runs Conquest and CTF captures don't count for them. Score goals still count. HotH rocket captures do count (`server_python/bf2/hothmissions.py`).
- **The "war stats" arrow on the end-of-round page does nothing.** The scoreboard and personal stats are correct.

**Maps and server**
- **rcon `map` cuts the rotation to one map.**
- **With 1 round per map, the map changes when warmup ends**, so use 2 or more rounds per map with a rotation.
- **Switching maps while a closed client is still timing out can hang the server.** Wait until it has dropped from `players` (about `BFH_DEAD_TIMEOUT`, default 20 s) before a live map switch.

**Clients**
- **memory.dll crash about 10 minutes after launch** ("deallocating main thread memory", then an access violation in MemoryDll.dll). Fixed for clients started with `join_client.py` (`MEMTHREAD-FIX`); the stock exe can still hit it.
- **Re-joining from the menu gets you kicked.** Opening the menu while on the server and pressing Play again joins the same hero twice ("You were kicked (1)"). Pick missions before joining; to change one, leave, pick, then join.
- **Closing the `join_client.py` window does not close the game.** Close the game window too, and make sure no old copy is still running before relaunching (an old copy of the same hero on the server gets the new one kicked).

Not bugs: CDM shows enemy name tags through walls while each team has one living player, and in the last 60 s of a heat (stock). TDM spawn spread is as designed.

## Notes

### Launch lines for the example heroes

The Blaze/Magma repo's example accounts file has one account (22) with two heroes: **Example** (23) and **CoolerExample** (339). `GameServer` (341) is the dedicated server's own login: never start a client as it. Map a session id to account 22 once, on the server PC with Blaze and Magma stopped:

```
python blaze\manage_players.py add-account --session example1
python blaze\manage_players.py add-account --session example2
```

(or start Blaze and Magma with `BFH_UNKNOWN_SESSION=first` for a quick local test: every unknown session id goes to the first account). Replace `SERVER_IP` with the Blaze/Magma PC's address (`127.0.0.1` on the same PC; add `:8080` to `+magmaHost` if Magma runs on 8080).

**Stock exe** (run from the game folder):

```
BFHeroes.exe +sessionId example1 +magma 1 +magmaHost SERVER_IP +magmaProtocol http +webBrowser 1 +lang en +soldierName "Example" +multi 1
BFHeroes.exe +sessionId example2 +magma 1 +magmaHost SERVER_IP +magmaProtocol http +webBrowser 1 +lang en +soldierName "CoolerExample" +multi 1
```

Then PLAY NOW, or add `+joinServer SERVER_IP:18568` to go straight to the dedicated server.

**Frida launcher** (`join_client.py`, from this repo; it joins the server by itself):

```
python bindhook\join_client.py "C:\Games\Battlefield Heroes\BFHeroes.exe" +sessionId example1 +magma 1 +magmaHost SERVER_IP +magmaProtocol http +webBrowser 0 +soldierName Example +multi 1 +joinServer SERVER_IP:18568
python bindhook\join_client.py --client 2 "C:\Games\Battlefield Heroes\BFHeroes.exe" +sessionId example2 +magma 1 +magmaHost SERVER_IP +magmaProtocol http +webBrowser 0 +soldierName CoolerExample +multi 1 +joinServer SERVER_IP:18568
```

`--client N` only names the log files (`join_clientN_log.txt`, `join_clientN_packets.txt`; client 1 writes `join_client_log.txt`), so two clients on one PC don't overwrite each other's logs: give the second one `--client 2`. `--soldier` is only needed when you pass no game arguments. With no arguments after the exe path, `join_client.py` uses session id `clientN`, `+magmaHost 127.0.0.1` and `BFH_JOIN_SERVER` (default `127.0.0.1:18568`).

### `+multi 1`

The game allows one copy per PC: a second `BFHeroes.exe` finds `BFHeroes_Instance_Mutex` and exits with code 42. `+multi 1` turns that check off, so add it to every client you start on a PC that already runs the game (a second client, or a client next to the dedicated server, which is also a `BFHeroes.exe`). It is harmless on a single client, so the lines above always include it.
