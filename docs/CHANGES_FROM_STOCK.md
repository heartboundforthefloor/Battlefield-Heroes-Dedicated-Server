# Changes from stock and assumptions

What this project changes compared with the stock Battlefield Heroes game (client install 1.126.254667.0 run as a dedicated server), and what it assumes where the original server behaviour is unknown. For settings and how to use them, see the main `README.md`. "Stock" means the game files as shipped in the client install; EA's own server package (with its own scripts) is not available, so several items below fill gaps it would have filled.

The same file is in the bfhdedi repo at `docs/CHANGES_FROM_STOCK.md`.

Labels: **[fix]** stock bug or missing piece repaired; **[rule]** changes how the game plays; **[stand-in]** replaces something EA's backend or server package did; **[assumption]** a choice made without proof of the original behaviour.

## 1. Game server binary: in-memory patches (`bindhook/dedi_crash.py`)

The stock exe is never changed on disk; `dedi_crash.py` starts it under Frida and patches it in memory.

Making `+dedicated` run at all **[fix]**
- No-GUI crashes: level `.desc` name localisation, the window/minimised check in the main loop, render-geometry update, and a stand-in `GeometryTemplateManager` (stub vtable) for globals only the client renderer creates.
- Engine asserts that would break into a debugger are logged and skipped.
- A one-shot client-only report (engine event 12,6) is skipped.
- BlazeSDK version-string crash at start-up (`VERCMP`): the comparison is given `0.0.0.0`.
- The stock exe never calls the game server's network-processing function; the dedi runs it from the server tick (`NETPROC`).
- CTF flag pickup crashed in a HUD-only update (no HUD on a server): that block is skipped.

Players joining **[stand-in]**
- The server never creates a game-logic player for a remote connection (the Blaze join path did that); the dedi creates one with the game's own creator (`CREATEPLAYER`), sends appearance (`CUSTOMIZE`), and resends MapInfo and pickups to late joiners.
- **[fix]** A player's first-spawn appearance (`CustomizeEvent`) that carries no equipment yet (CDM spawns everyone at the same instant at round start), or a late-joiner resend sent while the player is between spawns, is built and broadcast again every 2 s, up to 5 times, until it does (`CUSTRETRY`); otherwise the other clients draw a default soldier with a floating name tag. (2026-12-11: the emptiness check reads event bytes the constructor does not fill, so it is not reliable; see `JOINLOOK`.)
- **[fix]** A joining player is sent the look of every player already on the server in the join itself, also of players who have not spawned in this round yet (`JOINLOOK`). The client redraws other heroes in one pass after joining and then only while its own player is dead, so a later look left them in the default body. Stock behaviour kept: a player who joined earlier can see a later joiner in the default look until their own next death or a round restart.
- Player validation waits for a backend that isn't there and kicks after ~25 s (code 0x21): a timed-out entry counts as validated.
- Item ownership: the server has no backend inventory, so every item counts as owned (otherwise kick code 0x15). **[assumption]** Ownership is enforced by Magma/Blaze entitlements instead (non-starter cosmetics need a Magma `<id>-UNLM-` entitlement or the client resets them).
- Silent connections are dropped after `BFH_DEAD_TIMEOUT` (20 s); plain UDP has no "gone" signal. The box uses 60 s: a client loading a new map can be silent for about 21 s.
- Blaze does not count a reported game under `BFH_MIN_GAME_SECONDS` (30 s; 0 = count all) in which the player earned no score, XP or Valor Points: leaving just after the next round started, or a map switch, otherwise saves an extra loss.
- A client with no known hero (never logged in to Blaze) is kicked about 2 s after joining instead of playing as a fallback hero; `BFH_UNKNOWN_HERO=fallback` keeps the fallback for offline tests.

Spawning **[fix]**
- The round loop skipped auto-respawn for the ranked (Blaze) game type, CDM and hoth ("respawning is driven elsewhere", i.e. by EA's backend). Those skips are removed, so players respawn in all modes.

Round start **[fix]**
- The game ignores `sv.numPlayersNeededToStart` while `sv.ranked` is on and uses 2 per team, so a 1v1 never started. The dedi applies the file's value (`BFH_PLAYERS_NEEDED` overrides). Optional replacement check `BFH_MIN_PER_TEAM` / `BFH_MINPLAYERS` (test setups).
- The game also ignores `sv.roundsPerMap` while ranked (setter 0x47a76a) and plays 3. `BFH_ROUNDS_PER_MAP=N` makes the dedi write N into the live settings; unset = stock.
- Ranked/unranked is one switch, the first `sv.ranked` line of `ServerSettings.con`, applied by the dedi.

Warmup **[rule]**
- The wait after the warmup round is 3 s instead of the stock 30 s (`BFH_WARMUP_EOR_SECONDS`, 0 = stock).

End of round **[fix]/[stand-in]**
- The end-of-round screen waited for a per-player backend download (WarRoomStats) that never finished without Blaze, so it never showed. With Blaze's `GeneralStats.Light` group it completes; a fallback patch (`BFH_EOR_PATCH=1`) skips the wait.
- The game's own XP (boosters included) is put into the end-of-round report (`BFH_GAME_XP`).
- End-of-round watchdog: if the end-of-round screens have not gone out 8 s after the round ends (Blaze down, a player sharing the server's persona), the fallback patch is applied then, so the screen still shows.
- Blaze restart **[fix]**: when the server's Blaze connection drops, the game frees the server's LocalUser but leaves it on the user-listener list (the same bug as the client's hero switch, section 3), and the next user event crashed the server (illegal instruction in the heap, from 0xa630d2). `dedi_crash.py` uses the same hook at 0xa635ec with the same byte check (`BLAZELOSS-FIX:`). The server then stays up, logs back in to the new Blaze as its own persona, and the round in progress is reported normally (box test 2026-12-10: Blaze restarted 3 min into a 2-bot round, one report per hero at the round end).
- XP at join **[fix]**: the game's stats script sets each joining player's XP from a lookup that is a stub returning 0 in this exe, which emptied the HUD XP ring. For 8 s after a join the dedi puts the hero's saved XP (and level) back; later changes (in-round level-ups) are left alone.
- The report is sent to Blaze for every player (the stock "validated" check is skipped).

CTF **[rule]** (all on by default, each can be turned off)
- `BFH_CTF_DROPFIX`: a dropped flag can be picked up and returns home after 45 s.
- `BFH_CTF_RETURNMSG`: a single-flag "returned" message instead of "Both flags returned".
- `BFH_CTF_RETURN_ASSIST`: team-mates near their own dropped flag (up to 4, within 5 m, `BFH_CTF_ASSIST_RADIUS`) speed its return: N near it = (1 + N)x. **[assumption]** Our own rule; clients' countdown keeps the normal rate.
- `BFH_CTF_STALEMATE_FIX` **[fix]**: a flag dropped while no stalemate is running no longer pauses the stalemate timer (stock never cleared the pause, so both flags later went home at once).
- Ties kept stock: when the 600 s limit runs out, the game's own `gpm_ctf.py` decides. Nobody scored: team 1 wins. Otherwise it compares the two teams' tickets, and equal tickets go to the team that scored first. Not changed.

Mission status **[fix]** (`BFH_MISSION_STATUS`)
- Each hero's completed missions are loaded into the server's mission check at join. Stock loaded none, so missions with completed prerequisites were dropped and completed one-time missions kept.

Optional / off by default: `BFH_GEAR` (server applies Workshop upgrades itself; Magma entitlements already do it), `BFH_EOR_PATCH`, test switches (`BFH_END_ROUND_AT`, `BFH_TEST_GIVEXP`, `BFH_DEBUG`).

## 2. Server Python the client install lacks (`server_python/`, `server_mods/`)

All of these are our own code (no code from EA's server package). The game's own scripts are not edited.

- `bf2/stats/rank.py` **[stand-in]**: handles the engine's `PlayerXP` event (round XP totals for the end-of-round page; in-round level-ups, message and HUD ring). Level table matches Blaze's. Also logs missions to `rank_xp.log`.
- `bf2/stats/endofround.py` **[stand-in]**: minimal; sends the end-of-round data block to clients. Without it the stats script's end-of-round step errored and stopped.
- `bf2/killargs.py` **[fix]**, loaded from `rank.py`: the game sends `PlayerKilled` with 6 values (attacker's active ability added); the game's `gpm_ctf.py` handler takes the old 5, so every CTF kill raised a TypeError. At import, its handler is swapped for one that accepts both. Effect: the game's own Conquest kill step now runs in CTF: +25 defend score for killing an enemy inside a flag your team holds (on village CTF only the middle fountain flag; the bases can't change team), flag-defense mission progress, flag-area update on death. The Hero of the Hill handler (`gpm_hoth.onPlayerKilledHOTH`, also 5 values) is adapted the same way, so HotH kills run Conquest's kill step too.
- `bf2/hothmissions.py` **[assumption]**, loaded from `rank.py`, deployed 2026-12-11: Hero of the Hill rocket captures count for flag-capture missions (Conquest I-IV and any other mission with a "Capture Flag" goal). At import, `HothGameModeController.updatePlayerScore` is wrapped: stock scoring runs first, then for a capture it calls `bf2.Missions.onFlagCapture(player, False)`. The game's file is not changed. Evidence and assumptions:
  - **Evidence against:** neither HotH script we have credits missions: the client install's `gpm_hoth.py` and the original 1.42 server's (older than the client's copy) both only add HotH score and `rocketCaptures`. Missions use `GPM_ANY` (any mode) and the owner remembers completing Conquest missions in HotH on the live servers; a later server version may have added it. Without the hook, the only way to complete them here is TDM (below).
  - **[assumption]** every player the game counts as capturing (`scoringPlayers`: the capturing team's players inside the rocket's area when it changes team) gets one call, as Conquest's `gpm_cq.py` does for a flag.
  - **[assumption]** each counts as a full capture (`isAssist` False), as in `gpm_cq.py` (its assist handling is a TODO, always False). `onFlagCapture` then feeds both the "capture or assist" goal (`CRITERIA_FLAG_CAPTURE_LAZY`, used by Conquest I-IV) and the pure capture goal.
  - **[assumption]** a neutralize (rocket taken from the other team but not yet own) does not count, as in Conquest, where a neutralize only adds `cpNeutralizes`.
  - **[assumption]** HotH counts the same as a Conquest flag: no extra weight, no HotH-only mission rule. The other goals (score, kills) already count in any mode.
  - Not changed: holding the rocket, the launch, `rocketCaptures`, HotH score and War Room points stay stock.
- Note: our `gpm_tdm.py` reuses Conquest's flag code, so TDM flag captures count for missions. The original 1.42 server's own `gpm_tdm.py` does the same (stock Conquest controller), so this is original behaviour (Example completed Conquest I that way on 2026-12-07).
  - **[assumption]** Whether EA's live CTF servers gave defends is unknown (their `gpm_ctf.py` may have had the same bug). Kept by decision.
  - The "defend" on-screen message is a Conquest event the CTF HUD doesn't show; only the score changes. Stock client behaviour.
  - Not applied to `gpm_cq.py` (Conquest) or `gpm_hoth.py`, which have the same 5-value handler (one line each if wanted).
- `admin/default.py` **[stand-in]**: our own remote admin console (rcon) in place of the old server's DICE admin folder (installed in `install/admin/`, loaded by `sv.adminScript "default"`). Off unless `BFH_RCON_PASSWORD` is set; listens on 127.0.0.1:4711 by default (`BFH_RCON_PORT`, `BFH_RCON_BIND`). Old-style seeded MD5 login and in-game `rcon login`; players, kick, ban (whole user account) / banhero (one hero) / unban / banlist, say, map, nextmap, restart, exec; 5 failed logins lock an address out for 10 minutes; every action in `rcon.log`. The old folder's autobalance, team-kill punishment and rank checks are left out (they need `bf2.serverSettings` and `gameLogic.sendClientCommand`, which this game lacks). `ban` keeps the player's user account id (looked up from the hero in `bfh_heroaccounts.txt`, written by dedi_crash.py) in `bfh_accountbans.txt`; `banhero` keeps hero ids in `bfh_herobans.txt`; the script kicks a banned player when they join, rcon on or off. **[design]** It also kicks a second copy of a hero that is already playing (same hero on two clients; the stock game let it in as `<name>_2`), 2 s after it joins, with "<name> is already playing on this server"; the first copy stays. dedi_crash.py keeps the first copy's round report either way (a hero's earlier game player is forgotten only once its connection is gone). Not the engine's ban list: `admin.banplayer` bans the account id slot, which holds the hero id in this setup, and a client connects with its user account id (box test 2026-12-09: the banned hero got back in); `admin.addaccountidtobanlist` added nothing in the same test.
- `game/gamemodes/gpm_tdm.py` **[stand-in]/[rule]**: our own TDM. Without it the game ran TDM maps as Conquest (every death costs 1 ticket, flags do nothing). Rules:
  - a kill by another player takes the killer's team's ticket multiplier off the victim's team (from flags held; village: bases 0.5, other flags 0.25; river: bases 1, other flags 0);
  - whole tickets only, fraction dropped (multiplier up to 1 = 1 ticket, above 1 = 2, 0 = nothing), matching the original script's truncation;
  - suicides and falls cost nothing; no ticket drain for holding flags;
  - no revive refund (this game has no revive);
  - **[assumption]** these follow the original server's TDM rules as known; flags, capture scoring and round end are the game's own `gpm_cq.py`.
  - `BFH_TDM_TICKETS=N`: N start tickets per team (ranked too). The game's Python has no `os.environ`, so `dedi_crash.py` writes it to `bfh_tdm_settings.txt` in the install folder (removed when unset).
  - No round time limit: tried and removed. The TDM HUD has no round clock (only the CTF HUD has one), and village TDM sets no limit in its map files.

## 3. Blaze (`blaze/bfh_blaze_server.py`) **[stand-in]**

Replaces EA's Blaze login/redirector/game/stats services. Behaviour choices:
- Level-ups from report XP, with the game's XP table (`BFH_LEVELUP`).
- **[assumption]** +1 Hero Point (Magma `_DH`) per even level (`BFH_LEVELUP_HEROPOINTS`).
- XP Booster multiplier only for the score-based XP estimate when a report has no XP (`BFH_XP_BOOSTERS`).
- War Room `getStats` reply (`BFH_GETSTATS`).
- Mission progress from the round report is saved and survives a relog; completed missions are counted (`BFH_MISSION_SAVE`). Mission picks from the game menu are applied at the next join (`BFH_MISSION_PICKS`; the client never sends picks to the server, so the test client posts them to Magma).
- **[assumption]** Swapping a slot to a different mission zeroes that slot's progress.
- **[assumption]** A player is not removed from the Blaze game when its client reports the game connection lost (`BFH_MESH_LOST_REMOVES` off; the live server removes them).
- No per-player login yet: any session token maps to the first account (`accept_any_token`); see README "Hosting for other people". With `accept_any_token` on, a token Magma issued (`magma_tokens.json`) logs in to the account Magma issued it for, so a `+sessionId` mapped to another account in `magma_state.json` lands there. dedi_crash.py finds a joining hero after any account id that owns it (it used to look only after account 22).
- Public-server hardening (README "Hosting for other people"; limits can be set in `blaze/server_config.json` or on the command line):
  - Before a login succeeds, only getServerInstance, preAuth, ping, fetchClientConfig and login are answered. Anything else gets error 0x0B. **[assumption]** The client never sends anything else first, and every connection in the traces confirms this.
  - A known email with a wrong password is refused, where it used to fall through to `accept_any_token`. After 5 failed logins (`--max-failed-logins`), the connection is closed.
  - **[assumption]** A connection is dropped after 120 s with no packet (`--idle-timeout`, 0 = off), or if it takes more than 15 s to send its first bytes and finish SSL (`--handshake-timeout`). This relies on clients and the dedi pinging every 15 s, as the traces show; a dedi silent for over 2 minutes, for example during a long map load, would be dropped.
  - A packet can be at most 256 KB, or 16 KB before login. The server takes at most 256 connections in total, and per address 16 open and 30 new per minute; loopback is exempt from the per-address caps. The tunnel proxy relays at most 64 clients, 8 per address.
  - `bfh_accounts.json` stores a PBKDF2 `password_hash` and `sha256:` token digests. Plaintext in an older file is converted on first load (`manage_players.py set-password`).
  - Passwords, tokens and session keys are redacted in the `--trace` file (`--trace-secrets` keeps them).
  - GameReporting (end-of-round reports) is accepted only from the game server's own login: a persona named in `BFH_SERVER_SOLDIER` (default `GameServer`, comma list). Anyone else gets error 0x0B and a `REFUSED` log line; nothing is saved or applied. Before this any logged-in player could send a made-up report. **[assumption]** Stock clients never send GameReporting; only the dedi does (all 491 saved reports on the test box came from the server's persona).
  - The game server's persona (`BFH_SERVER_SOLDIER`, default `GameServer`) shares the LAN account with the players, so players saw it in their hero list and could pick it. Blaze now leaves it out of the persona lists (login, listPersonas, loginPersona) for connections that are not from the game server's addresses (loopback, Blaze's `--host`, `BFH_BLAZE_SERVER_IPS`) and refuses loginPersona as it from anywhere else.
  - Hero switch from the menu: the client does logoutPersona + loginPersona(new hero) on the same connection. The stock client crashes there: UserManager vfn 0xa635b0 frees the LocalUser without removing it from the user-listener list at UserManager+0x174, where its constructor registered it (0xa631a8). The new hero's UserAdded dispatch (0xa639ef) then calls the freed object, and it crashes once the hero preview reuses that heap block. `join_client.py` hooks 0xa635ec (esi = LocalUser, ebp = UserManager) and nulls its entries in that list and in its pending-add buffer; the dispatcher skips nulls. The hook checks the pristine bytes at 0xa635da first (`HEROSWITCH-FIX:`). The same free runs when the Blaze connection drops; the hook covers it too, and after a Blaze restart the client logs back in as its current hero. Answering the old name with the picked hero in Blaze doesn't work: the client checks the persona it gets against its `+soldierName` and logs out.
  - memory.dll crash under Frida (`MEMTHREAD-FIX`, `join_client.py`, 2026-12-11): memory.dll records the thread that runs its DllMain (MemoryDll+0x28c1 -> [+0xd278]) as the main thread; only it gets chunk-pool blocks, and a pool block freed by another thread raises "thread N is deallocating main thread memory", then crashes on purpose (+0x28a2). `frida.spawn` runs process start-up on Frida's injected thread, which exits, so the recorded id is a dead thread's; when Windows reuses it for a game worker thread (on this PC an id came back after 1-4 min), the game thread later frees one of its blocks and dies (seen ~10 min after launch). The client hooks the exe entry point (0x9f0e5f) and writes the primary thread id there, as a normal launch has it. Checks MemoryDll bytes first. Not a stock-game bug: a launch without Frida never hits it.
  - Matchmaking (startMatchmaking) puts a player on the hero's own side, from its CoreStats `team` stat (1 National, 2 Royal), the side the game plays the hero on. Before, Blaze balanced teams itself, so its log line and its game setup message (TIDX) could name the other team. A hero with no known side still goes to the smaller team.
  - `manage_players.py add` gives a new hero the game's own starter look, weapons, ability and emotes for its side and class (`DefaultCustomization.xml` in `Items_server.zip`; `--copy-look` keeps the old copy-the-template behaviour). Before, it copied the template's loadout, which a hero of another class can't use, and a client sent in with `+joinServer` skips the PLAY NOW weapon check, so the hero joined with nothing equipped. `--kit` now takes the game's numbers: 0 Commando, 1 Soldier, 2 Gunner (team 1 National, 2 Royal).

## 4. Magma (`magma/magma_server.py`) **[stand-in]**

Replaces EA's Magma web services (store, inventory, entitlements, demangler stub).
- New heroes start with 5000 Valor Points, 5 chest keys, 5 chests (`--start-valor/keys/chests`). **[assumption]** Test-friendly defaults, not the live game's.
- Treasure chests give only `magma/chest_prizes.json` items (permanent items with a reveal picture and a name, plus consumables sold in the store and not event-themed, with their count (the open reply carries the new total), only those for the hero's side or both; `BFH_CHEST_PRIZES=all` for any item) **[assumption]**: the real prize list is lost. Items inside a bundle get the catalogue item's count (bandages from a supplies box: 5, not 0). A mission removed from a slot in the menu is passed on like a pick (`join_client.py`).
- Refunding abilities gives the Hero Points back (`BFH_REFUND_ABILITIES`).
- Valor Points credits are de-duplicated by the game server's transaction id: the server sent a completed mission's VP twice with one id, and a repeated id is credited once.
- The store's Developer's Set bundle appears in Hot Deals. It comes from the catalogue data (`magma/catalog/bundles.xml`) and was kept as is by decision.
- Store Hot Deals pictures are served locally from `magma/static/hotdeals/` (`BFH_MAGMA_LOCAL_IMAGES`); the catalogue no longer points at any outside host. Their URL never carries a port (the Windows client's cache file name would become an NTFS alternate data stream), so pictures show only when Magma is reachable on port 80 (or `BFH_MAGMA_IMAGE_BASE`). 4 pictures are missing and left empty.
- Cosmetics outside each kit's starter set need a Magma entitlement (`<id>-UNLM-`), or the client resets them.
- War Room territories (`api/warRoom/getAllTerritories`): off by default, the reply is the live server's empty list. `BFH_WARROOM_TERRITORIES=1` serves 26 test territories (Alpha..Zulu, ids 101..126, the fields the client's parser reads), or a path to a JSON file serves that file. Added as a test; it does not make the end-of-round war stats page open, so it stays off.
- Public-server hardening (limits can be set in `magma/server_config.json` or on the command line):
  - Only persona ids in `bfh_accounts.json` get Magma data. Any other id gets a 404 (`PERSONA_NOT_FOUND`), where it used to create a new wallet.
  - At most 2000 session cookies, 2000 auth tokens and 2000 relationship statuses are kept, oldest dropped first, and a status body is cut to 1 KB.
  - A request body can be at most 2 MB, and a client that stalls mid-request is dropped after 30 s. The server takes at most 256 connections in total, and per address 16 open and 120 new per minute; loopback is exempt from the per-address caps.
  - Cookies, tokens and passwords are redacted in the console and in `magma_log/`, which gets at most 5000 files per run.
  - Game-server-only routes answer only loopback, the `--peer` IP and the allowlist `BFH_MAGMA_SERVER_IPS` (`--server-ips`, `"server_ips"`); others get 403 and a `REFUSED` line. The routes: wallet credit, `api/game/eorreported`, `api/warRoom/clearUserStats`, `nucleus/entitlement/<id>/useCount/<n>`, `nucleus/entitlement/<id>/status/<s>`, `nucleus/stackEntitlementUseCount`. Evidence: in the exe these are one block of `backend::Magma` methods (vfns 0xa4 wallet credit, 0xa8 useCount, 0xac status, 0xb4 stackEntitlementUseCount, 0xb8 eorreported); on the box the dedi's own HTTP log shows it making the wallet credits and eorreported calls, no client log ever shows one, and stackEntitlementUseCount carries the server's own user id (22). useCount and status were never called in any log; **[assumption]** they are server calls like the rest of that block. Purchases, refunds, equip and wallet reads stay open.
  - Magma has no login of its own: it trusts the `magma=` cookie, so anyone who can reach it can act on any persona.
- Licensing: the store catalogue and the Hot Deals pictures are game store content, not our work; they are kept locally only so the store works without any outside host. Our own server scripts (section 2) contain no code from EA's server package.
- Port 80: on the Linux test box, port 80 is reached through a forward to Magma's 8080 that is deliberately not permanent (a reboot clears it); `lan_start.sh` sets `BFH_MAGMA_IMAGE_BASE` only while it exists.

## 5. Client

- The stock client accepts the redirector's certificate (no client patch needed; tested 2026-12-11). Hosts-file entries point `gosredirector.ea.com` and `demangler.ea.com` at the server.
- The client's HUD files are not changed (so no TDM clock, no CTF "defend" message).
- Test client only: `bindhook/join_client.py` joins the game server named by `BFH_JOIN_HOST` on PLAY NOW (default: the `+joinServer`, else the `+magmaHost` host).

## 6. Known stock issues left alone

- `gpm_cq.py` and `gpm_hoth.py` kill handlers have the same 5-value bug as CTF had (not fixed; only matters for Conquest/hoth maps).
- Python errors in game scripts don't reach any log we keep; a failing handler is silent.
- Village TDM has no round clock on the HUD; CTF has one (600 s from the map).

## 7. Test status on Valor Village (village)

- CTF: well tested (captures, dropped flags, return assist, stalemate, the 600 s time-limit end, ranked XP); defend score verified in a real round.
- TDM: done (default tickets full round, custom start tickets, kills to 0, one end screen, XP saved once).
- CDM: never run on village (only on ruin and seaside_skirmish). `village_snow` never started.
