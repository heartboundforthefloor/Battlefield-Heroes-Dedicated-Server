# bindhook: dedicated game server and test clients (Frida)

Runs the retail BFH 1.126 client as a dedicated game server (`+dedicated 1`) and joins it with normal clients.
Every fix is applied in memory with Frida; no game file is changed. Python 3.9+ with `pip install frida`
Blaze and Magma (separate repo) must already be running.

| File | What it does |
|---|---|
| `dedi_crash.py` | Starts the dedicated server on port 18568 (level `BFH_MAP`, default `village`; mode `BFH_GAMEMODE`, default `gpm_tdm`). Patches the exe, opens the listen socket, creates a game player for each connection, sends appearance (CustomizeEvent) and replays existing soldiers to late joiners, and works around the BlazeSDK version-string crash (0xac38f3). Log: `dedi_crash_log.txt`. |
| `join_client.py` | Starts a client that logs in and joins `127.0.0.1:18568` (`BFH_JOIN_SERVER=host:port` to change). `--client N` picks the session/log, `--soldier NAME` the persona. Records every game packet to `join_client[N]_packets.txt`. |
| `py_cmd.py` | Run inside the server's embedded Python once a player is in game (and again when the file changes); output in `py_out.txt`. |

Set `BFH_DEBUG=1` before starting to turn on the diagnostic hooks and log lines used while bringing the server up
(packet hex dumps, ghost lists, spawner/kit/round probes, client UI and model probes). They are off by default.

`dedi_crash.py` has a small hero table (`HEROES`) keyed by hero id, with persona/hero ids and team/kit for each
test persona. At start-up it is replaced by the heroes in the Blaze/Magma repo's `blaze\bfh_accounts.json`, found via
`BFH_ACCOUNTS`, else `BFH_BACKEND\blaze`, else `..\blaze` or the Blaze/Magma repo checked out next to this repo; the
built-in table is only the fallback when no accounts file is found.

Status (2026-11-30): two players on one PC can join, see each other on foot and in vehicles, fight, respawn and
leave. Vehicles respawn the way the map defines it (a team's base vehicle is created when a player of that team spawns
at the base and the old one is gone). Fixed 2026-12-11 (`MEMTHREAD-FIX`, needs a test): the memory.dll "deallocating main thread memory" box, followed by an
access violation at MemoryDll.dll+0x28a2, about 10 minutes after a client launch (12-10 Example in a round, 12-11
NatGunner idle in the menu). memory.dll saves the thread that runs its DllMain as its "main thread"; only that thread
gets chunk-pool blocks, and freeing one on another thread is fatal. `frida.spawn` runs process start-up (every static
DllMain) on its own injected thread, which then exits, so memory.dll keeps a dead thread id; once Windows reuses that
id for a game worker thread, the game thread soon frees one of its pool blocks. `join_client.py` now writes the game's
primary thread id into memory.dll at the exe entry point (log line `MEMTHREAD-FIX: memory.dll main thread X -> Y`).
Not the server. `dedi_crash.py` also uses spawn and is unchanged.

## Maps and modes

The game accepts only the modes listed in the level's `Levels\<map>\Info\<map>.desc` (the `GameModes` folders in
`server.zip` include modes the .desc does not list; those are refused and the server falls back to village / gpm_tdm).

- gpm_hoth: Mayhem, Smack2, smack2_night, woodlands, ruin, ruin_snow, seaside_skirmish
- gpm_cdm: village, royal_rumble, ruin, seaside_skirmish
- gpm_ctf: village, village_snow, royal_rumble, royal_rumble_day, heat, lake, lake_night, Lunar
- gpm_tdm: every map except Lunar, royal_rumble_day, ruin and ruin_snow

PowerShell: `$env:BFH_MAP = "woodlands"; $env:BFH_GAMEMODE = "gpm_hoth"; python dedi_crash.py`

Tested: village gpm_tdm, woodlands gpm_hoth (spawn, flag capture, round end and restart, scoreboard names),
village gpm_ctf (flag pickup, captures, round end with the War Room / stats screen, next round),
gpm_ctf on the seven other CTF maps (2 humans, 2026-12-11).
village gpm_cdm (heats; a player who joins mid-heat waits in the overhead camera until the next heat, by design).

Round end: the server sends each player an EndOfRoundEvent (opens the War Room / stats screen) only after every player's
backend stats operation (a WarRoomStats re-download) finishes. With Blaze serving every stat group that now happens
at once; if it has not after 8 s, `dedi_crash.py` patches the wait out (0x52e42e, 0x52e463; `BFH_EOR_PATCH=1` patches
it from the start).

Game reporting: after the EndOfRoundEvents the server submits an end-of-round report to Blaze (GameReporting
submitTrustedEndGameReport); the Blaze server adds it to each player's saved stats (the Blaze/Magma repo's `blaze\bfh_accounts.json`)
and logs it to the Blaze/Magma repo's `blaze\game_reports.jsonl`. `BFH_REPORT=0` turns the report off.

The server logs in to Blaze as its own soldier, **GameServer** (persona 341, in the Blaze/Magma repo's `blaze\bfh_accounts.json`, with
the same stat seed as Example3 in `bfh_stat_groups.json`). Nobody plays it, and the name matches the games' Blaze
`host_name`. `BFH_SERVER_SOLDIER` picks another persona (until 2026-12-04 the default was Example3). The report is only
sent when no player uses the server's soldier, so never start a client as GameServer. Example3 (340) is now free
for a third test player.
