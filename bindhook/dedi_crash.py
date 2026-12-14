"""Spawn the game in +dedicated mode under Frida: applies in-memory patches, logs bind() calls and crashes.

Usage:
    python dedi_crash.py "C:\\path\\to\\Battlefield Heroes\\BFHeroes.exe" [extra args...]
    (or set BFH_EXE to the exe path)
Output also goes to dedi_crash_log.txt next to this script.
"""
import os, sys, time, frida

exe = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("BFH_EXE", r"C:\Games\Battlefield Heroes\BFHeroes.exe")
# The server logs in to Blaze/Magma as GameServer (persona 341), a soldier nobody plays; it matches the games'
# Blaze host_name. BFH_SERVER_SOLDIER=Example3 (or any persona in bfh_accounts.json) still works.
extra = sys.argv[2:] or ["+sessionId", "server1", "+magma", "1", "+magmaHost", "127.0.0.1", "+magmaProtocol", "http",
                         "+webBrowser", "0", "+soldierName", os.environ.get("BFH_SERVER_SOLDIER", "GameServer"),
                         "+dedicated", "1", "+multi", "1", "+loadLevel", os.environ.get("BFH_MAP", "village"), "+gameMode", os.environ.get("BFH_GAMEMODE", "gpm_tdm"),
                         "+maxPlayers", "16", "+port", "18568"]


def load_hero_table():
    """Hero table for the JS (HEROES/HERONAMES), built from Blaze's data so a player added to bfh_accounts.json
    (e.g. with blaze/manage_players.py) needs no edit here. Per persona: account = user_id, team/kit/level = the
    CoreStats values Blaze serves that persona (its saved stats, else its seed in bfh_stat_groups.json, else the
    template seed 339; the client reads the same 'team'/'kit' stats for itself), app = settings.appearance.
    Files: env BFH_ACCOUNTS (and BFH_STAT_GROUPS), else $BFH_BACKEND\\blaze, ..\\blaze or the Blaze/Magma repo checked out next to this repo.
    Returns ({hero id: entry}, message). The JS keeps its built-in table as the fallback."""
    import json
    here = os.path.dirname(os.path.abspath(__file__))
    be = os.environ.get("BFH_BACKEND")
    cands = [os.environ.get("BFH_ACCOUNTS")] + ([os.path.join(be, "blaze", "bfh_accounts.json")] if be else []) + [os.path.join(here, "..", d, "bfh_accounts.json") for d in ("blaze", os.path.join("..", "Battlefield-Heroes-Blaze-and-Magma-Server", "blaze"), os.path.join("..", "Battlefield Heroes Blaze and Magma Server", "blaze"))]
    acc = next((p for p in cands if p and os.path.exists(p)), None)
    if not acc:
        return {}, "no bfh_accounts.json found (BFH_ACCOUNTS), using the built-in hero table"
    sg = os.environ.get("BFH_STAT_GROUPS") or os.path.join(os.path.dirname(acc), "bfh_stat_groups.json")
    try:
        accounts = json.load(open(acc, encoding="utf-8")).get("accounts", [])
        groups, seeds = {}, {}
        if os.path.exists(sg):
            d = json.load(open(sg, encoding="utf-8")); groups, seeds = d.get("groups", {}), d.get("seed_values", {})
        names = [s.get("NAME") for s in groups.get("CoreStats", {}).get("stats", [])]
        table, n = {}, 0
        for a in accounts:
            for p in a.get("personas", []):
                core = (p.get("stats") or {}).get("CoreStats") or seeds.get(str(p["id"]), {}).get("CoreStats") \
                       or seeds.get("339", {}).get("CoreStats")
                def stat(nm, dflt):
                    try: return int(core[names.index(nm)]) if core and len(core) == len(names) else dflt
                    except (ValueError, IndexError): return dflt
                app = [int(x) for x in str((p.get("settings") or {}).get("appearance", "")).split(";") if x.strip().lstrip("-").isdigit()]
                n += 1
                team = stat("team", 1 + (n + 1) % 2)  # no stats at all: alternate 1, 2, 1, ...
                table[int(p["id"])] = {"name": p["name"], "persona": int(a["user_id"]), "hero": int(p["id"]),
                                       "f34": team, "f38": stat("kit", 1), "app": (app + [0, 0, 0])[:3],
                                       "level": max(1, stat("level", 1)), "xp": max(0, stat("xp", 0))}
        return table, "hero table from %s: %s" % (acc, ", ".join("%s (%d) team %d kit %d level %d xp %d" % (
            h["name"], i, h["f34"], h["f38"], h["level"], h["xp"]) for i, h in table.items()))
    except Exception as e:
        return {}, "reading %s failed (%s), using the built-in hero table" % (acc, e)


HERO_TABLE, HERO_TABLE_MSG = load_hero_table()
JS = r"""
function bt(ctx) { return Thread.backtrace(ctx, Backtracer.FUZZY).slice(0, 12).map(function (a) {
  var m = Process.findModuleByAddress(a);
  if (m && m.base.equals(Process.enumerateModules()[0].base)) return 'exe!' + a.sub(m.base).add(0x400000);
  return m ? (m.name + '+' + a.sub(m.base)) : a.toString(); }).join(' <- '); }
function exp(mod, name) {
  try { return Process.getModuleByName(mod).findExportByName(name); } catch (e) { return null; }
}
// In-memory patches (static VA in the 0x400000-based image -> new bytes). Image is relocated at runtime.
var PATCHES = [
  // blazeSockets default -> false (same as the 1-byte file patch; harmless if already applied)
  [0x4c2ded, [0xc6, 0x45, 0xf3, 0x00]],
  // level .desc parser: skip localizing <name> (needs the GUI/localization manager, null in +dedicated)
  [0x4bf2b3, [0xeb]],
  // engine event (12,6) one-shot client report (Backend/sessionId/admin): reads a client-only member, skip it
  [0x421812, [0xe9, 0x03, 0x08, 0x00, 0x00, 0x90]],
  // assert/log dispatcher: never int3 + write to address 0 when an assert asks to break; log it and go on
  [0xb1f31b, [0xeb]],
  // 0x73687d (render-geometry update, called with this=[obj+0x2a0], null in +dedicated): it only checks that
  // GeometryTemplateManager exists, which our stand-in makes true. Replace that check with a null-this check.
  [0x736888, [0x85, 0xf6, 0x0f, 0x84, 0x80, 0x02, 0x00, 0x00, 0x90, 0x90, 0x90, 0x90]],
  // main loop: game->[+0x10] (window/renderer, null in +dedicated)->vfn 0x34 gives the HWND for an
  // IsIconic() check; skip that whole window block straight to the loop tail at 0x426875
  [0x426692, [0xe9, 0xde, 0x01, 0x00, 0x00]],
  // PlayerValidator (GameServer +0x1e8) waits ~25 s for the backend to validate a joining player (entitlement,
  // level, team, kit); with no backend it times out and kicks with code 0x21. Treat a timed-out entry as validated.
  [0x514b23, [0x90, 0x90]],
  // (round logic 0x52a77b 'not enough players' is rewritten below, after the patch list)
  // (2 per team; rcon can't change it). Keeps the round in pre-game. Always return false (xor al,al; ret).
  // round update player loop 0x5315a7: skip auto-respawn when settings+0x8c && GameServer vfn10c (game type +0xa4 == 1, the
  // Blaze/ranked type) -> in that mode respawning is driven elsewhere. Don't skip (jne 0x53164c -> 6 NOPs).
  [0x5315a7, [0x90, 0x90, 0x90, 0x90, 0x90, 0x90]],
  // same loop, the other two game types that skip it: vfn11c (+0xa4 == 0x10, gpm_cdm) at 0x5315bd (6-byte jne) and
  // vfn110 (+0xa4 == 2, gpm_hoth) at 0x5315d3 (2-byte jne). Without these, players never spawn in cdm/hoth.
  [0x5315bd, [0x90, 0x90, 0x90, 0x90, 0x90, 0x90]],
  [0x5315d3, [0x90, 0x90]],
  // CTF flag (CtfObject, vtable 0xf75194) carried-state update 0x6a8ffc ends by updating the HUD through HudManager
  // [0x13bd0c4], which is null on a dedicated server -> crash at 0x6a909a when a player picks up the flag.
  // The HUD block 0x6a9095..0x6a90c9 only feeds the HUD: jump over it to the epilogue 0x6a90cf (jmp +0x38).
  [0x6a9095, [0xeb, 0x38]],
  // end of round 0x52e3ce: the EndOfRoundEvents (the clients' War Room / stats screen) go out once every player is
  // flagged 0x2000 AND a backend-ready flag (singleton [0x133548c] vfn14 -> vfn24, byte +4) is set; otherwise only after a
  // 30 s timeout, the same moment the next round starts, so the screen never shows. The run of 12/01 02:40 showed the
  // global flag is set (1); what never completes is the per-player one: endGame starts a backend operation 0x2000 on each
  // player's Backend object (player vfn 0x5fc, vfn 0xac(0x2000, 1)) and this loop waits for vfn 0xb8(0x2000) = done.
  // With no Blaze connection it never finishes. Don't let it clear the all-done flag (mov [ebp-1],al at 0x52e42e -> NOPs).
  // That operation is the backend Soldier re-downloading WarRoomStats (bit 0x2000) through Blaze; with the Blaze server's
  // GeneralStats.Light group in place it completes, so these two patches are only a fallback now: BFH_EOR_PATCH=1.
  [0x52e42e, [0x90, 0x90, 0x90], 'eor'],
  [0x52e463, [0xeb], 'eor'],
  // item ownership 0x6ebb51 (player vfn 0x474): the server has no backend inventory for joined players, so unlockable
  // weapons count as not owned and 0x71f233 kicks with code 0x15. Treat every item as owned (jne 0x6ebbd0 -> jmp).
  [0x6ebb91, [0xeb]],
  // same check, earlier exit: items whose vfn 0x1b0 is false fail when arg2 == 0 (the weapon check passes 0). NOP the je.
  [0x6ebb7f, [0x90, 0x90]],
  // soldier weapon check 0x71f233: if slot 0 still has no usable item, don't kick (code 0x15); je 0x71f2c5 -> jmp
  [0x71f277, [0xeb]],
  [0x4839b1, [0x8b, 0x45, 0x0c, 0xeb, 0xd5]],  // bitstream writeRanged: out-of-range value -> write the minimum instead of error flag + INT3 (player stats field +0x2c was 0x40001)
];
var EOR_PATCH = @@EORPATCH@@;
if (!EOR_PATCH) PATCHES = PATCHES.filter(function (p) { return p[2] !== 'eor'; });
send('EOR: end-of-round backend wait ' + (EOR_PATCH ? 'patched out (BFH_EOR_PATCH=1)' : 'left in place (per-player WarRoomStats download must finish; BFH_EOR_PATCH=1 skips it)'));
var mainMod = Process.enumerateModules()[0];
var delta = mainMod.base.sub(0x400000);
PATCHES.forEach(function (p) {
  var at = ptr(p[0]).add(delta);
  Memory.patchCode(at, p[1].length, function (code) { code.writeByteArray(p[1]); });
  dbg('patched ' + ptr(p[0]) + ' (runtime ' + at + ')');
});
// round logic 0x52a77b 'not enough players' (0x4a bytes): stock returns true while team 1 OR team 2 (PlayerManager
// vfn 0x94(team)) has fewer than sv.numPlayersNeededToStart (getter 0x47a976, settings [0x1349204]+0x15c, constructor
// default 2 at 0x47bc1b). Its console setter 0x47a631 ignores the value while sv.ranked (+0x8c) is on, and the
// shipped ServerSettings.con sets sv.ranked 1 on its first line, so the file's "sv.numPlayersNeededToStart 1" never
// applied: 2 per team, a 1v1 never started (box run 20261206_111343). Reordering the file does not help: the
// settings constructor already sets sv.ranked = 1 (0x47bb49; GSRanked forces it too, 0x47ba83), and ranked must stay
// on (the XP gate 0x52bc99 reads the same +0x8c). So (BFH_MIN_PER_TEAM unset, the default) the dedi puts the file's
// value into +0x15c itself (python reads ServerSettings.con; BFH_PLAYERS_NEEDED=N overrides, 0 = leave the game's 2)
// and the stock check then does N per team by itself.
// Fallback, BFH_MIN_PER_TEAM=N: rewrite the check (hand-assembled, 62 bytes): true while either team has fewer than N
// (0 = no per-team check, both teams counted together, for single-team bot tests) or team1 + team2 < MIN_PLAYERS
// (BFH_MINPLAYERS, default 2).
var MIN_PLAYERS = @@MINPLAYERS@@, MIN_PER_TEAM = @@MINPERTEAM@@;
var PLAYERS_NEEDED = @@PLAYERSNEEDED@@;
if (MIN_PER_TEAM < 0) { var npnLogged = false;
  hookAt(0x52a77b, function () {
    if (PLAYERS_NEEDED > 0) try { var sv = ptr(0x1349204).add(delta).readPointer(), raw = sv.add(0x15c).readS32();
      if (raw !== PLAYERS_NEEDED) { sv.add(0x15c).writeS32(PLAYERS_NEEDED);
        send('ROUND: sv.numPlayersNeededToStart ' + raw + ' -> ' + PLAYERS_NEEDED + ' (ServerSettings.con / BFH_PLAYERS_NEEDED; the game skips it while sv.ranked is on)'); } } catch (e) {}
    if (npnLogged) return; npnLogged = true;
    try { var set = ptr(0x1349204).add(delta).readPointer();
      var n = new NativeFunction(ptr(0x47a976).add(delta), 'int', ['pointer'], 'thiscall')(set);
      send('ROUND: stock start check: each team needs sv.numPlayersNeededToStart = ' + n + ' (raw ' + set.add(0x15c).readS32() + ', sv.ranked ' + set.add(0x8c).readU8() + ')' +
           (n > 1 ? ' -- a 1v1 cannot start; set BFH_PLAYERS_NEEDED=1 or BFH_MIN_PER_TEAM=1' : ''));
    } catch (e) { send('ROUND: stock start check: could not read sv.numPlayersNeededToStart ' + e); } });
  send('ROUND: stock start rule (BFH_MIN_PER_TEAM unset): each team needs sv.numPlayersNeededToStart players' + (PLAYERS_NEEDED > 0 ? ', set to ' + PLAYERS_NEEDED : ' (game value)'));
} else (function () { var at = ptr(0x52a77b).add(delta), pmg = ptr(0x13d5d5c).add(delta).toUInt32();
  var c = [0x56, 0x57, 0x8b, 0x35, pmg & 0xff, (pmg >>> 8) & 0xff, (pmg >>> 16) & 0xff, (pmg >>> 24) & 0xff, // push esi; push edi; mov esi, [pmg]
           0x8b, 0x06, 0x6a, 0x01, 0x8b, 0xce, 0xff, 0x90, 0x94, 0, 0, 0, 0x8b, 0xf8,               // edi = pm->vfn94(1)
           0x8b, 0x06, 0x6a, 0x02, 0x8b, 0xce, 0xff, 0x90, 0x94, 0, 0, 0], jl = [];                  // eax = pm->vfn94(2)
  function cmpJl(modrm, v) { c.push(0x83, modrm, v & 0x7f, 0x7c, 0); jl.push(c.length - 1); }
  if (MIN_PER_TEAM > 0) { cmpJl(0xff, MIN_PER_TEAM); cmpJl(0xf8, MIN_PER_TEAM); }                     // cmp edi/eax, n; jl few
  c.push(0x01, 0xf8); cmpJl(0xf8, MIN_PLAYERS);                                                        // add eax, edi; cmp eax, m; jl few
  c.push(0x31, 0xc0, 0x5f, 0x5e, 0xc3);                                                                // enough: return 0
  var few = c.length; c.push(0x31, 0xc0, 0x40, 0x5f, 0x5e, 0xc3);                                      // few: return 1
  jl.forEach(function (i) { c[i] = few - (i + 1); });
  if (c.length > 0x4a) throw new Error('min-players stub too long ' + c.length);
  Memory.patchCode(at, c.length, function (code) { code.writeByteArray(c); });
  send('ROUND: a round starts once ' + MIN_PLAYERS + ' players have joined' + (MIN_PER_TEAM > 0 ? ', at least ' + MIN_PER_TEAM + ' on each team (BFH_MIN_PER_TEAM)' : ' (both teams counted together, BFH_MIN_PER_TEAM=0)') + ', stub ' + c.length + ' bytes'); })();
// Fake managers for globals that only the client/renderer creates. Each vtable slot is a stub that
// returns 0 and pops the same number of argument bytes as the real method (from RendDX9.dll's vtable).
var KEEP = [];  // Memory.alloc blocks are freed when garbage-collected, so keep references alive
function fakeObject(label, globalVa, retBytes, extraSlots) {
  var slots = retBytes.concat(new Array(extraSlots).fill(0));
  var code = Memory.alloc(Process.pageSize);
  Memory.protect(code, Process.pageSize, 'rwx');
  var vt = Memory.alloc(slots.length * 4 + 16);
  var obj = Memory.alloc(64);
  var off = 0;
  slots.forEach(function (n, i) {
    var stub = code.add(off);
    if (n === 0) { stub.writeByteArray([0x31, 0xc0, 0xc3]); off += 3; }
    else { stub.writeByteArray([0x31, 0xc0, 0xc2, n & 0xff, (n >> 8) & 0xff]); off += 5; }
    vt.add(i * 4).writePointer(stub);
  });
  obj.writePointer(vt);
  KEEP.push(code, vt, obj);
  var g = ptr(globalVa).add(delta);
  if (g.readPointer().isNull()) { g.writePointer(obj); send('fake ' + label + ' installed at ' + ptr(globalVa) + ' (runtime ' + g + ') obj ' + obj + ' vt ' + vt); }
}
// GeometryTemplateManager (global 0x13495e4), 30 slots from RendDX9.dll vtable 0x1038277c
fakeObject('GeometryTemplateManager', 0x13495e4,
  [0,0,0,4,8,8,4,4,0,4,0,0,4,0,0,0,0,0,0,0,0,8,8,0,8,4,4,0,0,0], 34);
// Log every engine assert/log message that reaches the dispatcher (struct in esi: [0]=category,
// +4 = file std::string, +0x20 = message std::string, +0x3c = line), capped so it can't flood.
function msStr(p) { try { var size = p.add(0x14).readU32(), res = p.add(0x18).readU32();
  if (size > 4096) return '?len' + size;
  var b = res >= 16 ? p.add(4).readPointer() : p.add(4);
  return b.readCString(size); } catch (e) { return '?'; } }
var nAssert = 0;
Interceptor.attach(ptr(0xb1f30a).add(delta), function () {
  if (nAssert++ > 300) return;
  var e = this.context.esi, ebp = this.context.ebp;
  var brk = 0; try { brk = ebp.sub(0x4d).readU8(); } catch (x) {}
  send('ASSERT/LOG cat=' + e.readU32() + ' break=' + brk + ' ' + msStr(e.add(4)) + ':' + e.add(0x3c).readU32() + ' ' + JSON.stringify(msStr(e.add(0x20))));
});
// --- where does the server's listen socket get created? ---------------------------------------
function hookAt(va, fn) { try { Interceptor.attach(ptr(va).add(delta), fn); } catch (e) { send('hook ' + ptr(va) + ' failed: ' + e); } }
// DEBUG: diagnostic-only hooks and log lines from the bring-up work. Off for normal runs (set BFH_DEBUG=1 to turn on).
var DEBUG = @@DEBUG@@;
function dbgHook(va, fn) { if (DEBUG) hookAt(va, fn); }
function dbg(m) { if (DEBUG) send(m); }
dbgHook(0x41ec91, function () { send('startGame entered\nbacktrace ' + bt(this.context)); });
dbgHook(0x41ef24, function () { send('startGame: server-mode check [0x13439a8]->vfn10 = ' + (this.context.eax.toUInt32() & 0xff)); });
hookAt(0x41efcc, function () { var c = this.context;  // ecx=server object, edx=its vtable, edi=port, eax=settings
  var fn = c.edx.add(0x1c).readPointer();
  lastServer = c.ecx; lastPort = c.edi.toUInt32();
  send('startGame: server obj ' + c.ecx + ' vtable static ' + st(c.edx) + ' start fn static ' + st(fn) +
       ' ip=' + JSON.stringify(msStr(c.eax.add(0x124))) + ' port=' + c.edi.toUInt32()); });
// Trace every method of TransportManager (vtable 0xffa45c, 30 slots) and SocketManager (0xffc814, 11 slots)
function traceVtable(label, vtVa, n) {
  var vt = ptr(vtVa).add(delta), seen = {};
  for (var i = 0; i < n; i++) (function (i) {
    var fn = vt.add(i * 4).readPointer();
    if (seen[fn]) return; seen[fn] = 1;
    var cnt = 0;
    try { Interceptor.attach(fn, function () {
      cnt++; if (cnt > 3 && cnt !== 100 && cnt !== 1000) return;
      send(label + ' slot ' + i + ' (+0x' + (i * 4).toString(16) + ', static ' + st(fn) + ') call #' + cnt + ' this=' + this.context.ecx +
           (cnt === 1 ? '\nbacktrace ' + bt(this.context) : '')); }); }
    catch (e) { send('trace ' + label + ' slot ' + i + ' failed: ' + e); }
  })(i);
}
// Missions: log how the game server's MissionManager (vtable 0xfe305c) loads a hero's missions. Few calls per join.
// 0x81448a load(stat store); 0x813dfe setMissionStatus(id, status: 1 completed, 2 not completed);
// 0x8137a5 checkMission(id, flags, player) -> 0 ok, 1 unknown, 2/6/8/0xb item or kit, 3 already completed, 5 level,
// 7 prerequisite not completed, 9 daily, 0xa other. validateActiveMission (0x813985) clears the slot on a non-zero code.
// Fix (BFH_MISSION_STATUS=0: off): load() asks vfn +0x24 (0x814604) which missions' "timesCompleted_mission<id>" to read;
// 0x813e19 then clears the completed-status map (+0x148) and reads those. The list comes from a slot field that is still
// empty when load runs, so the map stays empty: a mission whose prerequisite the hero completed (Combat Mastery II after
// I) fails with code 7 and its slot is cleared, and a completed one-time mission is not refused. So right after that step
// (0x8144d1, esi = manager, edi = stat store, before the slots are read and checked), read timesCompleted_mission6000..7999
// with the store's own getter (vfn +0x28, default -1) and set the status the way 0x813e19 does (>= 1 completed, else 2).
var MISSION_STATUS = @@MISSIONSTATUS@@;
hookAt(0x81448a, function () { if (!MISSION_STATUS) send('missions: load for manager ' + this.context.ecx); });
if (MISSION_STATUS) hookAt(0x8144d1, function () {
  var mgr = this.context.esi, store = this.context.edi;
  try {
    var strCtor = new NativeFunction(ptr(0x149c780).add(delta).readPointer(), 'pointer', ['pointer', 'pointer'], 'thiscall');
    var strDtor = new NativeFunction(ptr(0x149c77c).add(delta).readPointer(), 'void', ['pointer'], 'thiscall');
    var getInt = new NativeFunction(store.readPointer().add(0x28).readPointer(), 'int', ['pointer', 'pointer', 'int'], 'thiscall');
    var setStatus = new NativeFunction(ptr(0x813dfe).add(delta), 'void', ['pointer', 'int', 'int'], 'thiscall');
    var str = Memory.alloc(0x40), done = [];
    for (var id = 6000; id < 8000; id++) {
      strCtor(str, Memory.allocUtf8String('timesCompleted_mission' + id));
      var v = getInt(store, str, -1);
      strDtor(str);
      if (v === -1) continue;
      setStatus(mgr, id, v >= 1 ? 1 : 2);
      if (v >= 1) done.push(id + 'x' + v);
    }
    send('missions: load for manager ' + mgr + ': completed ' + (done.join(' ') || 'none'));
  } catch (e) { send('missions: status load failed: ' + e); }
});
hookAt(0x8137a5, { onEnter: function () { var sp = this.context.esp; this.id = sp.add(4).readU32(); this.fl = sp.add(8).readS32(); },
  onLeave: function (r) { var c = r.toUInt32(); if (c !== 0) send('missions: mission ' + this.id + ' rejected, code ' + c + ' (flags ' + this.fl + ')'); } });
if (DEBUG) traceVtable('NetClient', 0xffa45c, 30);
if (DEBUG) traceVtable('SocketManager', 0xffc814, 11);
if (DEBUG) traceVtable('NetServer', 0xff8c6c, 37);  // io::NetServer, created by GameServer start (0x51758c)
var lastServer = null, lastPort = 0, listenFd = -1;
// Log traffic on the game listen socket (first 60 packets each way)
function sockAddr(p) { try { var port = (p.add(2).readU8() << 8) | p.add(3).readU8();
  return p.add(4).readU8() + '.' + p.add(5).readU8() + '.' + p.add(6).readU8() + '.' + p.add(7).readU8() + ':' + port; } catch (e) { return '?'; } }
function hex(p, n) { try { return Array.prototype.map.call(new Uint8Array(p.readByteArray(Math.min(n, 48))), function (b) { return ('0' + b.toString(16)).slice(-2); }).join(' '); } catch (e) { return '?'; } }
var nIn = 0, nOut = 0, nRecvCalls = 0;
var rf = exp('ws2_32.dll', 'recvfrom');
if (DEBUG && rf) Interceptor.attach(rf, { onEnter: function (a) { this.fd = a[0].toUInt32(); this.buf = a[1]; this.from = a[4]; },
  onLeave: function (r) { var n = r.toInt32();
    if (this.fd === listenFd) { nRecvCalls++; if (nRecvCalls <= 5 || nRecvCalls % 2000 === 0) send('recvfrom on listen fd: call #' + nRecvCalls + ' returned ' + n); }
    if (this.fd !== listenFd || n <= 0 || nIn++ >= 60) return;
    send('GAME-IN  ' + n + 'B from ' + sockAddr(this.from) + ': ' + hex(this.buf, n)); } });
var sf = exp('ws2_32.dll', 'sendto');
if (DEBUG && sf) Interceptor.attach(sf, { onEnter: function (a) { var fd = a[0].toUInt32(), n = a[2].toInt32();
    if (fd !== listenFd || nOut++ >= 60) return;
    send('GAME-OUT ' + n + 'B to ' + sockAddr(a[4]) + ': ' + hex(a[1], n)); } });

// Receive path in NetServer update (slot 35, 0x866410): skipped if [0x13bb6f4] != 0 or the socket at +0x45c is null;
// 0x870bbb(this+0x544) runs first and, if it returns nonzero, the socket read at 0x8664ac is skipped.

// --- what the receive thread does with each packet (0x86797d) ---
var nPk = 0;
function pkLog(m) { if (nPk++ < 80) send('RX: ' + m); }
dbgHook(0x867a07, function () { pkLog('filter 0x868c57 returned ' + this.context.eax.toInt32() + ' (1 = game packet, else -> 0x868d70 side handler)'); });
dbgHook(0x867aa5, function () { var e = this.context.ebp;
  pkLog('header decode ok=' + (this.context.eax.toUInt32() & 0xff) + ' type=' + e.sub(0x3c).readS32() + ' conn id=' + e.sub(0x2d).readU8()); });
if (DEBUG) try { Interceptor.attach(ptr(0x8673c6).add(delta), { onEnter: function () { pkLog('connect request handler 0x8673c6 entered'); },
  onLeave: function (r) { pkLog('connect request handler returned ' + r.toInt32()); } }); } catch (e) { send('hook 0x8673c6 failed ' + e); }
if (DEBUG) try { Interceptor.attach(ptr(0x866508).add(delta), { onEnter: function (a) { pkLog('send reply/reject 0x866508 code ' + a[0].toInt32() + '\nbacktrace ' + bt(this.context)); } }); } catch (e) { send('hook 0x866508 failed ' + e); }
if (DEBUG) try { Interceptor.attach(ptr(0x868d70).add(delta), { onEnter: function () { pkLog('side handler 0x868d70 entered'); } }); } catch (e) { send('hook 0x868d70 failed ' + e); }
// --- game side: does the GameServer update (0x519f65) run and poll connections (0x866823)? ---
var nUpd = 0;
dbgHook(0x519f65, function () { nUpd++; if (nUpd <= 2 || nUpd % 1000 === 0)
  send('GameServer update (0x519f65) call #' + nUpd + ', blaze socket object [0x13a8360]=' + ptr(0x13a8360).add(delta).readPointer() + ' (0 skips NetServer receive slot 11)'); });
var nPoll = 0, nEv = 0;
if (DEBUG) try { Interceptor.attach(ptr(0x866823).add(delta), { onEnter: function (a) { this.id = a[0]; },
  onLeave: function (r) { nPoll++; var v = r.toInt32();
    if (nPoll === 1) send('GAME: connection poll 0x866823 first call, result ' + v + ' (8 = nothing pending)');
    if (v !== 8 && nEv++ < 40) send('GAME: connection poll result ' + v + ' for conn id ' + this.id.readU32() + ' (0 = message, others = connection events)'); } }); } catch (e) { send('hook 0x866823 failed ' + e); }
// --- the retail exe never calls the GameServer's network-processing function 0x519f65 (no references anywhere).
// Patch both calls to 0x519dfa (per-tick connection send loop) in the server tick 0x51c83f so they first run 0x519f65.
(function () {
  var procNet = ptr(0x519f65).add(delta), sendLoop = ptr(0x519dfa).add(delta);
  var stub = Memory.alloc(Process.pageSize); KEEP.push(stub);
  Memory.protect(stub, Process.pageSize, 'rwx');
  Memory.patchCode(stub, 64, function (code) {
    var w = new X86Writer(code, { pc: stub });
    w.putPushfx(); w.putPushax();
    w.putMovRegReg('ecx', 'esi');
    w.putCallAddress(procNet);
    w.putPopax(); w.putPopfx();
    w.putJmpAddress(sendLoop); w.flush(); });
  [0x51c91d, 0x51c98e].forEach(function (va) {
    var site = ptr(va).add(delta);
    if (site.readU8() !== 0xe8) { send('NETPROC: unexpected bytes at ' + ptr(va)); return; }
    Memory.patchCode(site, 5, function (code) { var w = new X86Writer(code, { pc: site }); w.putCallAddress(stub); w.flush(); });
  });
  send('NETPROC: server tick now runs network processing 0x519f65 before 0x519dfa (stub ' + stub + ')');
})();
var nSendLoop = 0;
dbgHook(0x519dfa, function () { nSendLoop++; if (nSendLoop <= 2 || nSendLoop % 1000 === 0) send('GameServer tick send loop (0x519dfa) call #' + nSendLoop); });
// --- MapInfo for late joiners: the server only broadcasts MapInfo (datablock 2) at level start (0x51b87f -> 0x518013(-1)),
// before anyone is connected. When a client sends its ClientInfo (datablock 1, handled by 0x514bf3), send MapInfo to it.
var gsThis = null;
hookAt(0x519f65, function () { if (gsThis === null) { gsThis = this.context.ecx; send('MAPINFO: GameServer object ' + gsThis); } });
var sendMapInfo = new NativeFunction(ptr(0x518013).add(delta), 'void', ['pointer', 'int'], 'thiscall');
var mapSent = {};
var CLIENTHERO = {};  // conn id -> hero id the client sent in its ClientInfo datablock
var HEROTABLE = @@HEROTABLE@@;  // hero id -> {name, persona, hero, f34 team, f38 kit, app, level} from bfh_accounts.json
// HEROREFRESH: dedi_crash.py re-reads bfh_accounts.json whenever Blaze saves it (after a round report: level-ups) and
// posts the new table, so the next join uses the hero's current level, not the one from server start-up.
function onHeroTable(m) { try { if (m.table) { HEROTABLE = m.table; send('HEROTABLE: refreshed from bfh_accounts.json (' + Object.keys(HEROTABLE).map(function (k) { return HEROTABLE[k].name + ' level ' + HEROTABLE[k].level; }).join(', ') + ')'); } } catch (e) {} recv('herotable', onHeroTable); }
recv('herotable', onHeroTable);
try { Interceptor.attach(ptr(0x514bf3).add(delta), {
  onEnter: function (a) { this.ev = a[0]; this.t = -1; try { this.t = a[0].add(0x2c).readS32(); } catch (e) {}
    var f = []; for (var o = 0x1c; o <= 0x34; o += 4) { try { f.push('+0x' + o.toString(16) + '=' + a[0].add(o).readU32()); } catch (e) {} }
    dbg('MAPINFO: server datablock handler got type ' + this.t + ' fields ' + f.join(' '));
    if (this.t === 1) { try { var cid = a[0].add(0x28).readU32(), plen = a[0].add(0x30).readU32(), pd = a[0].add(0x34).readPointer();
      var by = new Uint8Array(pd.readByteArray(Math.min(plen, 96))), hx = [];
      for (var bi = 0; bi < by.length; bi++) hx.push(('0' + by[bi].toString(16)).slice(-2));
      dbg('CLIENTINFO: conn ' + cid + ' payload ' + plen + 'B: ' + hx.join(' '));
      // the user account id, then the hero id 8 bytes on: any account that owns that hero (HEROTABLE), else 22
      var off = -1; for (var bo = 0; bo + 12 <= by.length && bo < 8; bo++) { var ua = pd.add(bo).readU32(), uh = HEROTABLE[pd.add(bo + 8).readU32()]; if (uh && Number(uh.persona) === ua) { off = bo; break; } }
      if (off < 0) for (var bo2 = 0; bo2 + 12 <= by.length && bo2 < 8; bo2++) { if (pd.add(bo2).readU32() === 22) { off = bo2; break; } }
      if (off >= 0) { CLIENTHERO[cid] = pd.add(off + 8).readU32(); send('CLIENTINFO: conn ' + cid + ' persona ' + pd.add(off).readU32() + ' hero ' + CLIENTHERO[cid] + ' (at +' + off + ')'); }
      else send('CLIENTINFO: conn ' + cid + ' no known account and hero in payload'); } catch (e) { send('CLIENTINFO failed ' + e); } } },
  onLeave: function () {
    if (this.t !== 1 || gsThis === null) return;
    var id = 1; try { var v = this.ev.add(0x28).readU32(); if (v >= 1 && v <= 63) id = v; } catch (e) {}
    if (mapSent[id]) return; mapSent[id] = true;
    send('MAPINFO: ClientInfo received, sending MapInfo to connection ' + id);
    try { sendMapInfo(gsThis, id); send('MAPINFO: sent'); } catch (e) { send('MAPINFO: send failed ' + e); } } }); } catch (e) { send('hook 0x514bf3 failed ' + e); }
// --- player state tracking: player+0xc state (1 loading, 2 loaded, 3 joined, 4 ?), set by 0x740ba8
if (DEBUG) try { Interceptor.attach(ptr(0x740ba8).add(delta), { onEnter: function (a) {
  var r = this.returnAddress.sub(delta);
  send('PLAYER: state of player ' + this.context.ecx + ' set to ' + a[0].toInt32() + ' from ' + r + ' (was ' + this.context.ecx.add(0xc).readS32() + ')'); } }); } catch (e) { send('hook 0x740ba8 failed ' + e); }
dbgHook(0x5164fe, function (a) { send('PLAYER: level-loaded handler 0x5164fe for connection ' + a[0].toInt32()); });
dbgHook(0x51499f, function (a) { send('PLAYER: join handler 0x51499f for connection ' + a[0].toInt32()); });
var caseSeen = {};
dbgHook(0x51a5e5, function () { var c = this.context.eax.toInt32(); caseSeen[c] = (caseSeen[c] || 0) + 1;
  if (caseSeen[c] <= 10 || caseSeen[c] % 200 === 0) send('GAMEMSG: server message dispatch case ' + c + ' (#' + caseSeen[c] + ')'); });
// --- per-player world-update sender 0x51c23f diagnostics
var psCnt = { f: 0, chk: 0, ghost: 0, send: 0, gate: 0 };
dbgHook(0x51c23f, function () { psCnt.f++; if (psCnt.f === 1 || psCnt.f % 1000 === 0) send('SENDW: per-player sender 0x51c23f calls ' + psCnt.f + ' state checks ' + psCnt.chk + ' ghost updates ' + psCnt.ghost + ' bitstream-ready ' + psCnt.gate + ' sends ' + psCnt.send); });
dbgHook(0x51c360, function () { psCnt.chk++; var p = this.context.esi;
  if (psCnt.chk <= 3 || psCnt.chk % 500 === 0) { var f = '?'; try { var bs = p.add(0x84).readPointer();
      f = 'state ' + p.add(0xc).readS32() + ' active ' + p.add(0x10).readU8() + ' t1c ' + p.add(0x1c).readFloat().toFixed(3) + ' t20 ' + p.add(0x20).readFloat().toFixed(3) + ' ghostmgr ' + p.add(0x2c).readPointer() + ' bitstream ' + bs + ' bits ' + (bs.isNull() ? '-' : bs.add(0x18).readU32()) + ' conn ' + p.add(0x88).readS32(); } catch (e) { f = 'read error ' + e; }
    send('SENDW: player ' + p + ' ' + f); } });
dbgHook(0x74822b, function () { psCnt.ghost++; var g = this.context.ecx;
  if (psCnt.ghost <= 3 || psCnt.ghost % 300 === 0) { var f = '?'; try {
      var n = g.add(0x1044).readPointer().sub(g.add(0x1040).readPointer()).toInt32() / 4;
      f = 'objects in list ' + n + ' +0x2134 ' + g.add(0x2134).readPointer() + ' +0x2180 ' + g.add(0x2180).readPointer() + ' +0x10d8 ' + g.add(0x10d8).readPointer(); } catch (e) { f = 'read error ' + e; }
    send('GHOST: manager ' + g + ' update #' + psCnt.ghost + ' ' + f); } });
// GHOSTLIST: per connection ghost manager, dump its ghost records every 5 s when they change: record +0x4 state
// (1 = live on the client), +0x3c net object -> [+0x10][+4][0] game object (same path the filter 0x7469af uses)
var GMGRS = {};
dbgHook(0x748243, function () { var e = ptr(this.context.esi.toString()); GMGRS[e.toString()] = e; });
var ghostListLast = {};
// PICKUP RESEND (fix for invisible pre-existing soldiers on a late joiner): a client only gives a remote soldier its
// kit (and with it the kit's default customization = the model) when it gets HandlePickupEvent (vt 0xedf640, ctor
// 0x4ef781(u8 player index, u16 soldier net id, u16 kit net id), client handler 0x4ef881 -> GameLogic vfn 0x160).
// The server broadcasts it once at spawn (0x52b28a), so a client that connects later never gets it. ~5 s after each
// connection's ghost manager starts updating (150th update, game thread), send it a HandlePickupEvent for every other
// player's live soldier. The ghost-manager reset tried before (0x7481dc) made no difference and is no longer called.
var SOLDIER_OF = {};   // player pointer string -> { player, soldier, kit } from soldier init 0x725572
var gmUpdates = {}, gmPickupDone = {};
var JOINED_AT = {};    // conn id -> Date.now() when CREATEPLAYER created its game player
function sendPickupsTo(g) {
  var tp = g.add(0x2134).readPointer(); if (tp.isNull() || gsThis === null) return;
  var vfn = function (o, off, ret) { return new NativeFunction(o.readPointer().add(off).readPointer(), ret, ['pointer'], 'thiscall'); };
  var conn = vfn(tp, 0x60, 'int')(tp), n = 0;
  var sendTo = new NativeFunction(gsThis.readPointer().add(0x90).readPointer(), 'void', ['pointer', 'int', 'pointer'], 'thiscall');
  Object.keys(SOLDIER_OF).forEach(function (k) { var e = SOLDIER_OF[k];
    if (e.player.equals(tp)) return;
    try {
      if (String(e.soldier.readPointer().sub(delta)) !== '0xf9549c' || e.soldier.add(0x1a0).readS32() <= 0 || !e.soldier.add(0x264).readPointer().equals(e.kit)) {
        send('PICKUP: skip player ' + e.player + ': soldier ' + e.soldier + ' no longer live'); return; }
      var pIdx = vfn(e.player, 0x60, 'int')(e.player);
      var sid = vfn(e.soldier, 0xd0, 'pointer')(e.soldier).add(4).readU16();
      var kid = vfn(e.kit, 0xd0, 'pointer')(e.kit).add(4).readU16();
      var sp = SPAWNEV[sid];
      // spawned (pickup broadcast) after this connection's player was created: it already got every spawn event, and a
      // second CreateObject/Enter for the same soldier asserts the client (Soldier.cpp:806 "object != this", soak
      // 20261205_005422: a rejoin between rounds whose new round went live before this replay ran)
      if (sp && sp.t && JOINED_AT[conn] && sp.t >= JOINED_AT[conn]) { send('PICKUP: skip soldier id ' + sid + ': spawned after connection ' + conn + ' joined, it already has it'); return; }
      if (!sp || !sp.obj || !sp.kit || sp.kid !== kid) { send('PICKUP: skip soldier id ' + sid + ' kit id ' + kid + ': spawn events not recorded (' + (sp ? 'kit id ' + sp.kid + (sp.obj ? '' : ', no object event') + (sp.kit ? '' : ', no kit event') : 'none') + ')'); return; }
      if (CUSTOMIZE_ENABLED) { sendTo(gsThis, conn, makeCustomize(pIdx)); send('CUSTOMIZE: sent CustomizeEvent(player ' + pIdx + ') to connection ' + conn); }
      sendTo(gsThis, conn, cloneEv(sp.obj)); if (sp.enter) sendTo(gsThis, conn, cloneEv(sp.enter)); sendTo(gsThis, conn, cloneEv(sp.kit));
      send('PICKUP: replayed CreateObjectEvent(id ' + sid + ')' + (sp.enter ? ', EnterVehicleEvent' : '') + ' and CreateKitEvent(id ' + kid + ') to connection ' + conn);
      var ev = new NativeFunction(ptr(0x41b7fd).add(delta), 'pointer', ['uint'], 'mscdecl')(0x14);
      new NativeFunction(ptr(0x4ef781).add(delta), 'pointer', ['pointer', 'int', 'int', 'int'], 'thiscall')(ev, pIdx, kid, sid);
      sendTo(gsThis, conn, ev); n++;
      // player is in a vehicle right now: replay that enter too, so the late joiner has the same state as everyone else
      if (INVEH[pIdx]) { sendTo(gsThis, conn, cloneEv(INVEH[pIdx])); send('PICKUP: player ' + pIdx + ' is in vehicle id ' + new Uint16Array(INVEH[pIdx].slice(0xe, 0x10))[0] + ', replayed that EnterVehicleEvent too'); }
      send('PICKUP: sent HandlePickupEvent(player ' + pIdx + ', soldier id ' + sid + ', kit id ' + kid + ') to connection ' + conn);
    } catch (x) { send('PICKUP: error for player ' + e.player + ': ' + x); } });
  send('PICKUP: connection ' + conn + ' (player ' + tp + '): sent ' + n + ' pickup event(s)');
}
hookAt(0x74822b, function () { var g = ptr(this.context.ecx.toString()), k = g.toString(); CURMGR = g;
  gmUpdates[k] = (gmUpdates[k] || 0) + 1;
  if (gmUpdates[k] === 150 && !gmPickupDone[k]) { gmPickupDone[k] = true; try { if (PICKUP_ENABLED) sendPickupsTo(g); } catch (e) { send('PICKUP: error ' + e); } } });
// The 17:07 run: the pickup event reached the late joiner and crashed it (0x536194: the kit net id resolved to an object
// that is not a kit there, because the kit object itself was created on clients by some spawn-time event this client
// never got). Pickup resend is off until we know which events to replay first.
var PICKUP_ENABLED = true;
// CTFLOG (diagnostic, human test 20261205: a dropped flag never went back to its base). CtfObject update(dt) 0x6a90d5
// switches on state +0x1a8: 0 -> 0x6a8c15, 1 -> 0x6a8d71 (server) / 0x6a8094, 2 -> 0x6a8ffc, 3 -> 0x6a8405, which counts
// +0x1bc down by dt while ServerGameLogic +0x51 (vfn 0x1b4, 1 on the server) is set and calls 0x6a7ce3 at 0, presumably
// the return to base (template timeInWorldWhenDropped 45 on village CTF). Log every state change, the timer every 10 s
// while it runs, and each 0x6a7ce3 call, to see which part never happens.
// CTFDROP (fix, BFH_CTF_DROPFIX=0 turns it off). Human retest 14:47: a dropped flag sat in state 2 with its timer at 0
// for 3+ minutes and nobody could pick it up. In this exe the state-2 handler 0x6a8ffc only counts the timer down: unlike
// states 0/1/3 it has no server branch (no ServerGameLogic +0x51 check), so nothing ever picks a dropped flag up or sends
// it home. Do on the server what state 0 (0x6a8c15) does at the base, but around the flag itself: every 0.2 s look for a
// player of the team that may take it (base point's +0x194 vfn 0x18) within the base point's radius (vfn 0x1c) of the
// flag (vfn 0x60 = position) with 0x6a87f8(team, radius, pos), and hand it over with the game's pickup 0x6a84ca(player).
// At 0 s return it to base with the reset 0x6a7ce3 and send the single-flag "returned" game event 0x30 for that flag.
// (Human test 21:47: returning it with 0x6a7ecb sent event 0x35, which clients show as "Both flags returned to their
// bases" - client handler 0x8acded, AUTO_RULES_ctfstalematereturn. Client handler 0x8acb4d for 0x30 reads data +4 = the
// team that could take the flag: that team sees "Too slow! The enemy flag returned", the other "Our Flag has returned",
// 3 = "The Flag returned"; +8 = the flag's +0x194 vfn 0x10, as in 0x6a7ecb's event.) Nothing in this exe sends 0x30.
// Data as 0x6a7ecb builds it with 0x53410c: carrier -1, team, flag +0x194 vfn 0x10, state 0, position (vfn 0x60).
// BFH_CTF_RETURNMSG=0: old behaviour (0x6a7ecb, "Both flags returned").
// Return assist (BFH_CTF_RETURN_ASSIST=0: off): players of the flag's own team standing near their dropped flag bring it
// home faster, up to 4 of them, like taking a control point (wiki rules; the exe has no server code for this state, and
// the map files no rate): with N of them alive and on foot within BFH_CTF_ASSIST_RADIUS m (default 5) the timer runs
// (1 + N) times as fast. Counted like the pickup search 0x6a87f8 does it: player manager [0x13d5d5c] vfn 0x40 = player
// list (node +0 next, +8 player), player vfn 0x7c alive, vfn 0x54 soldier, vfn 0xcc = vfn 0x54 (on foot), vfn 0x168
// team, soldier vfn 0x60 -> 0x4073a5 = position. Only the server's timer runs faster: clients count their copy down at
// the normal rate, and the returned event puts the flag home on every client when the server's timer runs out.
var CTF_DROPFIX = @@CTFDROPFIX@@, CTF_RETURNMSG = @@CTFRETURNMSG@@, CTF_ASSIST = @@CTFASSIST@@, CTF_ASSIST_R = @@CTFASSISTR@@, CTF_SCAN = {}, CTF_N = {};
function ctfCountNear(team, radius, pos) {
  var pm = ptr(0x13d5d5c).add(delta).readPointer(); if (pm.isNull()) return 0;
  var lst = new NativeFunction(pm.readPointer().add(0x40).readPointer(), 'pointer', ['pointer'], 'thiscall')(pm);
  var head = lst.add(4).readPointer(), node = head.readPointer(), n = 0, v = Memory.alloc(16), guard = 0;
  var toVec = new NativeFunction(ptr(0x4073a5).add(delta), 'pointer', ['pointer', 'pointer'], 'thiscall');
  var px = pos.readFloat(), py = pos.add(4).readFloat(), pz = pos.add(8).readFloat();
  while (!node.equals(head) && guard++ < 256 && n < 4) {
    var p = node.add(8).readPointer();
    if (!p.isNull() && (ctfVf(p, 0x7c, 'uint8')(p) & 0xff)) {
      var so = ctfVf(p, 0x54, 'pointer')(p);
      if (!so.isNull() && ctfVf(p, 0x168, 'int')(p) === team && ctfVf(p, 0xcc, 'pointer')(p).equals(so)) {
        toVec(v, ctfVf(so, 0x60, 'pointer')(so));
        var dx = v.readFloat() - px, dy = v.add(4).readFloat() - py, dz = v.add(8).readFloat() - pz;
        if (Math.sqrt(dx * dx + dy * dy + dz * dz) <= radius) n++;
      }
    }
    node = node.readPointer();
  }
  return n;
}
function ctfVf(obj, off, ret) { return new NativeFunction(obj.readPointer().add(off).readPointer(), ret, ['pointer'], 'thiscall'); }
function ctfReturn(o, k, team) {
  if (!CTF_RETURNMSG) { new NativeFunction(ptr(0x6a7ecb).add(delta), 'void', ['pointer'], 'thiscall')(o); send('CTFDROP: flag ' + k + ' returned with 0x6a7ecb (event 0x35)'); return; }
  new NativeFunction(ptr(0x6a7ce3).add(delta), 'void', ['pointer'], 'thiscall')(o);
  var sub = o.add(0x194), fid = ctfVf(sub, 0x10, 'int')(sub), pos = ctfVf(o, 0x60, 'pointer')(o);
  var d = Memory.alloc(0x1c); d.writeS32(-1); d.add(4).writeS32(team); d.add(8).writeS32(fid); d.add(0xc).writeS32(0);
  d.add(0x10).writeByteArray(pos.readByteArray(12));
  var mem = new NativeFunction(ptr(0x41b7fd).add(delta), 'pointer', ['uint'], 'mscdecl')(0x54);
  if (mem.isNull()) { send('CTFDROP: flag ' + k + ' returned to base, no memory for the returned event'); return; }
  var ev = new NativeFunction(ptr(0x4edc76).add(delta), 'pointer', ['pointer', 'int', 'int', 'int', 'pointer', 'int', 'float'], 'thiscall')(mem, 0, 0x30, 1, d, 0x1c, 0);
  var em = ptr(0x1342708).add(delta).readPointer();
  new NativeFunction(em.readPointer().add(0x94).readPointer(), 'void', ['pointer', 'pointer'], 'thiscall')(em, ev);
  send('CTFDROP: flag ' + k + ' returned to base, sent single-flag returned event 0x30 (team ' + team + ', flag ' + fid + ')');
}
function ctfDropTick(o, k, tm, dt) {
  var gl = ptr(0x13439a8).add(delta).readPointer(); if (gl.isNull() || gl.add(0x51).readU8() !== 1) return;
  var pt = new NativeFunction(ptr(0x6a7cca).add(delta), 'pointer', ['pointer'], 'thiscall')(o); if (pt.isNull()) return;
  var pn = pt.add(0x194), vf = ctfVf;
  var team = vf(pn, 0x18, 'int')(pn);
  if (tm <= 0) { send('CTFDROP: flag ' + k + ' dropped timer ran out, returning it to base'); ctfReturn(o, k, team); return; }
  if (CTF_ASSIST && CTF_N[k] > 0 && dt > 0 && dt < 1) { tm = Math.max(0, tm - CTF_N[k] * dt); o.add(0x1bc).writeFloat(tm); }
  var now = Date.now(); if (CTF_SCAN[k] && now - CTF_SCAN[k] < 200) return; CTF_SCAN[k] = now;
  var radius = vf(pn, 0x1c, 'float')(pn), pos = vf(o, 0x60, 'pointer')(o);
  var pl = new NativeFunction(ptr(0x6a87f8).add(delta), 'pointer', ['pointer', 'int', 'float', 'pointer'], 'thiscall')(o, team, radius, pos);
  if (!pl.isNull()) { send('CTFDROP: flag ' + k + ' picked up from the ground by player ' + pl + ' (team ' + team + ', radius ' + radius.toFixed(1) + ', ' + tm.toFixed(1) + ' s left)');
    new NativeFunction(ptr(0x6a84ca).add(delta), 'void', ['pointer', 'pointer'], 'thiscall')(o, pl); CTF_N[k] = 0; return; }
  if (CTF_ASSIST && (team === 1 || team === 2)) {
    var n = ctfCountNear(3 - team, CTF_ASSIST_R, pos);
    if (n !== (CTF_N[k] || 0)) send('CTFDROP: flag ' + k + ': ' + n + ' of its own team near it, returning ' + (1 + n) + 'x as fast (' + tm.toFixed(1) + ' s left)');
    CTF_N[k] = n;
  }
}
// CTFSTALE (fix, BFH_CTF_STALEMATE_FIX=0 turns it off). Box rounds 2026-12-07 01:04:36 and 01:37:17: both flags went home
// the moment the second flag was taken. The stalemate timer (0x4ff4a1 object: +0x28 running, +0x29 paused, +0x10 pause
// time, +0x18 end time, +0x20 limit) listens for flag events in 0x4ff6ec: 0x2e taken -> when every flag is carried, resume
// (if paused) or start (end = now + limit); 0x2f dropped -> pause (0x4ff4f7), even when no stalemate is running; 0x30
// returned -> stop, but only when running. So a flag dropped and returned home while the other was at base leaves the
// timer paused with no end time, and the next double carry "resumes" it with end = old end + paused time, already past:
// the check 0x4ff6c3 sends both flags home at once (0x4ff528). Pause only a running timer.
var CTF_STALEFIX = @@CTFSTALEFIX@@;
hookAt(0x4ff528, function () { send('CTFSTALE: stalemate timer ran out, both flags go home'); });
hookAt(0x4ff4df, function () { send('CTFSTALE: both flags carried, stalemate timer started'); });
hookAt(0x4ff508, function () { send('CTFSTALE: flag carried again, stalemate timer resumed'); });
(function () {
  var at = ptr(0x4ff4f7).add(delta), pauseOrig = new NativeFunction(at, 'void', ['pointer'], 'thiscall');
  try {
    Interceptor.replace(at, new NativeCallback(function (t) {
      if (CTF_STALEFIX && t.add(0x28).readU8() === 0) { send('CTFSTALE: flag dropped with no stalemate running, timer not paused'); return; }
      send('CTFSTALE: flag dropped during a stalemate, timer paused'); pauseOrig(t);
    }, 'void', ['pointer'], 'thiscall'));
  } catch (e) { send('CTFSTALE: hook failed: ' + e); }
})();
var CTF_ST = {}, CTF_T = {};
hookAt(0x6a90d5, function () { try { var o = ptr(this.context.ecx.toString()), k = o.toString(), st = o.add(0x1a8).readS32(), tm = o.add(0x1bc).readFloat();
  if (CTF_DROPFIX && st === 2) { try { ctfDropTick(o, k, tm, this.context.esp.add(4).readFloat()); } catch (e) { send('CTFDROP: error ' + e); } st = o.add(0x1a8).readS32(); tm = o.add(0x1bc).readFloat(); }
  if (CTF_ST[k] !== st) { if (st !== 2) CTF_N[k] = 0; send('CTFLOG: flag ' + k + ' state ' + (CTF_ST[k] === undefined ? '?' : CTF_ST[k]) + ' -> ' + st + ' timer ' + tm.toFixed(1) + ' dt ' + this.context.esp.add(4).readFloat().toFixed(3)); CTF_ST[k] = st; CTF_T[k] = Date.now(); }
  else if (st !== 0 && Date.now() - CTF_T[k] > 10000) { CTF_T[k] = Date.now(); send('CTFLOG: flag ' + k + ' still state ' + st + ' timer ' + tm.toFixed(1) + ' dt ' + this.context.esp.add(4).readFloat().toFixed(3)); } } catch (e) { } });
hookAt(0x6a7ce3, function () { send('CTFLOG: flag ' + this.context.ecx + ' 0x6a7ce3 called (state ' + this.context.ecx.add(0x1a8).readS32() + ')'); });
// ENTERLOG: GameServer vfn 0xa8 = 0x51ac52(player, object, flag, ?, ?) puts a player into an object and broadcasts
// EnterVehicleEvent; log who calls it with which flag.
var nEnterS = 0;
dbgHook(0x51ac52, function () { if (nEnterS++ >= 40) return; var sp = this.context.esp;
  send('ENTERLOG: player ' + sp.add(4).readPointer() + ' object ' + sp.add(8).readPointer() + ' (' + rttiName(sp.add(8).readPointer()) + ') flag ' + sp.add(12).readU32() + ' args ' + sp.add(16).readU32() + ',' + sp.add(20).readU32() + ' from ' + ptr(sp.readPointer()).sub(delta)); });
// SPAWNEV: the 17:11 run showed a spawn broadcasts CreateObjectEvent(soldier) -> EnterVehicleEvent -> CreateKitEvent ->
// HandlePickupEvent -> CreateObjectEvent. A late joiner gets none of them. Keep byte copies (their destructors free
// nothing, so a copy is safe) and replay object + kit before the pickup.
var SPAWNEV = {}, OBJEV = {}, KITEV = {}, ENTEREV = {}, extraFor = null, INVEH = {};  // INVEH: player idx -> last EnterVehicleEvent bytes for a vehicle (null after exit)
var SPAWNEV_SOLDIER_IDS = {};
function cloneEv(bytes) { var ev = new NativeFunction(ptr(0x41b7fd).add(delta), 'pointer', ['uint'], 'mscdecl')(bytes.byteLength);
  ev.writeByteArray(bytes); ev.add(4).writeU32(1); ev.add(8).writeS32(-1); return ev; }
function captureEv(ev) { var n = rttiName(ev);
  try {
    if (n === '.?AVCreateObjectEvent@hfe@dice@@') { var id = ev.add(0x10).readU16(), b = ev.readByteArray(0x34); OBJEV[id] = b;
      if (extraFor !== null) { dbg('SPAWNEV: object event after pickup of soldier id ' + extraFor + ': id ' + id + ' template ' + ev.add(0xc).readPointer() + ' ' + rttiName(ev.add(0xc).readPointer()) + ' count ' + ev.add(0x30).readU32()); extraFor = null; } }
    else if (n === '.?AVExitVehicleEvent@hfe@dice@@') { INVEH[ev.add(0xc).readU8()] = null; }
    else if (n === '.?AVCreateKitEvent@hfe@dice@@') { KITEV[ev.add(0x10).readU16()] = ev.readByteArray(0x20); }
    else if (n === '.?AVEnterVehicleEvent@hfe@dice@@') { if (CUSTOMIZE_ENABLED && ev.add(0x10).readU8() === 1 && !CUST_SENT[ev.add(0xc).readU8()]) { var cp = ev.add(0xc).readU8(); CUST_SENT[cp] = true;
      try { broadcastCustomize(cp); send('CUSTOMIZE: broadcast CustomizeEvent(player ' + cp + ') before its first spawn' + (CUST_EMPTY ? ' (no equipment yet: CUSTRETRY resends it)' : ''));
        if (CUST_EMPTY) CUST_RETRY[cp] = { due: Date.now() + 2000, n: 0 }; } catch (x) { send('CUSTOMIZE: broadcast error ' + x); } }
    ENTEREV[ev.add(0xe).readU16()] = ev.readByteArray(0x14); var evp = ev.add(0xc).readU8(), evo = ev.add(0xe).readU16(); INVEH[evp] = SPAWNEV_SOLDIER_IDS[evo] ? null : ev.readByteArray(0x14); dbg('SPAWNEV: EnterVehicleEvent player ' + ev.add(0xc).readU8() + ' object id ' + ev.add(0xe).readU16() + ' seat ' + ev.add(0x10).readU8()); }
    else if (n === '.?AVHandlePickupEvent@hfe@dice@@') { var pi = ev.add(0xc).readU8(), kid = ev.add(0xe).readU16(), sid = ev.add(0x10).readU16();  // server builds it as (player, kit id, soldier id)
      SPAWNEV_SOLDIER_IDS[sid] = true; INVEH[pi] = null; SPAWNEV[sid] = { obj: OBJEV[sid] || null, enter: ENTEREV[sid] || null, kit: KITEV[kid] || null, kid: kid, pIdx: pi, t: Date.now() }; extraFor = sid;
      send('SPAWNEV: pickup player ' + pi + ' soldier id ' + sid + ' kit id ' + kid + ' object event ' + (OBJEV[sid] ? 'yes' : 'NO') + ' kit event ' + (KITEV[kid] ? 'yes' : 'NO') + ' enter event ' + (ENTEREV[sid] ? 'yes' : 'NO')); }
  } catch (e) { send('SPAWNEV: error ' + e); } }
// CUSTOMIZE: the live server sends CustomizeEvent(player) (appearance) before a player's soldier is shown; our CREATEPLAYER path
// skips the normal join code (0x745f0a: CustomizeEvent ctor 0x4f0643(player index, 2), then event manager vfn 0x94), so
// other clients never get it and draw the remote soldier with no body. Build one the same way.
var CUSTOMIZE_ENABLED = true, CUST_SENT = {};
// CUSTRETRY (human test 2026-12-10, village CDM): CDM spawns every player at the same instant at round start; the
// CustomizeEvent built then for one player carried no equipment (all item fields 0), so the other client drew a default
// soldier with a floating name tag for the whole round. When the first-spawn event is empty, build and broadcast it
// again every 2 s (up to 5 times) until it carries equipment. First-spawn and late-joiner sends are unchanged.
var CUST_EMPTY = false, CUST_RETRY = {};
function makeCustomize(pIdx) { var ev = new NativeFunction(ptr(0x41b7fd).add(delta), 'pointer', ['uint'], 'mscdecl')(0x7c);
  new NativeFunction(ptr(0x4f0643).add(delta), 'pointer', ['pointer', 'int', 'int'], 'thiscall')(ev, pIdx, 2);
  try { var hb = new Uint8Array(ev.readByteArray(0x7c)), hs = ''; for (var i = 0; i < hb.length; i++) hs += ('0' + hb[i].toString(16)).slice(-2) + (i % 4 === 3 ? ' ' : '');
    send('CUSTOMIZE: event bytes for player ' + pIdx + ': ' + hs);
    CUST_EMPTY = true; for (var j = 0x14; j < 0x48; j++) if (hb[j]) { CUST_EMPTY = false; break; } } catch (e) {}
  return ev; }
hookAt(0x519f65, function () {
  var now = Date.now();
  Object.keys(CUST_RETRY).forEach(function (k) { var r = CUST_RETRY[k]; if (now < r.due) return;
    try { broadcastCustomize(+k); r.n++; } catch (x) { send('CUSTRETRY: player ' + k + ' error ' + x); delete CUST_RETRY[k]; return; }
    if (!CUST_EMPTY) { send('CUSTRETRY: player ' + k + ': CustomizeEvent now carries equipment, broadcast again (try ' + r.n + ')'); delete CUST_RETRY[k]; }
    else if (r.n >= 5) { send('CUSTRETRY: player ' + k + ': still no equipment after ' + r.n + ' tries, giving up'); delete CUST_RETRY[k]; }
    else r.due = now + 2000; }); });
function broadcastCustomize(pIdx) { var em = ptr(0x1342708).add(delta).readPointer();
  new NativeFunction(em.readPointer().add(0x94).readPointer(), 'void', ['pointer', 'pointer'], 'thiscall')(em, makeCustomize(pIdx)); }
// VERCMP: startup crash 0xac38f3 is BlazeSDK's string-to-int reading past a version string with fewer than 4 numbers
// (compare 0xac44b0, called from the RPC reply handler 0xac7c10). Log both strings so we know which reply supplies it.
var nVer = 0;
function verStr(p) { try { if (p.isNull()) return 'NULL'; var b = new Uint8Array(p.readByteArray(48)), o = '';
  for (var i = 0; i < 48; i++) { if (b[i] === 0) return JSON.stringify(o); o += String.fromCharCode(b[i]); } return JSON.stringify(o) + '...(no NUL in 48)'; } catch (e) { return 'unreadable ' + p; } }
// The 21:56 run showed b = "" (at startup, before any Blaze connection), so the parser walks off the end of it.
// Fix: give any version string with fewer than 4 numbers a safe "0.0.0.0" instead.
var VER_SAFE = Memory.allocUtf8String('0.0.0.0');
function verNums(p) { try { if (p.isNull()) return 0; var t = p.readCString(256); var m = t === null ? null : t.match(/\d+/g); return m ? m.length : 0; } catch (e) { return 0; } }
try { Interceptor.attach(ptr(0xac44b0).add(delta), { onEnter: function () { var sp = this.context.esp, fixed = '';
  for (var k = 4; k <= 8; k += 4) if (verNums(sp.add(k).readPointer()) < 4) { sp.add(k).writePointer(VER_SAFE); fixed += (k === 4 ? ' a' : ' b'); }
  if ((DEBUG && nVer++ < 10) || fixed) send('VERCMP: 0xac44b0 a=' + verStr(sp.add(4).readPointer()) + ' b=' + verStr(sp.add(8).readPointer()) + ' from ' + this.returnAddress.sub(delta) + (fixed ? ' (replaced' + fixed + ' with 0.0.0.0)' : '')); } }); }
catch (e) { send('VERCMP hook failed: ' + e); }
// SPAWNER: vehicles stopped respawning after being destroyed or abandoned (22:26 run). Log calls into ObjectSpawner's own
// virtual methods (vtable 0xf9712c slots 0..12, interface at +0x18c vtable 0xf970ac) to see what the spawner does when its vehicle
// goes away and when players spawn. First 15 calls of each, then every 2000th.
(function () { if (!DEBUG) return;
  var fns = {}, add = function (a, tag) { if (a >= 0x730000 && a < 0x734000 && !fns[a]) fns[a] = tag; };
  [0x73381f, 0x73382a, 0x733831, 0x733759, 0x7338e3, 0x730d4c, 0x730dbb, 0x730da1, 0x73100b, 0x7329d0, 0x730dd5].forEach(function (a, i) { add(a, 'main#' + i); });
  [0x733884, 0x7338b0, 0x73388f, 0x733809, 0x7310b2, 0x7337a5, 0x73119a, 0x7337a9, 0x730ea5, 0x7337ad, 0x7337b1, 0x7337c1, 0x7337c5, 0x7337ce,
   0x7337d2, 0x7337e2, 0x73384b, 0x73385e, 0x7312df, 0x7337e9, 0x733802, 0x730e85, 0x733874, 0x730eb7].forEach(function (a, i) { add(a, 'iface slot ' + i + ' (+' + (i * 4).toString(16) + ')'); });
  var ok = 0, bad = 0;
  Object.keys(fns).forEach(function (k) { var a = parseInt(k), n = 0, tag = fns[k];
    try { Interceptor.attach(ptr(a).add(delta), { onEnter: function () { n++; if (n <= 15 || n % 2000 === 0) {
      var sp = this.context.esp, args = [];
      for (var i = 1; i <= 3; i++) { try { args.push(sp.add(4 * i).readPointer()); } catch (e) {} }
      send('SPAWNER: ' + ptr(a) + ' ' + tag + ' call #' + n + ' this ' + this.context.ecx + ' args ' + args.join(' ') + ' from ' + this.returnAddress.sub(delta)); } } }); ok++; }
    catch (e) { bad++; } });
  send('SPAWNER: hooked ' + ok + ' spawner methods (' + bad + ' too short to hook)');
})();
// EVENTLOG: name (RTTI) of every event the server broadcasts (event manager [0x1342708] vfn 0x84) or sends to one
// connection (GameServer vfn 0x90), to find what a spawn sends besides HandlePickupEvent.
function rttiName(o) { try { var col = o.readPointer().sub(4).readPointer(), td = col.add(12).readPointer(); return td.add(8).readCString(); } catch (e) { return '?'; } }
var evLogN = {}, evHooked = false;
function logEv(kind, ev, extra) { var n = rttiName(ev), k = kind + n; evLogN[k] = (evLogN[k] || 0) + 1;
  if (DEBUG && (evLogN[k] <= 30 || evLogN[k] % 500 === 0)) send('EVENTLOG: ' + kind + ' ' + n + extra + ' (#' + evLogN[k] + ')'); }
var evTimer = setInterval(function () { if (evHooked || gsThis === null) return; evHooked = true; clearInterval(evTimer);
  try { var em = ptr(0x1342708).add(delta).readPointer();
    Interceptor.attach(em.readPointer().add(0x84).readPointer(), function () { var ev = this.context.esp.add(4).readPointer(); logEv('broadcast', ev, ''); captureEv(ev); });
    Interceptor.attach(em.readPointer().add(0x94).readPointer(), function () { logEv('broadcast94', this.context.esp.add(4).readPointer(), ''); });
    Interceptor.attach(gsThis.readPointer().add(0x90).readPointer(), function () { var sp = this.context.esp; logEv('sendTo', sp.add(8).readPointer(), ' -> conn ' + sp.add(4).readS32()); });
    // vfn 0x98(player id, ev) = send to one player (the per-player EndOfRoundEvent at 0x52e3a4 uses it)
    try { Interceptor.attach(em.readPointer().add(0x98).readPointer(), function () { var sp = this.context.esp; logEv('sendToPlayer', sp.add(8).readPointer(), ' -> player ' + sp.add(4).readS32()); }); } catch (e) { send('EVENTLOG: vfn98 hook failed ' + e); }
    send('EVENTLOG: hooked broadcast and sendTo'); } catch (e) { send('EVENTLOG: hook failed ' + e); } }, 1000);
setInterval(function () { if (!DEBUG) return; Object.keys(GMGRS).forEach(function (k) { var g = GMGRS[k], stage = 'begin'; try {
  stage = 'list'; var a = g.add(0x1040).readPointer(), b = g.add(0x1044).readPointer();
  stage = 'count ' + a + '..' + b; var n = (b.toUInt32() - a.toUInt32()) / 4, out = [];
  for (var i = 0; i < n && i < 80; i++) {
    stage = 'record ' + i; var r = a.add(4 * i).readPointer(); var st4 = r.add(4).readS32(); var no = r.add(0x3c).readPointer(), go = '-', gv = '-';
    try { if (!no.isNull()) { go = no.add(0x10).readPointer().add(4).readPointer().readPointer(); gv = String(go.readPointer().sub(delta)); } } catch (e) {}
    out.push(i + ':s' + st4 + ' ' + gv + '@' + go); }
  stage = 'format'; var l = 'manager ' + g + ' player ' + g.add(0x2134).readPointer() + ' records ' + n + ' | ' + out.join(' ');
  if (ghostListLast[k] !== l) { ghostListLast[k] = l; send('GHOSTLIST: ' + l); } } catch (e) { send('GHOSTLIST: error at ' + stage + ': ' + e); delete GMGRS[k]; } }); }, 5000);
var scopeCnt = { t: 0, f: 0 };
// OWNGHOST: 0x746bb8(netobj) = ghost manager 'remove ghost' (finds the record via 0x746acd(id), sets state 3).
// Ours removes a client's OWN soldier and kit right after spawn; the live server keeps updating them for the owner.
// Log every removal; for the manager's own player's soldier/kit, put the record back to live.
var KEEP_OWN = true, nRemove = 0;
var findRec = new NativeFunction(ptr(0x746acd).add(delta), 'pointer', ['pointer', 'int'], 'thiscall');
if (DEBUG) try { Interceptor.attach(ptr(0x746bb8).add(delta), {
  onEnter: function (a) { this.keep = false; try {
    var mgr = this.context.ecx, no = this.context.esp.add(4).readPointer(), go = no.add(0x10).readPointer().add(4).readPointer().readPointer();
    var id = go.add(4).readU16(), nm = rttiName(go), pl = null, own = false;
    try { pl = mgr.add(0x2134).readPointer(); var e = SOLDIER_OF[pl.toString()]; if (e && (go.equals(e.soldier) || go.equals(e.soldier.add(0xc)) || go.equals(e.kit) || go.equals(e.kit.add(0xc)))) own = true; } catch (x) { }
    if (nRemove++ < 60) send('OWNGHOST: remove ghost id ' + id + ' ' + nm + ' for manager ' + mgr + ' player ' + pl + (own ? ' (OWN soldier/kit' + (KEEP_OWN ? ', kept' : '') + ')' : '') + (nRemove <= 6 ? '\nbacktrace ' + Thread.backtrace(this.context, Backtracer.ACCURATE).slice(0, 6).map(function (x) { return x.sub(delta); }).join(' <- ') : ''));
    if (own && KEEP_OWN) { var rec = findRec(mgr, id); if (!rec.isNull()) { this.keep = true; this.rec = rec; this.st = rec.add(4).readU32(); this.pr = rec.add(0x44).readU32(); } }
  } catch (x) { send('OWNGHOST: error ' + x); } },
  onLeave: function () { if (this.keep) { this.rec.add(4).writeU32(this.st); this.rec.add(0x44).writeU32(this.pr); } } }); } catch (e) { send('hook 0x746bb8 failed ' + e); }
// PLAYERGHOST: the live server updates every player ghost in every packet (decoded gameplay_11_30); ours went out ~20 times in
// 3 min because this filter only passes a record when it is dirty or its priority timer ran out. Pass player records
// (game object vtable 0xf89d6c) every time.
var PLAYER_EVERY_PACKET = false, nPlayerForced = 0, CURMGR = null;
function recGameObj(rec) { var no = rec.add(0x3c).readPointer(); if (no.isNull()) return null; return no.add(0x10).readPointer().add(4).readPointer().readPointer(); }
// Forcing the filter's result (20:31 run) stopped remote player ghosts from being created at all, so instead mark
// the record fully dirty before the filter looks at it (what the game's own mark-dirty 0x746b85 does:
// 0x746560(rec+0xc, -1) sets the 12-dword dirty mask), and let the normal path write it.
var markDirty = new NativeFunction(ptr(0x746560).add(delta), 'void', ['pointer', 'int'], 'thiscall');
if (DEBUG) try { Interceptor.attach(ptr(0x7469af).add(delta), { onEnter: function (a) {
  if (!PLAYER_EVERY_PACKET) return;
  try { var rec = this.context.esp.add(4).readPointer(), go;
    if (rec.add(4).readU32() === 1 && (go = recGameObj(rec)) !== null && go.readPointer().sub(delta).toUInt32() === 0xf89d6c
      && !(CURMGR !== null && go.equals(CURMGR.add(0x2134).readPointer().add(0xc)))) {
      markDirty(rec.add(0xc), -1); if (nPlayerForced++ % 2000 === 0) send('PLAYERGHOST: marked remote player record dirty #' + nPlayerForced); } } catch (e) { } },
  onLeave: function (r) {
  if ((r.toInt32() & 0xff) !== 0) scopeCnt.t++; else scopeCnt.f++;
  if ((scopeCnt.t + scopeCnt.f) % 2000 === 1) send('GHOST: object filter 0x7469af true ' + scopeCnt.t + ' false ' + scopeCnt.f); } }); } catch (e) { send('hook 0x7469af failed ' + e); }
var ctlCnt = 0;
if (DEBUG) try { Interceptor.attach(ptr(0x74373e).add(delta), { onEnter: function () { this.p = this.context.ecx; },
  onLeave: function () { ctlCnt++; if (ctlCnt <= 3 || ctlCnt % 300 === 0) { var b = '?'; try { b = this.p.add(0x84).readPointer().add(0x18).readU32(); } catch (e) {}
    send('GHOST: player update writer 0x74373e #' + ctlCnt + ', bitstream bits after ' + b); } } }); } catch (e) { send('hook 0x74373e failed ' + e); }
dbgHook(0x51c460, function () { psCnt.gate++; });
dbgHook(0x51c472, function () { psCnt.send++; });
// --- backend traffic from the server (hero lookups etc.)
(function () { if (!DEBUG) return; var wc = exp('winhttp.dll', 'WinHttpConnect'), wo = exp('winhttp.dll', 'WinHttpOpenRequest');
  if (wc) Interceptor.attach(wc, { onEnter: function (a) { send('HTTP: WinHttpConnect ' + a[1].readUtf16String() + ':' + a[2].toInt32()); } });
  if (wo) Interceptor.attach(wo, { onEnter: function (a) { send('HTTP: WinHttpOpenRequest ' + (a[1].isNull() ? 'GET' : a[1].readUtf16String()) + ' ' + (a[2].isNull() ? '' : a[2].readUtf16String())); } });
  if (!wc || !wo) send('HTTP: winhttp exports not found at startup'); })();
// --- Python console: runs py_cmd.py (next to this script) inside the server's embedded Python, on the game thread.
// Runs once ~5 s after a player is fully in game, then again whenever py_cmd.py changes. Output -> py_out.txt
var PYDIR = '@@HERE@@';
var pyRun = null, pyEns = null, pyRel = null;
function pyInit() { if (pyRun) return true;
  var r = exp('dice_py.dll', 'PyRun_SimpleString'), e = exp('dice_py.dll', 'PyGILState_Ensure'), l = exp('dice_py.dll', 'PyGILState_Release');
  if (!r) return false;
  pyRun = new NativeFunction(r, 'int', ['pointer'], 'mscdecl');
  if (e && l) { pyEns = new NativeFunction(e, 'int', [], 'mscdecl'); pyRel = new NativeFunction(l, 'void', ['int'], 'mscdecl'); }
  return true; }
var pyLast = null, pyArmTick = -1, pyTick = 0;
function pyRunCmd(why) {
  if (!pyInit()) { send('PY: dice_py.dll PyRun_SimpleString not found'); return; }
  var wrap = "import sys\n__o = open(r'" + PYDIR + "\\py_out.txt', 'a')\n__so, __se = sys.stdout, sys.stderr\nsys.stdout = __o\nsys.stderr = __o\n" +
    "try:\n    try:\n        execfile(r'" + PYDIR + "\\py_cmd.py', {'__name__': '__pycmd__'})\n    except:\n        import traceback\n        traceback.print_exc()\n" +
    "finally:\n    sys.stdout = __so\n    sys.stderr = __se\n    __o.close()\n";
  var g = pyEns ? pyEns() : 0;
  var rc = pyRun(Memory.allocUtf8String(wrap));
  if (pyRel) pyRel(g);
  send('PY: ran py_cmd.py (' + why + '), result ' + rc + ' (0 = ok); output in py_out.txt'); }
try { Interceptor.attach(ptr(0x740ba8).add(delta), { onEnter: function (a) { if (a[0].toInt32() === 4 && pyArmTick < 0) pyArmTick = pyTick + 300; } }); } catch (e) {}
hookAt(0x519f65, function () { pyTick++;
  if (pyTick % 120 !== 0 && pyTick !== pyArmTick) return;
  var txt = null; try { txt = File.readAllText(PYDIR + '\\py_cmd.py'); } catch (e) { return; }
  if (pyArmTick >= 0 && pyTick >= pyArmTick && pyLast === null) { pyLast = txt; pyRunCmd('player in game'); return; }
  if (pyLast !== null && txt !== pyLast) { pyLast = txt; pyRunCmd('file changed'); } });
// --- PMGR: trace the game PlayerManager [0x13d5d5c] methods, to see what (if anything) registers a joining player
var pmTraced = false;
dbgHook(0x519f65, function () {
  if (pmTraced) return;
  var pm = ptr(0x13d5d5c).add(delta).readPointer(); if (pm.isNull()) return;
  pmTraced = true;
  var vt = pm.readPointer(), n = 0, txtLo = ptr(0x401000).add(delta), txtHi = ptr(0xec1104).add(delta);
  while (n < 80) { var f = vt.add(n * 4).readPointer(); if (f.compare(txtLo) < 0 || f.compare(txtHi) >= 0) break; n++; }
  var list = [];
  for (var i = 0; i < n; i++) list.push('+0x' + (i * 4).toString(16) + '=' + st(vt.add(i * 4).readPointer()));
  send('PMGR: PlayerManager ' + pm + ' vtable static ' + st(vt) + ', ' + n + ' slots: ' + list.join(' '));
  traceVtable('PMGR', vt.sub(delta), n);
});
// --- CREATEPLAYER: the server never creates a game-logic player for a remote connection (normally the Blaze
// join path does). When a connection's level is loaded (state 2), create one with the server's own human-player
// creator (GameServer iface +0xb0 vfn +0x20 = 0x5161b4(std::string name, bool isAI)), with two temporary patches:
// index 0xff (auto) -> the connection id, and skip its setLocalPlayer call. Then link the net player to it.
var cpPending = [], cpDone = {};
try { Interceptor.attach(ptr(0x740ba8).add(delta), { onEnter: function (a) {
  var np = this.context.ecx;
  // keyed by net player AND connection id: once a dropped player's net player is freed, a rejoin can get the same address
  var key = np + '/' + np.add(0x88).readS32();
  if (a[0].toInt32() === 2 && !cpDone[key]) { cpDone[key] = 1; cpPending.push(np); } } }); } catch (e) { send('CREATEPLAYER hook failed ' + e); }
function patchBytes(va, bytes) { var at = ptr(va).add(delta), old = at.readByteArray(bytes.length);
  Memory.patchCode(at, bytes.length, function (c) { c.writeByteArray(bytes); }); return old; }
hookAt(0x519f65, function () {
  if (cpPending.length === 0 || gsThis === null) return;
  var np = cpPending.shift();
  try {
    var pm = ptr(0x13d5d5c).add(delta).readPointer();
    var connId = np.add(0x88).readS32();
    // scoreboard name = the hero's soldier name (by the hero id the client sent in ClientInfo); fall back to PlayerN
    // built-in names, overridden by the table dedi_crash.py builds from bfh_accounts.json (HEROTABLE)
    var HERONAMES = { 23: 'Example', 339: 'CoolerExample', 340: 'Example3' };
    Object.keys(HEROTABLE).forEach(function (k) { HERONAMES[k] = HEROTABLE[k].name; });
    var name = HERONAMES[CLIENTHERO[connId]] || ('Player' + connId);
    var str = Memory.alloc(0x40), cstr = Memory.allocUtf8String(name);
    new NativeFunction(ptr(0x149c780).add(delta).readPointer(), 'pointer', ['pointer', 'pointer'], 'thiscall')(str, cstr);
    var oldImm = patchBytes(0x5161c9, [connId & 0xff, 0, 0, 0]);
    var oldLocal = patchBytes(0x51625c, [0x90, 0x90, 0x90, 0x90, 0x90, 0x90, 0x90, 0x90, 0x90, 0x90, 0x90, 0x90]);
    // skip its broadcast of a "remote" CreatePlayerEvent (call [edx+0x94] -> add esp,4): the owner must get a local one
    var oldBcast = patchBytes(0x516247, [0x83, 0xc4, 0x04, 0x90, 0x90, 0x90]);
    var before = pm.add(0x14).readU32();
    var gsIface = gsThis.add(0xb0);
    var create = new NativeFunction(gsIface.readPointer().add(0x20).readPointer(), 'int', ['pointer', 'pointer', 'int'], 'thiscall');
    var r = create(gsIface, str, 0);
    Memory.patchCode(ptr(0x5161c9).add(delta), 4, function (c) { c.writeByteArray(oldImm); });
    Memory.patchCode(ptr(0x51625c).add(delta), 12, function (c) { c.writeByteArray(oldLocal); });
    Memory.patchCode(ptr(0x516247).add(delta), 6, function (c) { c.writeByteArray(oldBcast); });
    var gp = new NativeFunction(pm.readPointer().add(0x20).readPointer(), 'pointer', ['pointer', 'int'], 'thiscall')(pm, connId);
    send('CREATEPLAYER: net player ' + np + ' conn ' + connId + ': create("' + name + '") returned ' + r + ', PlayerManager count ' + before + ' -> ' + pm.add(0x14).readU32() + ', player at index ' + connId + ' = ' + gp);
    if (!gp.isNull()) {
      new NativeFunction(np.readPointer().add(0x18).readPointer(), 'void', ['pointer', 'pointer'], 'thiscall')(np, gp);
      send('CREATEPLAYER: linked, net player +0x8 now ' + np.add(8).readPointer());
      // HERO: fill the player's hero info the way the listen-server path does (0x5162df..0x516391): struct ctor 0x74635e,
      // +0x8/+0xc persona id, +0x10/+0x14 hero id, +0x34 (vfn108), +0x38 (vfn10c), +0x3c.. / +0x48.. appearance (3 each),
      // then player vfn 0x5cc(&info), dtor 0x51e786. Values = what the joining client's backend reports (HERO: lines).
      try {
        // per connection (join order): values from each client's 'HERO:' log line (vfn10 persona, vfn0c hero, vfn10c, vfn108)
        // keyed by the hero id each client sends in its ClientInfo (CLIENTINFO: lines); f34/f38 = team/kit from the client's HERO: line
        // app = the persona's appearance setting from bfh_accounts.json; tried as the hero d0/dc slots (test for invisible remote models)
        // level = hero level shown on name tags. f34 = hero 'team' stat (hero vfn108 reads stat "team"), f38 = 'kit' (vfn10c).
        // The built-in entries are the fallback; HEROTABLE (built by dedi_crash.py from bfh_accounts.json and the stat
        // seeds: the same team/kit/level stats Blaze serves the client) replaces them per hero id.
        var HEROES = { 23: { persona: 22, hero: 23, f34: 2, f38: 2, app: [4, 36, 444], level: 1 },      // Example
                       339: { persona: 22, hero: 339, f34: 1, f38: 1, app: [10, 978, 980], level: 1 },    // CoolerExample
                       340: { persona: 22, hero: 340, f34: 1, f38: 1, app: [10, 978, 980], level: 1 } };  // Example3 (3rd test player, team 1)
        Object.keys(HEROTABLE).forEach(function (k) { HEROES[k] = HEROTABLE[k]; });
        var hid = CLIENTHERO[connId], HERO = HEROES[hid];
        if (HERO) send('HERO: conn ' + connId + ' hero ' + hid + ' (' + (HERO.name || HERONAMES[hid]) + ') team ' + HERO.f34 + ' kit ' + HERO.f38 + ' level ' + HERO.level + ' app ' + HERO.app);
        if (!HERO && UNKNOWN_HERO_KICK) {  // UNKNOWN-HERO: no hero this server knows (the client did not log in through Blaze)
          HERO = { persona: 0, hero: 0, f34: 1, f38: 0, app: [0, 0, 0], level: 1, xp: 0 };  // nobody's identity, while the kick is queued
          unknownKick(connId, hid);
        }
        if (!HERO) { /* BFH_UNKNOWN_HERO=fallback (offline tests): the old fallback hero */ HERO = HEROES[connId === 2 ? 339 : 23]; send('HERO: conn ' + connId + ' sent hero ' + hid + ', not in table; falling back to ' + HERO.hero); }
        HERO.d0 = [0, 0, 0]; HERO.dc = [0, 0, 0];  // the real clients report 0 here too (app test made no difference)
        var hi = Memory.alloc(0x100);
        new NativeFunction(ptr(0x74635e).add(delta), 'pointer', ['pointer'], 'thiscall')(hi);
        hi.add(0x8).writeU32(HERO.persona); hi.add(0xc).writeU32(0);
        hi.add(0x10).writeU32(HERO.hero); hi.add(0x14).writeU32(0);
        hi.add(0x34).writeS32(HERO.f34); hi.add(0x38).writeS32(HERO.f38);
        for (var k = 0; k < 3; k++) { hi.add(0x3c + 4 * k).writeS32(HERO.d0[k]); hi.add(0x48 + 4 * k).writeS32(HERO.dc[k]); }
        var dirty = hi.add(4).readPointer(); if (!dirty.isNull()) dirty.add(0xc).writeU8(1);
        new NativeFunction(gp.readPointer().add(0x5cc).readPointer(), 'uint8', ['pointer', 'pointer'], 'thiscall')(gp, hi);
        new NativeFunction(ptr(0x51e786).add(delta), 'void', ['pointer'], 'thiscall')(hi);
        send('HERO: applied hero info to player ' + gp + ': +0x60 ' + gp.add(0x60).readS32() + ' +0x610 ' + gp.add(0x610).readU32() +
          ' +0xa78 ' + gp.add(0xa78).readU32() + ' kit(vfn244) ' + new NativeFunction(gp.readPointer().add(0x244).readPointer(), 'int', ['pointer'], 'thiscall')(gp));
        // LEVEL: player stats (player vfn 0x248) +0x58 = hero level, -1 until set; the clients' name tags read it and the
        // player ghost carries it (flag 0x4000, 0x6f1438). Set it with the game's own setter 0x6e4992(stats, level).
        try { var stats = new NativeFunction(gp.readPointer().add(0x248).readPointer(), 'pointer', ['pointer'], 'thiscall')(gp);
          new NativeFunction(ptr(0x6e4992).add(delta), 'void', ['pointer', 'int'], 'thiscall')(stats, HERO.level || 1);
          send('LEVEL: player ' + gp + ' level set to ' + stats.add(0x58).readS32()); } catch (e) { send('LEVEL: set failed ' + e); }
        // STARTXP: stats +0x8 = XP into the current level (Blaze CoreStats "xp"). The player ghost carries it (flag 8,
        // client 0x6f0de3 -> 0x6e4883) and the HUD XP ring is stats+0x8 / XP needed for the level (0x8ee699), so
        // without this the ring started at 0 and showed only this match's XP. The stock server set it from the
        // "experienceScore" stat (0x6a37fb); set it with the same setter 0x6e4883(stats, xp). gameXpJoin below takes
        // its baseline after this, so the report still carries only this match's XP.
        try { var st2 = new NativeFunction(gp.readPointer().add(0x248).readPointer(), 'pointer', ['pointer'], 'thiscall')(gp);
          new NativeFunction(ptr(0x6e4883).add(delta), 'void', ['pointer', 'int'], 'thiscall')(st2, HERO.xp || 0);
          send('STARTXP: player ' + gp + ' XP into level set to ' + st2.add(0x8).readS32()); STATSGP[st2.toString()] = gp; KEEPONCE[st2.toString()] = Date.now() + 8000; } catch (e) { send('STARTXP: set failed ' + e); }
        gameXpForget(hid, gp); PLAYERHERO[gp.toString()] = hid; GPCONN[gp.toString()] = connId; applyGear(gp, hid, 'join'); gameXpJoin(gp);
      } catch (e) { send('HERO: apply failed ' + e); }
      // tell the owning client about its player as a LOCAL player: CreatePlayerEvent(player, remote=0) sent only to it
      var ev = new NativeFunction(ptr(0x41b7fd).add(delta), 'pointer', ['uint'], 'mscdecl')(0x50);
      new NativeFunction(ptr(0x4ee6a0).add(delta), 'pointer', ['pointer', 'pointer', 'int'], 'thiscall')(ev, gp, 0);
      new NativeFunction(gsThis.readPointer().add(0x90).readPointer(), 'void', ['pointer', 'int', 'pointer'], 'thiscall')(gsThis, connId, ev);
      send('CREATEPLAYER: sent local CreatePlayerEvent ' + ev + ' to connection ' + connId); JOINED_AT[connId] = Date.now();
      // MULTI: tell every other player's connection about this player (remote CreatePlayerEvent), and tell this
      // connection about every player that already exists. PlayerManager vfn 0x20(i) = player i; i = connection id.
      try {
        var getP = new NativeFunction(pm.readPointer().add(0x20).readPointer(), 'pointer', ['pointer', 'int'], 'thiscall');
        var sendTo = new NativeFunction(gsThis.readPointer().add(0x90).readPointer(), 'void', ['pointer', 'int', 'pointer'], 'thiscall');
        var mkEv = function (player) { var e = new NativeFunction(ptr(0x41b7fd).add(delta), 'pointer', ['uint'], 'mscdecl')(0x50);
          new NativeFunction(ptr(0x4ee6a0).add(delta), 'pointer', ['pointer', 'pointer', 'int'], 'thiscall')(e, player, 1); return e; };
        for (var oi = 0; oi < 64; oi++) {
          if (oi === connId) continue;
          var op = getP(pm, oi); if (op.isNull()) continue;
          sendTo(gsThis, oi, mkEv(gp)); sendTo(gsThis, connId, mkEv(op));
          send('MULTI: exchanged remote CreatePlayerEvents between connection ' + connId + ' and ' + oi + ' (player ' + op + ')');
          // LATEJOIN CUSTOMIZE: the engine's own catch-up for a new connection (existing soldiers, kits, their
          // CustomizeEvent, Enter, HandlePickup) reaches the client just BEFORE the remote CreatePlayerEvent above, so the
          // client drops the existing player's CustomizeEvent and shows that player with no weapon model, no shots and no
          // carried flag for the rest of the session (human test 20261205: player 2 never saw player 1's weapon; decoded
          // join_client2_packets.txt). Resend it now that the client knows the player.
          // JOINLOOK (human test 2026-12-11/12, HotH): the client redraws changed heroes in ONE pass after it joins, then not again
          // until its own player has been alive and died (0x73687d, state 7). A look that arrives after that pass (even 0.5 s after
          // the join) leaves the other player in the default body until then, so send it right here, also for a player who has
          // not spawned in this round yet, as soon as the server knows its items. A viewer who joined earlier still sees a later
          // joiner in the default body until the viewer's next death; that is the stock client.
          if (CUSTOMIZE_ENABLED && (CUST_SENT[oi] || playerItems(op).length)) { sendTo(gsThis, connId, makeCustomize(oi)); send('CUSTOMIZE: resent CustomizeEvent(player ' + oi + ') to late joiner connection ' + connId + ' after its CreatePlayerEvent' + (CUST_EMPTY ? ' (no equipment at this moment: CUSTRETRY broadcasts it again)' : ''));
            if (CUST_EMPTY) CUST_RETRY[oi] = { due: Date.now() + 2000, n: 0 }; }  // CUSTRETRY2: a CDM join restarts the round and respawns everyone, so the resend can be empty too
        }
      } catch (e) { send('MULTI: failed ' + e); }
      // SPAWN: the join handler 0x51499f -> 0x7438b4 sends the spawn groups (SpawnPointManager [0x1397ff8] vfn 0x4c(connId))
      // before this player existed, so the client has none and gets no spawn screen. Send them again now.
      try { var spm = ptr(0x1397ff8).add(delta).readPointer();
        new NativeFunction(spm.readPointer().add(0x4c).readPointer(), 'uint8', ['pointer', 'int'], 'thiscall')(spm, connId);
        send('SPAWN: re-sent spawn groups to connection ' + connId); } catch (e) { send('SPAWN: re-send failed ' + e); }
    }
  } catch (e) { send('CREATEPLAYER: failed ' + e + '\n' + e.stack); }
});
// --- SPAWN (server): 0x7e0b43 = SpawnPointManager vfn 0x4c(playerId) sends every spawn group via 0x7e039f(playerId or -1, group);
// 0x4f9acf = CreateSpawnGroupEvent ctor. 0x52a5cc = GameLogic vfn 0x60 (player, group) = spawn request.
var nSgS = 0;
dbgHook(0x7e0b43, function () { send('SPAWN: send all spawn groups to ' + this.context.esp.add(4).readS32() + ' from ' + this.returnAddress.sub(delta)); });
dbgHook(0x7e039f, function () { var sp = this.context.esp; if (nSgS++ < 60) send('SPAWN: send spawn group to ' + sp.add(4).readS32() + ' group ' + sp.add(8).readPointer()); });
dbgHook(0x4f9acf, function () { var sp = this.context.esp; if (nSgS < 60)
  send('SPAWN: CreateSpawnGroupEvent(' + [4, 8, 0xc, 0x10, 0x14, 0x18, 0x1c, 0x20].map(function (o) { return sp.add(o).readS32(); }).join(', ') + ')'); });
// 0x707de9 = soldier setDefaultWeapon (+0x214): who gives the soldier its default weapon, and does player 2 ever get one
dbgHook(0x707de9, function () { send('WEAPON: soldier ' + this.context.ecx + ' default weapon set to ' + this.context.esp.add(4).readPointer() + '\nbacktrace ' + bt(this.context)); });
// 0x725572 = soldier init(arg1, kit): stores kit at +0x264, kit interface vfn 0x10 fills weapon slots +0x208[3] / +0x214[3]
hookAt(0x725572, function () { var sp = this.context.esp, k = sp.add(8).readPointer();
  try { var pl = sp.add(4).readPointer(); SOLDIER_OF[pl.toString()] = { player: ptr(pl.toString()), soldier: ptr(this.context.ecx.toString()), kit: ptr(k.toString()) }; } catch (e) {}
  dbg('KIT: soldier init ' + this.context.ecx + ' arg1 ' + sp.add(4).readPointer() + ' kit ' + k + (k.isNull() ? '' : ' vt ' + k.readPointer().sub(delta))); });
dbgHook(0x7256b6, function () { var o = this.context.esi, a = [];
  for (var i = 0; i < 6; i++) a.push(o.add(0x208 + 4 * i).readPointer());
  send('KIT: after apply soldier ' + o + ' slots ' + a.slice(0, 3).join(',') + ' defaults ' + a.slice(3).join(',')); });
// name from a template vfn 0x28 result: MSVC9 std::string (buffer at +4 if capacity +0x18 < 16, else pointer at +4)
function tmplName(t) { try { var r = new NativeFunction(t.readPointer().add(0x28).readPointer(), 'pointer', ['pointer'], 'thiscall')(t);
  var cap = r.add(0x18).readU32(), len = r.add(0x14).readU32();
  var a = r.readCString(), b = '';
  try { if (len > 0 && len < 256) b = (cap < 16 ? r.add(4) : r.add(4).readPointer()).readUtf8String(len); } catch (e) {}
  return a + (b ? ' | ' + b : ''); } catch (e) { return '?'; } }
function strScan(t) { var out = [];
  for (var o = 0; o < 0x120 && out.length < 3; o += 4) { try { var len = t.add(o + 0x10).readU32(), cap = t.add(o + 0x14).readU32();
    if (len < 3 || len > 80 || cap < len || cap > 512) continue;
    var txt = (cap < 16 ? t.add(o) : t.add(o).readPointer()).readUtf8String(len);
    if (/^[A-Za-z0-9_\-\/\. ]+$/.test(txt)) out.push('+' + o.toString(16) + ' ' + txt); } catch (e) {} }
  var vt = '?'; try { vt = t.readPointer().sub(delta); } catch (e) {}
  return 'tvt ' + vt + (out.length ? ' ' + out.join(', ') : ' no string'); }
// kit apply 0x75af1c (kit iface vfn 0x10, this = kit+0x194, args player, soldier). Loop 1 takes items from the kit
// template list (+0x248); loop 2 takes items from the player's own item list (player vfn 0x364); 0x75ad64 builds the result.
dbgHook(0x75af1c, function () { var c = this.context.ecx, t = c.sub(0x170).readPointer(), nm = '?';
  nm = tmplName(t);
  send('KIT: apply kit ' + c.sub(0x194) + ' template ' + t + ' "' + nm + '" player ' + this.context.esp.add(4).readPointer()); });
dbgHook(0x75b10e, function () { send('KIT: template item count ' + this.context.eax.toInt32()); });
function sstr(p) { try { var len = p.add(0x14).readU32(), cap = p.add(0x18).readU32(); if (len > 200) return '?len' + len;
  return (cap < 16 ? p.add(4) : p.add(4).readPointer()).readUtf8String(len); } catch (e) { return '?'; } }
// loop 1: kit template entries are template names; each name of type [0x103eddc] with +0x2e8 in {1,4} expands its +0x248 child names
// loop 2: player item list node value [+0xc] = item id, looked up in the item db
dbgHook(0x75b225, function () { send('KIT: loop2 player item id ' + this.context.edi.toInt32()); });
dbgHook(0x75b239, function () { send('KIT: loop2   item def ' + this.context.eax); });
dbgHook(0x75b20a, function () { var l = this.context.eax, n = -1;
  if (!l.isNull()) { var h = l.add(4).readPointer(), x = h.readPointer(); n = 0; while (!x.equals(h) && n < 100) { n++; x = x.readPointer(); } }
  send('KIT: player item list ' + l + ' entries ' + n); });
// each collected kit item gets vfn 0x10(player, soldier) at 0x75b579; log what the items are
dbgHook(0x75b571, function () { var it = this.context.ecx, nm = '?', t = ptr(0);
  try { t = it.add(0x24).readPointer(); nm = tmplName(t); if (nm === '?') nm = strScan(t); } catch (e) {}
  send('KIT: item ' + it + ' vt ' + it.readPointer().sub(delta) + ' template ' + t + ' "' + nm + '"'); });
dbgHook(0x75b559, function () { var b = this.context.ebp; send('KIT: items given ' + b.sub(0x18).readPointer().sub(b.sub(0x1c).readPointer()).toInt32() / 4); });
// --- GEAR (server): Workshop weapon upgrades and boosts. OFF by default (BFH_GEAR=1 turns it on): box runs 2026-12-06
// showed the server already applies both from Magma by itself (BFH_GEAR=0: shotgun 3308 magazine 6 -> 7 with 8008
// equipped, health 150 -> 160 with 9040), so this is only a fallback for a server that doesn't.
// The original server got them from the backend at join (PlayerValidator's m_bksoldier stage, which never completes
// here: patch 0x514b23). Player +0x390 is the item-id set (vfn 0x364 get, vfn 0x36c add, 0x368 replace); player
// +0x39c is a map upgrade id -> set of weapon ids (vfn 0x388(weaponId, upgradeId) binds, vfn 0x384(weaponId) lists).
// At every kit apply (0x75af1c) loop 2 walks the item set; for each weapon item it asks vfn 0x384 for its upgrades and
// binds each one to the spawned weapon's runtime asset id (0x75b30a..0x75b34c), which is what an UpgradeWeapon
// component with appliesTo UVTDynamicAssetId (e.g. 8008 upgrade_shotgun_mag_packin_1, ammoCompMagSizeMod 1) needs.
// Boosts such as 9040 Item_IncreaseHPLimit (StatModifier +10) are ordinary items: added to the item set they are
// handed out by the same kit apply. dedi_crash.py reads each hero's Magma entitlements (BFHPC_EquippedWeaponUpgrade
// with <weaponId>, active boosts) and posts them here as GEAR = {heroId: {up: [[weapon, upgrade]...], boost: [id...]}}.
var GEAR_ENABLED = @@GEAR@@, GEAR = {}, PLAYERHERO = {}, GEAR_SIG = {};
function onGear(m) { try { GEAR = m.table || {}; } catch (e) {} recv('gear', onGear); }
recv('gear', onGear);
function itemDef(id) { try {
  var db = new NativeFunction(ptr(0x484e71).add(delta), 'pointer', [])();
  var reg = new NativeFunction(db.readPointer().add(0x34).readPointer(), 'pointer', ['pointer'], 'thiscall')(db);
  return new NativeFunction(reg.readPointer().add(4).readPointer(), 'pointer', ['pointer', 'int'], 'thiscall')(reg, id);
  } catch (e) { return ptr(0); } }
function playerItems(gp) { var out = []; try {
  var s = new NativeFunction(gp.readPointer().add(0x364).readPointer(), 'pointer', ['pointer'], 'thiscall')(gp);
  out = setValues(s); } catch (e) {} return out; }
// MSVC9 std::set<int>: +4 head node; node: +0 left, +4 parent, +8 right, +0xc value, +0x11 isnil
function setValues(s) { var out = [], head = s.add(4).readPointer();
  function walk(n, depth) { if (depth > 64 || n.equals(head) || n.add(0x11).readU8()) return;
    walk(n.readPointer(), depth + 1); out.push(n.add(0xc).readS32()); walk(n.add(8).readPointer(), depth + 1); }
  walk(head.add(4).readPointer(), 0); return out; }
function applyGear(gp, hid, why) {
  if (!GEAR_ENABLED || gp === null || gp.isNull()) return;
  var g = GEAR[String(hid)]; if (!g) return;
  try {
    var vt = gp.readPointer(), done = [];
    var bind = new NativeFunction(vt.add(0x388).readPointer(), 'void', ['pointer', 'int', 'int'], 'thiscall');
    var addItem = new NativeFunction(vt.add(0x36c).readPointer(), 'void', ['pointer', 'int'], 'thiscall');
    var have = playerItems(gp);
    (g.up || []).forEach(function (wu) {
      if (itemDef(wu[0]).isNull() || itemDef(wu[1]).isNull()) { done.push('upgrade ' + wu[1] + ' on weapon ' + wu[0] + ' skipped (unknown item)'); return; }
      bind(gp, wu[0], wu[1]); done.push('upgrade ' + wu[1] + ' bound to weapon ' + wu[0] + (have.indexOf(wu[0]) < 0 ? ' (weapon not in item list)' : '')); });
    (g.boost || []).forEach(function (b) {
      if (itemDef(b).isNull()) { done.push('boost ' + b + ' skipped (unknown item)'); return; }
      if (have.indexOf(b) < 0) addItem(gp, b); done.push('boost ' + b + (have.indexOf(b) < 0 ? ' added' : ' already in item list')); });
    var sig = JSON.stringify(g);
    if (GEAR_SIG[gp.toString()] !== sig || DEBUG) { GEAR_SIG[gp.toString()] = sig;
      send('GEAR: player ' + gp + ' hero ' + hid + ' (' + why + '): ' + (done.join('; ') || 'nothing equipped')); }
  } catch (e) { send('GEAR: apply failed ' + e); } }
// refresh before every kit apply (spawn), so an upgrade equipped in the menu mid-session counts from the next spawn
if (GEAR_ENABLED) hookAt(0x75af1c, function () { try { var pl = this.context.esp.add(4).readPointer(), h = PLAYERHERO[pl.toString()];
  if (h !== undefined) applyGear(pl, h, 'spawn'); } catch (e) {} });
// debug: MAGSCAN looks for the magazine size in the soldier's weapon slots (+0x208[3], defaults +0x214[3] = slots 3..5) right after the kit apply and
// 10 s later: every int32 / float 5..9 in the weapon object and in the objects its first 0x100 bytes point to.
// A baseline run (BFH_GEAR=0) against a run with an equipped mag upgrade shows which field moves by the upgrade.
function magScan(o) { var hits = [];
  function look(base, label, len) { for (var off = 0; off < len && hits.length < 60; off += 4) { try {
    var i = base.add(off).readS32(), f = base.add(off).readFloat();
    if (i >= 5 && i <= 9) hits.push(label + '+' + off.toString(16) + '=' + i + 'i');
    else if (f >= 5 && f <= 9 && Math.abs(f - Math.round(f)) < 1e-6) hits.push(label + '+' + off.toString(16) + '=' + f + 'f'); } catch (e) {} } }
  look(o, 'w', 0x400);
  for (var p = 0; p < 0x100; p += 4) { try { var q = o.add(p).readPointer();
    if (q.compare(ptr(0x10000)) > 0 && q.compare(ptr(0x7fff0000)) < 0) look(q, 'w[' + p.toString(16) + ']', 0x200); } catch (e) {} }
  return hits.join(' '); }
dbgHook(0x7256b6, function () { var s = ptr(this.context.esi.toString());
  function scan(when) { for (var i = 0; i < 6; i++) { try { var w = s.add(0x208 + 4 * i).readPointer(); if (w.isNull()) continue;
    var tn = '?'; try { tn = tmplName(w.add(0x24).readPointer()); } catch (e) {}
    send('MAGSCAN (' + when + ') soldier ' + s + ' slot ' + i + ' obj ' + w + ' vt ' + w.readPointer().sub(delta) + ' "' + tn + '": ' + magScan(w)); } catch (e) {} } }
  scan('kit applied'); setTimeout(function () { scan('10 s later'); }, 10000); });
// --- WARMUP end-of-round wait (BFH_WARMUP_EOR_SECONDS, default 3; 0 = stock). When a warmup round gets enough
// players, the stock round update restarts it after sv.notEnoughPlayersRestartDelay (4 s) by ENDING it like a round:
// endGame 0x52d35d(winner 0, victory type 0, delay 0) with the warmup byte (GameLogic +0x4f8) set. The end-of-round
// setup 0x52a8c5 then holds the next-round countdown (+0x508) at 2 * sv.endOfRoundDelay = 30 s, then sv.startDelay
// 10 s: 44 s from the 2nd join to a live round (box tick test 20261206). Real round ends keep the stock 30 s.
// Same spot as the box EORHOLD: the per-frame end-of-round update 0x52e3ce (ecx = game logic), when [+0x78c] goes
// 0 -> 1 (EndOfRoundEvents sent), lowers +0x508 to N if this end was the warmup one.
var WARMUP_EOR_S = @@WARMUPEOR@@, warmupEnd = false, warmupEorDone = false;
if (WARMUP_EOR_S > 0) {
  hookAt(0x52d35d, function (args) { try {
    var winner = args[0].toInt32(), vt = args[1].toInt32(), w = ptr(this.context.ecx.toString()).add(0x4f8).readU8();
    warmupEnd = winner === 0 && (w === 1 || vt === 0);
    if (DEBUG) send('WARMUP: endGame winner ' + winner + ' victoryType ' + vt + ' warmup byte ' + w + (warmupEnd ? ' = warmup end' : ''));
  } catch (e) { warmupEnd = false; } });
  hookAt(0x52e3ce, function () { try { var o = ptr(this.context.ecx.toString());
    if (!o.add(0x78c).readU8()) { warmupEorDone = false; return; }
    if (warmupEorDone) return; warmupEorDone = true;
    if (!warmupEnd) return;
    warmupEnd = false;
    var before = o.add(0x508).readFloat();
    if (before > WARMUP_EOR_S) o.add(0x508).writeFloat(WARMUP_EOR_S);
    send('WARMUP: warmup over, next-round wait ' + before.toFixed(1) + ' s -> ' + o.add(0x508).readFloat().toFixed(1) + ' s (BFH_WARMUP_EOR_SECONDS)');
  } catch (e) { send('WARMUP: error ' + e); } });
}
send('WARMUP: wait after warmup ' + (WARMUP_EOR_S > 0 ? WARMUP_EOR_S + ' s (stock 30 s)' : 'stock 30 s (BFH_WARMUP_EOR_SECONDS=0)'));
// debug: TICK: engine tick counter [0x132f078] (the clock 0x41ade0 that the warmup restart delay counts in) and the round
// update's calls per second, the team counts (TeamManager [0x13d5d5c] vfn 0x94) and the warmup inputs, every 5 s and
// whenever the team counts / warmup byte / +0x500 timer change; sampled on the game thread in the state-3 branch.
var tickLast = null, tickCalls = 0, tickSig = '';
if (DEBUG) hookAt(0x531e4b, function () { tickCalls++;
  try { var gl = ptr(this.context.esi.toString()), now = Date.now(), tk = ptr(0x132f078).add(delta).readU32();
    var tm = ptr(0x13d5d5c).add(delta).readPointer(), cnt = new NativeFunction(tm.readPointer().add(0x94).readPointer(), 'int', ['pointer', 'int'], 'thiscall');
    var t1 = cnt(tm, 1), t2 = cnt(tm, 2), w = gl.add(0x4f8).readU8(), t500 = gl.add(0x500).readU32();
    var sig = t1 + '/' + t2 + '/' + w + '/' + (t500 ? 'armed' : '0');
    if (tickLast === null) tickLast = { now: now, tk: tk, calls: tickCalls };
    if (sig !== tickSig || now - tickLast.now >= 5000) {
      var dt = (now - tickLast.now) / 1000;
      send('TICK: teams ' + t1 + '+' + t2 + ' warmup ' + w + ' timer500 ' + t500 + ' tick ' + tk + (t500 ? ' (restart at tick ' + (t500 + Math.floor(ptr(0x1349204).add(delta).readPointer().add(0x160).readFloat() * 30)) + ')' : '') +
           (dt > 0 ? ' | ' + ((tk - tickLast.tk) / dt).toFixed(1) + ' ticks/s, state-3 updates ' + ((tickCalls - tickLast.calls) / dt).toFixed(1) + '/s over ' + dt.toFixed(1) + ' s' : ''));
      tickSig = sig; tickLast = { now: now, tk: tk, calls: tickCalls }; }
  } catch (e) { send('TICK: probe error ' + e); } });
// --- GAME XP into the report (BFH_GAME_XP, default on). The game's XP (giveXP 0x6e4890: score * xpMod * booster, only
// outside warmup) adds to player stats (vfn 0x248) +0x8, a running total that never resets. The end-of-round report
// takes XP only from the player's named stat store (+0x760, key "@xp", 0x80dc40 -> player report +0x30, "has @xp"
// flag +0xc set at 0x80da7a), which nothing writes here, so the report always said XP 0. Per-player report builder
// 0x80da25 (this = the player's report key object, ebx = its player report, called from 0x80e3c1 for every player of every report, mid-game
// ones included): on leave write the XP gained since that player's last report (or since it joined) into +0x30.
var GAME_XP = @@GAMEXP@@, XPACC = {};
// XP gained per game player since its last report: giveXP 0x6e4890(stats, xp, frac) returns what it added (boosters
// included, 0 when gated off). Summed here rather than taken from the change in stats +0x8, because an in-round
// level-up (python bf2/stats/rank.py) takes the level's XP off +0x8.
hookAt(0x6e4890, { onEnter: function () { this.sk = this.context.ecx.toString(); },
  onLeave: function (r) { try { var n = r.toInt32(); if (n <= 0) return; var gp = STATSGP[this.sk]; if (!gp) return;
    var k = gp.toString(); XPACC[k] = (XPACC[k] || 0) + n; } catch (e) {} } });
function statsXp(gp) { var st = new NativeFunction(gp.readPointer().add(0x248).readPointer(), 'pointer', ['pointer'], 'thiscall')(gp);
  return st.isNull() ? null : st.add(8).readS32(); }
function gameXpJoin(gp) { XPACC[gp.toString()] = 0; }
// The report loop's key (ecx) is a per-player stats-side object (vt 0xfdcc54), not the game player; the report's
// +0x8/+0xa are team/kit and its vfn 0xc gives another object, not the persona id (box runs 20261206_100325/_101004/
// _101801). Find the game player linked to it by pointer: one that the key holds (first 0x400 bytes) or that holds
// the key (first 0x1000 bytes), or the key holds the player's stats (vfn 0x248); remember it per key.
// The game reuses a key's address for the next player (a hero who left and rejoined got the same key, box run
// 20261208 T7), so a remembered link is checked again before use, and the stats come from STATSGP (set at join)
// rather than from a call into a player object that may be gone.
var GXKEY = {};
function gxStats(gp) { for (var sk in STATSGP) if (STATSGP[sk].equals(gp)) return ptr(sk); return null; }
function gxLinked(key, m) { try {
  if (!PLAYERHERO[m.gp.toString()]) return false;
  if (m.kind === 'k') return key.add(m.off).readPointer().equals(m.gp);
  if (m.kind === 's') return m.st !== null && key.add(m.off).readPointer().equals(m.st);
  return m.gp.add(m.off).readPointer().equals(key);
} catch (e) { return false; } }
function gxFind(key) {
  var ks = key.toString(), m = GXKEY[ks];
  if (m && gxLinked(key, m)) return m;
  if (m) { send('GAMEXP: report key ' + key + ' no longer linked to game player ' + m.gp + '; looking again'); delete GXKEY[ks]; }
  for (var g in PLAYERHERO) {
    var gp = ptr(g), hit = null, kind = null, off = 0;
    for (var o = 0; o < 0x400 && !hit; o += 4) try { if (key.add(o).readPointer().equals(gp)) { hit = 'key+0x' + o.toString(16); kind = 'k'; off = o; } } catch (e) { break; }
    var st = gxStats(gp);
    for (var o3 = 0; st && o3 < 0x400 && !hit; o3 += 4) try { var v = key.add(o3).readPointer(); if (v.equals(st)) { hit = 'key+0x' + o3.toString(16) + ' = its stats'; kind = 's'; off = o3; } } catch (e) { break; }
    for (var o2 = 0; o2 < 0x1000 && !hit; o2 += 4) try { if (gp.add(o2).readPointer().equals(key)) { hit = 'player+0x' + o2.toString(16); kind = 'p'; off = o2; } } catch (e) { break; }
    if (hit) { GXKEY[ks] = { gp: gp, how: hit, kind: kind, off: off, st: st }; send('GAMEXP: report key ' + key + ' = game player ' + gp + ' hero ' + PLAYERHERO[g] + ' (' + hit + ')'); return GXKEY[ks]; }
  }
  return null;
}
// A hero joining again (left and came back, maybe in the same round) gets a new game player: forget the old one,
// so its stats, report key and XP count are not used after the game freed it. But not while the old one is still
// connected: a client that joined twice at once (box 2026-12-09 snow round: CoolerExample on conn 1 and conn 2, conn 2
// kicked 25 s later) kept playing on the first player, and forgetting it lost its round report (XP 0, VP 0). The
// second one is forgotten instead when its connection drops (gameXpDropConn).
var GPCONN = {};   // game player -> its connection id, set at join
function gameXpLive(g) {
  var c = GPCONN[g]; if (c === undefined) return false;
  try { var pm = ptr(0x13d5d5c).add(delta).readPointer(); if (pm.isNull()) return false;
    var p = new NativeFunction(pm.readPointer().add(0x20).readPointer(), 'pointer', ['pointer', 'int'], 'thiscall')(pm, c);
    return !p.isNull() && p.toString() === g; } catch (e) { return false; }
}
function gameXpDrop(g, why) {
  var old = ptr(g), hid = PLAYERHERO[g];
  for (var sk in STATSGP) if (STATSGP[sk].equals(old)) { delete STATSGP[sk]; delete KEEPONCE[sk]; }
  for (var ks in GXKEY) if (GXKEY[ks].gp.equals(old)) delete GXKEY[ks];
  delete XPACC[g]; delete PLAYERHERO[g]; delete GPCONN[g];
  send('GAMEXP: hero ' + hid + ': forgot game player ' + g + ' (' + why + ')');
}
function gameXpForget(hid, gp) {
  for (var g in PLAYERHERO) if (PLAYERHERO[g] === hid && g !== gp.toString()) {
    if (gameXpLive(g)) { send('GAMEXP: hero ' + hid + ' joined again as game player ' + gp + ' while game player ' + g + ' (conn ' + GPCONN[g] + ') is still connected: kept both'); continue; }
    gameXpDrop(g, 'joined again as game player ' + gp);
  }
}
// A connection dropping: if its hero has another live game player (it had joined twice), forget this one, so the
// report goes to the one still playing. A hero's only player is left alone (its leave report may still come).
function gameXpDropConn(cid) {
  for (var g in GPCONN) if (GPCONN[g] === cid && PLAYERHERO[g] !== undefined) {
    var hid = PLAYERHERO[g], other = null;
    for (var g2 in PLAYERHERO) if (g2 !== g && PLAYERHERO[g2] === hid && gameXpLive(g2)) other = g2;
    if (other) gameXpDrop(g, 'conn ' + cid + ' left; game player ' + other + ' plays on as this hero');
  }
}
// STARTXP keeper: python stats.onPlayerConnect (about 1 s after the join) sets player.score.experienceScore from
// host.pers_getStatsKeyVal('xp'), which is a stub returning 0 in this exe (0x69f961), via 0x6e4883(stats, xp) from
// 0x6a3800; that emptied the HUD ring again (box run 20261206_160230; the first player saw it twice). For 8 s after
// a join, put the hero's saved XP (and level, if Blaze levelled the hero up since) back in. Later calls (rank.py's
// in-round level-ups) are left alone.
var STATSGP = {}, KEEPONCE = {}, nKeep = 0;
hookAt(0x6e4883, { onEnter: function () { try {
  var sk = this.context.ecx.toString(); if (!KEEPONCE[sk]) return;
  if (Date.now() > KEEPONCE[sk]) { delete KEEPONCE[sk]; return; }
  var gp = STATSGP[sk]; if (!gp) return;
  var hid = PLAYERHERO[gp.toString()], H = HEROTABLE[hid]; if (!H) return;
  var a = this.context.esp.add(4), v = a.readS32(), want = H.xp || 0;
  if (v === want) return;
  a.writeS32(want);
  var stats = this.context.ecx, lv = stats.add(0x58).readS32(), relvl = H.level && lv !== H.level;
  if (relvl) new NativeFunction(ptr(0x6e4992).add(delta), 'void', ['pointer', 'int'], 'thiscall')(stats, H.level);
  if (nKeep++ < 60) send('STARTXP: game set XP ' + v + ' for hero ' + hid + ' (from ' + st(this.returnAddress) + '), kept the saved ' + want +
    (relvl ? ', level ' + lv + ' -> ' + H.level : ''));
} catch (e) { send('STARTXP: keep failed ' + e); } } });
// TEST (BFH_TEST_GIVEXP=N): every 5 s give each joined player N XP through the game's own giveXP, as scoring does
// (scoringCommon.giveExperienceScore -> player.giveXP), so bot test rounds earn XP. Gated by the game like real XP.
var TEST_GIVEXP = @@TESTGIVEXP@@;
if (TEST_GIVEXP > 0) setInterval(function () { try {
  var give = new NativeFunction(ptr(0x6e4890).add(delta), 'int', ['pointer', 'int', 'double'], 'thiscall'), out = [];
  for (var sk in STATSGP) { var r = give(ptr(sk), TEST_GIVEXP, 0); if (r > 0) out.push('hero ' + PLAYERHERO[STATSGP[sk].toString()] + ' +' + r + ' (now ' + ptr(sk).add(8).readS32() + ', level ' + ptr(sk).add(0x58).readS32() + ')'); }
  if (out.length) send('TESTXP: ' + out.join(', '));
} catch (e) { send('TESTXP: failed ' + e); } }, 5000);
// EORDATA: the end-of-round values each player's EndOfRoundEvent carries from python stats.onPushEORData (startLVL,
// startXP, roundXP, roundHP, ...: the personal stats page). Logged per player from the builder loop (0x52e352).
var EORKEYS = { startLVL: 1, startXP: 1, roundXP: 1, roundBXP: 1, roundVP: 1, roundHP: 1 }, eorLine = [];
hookAt(0x4f49b9, { onEnter: function () { try {
  if (!this.returnAddress.sub(delta).equals(ptr(0x52e357))) return;
  var so = this.context.esp.add(4).readPointer(), key = so.add(0x18).readU32() >= 16 ? so.add(4).readPointer().readUtf8String() : so.add(4).readUtf8String();
  if (EORKEYS[key]) eorLine.push(key + ' ' + this.context.esp.add(8).readS32());
} catch (e) {} } });
hookAt(0x52e369, function () { if (eorLine.length) send('EORDATA: player ' + this.context.esi + ' hero ' + PLAYERHERO[this.context.esi.toString()] + ': ' + eorLine.join(', ')); eorLine = []; });
if (GAME_XP) try { Interceptor.attach(ptr(0x80da25).add(delta), {
  onEnter: function () { this.key = ptr(this.context.ecx.toString()); this.rep = ptr(this.context.ebx.toString()); },
  onLeave: function () { try {
    var key = this.key, m = gxFind(key);
    if (m === null) { send('GAMEXP: no game player linked to report key ' + key + ' (team ' + this.rep.add(8).readU16() + '); players ' + Object.keys(PLAYERHERO).join(' ')); return; }
    var gp = m.gp, idx = PLAYERHERO[gp.toString()];
    var k = gp.toString(), x = statsXp(gp); if (x === null) return;
    var d = XPACC[k] || 0, had = this.rep.add(0x30).readS32();
    XPACC[k] = 0;
    this.rep.add(0x30).writeS32(d); this.rep.add(0xc).writeU8(1);
    send('GAMEXP: report for persona ' + idx + ' (game player ' + gp + ') hero ' + PLAYERHERO[k] + ': XP ' + d + ' (XP into level now ' + x + (had ? ', report had ' + had : '') + ')');
  } catch (e) { send('GAMEXP: failed ' + e); } } }); } catch (e) { send('GAMEXP hook failed ' + e); }
send('GAMEXP: game XP into the report ' + (GAME_XP ? 'on' : 'off (BFH_GAME_XP=0: Blaze uses its score stand-in)'));
// debug: XP: python player.giveXP -> pmgr_p_giveXP 0x6a3c81 -> stats(player vfn 0x248).giveXP 0x6e4890(xp, frac):
// gated by [0x13439a8] vfn 0x368(1) and level (+0x58) < max level, scaled by the multiplier at +0x18, added to +0x8.
var nXP = 0;
if (DEBUG) try { Interceptor.attach(ptr(0x6e4890).add(delta), {
  onEnter: function (a) { this.st = ptr(this.context.ecx.toString()); this.xp = this.context.esp.add(4).readS32();
    this.before = this.st.add(8).readS32(); },
  onLeave: function (r) { if (nXP++ < 80) { var g = 'n/a'; try { var o = ptr(0x13439a8).add(delta).readPointer();
      g = o.isNull() ? 'null' : (new NativeFunction(o.readPointer().add(0x368).readPointer(), 'uint8', ['pointer', 'int'], 'thiscall')(o, 1) + ' vt ' + o.readPointer().sub(delta)); } catch (e) { g = 'err ' + e; }
    send('XP: giveXP ' + this.xp + ' -> returned ' + r.toInt32() + ', stats ' + this.st + ' level ' + this.st.add(0x58).readS32() +
      ' mult ' + this.st.add(0x18).readFloat().toFixed(3) + ' total +0x8 ' + this.before + ' -> ' + this.st.add(8).readS32() + ', gate ' + g); } } }); } catch (e) { send('XP hook failed ' + e); }
// debug: WARROOM: the Stats.getStats reply callback 0x752f97 stores territoryId -> versionId at 0x75300d
// (esi = versionId, [ebp+0xc] = territoryId); proves Blaze's WarRoomGlobalStats reply is read
dbgHook(0x75300d, function () { send('WARROOM: global stats stored territory ' + this.context.ebp.add(0xc).readS32() + ' version ' + this.context.esi.toInt32()); });
// debug: each upgrade the kit binds to a spawned weapon (weapon runtime asset id, upgrade id)
dbgHook(0x75b34c, function () { var sp = this.context.esp; send('GEAR: kit bound upgrade ' + sp.add(4).readS32() + ' to spawned weapon asset ' + sp.readS32()); });
// debug: KITUP: how far loop 2 gets toward the upgrade binding for each item (gates at 0x75b24c .. 0x75b317)
var KITUP_ID = 0;
dbgHook(0x75b225, function () { KITUP_ID = this.context.edi.toInt32(); });
dbgHook(0x75b252, function () { send('KITUP: ' + KITUP_ID + ' flags&0x6e ok, flags ' + ptr(this.context.eax.toString()).and(0xff)); });
dbgHook(0x75b261, function () { send('KITUP: ' + KITUP_ID + ' is a weapon (flag 0x40)'); });
dbgHook(0x75b26a, function () { send('KITUP: ' + KITUP_ID + ' component 7 ' + this.context.eax); });
dbgHook(0x75b290, function () { send('KITUP: ' + KITUP_ID + ' template ' + this.context.eax + ' [ebp-0x6c] ' + this.context.ebp.sub(0x6c).readS32()); });
dbgHook(0x75b2b4, function () { send('KITUP: ' + KITUP_ID + ' child ' + this.context.edi); });
dbgHook(0x75b2c3, function () { send('KITUP: ' + KITUP_ID + ' child+0x14 ' + this.context.eax.add(0x14).readPointer()); });
dbgHook(0x75b2e8, function () { send('KITUP: ' + KITUP_ID + ' spawned weapon ' + this.context.edi); });
dbgHook(0x75b310, function () { var h = this.context.ebp.sub(0x18).readPointer(), n = 0, x = h.readPointer();
  while (!x.equals(h) && n < 50) { n++; x = x.readPointer(); }
  send('KITUP: ' + KITUP_ID + ' vfn 0x384(' + this.context.ebp.sub(0x6c).readS32() + ') upgrades ' + n); });
dbgHook(0x71f233, function () { var c = this.context.ecx; send('WEAPON: soldier ' + c + ' slot0 item ' + c.add(0x208).readPointer() + ' default ' + c.add(0x214).readPointer()); });
dbgHook(0x52a5cc, function () { var sp = this.context.esp; send('SPAWN: server spawn request player ' + sp.add(4).readPointer() + ' group ' + sp.add(8).readS32() + ' from ' + this.returnAddress.sub(delta)); });
// --- SPAWN2 (server): the round update loop 0x53156b walks the players; when a dead player's respawn time (vfn 0x17c) is due and
// it has a spawn group (vfn 0x220) it calls 0x530015(player, 0) = spawn. Log the per-player inputs and how far 0x530015 gets.
var sp2 = { loop: 0, spawn: 0, c1: 0, c2: 0, c3: 0, c4: 0 }, sp2Last = '';
dbgHook(0x5315d5, function () { sp2.c1++; }); dbgHook(0x5315ee, function () { sp2.c2++; });
dbgHook(0x531633, function () { sp2.c3++; }); dbgHook(0x531641, function () { sp2.c4++; });
function sp2vf(o, off, ret) { return new NativeFunction(o.readPointer().add(off).readPointer(), ret, ['pointer'], 'thiscall')(o); }
dbgHook(0x531573, function () { if (sp2.loop++ % 60 !== 0) return;
  try { var p = this.context.eax, gl = ptr(0x13439a8).add(delta).readPointer();
    var now = new NativeFunction(ptr(0x41ade0).add(delta), 'uint', [], 'mscdecl')();
    var l = 'player ' + p + ' vfn360 ' + sp2vf(p, 0x360, 'uint8') + ' vfn7c(+15d) ' + sp2vf(p, 0x7c, 'uint8') + ' vfn194 ' + sp2vf(p, 0x194, 'uint8') +
      ' respawnAt(vfn17c) ' + sp2vf(p, 0x17c, 'uint') + ' now ' + now + ' spawngroup(vfn220) ' + sp2vf(p, 0x220, 'int') + ' vfn168 ' + sp2vf(p, 0x168, 'int') +
      ' | gl state ' + gl.add(0x204).readS32() + ' +518 ' + gl.add(0x518).readU8() + ' +4c ' + gl.add(0x4c).readS32();
    var em = ptr(0x1342708).add(delta).readPointer(), set = ptr(0x1349204).add(delta).readPointer();
    l += ' | settings+8c ' + set.add(0x8c).readU8() + ' em vfn10c ' + sp2vf(em, 0x10c, 'uint8') + ' vfn11c ' + sp2vf(em, 0x11c, 'uint8') + ' vfn110 ' + sp2vf(em, 0x110, 'uint8') +
      ' | passed filter ' + sp2.c1 + ' alive-check ok ' + sp2.c2 + ' time ok ' + sp2.c3 + ' call spawn ' + sp2.c4;
    sp2.n = (sp2.n || 0) + 1; if (sp2.n <= 30 || sp2.n % 20 === 0) send('SPAWN2: loop ' + l);
    sp2Last = l.replace(/now \d+ /, '').replace(/respawnAt\(vfn17c\) \d+ /, ''); } catch (e) { send('SPAWN2: loop probe error ' + e); sp2.loop = -1e9; } });
var sp2Marks = { 0x530015: 'enter', 0x53007d: 'passed state check', 0x5300ce: 'game type 1: checking kit table', 0x5300f8: 'kit table ok', 0x530108: 'past kit', 0x53013f: 'past +73e', 0x530094: 'has spawn group', 0x5300a6: 'vfn168 ok', 0x5302cc: 'looking up spawn group', 0x530354: 'spawn group accepted', 0x531085: 'no spawn group object' };
Object.keys(sp2Marks).forEach(function (k) { var va = parseInt(k);
  dbgHook(va, function () { if (sp2.spawn < 80) { sp2.spawn++; send('SPAWN2: 0x530015 ' + sp2Marks[k] + ' (' + ptr(va) + ')'); } }); });
// --- EOR (server): end of round. 0x52d35d = GameLogic endGame(winner, victoryType, float delay) (host.sgl_endGame);
// 0x52dffd = builds one EndOfRoundEvent per player; 0x52e378 = the player is the server's local player (processed here),
// 0x52e388 = sent to the player through event manager vfn 0x98.
dbgHook(0x52d35d, function () { var sp = this.context.esp; send('EOR: endGame(winner ' + sp.add(4).readS32() + ', victoryType ' + sp.add(8).readS32() + ', delay ' + sp.add(12).readFloat() + ') from ' + this.returnAddress.sub(delta)); });
var eorWait = 0;
dbgHook(0x52e459, function () { if (eorWait++ % 60 !== 0) return; var c = this.context;
  send('EOR: waiting, all players flagged ' + c.ebp.sub(1).readU8() + ' backend-ready ' + (c.eax.isNull() ? '?' : c.eax.add(4).readU8()) + ' timer ' + c.esi.add(0x790).readFloat().toFixed(1)); });
dbgHook(0x52dffd, function () { send('EOR: building EndOfRoundEvents from ' + this.returnAddress.sub(delta)); });
dbgHook(0x52e378, function () { send('EOR: player ' + this.context.esi + ' is the local player, event kept on the server'); });
dbgHook(0x52e388, function () { send('EOR: sending EndOfRoundEvent to player ' + this.context.esi); });
// --- REPORT (server): end-of-round game report to Blaze GameReporting (component 0x1c). Path (pristine exe):
//   0x6c7f18 end of round / 0x6c8020 mid-game -> 0x6c78c3(players, isMidGame): gate 0x6c64fa = settings [0x13499c0]+0xa5 &&
//   GameLogic [0x13439a8] && !warmup (GameLogic vfn 0x360); per player vfn 0x360 = validated (+0x9cf) else skipped;
//   -> GameReporter 0x80e354 ("BFHFullReport") / 0x80e42e ("BFHWarRoom") -> 0x80d640(report, type name, isMidGame, ...):
//   GameReportingId = [[BlazeHub+0x578] game 0 +0x2d8] (0 when there is no Blaze game), then GameReporting
//   submitTrustedEndGameReport (0x80f413) / submitTrustedMidGameReport (0x80f4a4) through the server's own Blaze connection.
// Our CREATEPLAYER path skips the join code that marks a player validated (0x745f36: +0x9cf = 1), so 0x6c78c3 skipped
// everyone. Setting +0x9cf at join made the joining client crash 2 s later (12/03 23:19 run, client access violation at
// 0x4851fc), so instead the per-player check in 0x6c78c3 is skipped: je 0x6c7e75 at 0x6c798a -> 6 NOPs.
// BFH_REPORT=0 leaves it in place (old behaviour: no report is ever sent).
var REPORT_ENABLED = @@REPORT@@;
if (REPORT_ENABLED) { Memory.patchCode(ptr(0x6c798a).add(delta), 6, function (c) { c.writeByteArray([0x90, 0x90, 0x90, 0x90, 0x90, 0x90]); });
  send('REPORT: end-of-round report includes every player (validated check 0x6c798a skipped)'); }
// --- RANKED / UNRANKED: sv.ranked in ServerSettings.con is the one switch (20261206). The settings constructor
// sets ranked = 1 itself (0x47bb49) and only the FIRST sv.ranked call changes it live (0x47ba39: later calls only set
// the pending copy +0x2f1), so python reads the file's first sv.ranked line and this makes the live flag (settings
// [0x1349204]+0x8c) and the pending copy match it. Ranked on: the game gives XP (gate 0x52bc99 reads +0x8c) and sends
// the end-of-round report, so Blaze counts XP, levels, Hero Points and stats. Ranked off: the game gives no XP, and
// the report builder 0x6c78c3 is told it has no players (eax = 0 at its "cmp eax, 1; jb exit", 0x6c78e6), so no
// report reaches Blaze and the round changes nobody's XP, level, Hero Points or stats.
var RANKED = @@RANKED@@, rankedSeen = -1, unrankedSkipLog = 0;
setInterval(function () { try { var sv = ptr(0x1349204).add(delta).readPointer(); if (sv.isNull()) return;
  var cur = sv.add(0x8c).readU8();
  if (cur !== RANKED || sv.add(0x2f1).readU8() !== RANKED) { sv.add(0x8c).writeU8(RANKED); sv.add(0x2f1).writeU8(RANKED);
    send('RANKED: ranked mode from ServerSettings.con: ' + (RANKED ? 'on' : 'off') + (cur !== RANKED ? ' (game had it ' + (cur ? 'on' : 'off') + ', changed)' : '')); cur = RANKED; }
  if (cur !== rankedSeen) { rankedSeen = cur; send('RANKED: server is ' + (cur ? 'ranked (XP, levels, Hero Points and stats count)' : 'unranked (no XP; no game report to Blaze, so no stats change)')); }
} catch (e) {} }, 1000);
hookAt(0x6c78e6, function () { try { var sv = ptr(0x1349204).add(delta).readPointer();
  if (!sv.isNull() && sv.add(0x8c).readU8() === 0) { this.context.eax = ptr(0);
    if (Date.now() - unrankedSkipLog > 5000) { unrankedSkipLog = Date.now(); send('RANKED: unranked round, game report not sent to Blaze'); } } } catch (e) {} });
// --- ROUNDSPERMAP (BFH_ROUNDS_PER_MAP=N, unset/0 = leave the game's value): the console setter 0x47a76a ignores
// sv.roundsPerMap while sv.ranked is on, so the game keeps its own 3. Write settings [0x1349204]+0x17c directly.
var ROUNDS_PER_MAP = @@ROUNDSPERMAP@@;
if (ROUNDS_PER_MAP > 0) setInterval(function () { try { var sv = ptr(0x1349204).add(delta).readPointer(); if (sv.isNull()) return;
  var cur = sv.add(0x17c).readS32(); if (cur === ROUNDS_PER_MAP) return;
  sv.add(0x17c).writeS32(ROUNDS_PER_MAP); send('ROUNDSPERMAP: sv.roundsPerMap ' + cur + ' -> ' + ROUNDS_PER_MAP + ' (BFH_ROUNDS_PER_MAP)'); } catch (e) {} }, 1000);
// The trigger: after the EndOfRoundEvents the server fires game event (category 0, type 0x25) through [0x132bd14] vfn 0x14
// (0x52e4c5); listener 0x6c7fb0(category, type, ?, data) runs the end-of-round report if its own vfn 4 (enabled) and
// GameLogic vfn 0x1b4 are true. (category 1, type 2) -> 0x6c7f5a; (category 0xc, type 0xc) -> 0x6c7349.
var nRepEv = 0;
dbgHook(0x6c7fb0, function () { var sp = this.context.esp, cat = sp.add(4).readS32(), typ = sp.add(8).readS32();
  if (!((cat === 0 && typ === 0x25) || nRepEv < 5)) return; nRepEv++;
  var o = this.context.ecx.sub(4), en = '?', g = '?';
  try { en = new NativeFunction(o.readPointer().add(4).readPointer(), 'uint8', ['pointer'], 'thiscall')(o); } catch (e) { en = 'err ' + e; }
  try { var c = o.add(0xc).readPointer(), f18 = c.readPointer().add(0x18).readPointer();
    var r = new NativeFunction(f18, 'pointer', ['pointer'], 'thiscall')(c), f14 = r.readPointer().add(0x14).readPointer();
    var conn = '?', u = ptr(0), ent = '?';
    try { conn = new NativeFunction(ptr(0x4c6091).add(delta), 'uint8', ['pointer'], 'thiscall')(r.add(8).readPointer()); } catch (e) { conn = 'err'; }
    try { u = new NativeFunction(r.readPointer().add(0x18).readPointer(), 'pointer', ['pointer'], 'thiscall')(r);
      if (!u.isNull()) ent = new NativeFunction(u.readPointer().add(0xb8).readPointer(), 'uint8', ['pointer', 'int'], 'thiscall')(u, 0x2ffe) + ' (vt ' + u.readPointer().sub(delta) + ' vfnb8 ' + u.readPointer().add(0xb8).readPointer().sub(delta) + ')'; } catch (e) { ent = 'err ' + e; }
    en += ' [ClientInterface ' + r + ': conn(0x4c6091) ' + conn + ' flags+0x3c 0x' + r.add(0x3c).readU32().toString(16) + ' user ' + u + ' user.vfnb8(0x2ffe) ' + ent + ']'; } catch (e) { en += ' [chain err ' + e + ']'; }
  try { var gl = ptr(0x13439a8).add(delta).readPointer(); g = new NativeFunction(gl.readPointer().add(0x1b4).readPointer(), 'uint8', ['pointer'], 'thiscall')(gl) + ' (vfn ' + gl.readPointer().add(0x1b4).readPointer().sub(delta) + ')'; } catch (e) { g = 'err ' + e; }
  send('REPORT: game event (' + cat + ', 0x' + typ.toString(16) + ') to report listener ' + o + ' vt ' + o.readPointer().sub(delta) + ': enabled(vfn4 ' + o.readPointer().add(4).readPointer().sub(delta) + ') ' + en + ', GameLogic vfn1b4 ' + g); });
// backend::Soldier vfn 0xac (0x7f9be6): request(mask, force) - force clears loaded bits [+0x54]; the report listener needs
// all of 0x2ffe loaded on the server's own soldier (ClientInterface 0x6b5ec4).
var nSolReq = 0;
dbgHook(0x7f9be6, function () { if (nSolReq++ > 60) return; var sp = this.context.esp, c = this.context.ecx;
  send('REPORT: Soldier ' + c + ' request(mask 0x' + sp.add(4).readU32().toString(16) + ', force ' + sp.add(8).readU8() + ') loaded 0x' + c.add(0x54).readU32().toString(16) + ' pending 0x' + c.add(0x4c).readU32().toString(16) + '/0x' + c.add(0x50).readU32().toString(16) + ' from ' + this.returnAddress.sub(delta)); });
dbgHook(0x6d0a74, function () { send('REPORT: Magma eorreported (backend::Magma vfn 0xb8) from ' + this.returnAddress.sub(delta)); });
dbgHook(0x6c7f18, function () { send('REPORT: end-of-round report (0x6c7f18) from ' + this.returnAddress.sub(delta)); });
dbgHook(0x6c8020, function () { send('REPORT: mid-game report (0x6c8020) from ' + this.returnAddress.sub(delta)); });
dbgHook(0x6c78c3, function () { var sp = this.context.esp, l = sp.add(4).readPointer();
  var n = -1; try { n = l.add(8).readPointer().sub(l.add(4).readPointer()).toInt32() / 4; } catch (e) {}
  var set = ptr(0x13499c0).add(delta).readPointer(), gl = ptr(0x13439a8).add(delta).readPointer(), w = '?';
  try { w = new NativeFunction(gl.readPointer().add(0x360).readPointer(), 'uint8', ['pointer'], 'thiscall')(gl); } catch (e) {}
  send('REPORT: 0x6c78c3 players ' + n + ' isMidGame ' + sp.add(8).readU8() + ' | settings+0xa5 ' + (set.isNull() ? 'null' : set.add(0xa5).readU8()) + ' GameLogic ' + gl + ' warmup ' + w); });
dbgHook(0x6c7988, function () { send('REPORT: player ' + this.context.esi + ' validated ' + (this.context.eax.toUInt32() & 0xff)); });
dbgHook(0x6c7620, function () { send('REPORT: alternative report path 0x6c7620 taken'); });
dbgHook(0x80e354, function () { var m = this.context.esp.add(4).readPointer(); send('REPORT: GameReporter full report, entries ' + m.add(8).readU32()); });
dbgHook(0x80e42e, function () { var m = this.context.esp.add(4).readPointer(); send('REPORT: GameReporter war room report, entries ' + m.add(8).readU32()); });
dbgHook(0x80d640, function () { send('REPORT: submit (0x80d640) isMidGame ' + this.context.esp.add(12).readU8() + ' from ' + this.returnAddress.sub(delta)); });
dbgHook(0x80d691, function () { send('REPORT: GameReportingId ' + this.context.eax + ':' + this.context.esi + ' (hi:lo)'); });
dbgHook(0x80d740, function () { var j = 0; try { j = this.context.eax.readU32(); } catch (e) {} send('REPORT: submit returned job id ' + j); });
// BFH_END_ROUND_AT=N (testing): N s after the round goes live (setWarmup(0)), end it with GameLogic endGame(team 1, victory
// type 3, delay 0), the call the round update itself makes when the timer runs out (0x5317b9), from the same place:
// the round update's player loop (0x531573, game thread). GameLogic = [0x13439a8].
// End-of-round watchdog (when BFH_EOR_PATCH is not 1): the EndOfRoundEvents wait for every player's WarRoomStats
// download (see PATCHES). If they have not gone out 8 s after endGame (Blaze down, a player sharing the server's
// persona, ...), apply the two fallback patches then, so the War Room still shows instead of the 30 s timeout.
var EOR_WATCHDOG_S = 8, eorEndAt = 0, eorPatched = EOR_PATCH;
hookAt(0x52d35d, function () { eorEndAt = Date.now(); });
if (!EOR_PATCH) hookAt(0x52e3ce, function () {
  if (eorPatched || !eorEndAt || Date.now() - eorEndAt < EOR_WATCHDOG_S * 1000) return;
  var gl = this.context.ecx; try { if (gl.add(0x78c).readU8() !== 0) { eorEndAt = 0; return; } } catch (e) {}
  eorPatched = true;
  Memory.patchCode(ptr(0x52e42e).add(delta), 3, function (c) { c.writeByteArray([0x90, 0x90, 0x90]); });
  Memory.patchCode(ptr(0x52e463).add(delta), 1, function (c) { c.writeByteArray([0xeb]); });
  send('EOR: players\' end-of-round backend downloads not done ' + EOR_WATCHDOG_S + ' s after endGame: wait patched out from now on (as BFH_EOR_PATCH=1)'); });
var END_ROUND_AT = @@ENDROUNDAT@@, roundLiveAt = 0, roundEnded = false;
hookAt(0x52bb5e, function () { if (this.context.esp.add(4).readU8() === 0) { roundLiveAt = Date.now(); roundEnded = false; } });
if (END_ROUND_AT > 0) hookAt(0x531573, function () {
  if (!roundLiveAt || roundEnded || Date.now() - roundLiveAt < END_ROUND_AT * 1000) return;
  roundEnded = true;
  try { var gl = ptr(0x13439a8).add(delta).readPointer();
    new NativeFunction(ptr(0x52d35d).add(delta), 'void', ['pointer', 'int', 'int', 'float'], 'thiscall')(gl, 1, 3, 0); eorEndAt = Date.now();
    send('ENDROUND: ended the round after ' + END_ROUND_AT + ' s (endGame(1, 3, 0))'); } catch (e) { send('ENDROUND: failed ' + e); } });
// --- DEADCONN: drop a game connection that has gone silent (client killed or crashed). Plain UDP has no "gone" signal,
// and this server never timed such a connection out: the player stayed in the game and the server kept sending to it.
// BFH_DEAD_TIMEOUT=N (default 20 s, 0 = off): once a connection has a game-logic player (CREATEPLAYER linked it, so a
// client still loading the level is never counted) and nothing has been received from it for N s, queue the engine's own
// "connection lost" kick, as its NetServer event loop does (0x519ed9: KickRecord(conn, 0x1c, "") -> 0x519241). The
// GameServer then removes the game player, deletes the net player and closes the connection (0x518209).
// The receive time comes from the packet header decode in the receive thread (0x867aa5, al = decoded ok, conn id [ebp-0x2d]).
// UNKNOWN-HERO (default on; BFH_UNKNOWN_HERO=fallback turns it off): a connection whose ClientInfo names no hero in
// bfh_accounts.json (a client that never logged in to Blaze: no account and hero in its payload) used to be given a
// fallback hero (Example/CoolerExample) and played with that hero's level and look. Now it gets a blank hero and is
// kicked ~2 s after its player is created, with the engine's own kick (KickRecord 0x513620 -> queue 0x519241, as DEADCONN).
// A normal client's ClientInfo (with its hero) always arrives before its player is created (CLIENTINFO before HERO lines).
var UNKNOWN_HERO_KICK = @@UNKNOWNHERO@@, unknownPending = {};
function unknownKick(id, hid) { unknownPending[id] = Date.now() + 2000;
  send('UNKNOWN-HERO: conn ' + id + ' sent hero ' + hid + ', which no logged-in hero matches (no Blaze login?): kicking it in 2 s (BFH_UNKNOWN_HERO=fallback keeps the old fallback)'); }
if (UNKNOWN_HERO_KICK) {
  try {
    var uGetNetPlayer = new NativeFunction(ptr(0x514163).add(delta), 'pointer', ['pointer', 'int'], 'thiscall');
    var uStrCtor = new NativeFunction(ptr(0x149c780).add(delta).readPointer(), 'pointer', ['pointer', 'pointer'], 'thiscall');
    var uStrDtor = new NativeFunction(ptr(0x149c77c).add(delta).readPointer(), 'void', ['pointer'], 'thiscall');
    var uKickRec = new NativeFunction(ptr(0x513620).add(delta), 'pointer', ['pointer', 'int', 'int', 'pointer'], 'thiscall');
    var uQueueKick = new NativeFunction(ptr(0x519241).add(delta), 'void', ['pointer', 'int', 'pointer'], 'thiscall');
    var uMsg = Memory.allocUtf8String('Log in through Blaze to join this server'); KEEP.push(uMsg);
    hookAt(0x519f65, function () {
      if (gsThis === null) return;
      var now = Date.now();
      Object.keys(unknownPending).forEach(function (k) {
        if (now < unknownPending[k]) return;
        var id = +k; delete unknownPending[k];
        if (uGetNetPlayer(gsThis, id).isNull()) { send('UNKNOWN-HERO: conn ' + id + ' already gone'); return; }
        var tmp = Memory.alloc(0x40), rec = Memory.alloc(0x40);
        uStrCtor(tmp, uMsg); uKickRec(rec, id, 0x15, tmp); uQueueKick(gsThis, id, rec); uStrDtor(rec.add(8)); uStrDtor(tmp);
        send('UNKNOWN-HERO: kicked conn ' + id + ' (code 0x15, "Log in through Blaze to join this server")'); }); });
    send('UNKNOWN-HERO: a connection with no known hero is kicked (BFH_UNKNOWN_HERO=fallback: old fallback hero)');
  } catch (e) { send('UNKNOWN-HERO: setup failed ' + e); }
} else send('UNKNOWN-HERO: off (BFH_UNKNOWN_HERO=fallback): a connection with no known hero gets a fallback hero');
var DEAD_TIMEOUT = @@DEADTIMEOUT@@;
var deadLast = {}, deadGap = {}, deadKicked = {}, deadJoined = {};
if (DEAD_TIMEOUT > 0) {
  try {
    hookAt(0x867aa5, function () { if ((this.context.eax.toUInt32() & 0xff) === 0) return;
      var id = this.context.ebp.sub(0x2d).readU8(), now = Date.now();
      if (deadLast[id] !== undefined && now - deadLast[id] > (deadGap[id] || 0)) deadGap[id] = now - deadLast[id];
      deadLast[id] = now; });
    var dGetNetPlayer = new NativeFunction(ptr(0x514163).add(delta), 'pointer', ['pointer', 'int'], 'thiscall');
    var dStrCtor = new NativeFunction(ptr(0x149c780).add(delta).readPointer(), 'pointer', ['pointer', 'pointer'], 'thiscall');
    var dStrDtor = new NativeFunction(ptr(0x149c77c).add(delta).readPointer(), 'void', ['pointer'], 'thiscall');
    var dKickRec = new NativeFunction(ptr(0x513620).add(delta), 'pointer', ['pointer', 'int', 'int', 'pointer'], 'thiscall');
    var dQueueKick = new NativeFunction(ptr(0x519241).add(delta), 'void', ['pointer', 'int', 'pointer'], 'thiscall');
    var dEmpty = Memory.allocUtf8String(''); KEEP.push(dEmpty);
    var deadCheckAt = 0, deadReportAt = 0;
    hookAt(0x519f65, function () {
      var now = Date.now();
      if (gsThis === null || now - deadCheckAt < 1000) return;
      deadCheckAt = now;
      Object.keys(deadLast).forEach(function (k) {
        var id = +k, np = dGetNetPlayer(gsThis, id);
        if (np.isNull()) { delete deadLast[id]; delete deadKicked[id]; delete deadJoined[id]; return; }  // gone (left, or kicked)
        if (np.add(8).readPointer().isNull()) return;             // no game player yet: still loading
        if (!deadJoined[id]) { deadJoined[id] = true; deadGap[id] = 0; }   // count gaps from here on, not the level load
        var quiet = now - deadLast[id];
        if (quiet < DEAD_TIMEOUT * 1000 || deadKicked[id]) return;
        deadKicked[id] = now;
        var tmp = Memory.alloc(0x40), rec = Memory.alloc(0x40);
        dStrCtor(tmp, dEmpty);
        dKickRec(rec, id, 0x1c, tmp);
        dQueueKick(gsThis, id, rec);
        dStrDtor(rec.add(8)); dStrDtor(tmp);
        send('DEADCONN: connection ' + id + ' (net player ' + np + ', game player ' + np.add(8).readPointer() + ') sent nothing for '
          + (quiet / 1000).toFixed(1) + ' s (BFH_DEAD_TIMEOUT ' + DEAD_TIMEOUT + '): queued the engine\'s connection-lost kick (code 0x1c)');
        delete deadLast[id]; });
      if (now - deadReportAt > 60000) { deadReportAt = now;   // longest receive gap per live connection, to tune the timeout
        var g = Object.keys(deadLast).filter(function (k) { return deadJoined[k]; }).map(function (k) { return 'conn ' + k + ' ' + ((deadGap[k] || 0) / 1000).toFixed(1) + ' s'; });
        if (g.length) send('DEADCONN: longest gap between packets so far: ' + g.join(', ')); } });
    send('DEADCONN: silent connections are dropped after ' + DEAD_TIMEOUT + ' s (BFH_DEAD_TIMEOUT)');
  } catch (e) { send('DEADCONN: setup failed ' + e); }
}
// --- KICK: log why the server drops a player: kick records 0x513620(connId, code, std::string msg) and disconnect 0x518209
function msStdStr(p) { try { var n = p.add(0x14).readU32(), cap = p.add(0x18).readU32();
  var b = cap >= 16 ? p.add(4).readPointer() : p.add(4); return b.readUtf8String(Math.min(n, 200)); } catch (e) { return '?'; } }
try { Interceptor.attach(ptr(0x513620).add(delta), { onEnter: function (a) {
  send('KICK: kick record conn ' + a[0].toInt32() + ' code 0x' + (a[1].toUInt32()).toString(16) + ' msg "' + msStdStr(a[2]) + '"\nbacktrace ' + bt(this.context)); } }); } catch (e) { send('KICK hook failed ' + e); }
try { Interceptor.attach(ptr(0x518209).add(delta), { onEnter: function (a) {
  send('KICK: disconnect 0x518209 conn ' + a[0].toInt32() + ' code 0x' + (a[1].toUInt32()).toString(16) + ' arg3 ' + a[2] + '\nbacktrace ' + bt(this.context));
  // the leaving player's game player is destroyed next: forget its soldier, or the next late joiner's PICKUP replay
  // reads freed memory (soak 20261205_005422: "PICKUP: error for player ...: access violation")
  var cid = a[0].toInt32(); delete JOINED_AT[cid];
  try { gameXpDropConn(cid); } catch (e) { send('GAMEXP: drop on leave failed ' + e); }
  Object.keys(SOLDIER_OF).forEach(function (k) { try { var pl = SOLDIER_OF[k].player;
    if (new NativeFunction(pl.readPointer().add(0x60).readPointer(), 'int', ['pointer'], 'thiscall')(pl) === cid) { delete SOLDIER_OF[k]; send('KICK: forgot soldier of leaving player ' + k + ' (conn ' + cid + ')'); } } catch (x) { delete SOLDIER_OF[k]; } }); } }); } catch (e) { send('KICK hook2 failed ' + e); }
// --- ROUND: watch the round state. GameLogic is [0x13439a8]; vfn +0x1dc = state, vfn +0x360 = warmup flag (byte +0x4f8),
// float +0x504 = warmup/start countdown. 0x52bb5e(bool) switches warmup ("waiting for more players") on/off.
var glLast = '', glTick = 0;
hookAt(0x4f45c6, function () { var sp = this.context.esp;
  var em = ptr(0x1342708).add(delta).readPointer();
  send('ROUND: GameStatus event created state ' + sp.add(4).readS32() + ' (event manager [0x1342708] ' + em + ', GameServer ' + gsThis + ') from ' + this.returnAddress.sub(delta)); });
hookAt(0x52bb5e, function () { send('ROUND: setWarmup(' + (this.context.esp.add(4).readU32() & 0xff) + ') from ' + this.returnAddress.sub(delta)); });
dbgHook(0x519f65, function () {
  if (++glTick % 60 !== 0) return;
  try {
    var gl = ptr(0x13439a8).add(delta).readPointer(); if (gl.isNull()) return;
    var vt = gl.readPointer();
    var st = new NativeFunction(vt.add(0x1dc).readPointer(), 'int', ['pointer'], 'thiscall')(gl);
    var wu = new NativeFunction(vt.add(0x360).readPointer(), 'uint8', ['pointer'], 'thiscall')(gl);
    var line = 'state ' + st + ' warmup ' + wu + ' byte4f8 ' + gl.add(0x4f8).readU8() + ' byte4fa ' + gl.add(0x4fa).readU8();
    if (line !== glLast || glTick % 3000 === 0) send('ROUND: ' + line + ' timer504 ' + gl.add(0x504).readFloat().toFixed(2) + ' (gl ' + gl + ')');
    glLast = line;
  } catch (e) { send('ROUND: probe error ' + e); glTick = -1e9; }
});
var nRx = 0;
dbgHook(0x86797d, function () { nRx++; if (nRx <= 3 || nRx % 500 === 0) send('NetServer receive (0x86797d) call #' + nRx); });
var nUpd = 0, nSockRead = 0, nAddr = 0, nRecvRet = 0;
dbgHook(0x866474, function () { var sk = this.context.edi.add(0x45c).readPointer(); if (sk.isNull()) return; nUpd++;
  if (nUpd <= 5 || nUpd % 200 === 0)
    send('NetServer update #' + nUpd + ' with socket: [0x13bb6f4]=' + ptr(0x13bb6f4).add(delta).readU32() + ' socket ' + sk + ' socket reads so far ' + nSockRead +
         ' addr string(+0x544) ' + JSON.stringify(msStr(this.context.edi.add(0x544)))); });
dbgHook(0x8664a5, function () { if (nAddr++ < 5) send('NetServer update: address parse 0x870bbb returned ' + this.context.eax.toInt32() + ' (nonzero skips the socket read)'); });
dbgHook(0x8664ac, function () { nSockRead++; });
dbgHook(0x8664bf, function () { if (nRecvRet++ < 5) send('NetServer update: socket vfn 0x24 (recv) returned ' + (this.context.eax.toUInt32() & 0xff)); });
hookAt(0x41efd6, function () {
  send('startGame: server start returned ' + (this.context.eax.toUInt32() & 0xff));
  if (lastServer) openListenSocket(lastServer, lastPort);
});
// The retail client's io::NetServer never creates its socket: its listen method (vtable slot 4, 0x865fd4)
// is a stub that returns 9, and nothing ever writes NetServer+0x45c (the socket). Do it ourselves with the
// engine's own SocketManager::createListenSocket (vtable slot 5, 0x87404f: (const std::string& "ip:port",
// bool blocking) -> Socket*), then hand the socket to the NetServer.

// NetServer::listen (vtable slot 4) is a stub in this build. Do what its teardown (slot 5, 0x866ef4) undoes and
// what NetClient's init (0x86a192) does for the client side:
//   +0x454 recv buffer (0x5c1)   +0x468 send buffer (0x5c1)   +0x46c send BitStream   +0x470 recv BitStream
//   +0x460 Socket* the receive thread select()s on (same socket as +0x45c)   +0x56c 64-slot connection table
//   +0x474 = 1 "listening" (slot 11 / receive refuses otherwise), then start "NetServerThread" (0x8666f4).
var idHooked = false;
function finishListen(ns, sock) {
  var malloc = new NativeFunction(ptr(0x41b813).add(delta), 'pointer', ['uint'], 'mscdecl');
  var opNew = new NativeFunction(ptr(0x41b7fd).add(delta), 'pointer', ['uint'], 'mscdecl');
  var bsCtor = new NativeFunction(ptr(0x850865).add(delta), 'pointer', ['pointer', 'pointer', 'uint'], 'thiscall');
  function bitStream() { var o = opNew(0x68); bsCtor(o, ptr(0), 0); return o; }
  var rb = malloc(0x5c1), sb = malloc(0x5c1), sbs = bitStream(), rbs = bitStream();
  // +0x56c: pool of 64 idle connection objects (0x110 bytes, ctor 0x888fb0, like NetClient's +0xbc); 0x865fda takes one
  var connCtor = new NativeFunction(ptr(0x888fb0).add(delta), 'pointer', ['pointer'], 'thiscall');
  var tbl = opNew(0x100);
  for (var ci = 0; ci < 64; ci++) { var co = opNew(0x110); connCtor(co); tbl.add(ci * 4).writePointer(co); }
  // +0x18: free connection-id queue (std::deque, count at +0x34) that listen would have filled. Replace the
  // "take a free id" function (0x868aaf) with a simple counter 1..63.
  if (!idHooked) { idHooked = true;
    var nextId = 1;
    var cb = new NativeCallback(function (self) { if (nextId > 63) return -1; var id = nextId++; send('LISTEN: handing out connection id ' + id); return id; },
                                'int', ['pointer'], 'thiscall');
    KEEP.push(cb); Interceptor.replace(ptr(0x868aaf).add(delta), cb); }
  ns.add(0x454).writePointer(rb); ns.add(0x468).writePointer(sb);
  ns.add(0x46c).writePointer(sbs); ns.add(0x470).writePointer(rbs);
  ns.add(0x460).writePointer(sock); ns.add(0x56c).writePointer(tbl);
  ns.add(0x14).writePointer(ns.add(0xc).readPointer());  // connection-map poll iterator starts at the map head (was null -> crash in 0x866823)
  send('LISTEN: connection map head ' + ns.add(0xc).readPointer() + ', poll iterator set');
  ns.add(0x474).writeU8(1); ns.add(0x475).writeU8(0); ns.add(0x570).writeU8(0);
  send('LISTEN: buffers recv ' + rb + ' send ' + sb + ' bitstreams send ' + sbs + ' recv ' + rbs + ' conn table ' + tbl + '; listening flag set');
  var startThread = new NativeFunction(ptr(0x8666f4).add(delta), 'uint8', ['pointer'], 'thiscall');
  var ok = startThread(ns);
  send('LISTEN: NetServerThread start returned ' + ok + ', thread object ' + ns.add(0x530).readPointer());
}
function openListenSocket(gameServer, port) {
  try {
    var ns = gameServer.add(0x1c).readPointer();
    if (ns.isNull()) { send('LISTEN: GameServer has no NetServer'); return; }
    if (!ns.add(0x45c).readPointer().isNull()) { send('LISTEN: NetServer already has a socket'); return; }
    var sm = ptr(0x13b7914).add(delta).readPointer();
    var smVt = sm.readPointer();
    send('LISTEN: SocketManager ' + sm + ' vtable static ' + st(smVt));
    if (!smVt.equals(ptr(0xffc814).add(delta))) { send('LISTEN: not the plain SocketManager, stopping'); return; }
    var strCtor = new NativeFunction(ptr(0x149c780).add(delta).readPointer(), 'pointer', ['pointer', 'pointer'], 'thiscall');
    var addr = Memory.alloc(0x40); KEEP.push(addr);
    var text = Memory.allocUtf8String('0.0.0.0:' + port); KEEP.push(text);
    strCtor(addr, text);
    var create = new NativeFunction(smVt.add(0x14).readPointer(), 'pointer', ['pointer', 'pointer', 'int'], 'thiscall');
    var sock = create(sm, addr, 0);
    send('LISTEN: createListenSocket("0.0.0.0:' + port + '") -> ' + sock);
    if (sock.isNull()) return;
    ns.add(0x45c).writePointer(sock);
    send('LISTEN: socket stored in NetServer ' + ns + ' (+0x45c)');
    listenFd = sock.add(0x4c).readU32();
    send('LISTEN: socket fd ' + listenFd);
    finishListen(ns, sock);
  } catch (e) { send('LISTEN failed: ' + e + '\n' + e.stack); }
}
dbgHook(0x870ad9, function () { send('Socket::listen-bind 0x870ad9 called\nbacktrace ' + bt(this.context)); });
send('image base ' + mainMod.base + ' (' + mainMod.name + '), delta ' + delta);
function st(a) { try { return ptr(a).sub(delta).toString(); } catch (e) { return String(a); } }
// --- diagnostics: what sends the game into its crash reporter -------------------------------
function exeAt(va) { return ptr(va).add(delta); }
function tryExc(pp) {  // treat pp as EXCEPTION_POINTERS*
  try { var rec = pp.readPointer(); var ctx = pp.add(4).readPointer();
        var code = rec.readU32(), addr = rec.add(12).readPointer();
        var eip = ctx.add(0xb8).readPointer();
        return 'code=0x' + (code >>> 0).toString(16) + ' addr=' + addr + ' (static ' + st(addr) + ') ctx.eip=' + eip + ' (static ' + st(eip) + ')';
  } catch (e) { return 'n/a'; } }
if (false) Interceptor.attach(exeAt(0x42161e), { onEnter: function (a) {
  send('CRASH-REPORTER entered args ' + a[0] + ' ' + a[1] + ' ' + a[2] + ' | as EXCEPTION_POINTERS(arg0): ' + tryExc(a[0]) +
       ' | (arg1): ' + tryExc(a[1]) + '\nbacktrace ' + bt(this.context)); } });
var re = exp('kernelbase.dll', 'RaiseException') || exp('kernel32.dll', 'RaiseException');
if (re) Interceptor.attach(re, { onEnter: function (a) {
  var code = a[0].toUInt32();
  if (code === 0x406d1388) return;  // thread naming
  var extra = '';
  if (code === 0xe06d7363) {  // C++ throw: try to get the thrown type name
    try { var info = a[3].add(8).readPointer();             // ThrowInfo*
          var cta = info.add(12).readPointer();              // CatchableTypeArray*
          var ct = cta.add(4).readPointer();                 // CatchableType*
          var td = ct.add(4).readPointer();                  // TypeDescriptor*
          extra = ' type=' + td.add(8).readCString(); } catch (e) {}
  }
  send('RaiseException code=0x' + code.toString(16) + extra + ' from ' + bt(this.context)); } });
['abort', '_purecall', '_invalid_parameter_noinfo'].forEach(function (n) {
  var f = exp('msvcr90.dll', n);
  if (f) Interceptor.attach(f, { onEnter: function () { send('MSVCR90!' + n + ' from ' + bt(this.context)); } });
});
var ods = exp('kernelbase.dll', 'OutputDebugStringA') || exp('kernel32.dll', 'OutputDebugStringA');
if (ods) Interceptor.attach(ods, { onEnter: function (a) { try { send('ODS ' + a[0].readCString().trim()); } catch (e) {} } });
var mb = exp('user32.dll', 'MessageBoxA');
if (mb) Interceptor.attach(mb, { onEnter: function (a) { try { send('MessageBoxA: ' + a[2].readCString() + ' | ' + a[1].readCString()); } catch (e) {} } });

var b = exp('ws2_32.dll', 'bind');
if (b) Interceptor.attach(b, {
  onEnter: function (a) { var s = a[1];
    this.m = 'bind ' + [4,5,6,7].map(function(i){return s.add(i).readU8();}).join('.') + ':' +
             ((s.add(2).readU8() << 8) | s.add(3).readU8()) + ' from ' + bt(this.context); },
  onLeave: function (r) { send(this.m + ' -> ' + r.toInt32()); } });
// (bind lines with port 0 are client sockets; the one we want has a real port)
Process.setExceptionHandler(function (d) {
  var c = d.context, regs = {};
  ['eax','ebx','ecx','edx','esi','edi','ebp','esp','eip'].forEach(function (r) { regs[r] = c[r] ? c[r].toString() : '?'; });
  var stack = [];
  try { for (var i = 0; i < 24; i++) stack.push(c.esp.add(i*4).readPointer().toString()); } catch (e) {}
  var code = '';
  try { code = hexdump(c.eip.sub(16), { length: 48, header: false, ansi: false }); } catch (e) {}
  send('EXCEPTION ' + d.type + ' at ' + d.address + ' (static ' + st(d.address) + ')' + ' memory=' + JSON.stringify(d.memory || null) +
       '\nregs ' + JSON.stringify(regs) + '\nstack ' + stack.join(' ') + '\nbacktrace ' + bt(c) + '\ncode\n' + code);
  return false;
});
// BLAZELOSS-FIX: the same game bug as the client's hero switch (join_client.py HEROSWITCH-FIX). When the server's Blaze
// connection drops (Blaze restarted), UserManager vfn 0xa635b0 frees the server's LocalUser without taking it off the
// user-listener list (UserManager+0x174); the UserRemoved dispatch (0xa632a3 -> 0xa630d2) then calls the freed object and
// the server dies (illegal instruction in the heap, box 2026-12-10 00:44). Same hook, same pristine-bytes check.
(function () {
  try {
    var d = Process.enumerateModules()[0].base.sub(0x400000), at = ptr(0xa635da).add(d);
    var want = '8b34b885f6743a8b4e04518bcde844fcffff6a01e81d03f9ff', got = '';
    var b = new Uint8Array(at.readByteArray(want.length / 2));
    for (var i = 0; i < b.length; i++) got += ('0' + b[i].toString(16)).slice(-2);
    if (got !== want) { send('BLAZELOSS-FIX: exe differs at 0xa635da, not hooked'); return; }
    Interceptor.attach(ptr(0xa635ec).add(d), function () {
      var lu = this.context.esi, list = this.context.ebp.add(0x174), n = 0;
      [[4, 8], [0x40, 0x44]].forEach(function (r) {
        var p = list.add(r[0]).readPointer(), e = list.add(r[1]).readPointer();
        for (; !p.isNull() && p.compare(e) < 0; p = p.add(4)) if (p.readPointer().equals(lu)) { p.writePointer(NULL); n++; }
      });
      send('BLAZELOSS-FIX: took the logged-out LocalUser ' + lu + ' off the user-listener list (' + n + ' entr' + (n === 1 ? 'y' : 'ies') + ')');
    });
    send('BLAZELOSS-FIX: hooked');
  } catch (e) { send('BLAZELOSS-FIX: hook failed ' + e); }
})();
send('hooks installed');
"""
logp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "dedi_crash_log.txt")
log = open(logp, "a", encoding="utf-8")
def out(line):
    line = time.strftime("%H:%M:%S ") + line
    print(line); log.write(line + "\n"); log.flush()
def on_msg(m, data):
    out(m["payload"] if m.get("type") == "send" else str(m))
try:
    old = [pr for pr in frida.get_local_device().enumerate_processes() if pr.name.lower() in ("bfheroes.exe", "_bfheroes.exe")]
    if old:
        out("WARNING: BFHeroes.exe already running (pid %s). An old server still holding port 18568 can steal the client's packets; close it first." % ", ".join(str(pr.pid) for pr in old))
except Exception as e:
    out("process check failed: %s" % e)
out("HEROTABLE: " + HERO_TABLE_MSG)
import json as _json
JS = JS.replace('@@HEROTABLE@@', _json.dumps({str(k): v for k, v in HERO_TABLE.items()}))
# BFH_CTF_DROPFIX=0 turns off the dropped-flag pickup and 45 s return (CTFDROP in the script)
JS = JS.replace('@@CTFDROPFIX@@', 'false' if os.environ.get('BFH_CTF_DROPFIX') == '0' else 'true')
JS = JS.replace('@@CTFSTALEFIX@@', 'false' if os.environ.get('BFH_CTF_STALEMATE_FIX') == '0' else 'true')
JS = JS.replace('@@CTFASSIST@@', 'false' if os.environ.get('BFH_CTF_RETURN_ASSIST') == '0' else 'true').replace('@@CTFASSISTR@@', str(float(os.environ.get('BFH_CTF_ASSIST_RADIUS') or 5)))
# BFH_CTF_RETURNMSG=0 returns a timed-out dropped flag the old way (event 0x35, "Both flags returned")
JS = JS.replace('@@CTFRETURNMSG@@', 'false' if os.environ.get('BFH_CTF_RETURNMSG') == '0' else 'true')
# BFH_GEAR=1 turns on the Workshop upgrades / boosts fallback (GEAR in the script); off by default
JS = JS.replace('@@GEAR@@', 'true' if os.environ.get('BFH_GEAR') == '1' else 'false')
# BFH_TDM_TICKETS is for our gpm_tdm.py. The game's own Python has no os.environ, so it goes to bfh_tdm_settings.txt
# in the install folder (the game's working folder), which gpm_tdm.py reads at each round start.
# Written only when it is set; an old file is removed when it is not.
def write_tdm_settings():
    path = os.path.join(os.path.dirname(exe), "bfh_tdm_settings.txt")
    lines = ["%s=%s" % (k, os.environ[k].strip()) for k in ("BFH_TDM_TICKETS",) if os.environ.get(k, "").strip()]
    try:
        if lines:
            with open(path, "w") as f:
                f.write("\n".join(lines) + "\n")
            out("TDM: settings for gpm_tdm.py: " + ", ".join(lines))
        elif os.path.exists(path):
            os.remove(path)
            out("TDM: no TDM settings; removed the old bfh_tdm_settings.txt")
    except OSError as e:
        out("TDM: could not write bfh_tdm_settings.txt: %s" % e)
write_tdm_settings()
# BFH_RCON_PASSWORD (and BFH_RCON_PORT, BFH_RCON_BIND) are for our admin/default.py (remote admin console). The game's
# Python has no os.environ, so they go to bfh_rcon.cfg in the install folder, which the admin script reads at start-up.
# With no password the file is removed and rcon stays off. The password itself is never logged.
def write_rcon_settings():
    path = os.path.join(os.path.dirname(exe), "bfh_rcon.cfg")
    pw = os.environ.get("BFH_RCON_PASSWORD", "").strip()
    try:
        if pw:
            port = os.environ.get("BFH_RCON_PORT", "").strip() or "4711"
            bind = os.environ.get("BFH_RCON_BIND", "").strip() or "127.0.0.1"
            with open(path, "w") as f:
                f.write("password=%s\nport=%s\nbind=%s\n" % (pw, port, bind))
            out("RCON: admin console on %s:%s (password from BFH_RCON_PASSWORD)" % (bind, port))
        elif os.path.exists(path):
            os.remove(path)
            out("RCON: no BFH_RCON_PASSWORD; removed the old bfh_rcon.cfg (admin console off)")
    except OSError as e:
        out("RCON: could not write bfh_rcon.cfg: %s" % e)
write_rcon_settings()
def write_hero_accounts(table):
    """bfh_heroaccounts.txt next to the exe: hero id, account (user) id, name per line, tab separated. The admin
    script (admin/default.py, Python 2.3 with no json module) reads it to ban a hero's whole account."""
    if not table:
        return
    try:
        with open(os.path.join(os.path.dirname(exe), "bfh_heroaccounts.txt"), "w") as f:
            for hid, h in sorted(table.items()):
                f.write("%d\t%d\t%s\n" % (int(hid), int(h["persona"]), h["name"]))
    except (OSError, KeyError, ValueError) as e:
        out("RCON: could not write bfh_heroaccounts.txt: %s" % e)
write_hero_accounts(HERO_TABLE)
pid = frida.spawn([exe] + extra, cwd=os.path.dirname(exe))
session = frida.attach(pid)
session.on("detached", lambda reason, crash: out("detached: %s %s" % (reason, crash.report if crash else "")))
def ranked_setting():
    """1 or 0: the FIRST sv.ranked line of ServerSettings.con next to the exe (the only one the game applies live;
    see RANKED in the JS). 1 when the file has none or cannot be read (the game's own default)."""
    try:
        f = os.path.join(os.path.dirname(exe), 'mods', 'bfheroes', 'Settings', 'ServerSettings.con')
        for line in open(f, errors='replace'):
            w = line.split()
            if len(w) >= 2 and w[0].lower() == 'sv.ranked':
                return 0 if w[1].strip('"') == '0' else 1
    except Exception as e:
        out('ranked_setting: could not read ServerSettings.con: %s' % e)
    return 1
def players_needed():
    """sv.numPlayersNeededToStart for the dedi to apply (see ROUND in the JS): BFH_PLAYERS_NEEDED, else the
    ServerSettings.con value next to the exe, else 0 (leave the game's value)."""
    v = os.environ.get('BFH_PLAYERS_NEEDED')
    if v not in (None, ''):
        return max(0, int(v))
    try:
        f = os.path.join(os.path.dirname(exe), 'mods', 'bfheroes', 'Settings', 'ServerSettings.con')
        for line in open(f, errors='replace'):
            w = line.split()
            if len(w) >= 2 and w[0].lower() == 'sv.numplayersneededtostart':
                return max(0, int(w[1]))
    except Exception as e:
        out('players_needed: could not read ServerSettings.con: %s' % e)
    return 0
script = session.create_script(JS.replace('@@DEBUG@@', 'true' if os.environ.get('BFH_DEBUG') == '1' else 'false').replace('@@MINPLAYERS@@', str(int(os.environ.get('BFH_MINPLAYERS', '2')))).replace('@@RANKED@@', str(ranked_setting())).replace('@@PLAYERSNEEDED@@', str(players_needed())).replace('@@MINPERTEAM@@', str(int(os.environ.get('BFH_MIN_PER_TEAM') or -1) if os.environ.get('BFH_MIN_PER_TEAM', 'stock') != 'stock' else '-1')).replace('@@WARMUPEOR@@', str(float(os.environ.get('BFH_WARMUP_EOR_SECONDS', '3') or 0))).replace('@@GAMEXP@@', 'false' if os.environ.get('BFH_GAME_XP') == '0' else 'true').replace('@@EORPATCH@@', 'true' if os.environ.get('BFH_EOR_PATCH') == '1' else 'false').replace('@@REPORT@@', 'false' if os.environ.get('BFH_REPORT') == '0' else 'true').replace('@@DEADTIMEOUT@@', str(int(os.environ.get('BFH_DEAD_TIMEOUT', '20') or 0))).replace('@@UNKNOWNHERO@@', 'false' if os.environ.get('BFH_UNKNOWN_HERO', '').lower() == 'fallback' else 'true').replace('@@MISSIONSTATUS@@', 'false' if os.environ.get('BFH_MISSION_STATUS') == '0' else 'true').replace('@@TESTGIVEXP@@', str(int(os.environ.get('BFH_TEST_GIVEXP', '0') or 0))).replace('@@ENDROUNDAT@@', str(int(os.environ.get('BFH_END_ROUND_AT', '0') or 0))).replace('@@ROUNDSPERMAP@@', str(int(os.environ.get('BFH_ROUNDS_PER_MAP', '0') or 0))).replace('@@HERE@@', os.path.dirname(os.path.abspath(__file__)).replace('\\', '\\\\')))
script.on("message", on_msg)
script.load()
frida.resume(pid)
out("spawned pid %d: %s %s" % (pid, exe, " ".join(extra)))

# GEAR: Workshop upgrades and boosts for the script's GEAR table (see GEAR in the script). Only with BFH_GEAR=1.
# Every BFH_GEAR_POLL s (default 10) read each hero's entitlements from Magma (the server's own +magmaHost):
#   BFHPC_EquippedWeaponUpgrade entries with <weaponId> -> [weaponId, upgradeId]
#   boosts: ids in BFH_GEAR_BOOSTS (default 9040, Item_IncreaseHPLimit), ACTIVE and not past their terminationDate.
# Heroes: the ones in HERO_TABLE (bfh_accounts.json), plus BFH_GEAR_HEROES (comma list) when that's empty.
def gear_thread():
    import threading, urllib.request, xml.etree.ElementTree as ET, datetime
    def arg(name, default):
        return extra[extra.index(name) + 1] if name in extra and extra.index(name) + 1 < len(extra) else default
    base = os.environ.get("BFH_MAGMA_URL") or "%s://%s" % (arg("+magmaProtocol", "http"), arg("+magmaHost", "127.0.0.1"))
    boosts = {int(x) for x in os.environ.get("BFH_GEAR_BOOSTS", "9040").split(",") if x.strip().isdigit()}
    heroes = [int(k) for k in HERO_TABLE] or [int(x) for x in os.environ.get("BFH_GEAR_HEROES", "23,339,340").split(",") if x.strip().isdigit()]
    poll = max(2, int(os.environ.get("BFH_GEAR_POLL", "10") or 10))
    def fetch(hid):
        with urllib.request.urlopen("%s/nucleus/entitlements/%d" % (base.rstrip("/"), hid), timeout=5) as r:
            root = ET.fromstring(r.read())
        now = datetime.datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")
        up, bo = [], []
        for e in root.iter("entitlement"):
            tag = (e.findtext("entitlementTag") or "").split("-")[0]
            if not tag.isdigit() or (e.findtext("status") or "ACTIVE") != "ACTIVE":
                continue
            term = e.findtext("terminationDate") or ""
            if term and term < now:
                continue
            if e.findtext("groupName") == "BFHPC_EquippedWeaponUpgrade" and (e.findtext("weaponId") or "").isdigit():
                up.append([int(e.findtext("weaponId")), int(tag)])
            elif int(tag) in boosts and int(tag) not in bo:
                bo.append(int(tag))
        return {"up": sorted(up), "boost": sorted(bo)}
    def run():
        last, errs = None, {}
        while True:
            table = {}
            for hid in heroes:
                try:
                    table[str(hid)] = fetch(hid); errs.pop(hid, None)
                except Exception as e:
                    if errs.get(hid) != str(e): out("GEAR: Magma entitlements for hero %d failed: %s" % (hid, e))
                    errs[hid] = str(e)
                    if last and str(hid) in last: table[str(hid)] = last[str(hid)]
            if table != last:
                try:
                    script.post({"type": "gear", "table": table})
                    out("GEAR: table from %s: %s" % (base, _json.dumps(table)))
                    last = table
                except Exception as e:
                    out("GEAR: post failed: %s" % e)
            time.sleep(poll)
    threading.Thread(target=run, daemon=True).start()
def hero_table_thread():
    """HEROREFRESH: re-read bfh_accounts.json (via load_hero_table) every 5 s when its modification time changes and
    post the table to the script, so a hero's level at join follows Blaze's saved stats (a level-up in this server's
    session used to show the old level until the dedi restarted)."""
    import threading
    acc = os.environ.get("BFH_ACCOUNTS") or next((p for p in ([os.path.join(os.environ["BFH_BACKEND"], "blaze", "bfh_accounts.json")] if os.environ.get("BFH_BACKEND") else []) + [os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", d, "bfh_accounts.json")
                                                         for d in ("blaze", os.path.join("..", "Battlefield-Heroes-Blaze-and-Magma-Server", "blaze"), os.path.join("..", "Battlefield Heroes Blaze and Magma Server", "blaze"))] if os.path.exists(p)), None)
    if not acc:
        return
    def run():
        last = None
        try: last = os.path.getmtime(acc)
        except OSError: pass
        while True:
            time.sleep(5)
            try:
                m = os.path.getmtime(acc)
                if m == last: continue
                last = m
                time.sleep(0.5)  # let Blaze finish writing
                table, msg = load_hero_table()
                write_hero_accounts(table)
                if table:
                    script.post({"type": "herotable", "table": {str(k): v for k, v in table.items()}})
            except Exception as e:
                out("HEROTABLE: refresh failed: %s" % e)
    threading.Thread(target=run, daemon=True).start()
hero_table_thread()
if os.environ.get("BFH_GEAR") == "1":
    gear_thread()
else:
    out("GEAR: off (the server applies Magma upgrades/boosts itself; BFH_GEAR=1 turns the fallback on)")
try:
    while True: time.sleep(1)
except KeyboardInterrupt:
    pass
