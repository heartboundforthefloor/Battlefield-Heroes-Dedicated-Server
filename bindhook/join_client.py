"""Start a normal (non-dedicated) client under Frida with blazeSockets off, and log its game-server traffic.

Usage:
    python join_client.py [--client N] [--soldier NAME] [exe] [args...]
Defaults to client 1, the pristine exe and a login as Example. Output also goes to join_client_log.txt next to this
script (join_clientN_log.txt for client N > 1).
"""
import json, os, sys, time, frida

# options: --client N (default 1) picks the session id and log file; --soldier NAME (default Example) the soldier to log in as
args = sys.argv[1:]
client, soldier = 1, "Example"
while args and args[0].startswith("--"):
    opt = args.pop(0)
    if opt == "--client": client = int(args.pop(0))
    elif opt == "--soldier": soldier = args.pop(0)
    else: sys.exit("unknown option " + opt)
exe = args[0] if args else os.environ.get("BFH_EXE", r"C:\Games\Battlefield Heroes\BFHeroes.exe")
extra = args[1:] or ["+sessionId", "client%d" % client, "+magma", "1", "+magmaHost", "127.0.0.1", "+magmaProtocol", "http",
                     "+webBrowser", "0", "+soldierName", soldier,
                     "+multi", "1", "+joinServer", os.environ.get("BFH_JOIN_SERVER", "127.0.0.1:18568")]
def join_host():
    """Game server host for PLAY NOW: BFH_JOIN_HOST, else the +joinServer host, else the +magmaHost host."""
    if os.environ.get("BFH_JOIN_HOST"):
        return os.environ["BFH_JOIN_HOST"]
    for opt in ("+joinServer", "+magmaHost"):
        if opt in extra[:-1]:
            return extra[extra.index(opt) + 1].split(":")[0]
    return ""


JS = r"""
// DEBUG: diagnostic-only hooks and log lines from the bring-up work. Off for normal runs (set BFH_DEBUG=1 to turn on).
var DEBUG = @@DEBUG@@;
// XPPROBE (BFH_XP_PROBE=1): log the HUD XP ring's inputs when they change: local player stats (vfn 0x248) +0x8 = XP into
// the level (from the player ghost, flag 8), +0x58 = level, and the ring value XpBarValue (HUD +0x788 = xp / XP needed
// for the level, written by 0x8ee699).
var XPPROBE = @@XPPROBE@@, xpLast = '';
if (XPPROBE) try { Interceptor.attach(ptr(0x8ee722).add(Process.enumerateModules()[0].base.sub(0x400000)), { onEnter: function () {
  try { var o = this.context.edi, d = Process.enumerateModules()[0].base.sub(0x400000), pm = ptr(0x13d5d5c).add(d).readPointer();
    var me = new NativeFunction(pm.readPointer().add(0x30).readPointer(), 'pointer', ['pointer'], 'thiscall')(pm); if (me.isNull()) return;
    var stt = new NativeFunction(me.readPointer().add(0x248).readPointer(), 'pointer', ['pointer'], 'thiscall')(me);
    var l = 'xp ' + stt.add(0x8).readS32() + ' level ' + stt.add(0x58).readS32() + ' ring ' + o.add(0x788).readFloat().toFixed(4) +
      ' (needed ' + (o.add(0x788).readFloat() > 0 ? Math.round(stt.add(0x8).readS32() / o.add(0x788).readFloat()) : '?') + ')';
    if (l !== xpLast) send('XPPROBE: ' + l); xpLast = l; } catch (e) { send('XPPROBE: error ' + e); } } });
  send('XPPROBE: on'); } catch (e) { send('XPPROBE: hook failed ' + e); }
var WRCLICK = @@WRCLICK@@;  // BFH_WARROOM_CLICK=1: the HTTP hook below also runs, so Python sees the war stats page open
var CDM_SHOWALL = @@CDMSHOWALL@@;
var JOIN_HOST = @@JOINHOST@@;  // game server host for PLAY NOW (see the CONNECT hook)
function dbgHook(va, fn) { if (DEBUG) hookAt(va, fn); }
var mainMod = Process.enumerateModules()[0];
var delta = mainMod.base.sub(0x400000);
// MEMTHREAD-FIX: memory.dll saves the thread that runs its DllMain (+0x28c1 -> [+0xd278]) as the "main thread"; only
// that thread gets chunk-pool blocks, and a pool block freed by any other thread raises "thread N is deallocating main
// thread memory", then a deliberate crash (+0x28a2). frida.spawn runs process start-up (every static DllMain) on its
// own injected thread, which then exits, so memory.dll keeps a dead thread id. Once Windows hands that id to a game
// worker thread, its allocations become pool blocks and the game thread dies freeing one (~10 min after launch).
// Put the game's primary thread there at the exe entry point, as a normal launch has it. Bytes checked first.
(function () { try {
  var mm = Process.getModuleByName('MemoryDll.dll'), at = mm.base.add(0x28c1), b = new Uint8Array(at.readByteArray(7));
  if (b[0] !== 0xff || b[1] !== 0x15 || b[6] !== 0xa3) { send('MEMTHREAD-FIX: MemoryDll differs at +0x28c1, not applied'); return; }
  var slot = at.add(7).readPointer(), done = false;  // &mainThreadId (MemoryDll+0xd278, relocated)
  if (!slot.equals(mm.base.add(0xd278))) { send('MEMTHREAD-FIX: unexpected main-thread slot ' + slot + ', not applied'); return; }
  Interceptor.attach(ptr(0x9f0e5f).add(delta), function () {  // exe entry point: runs first, on the primary thread
    if (done) return; done = true; var old = slot.readU32(), tid = Process.getCurrentThreadId(); slot.writeU32(tid);
    send('MEMTHREAD-FIX: memory.dll main thread ' + old + ' -> ' + tid + ' (game primary thread)'); });
  send('MEMTHREAD-FIX: hooked exe entry point');
} catch (e) { send('MEMTHREAD-FIX: failed ' + e); } })();
function st(a) { return ptr(a).sub(delta).toString(); }
function exp(mod, name) { try { return Process.getModuleByName(mod).findExportByName(name); } catch (e) { return null; } }
function bt(ctx) { return Thread.backtrace(ctx, Backtracer.FUZZY).slice(0, 10).map(function (a) {
  var m = Process.findModuleByAddress(a);
  if (m && m.base.equals(mainMod.base)) return 'exe!' + a.sub(m.base).add(0x400000);
  return m ? (m.name + '+' + a.sub(m.base)) : a.toString(); }).join(' <- '); }
// blazeSockets default -> false, so the client uses the plain SocketManager like the patched server
var at = ptr(0x4c2ded).add(delta);
Memory.patchCode(at, 4, function (c) { c.writeByteArray([0xc6, 0x45, 0xf3, 0x00]); });
send('patched blazeSockets off at ' + at);
// single-instance check (0x4275bc): CreateMutexA then GetLastError()==ERROR_ALREADY_EXISTS -> "already running".
// Force the result to "first instance" so this client can run next to the dedicated server.
var mu = ptr(0x4275db).add(delta);
Memory.patchCode(mu, 3, function (c) { c.writeByteArray([0xb0, 0x01, 0x90]); });
send('patched single-instance check at ' + mu);
function sockAddr(p) { try { var port = (p.add(2).readU8() << 8) | p.add(3).readU8();
  return p.add(4).readU8() + '.' + p.add(5).readU8() + '.' + p.add(6).readU8() + '.' + p.add(7).readU8() + ':' + port; } catch (e) { return '?'; } }
function hex(p, n) { try { return Array.prototype.map.call(new Uint8Array(p.readByteArray(Math.min(n, 48))), function (b) { return ('0' + b.toString(16)).slice(-2); }).join(' '); } catch (e) { return '?'; } }
function interesting(a) { return a.indexOf(':1856') >= 0 || a.indexOf(':3658') >= 0 || a.indexOf(':10000') >= 0; }  // game ports 18560-18569
var nIn = 0, nOut = 0;
var b = exp('ws2_32.dll', 'bind');
if (DEBUG && b) Interceptor.attach(b, { onEnter: function (a) { send('bind ' + sockAddr(a[1]) + ' from ' + bt(this.context)); } });
var sf = exp('ws2_32.dll', 'sendto');
if (sf) Interceptor.attach(sf, { onEnter: function (a) { var to = sockAddr(a[4]);
  if (interesting(to)) { gameFd = a[0].toUInt32(); try { send({ pkt: 'out' }, a[1].readByteArray(a[2].toInt32())); } catch (e) { } }
  if (!DEBUG || !interesting(to) || nOut++ >= 60) return;
  send('GAME-OUT ' + a[2].toInt32() + 'B to ' + to + ': ' + hex(a[1], a[2].toInt32()) + (nOut === 1 ? '\nbacktrace ' + bt(this.context) : '')); } });
var rf = exp('ws2_32.dll', 'recvfrom');
if (DEBUG && rf) Interceptor.attach(rf, { onEnter: function (a) { this.buf = a[1]; this.from = a[4]; },
  onLeave: function (r) { var n = r.toInt32(); if (n <= 0 || this.from.isNull()) return; var f = sockAddr(this.from);
    if (!interesting(f) || nIn++ >= 60) return; send('GAME-IN  ' + n + 'B from ' + f + ': ' + hex(this.buf, n)); } });
// The game socket can also be read with recv() once connected: log those reads too (first 60)
var gameFd = -1, nRecv = 0;
['recv', 'WSARecvFrom', 'WSARecv'].forEach(function (nm) {
  var f = exp('ws2_32.dll', nm); if (!f) return;
  Interceptor.attach(f, { onEnter: function (a) { this.fd = a[0].toUInt32(); this.buf = a[1]; },
    onLeave: function (r) { if (this.fd !== gameFd || gameFd < 0) return; var n = r.toInt32();
      if (nm === 'recv' && n > 0) try { send({ pkt: 'in' }, this.buf.readByteArray(n)); } catch (e) { }
      if (!DEBUG || nRecv++ >= 60) return;
      send('GAME-IN(' + nm + ') returned ' + n + (nm === 'recv' && n > 0 ? ': ' + hex(this.buf, n) : '')); } });
});
// --- level load after the server's MapInfo datablock (handler 0x52578a -> client vfn 0x1c = loadLevel 0x523eb1) ---
dbgHook(0x52578a, function () { send('LOAD: MapInfo datablock received by client (0x52578a)'); });
if (DEBUG) try { Interceptor.attach(ptr(0x523eb1).add(delta), { onEnter: function () { send('LOAD: client loadLevel 0x523eb1 entered\nbacktrace ' + bt(this.context)); },
  onLeave: function (r) { send('LOAD: client loadLevel returned ' + (r.toUInt32() & 0xff)); } }); } catch (e) { send('hook 0x523eb1 failed ' + e); }
dbgHook(0x523eee, function () { send('LOAD: loadLevel passed the already-loaded check'); });
dbgHook(0x523fc8, function () { var c = this.context; var vt = c.ecx.readPointer();
  send('LOAD: calling game-logic loadLevel fn static ' + st(vt.add(0x14).readPointer()) + ' path "' + msStr(c.edx) + '"'); });
dbgHook(0x523fd0, function () { send('LOAD: game-logic loadLevel returned ' + (this.context.eax.toUInt32() & 0xff) + ' (0 -> load failed path)'); });
dbgHook(0x52586a, function () { send('LOAD: datablock handler sees loadLevel result ' + (this.context.eax.toUInt32() & 0xff)); });
// --- GameClient event handler 0x525d8e(category, id, ?, event): category 6 id 1 = datablock -> 0x52561d ---
var evSeen = {};
dbgHook(0x525d8e, function () { var sp = this.context.esp; var cat = sp.add(4).readU32(), id = sp.add(8).readU32(), k = cat + '/' + id;
  evSeen[k] = (evSeen[k] || 0) + 1; if (evSeen[k] <= 20 || evSeen[k] % 500 === 0) send('EVENT: GameClient handler got category ' + cat + ' id ' + id + ' (#' + evSeen[k] + ')'); });
dbgHook(0x52561d, function () { var ev = this.context.esp.add(4).readPointer(); var t = -1; try { t = ev.add(0x2c).readS32(); } catch (e) {}
  send('EVENT: datablock handler 0x52561d, datablock type ' + t + ' (2 = MapInfo)'); });
dbgHook(0x525657, function () { send('EVENT: datablock handler passed the level-already-running check'); });
// --- ROUND (client): GameStatus event 0x4f454d (vtable 0xedfa1c slot 8) sets GameLogic state from ev+0xc.
// GameLogic is [0x13439a8]; state at +0x204 (1 = waiting, 2 = countdown, 3 = playing), warmup byte +0x4f8.
dbgHook(0x4f454d, function () { var e = this.context.ecx;
  send('ROUND: client got GameStatus event state ' + e.add(0xc).readS32() + ' f10 ' + e.add(0x10).readS32() + ' f14 ' + e.add(0x14).readS32() + ' f18 ' + e.add(0x18).readS32()); });
// --- HERO (client): dump the local hero the backend gave this client, the same calls the listen-server path
// 0x516274.. makes: obj = [0x132bd10]->vfn48("Backend"); h = obj->vfn18 -> vfn18; fields vfn10/0c (64-bit),
// vfn10c, vfn108, vfn d0(i)/dc(i) for i<3. The dedicated server will need these to fill the player (vfn 0x5cc).
var heroDumped = false, heroRedone = false;
function heroDump() {
  if (heroDumped) return; heroDumped = true;
  try {
    function vf(o, off, ret, args) { return new NativeFunction(o.readPointer().add(off).readPointer(), ret, ['pointer'].concat(args || []), 'thiscall'); }
    var str = Memory.alloc(0x20); new NativeFunction(ptr(0x149c780).add(delta).readPointer(), 'pointer', ['pointer', 'pointer'], 'thiscall')(str, Memory.allocUtf8String('Backend'));
    var mgr = ptr(0x132bd10).add(delta).readPointer();
    var be = vf(mgr, 0x48, 'pointer', ['pointer'])(mgr, str);
    send('HERO: backend object ' + be); if (be.isNull()) return;
    var a = vf(be, 0x18, 'pointer')(be); send('HERO: backend->vfn18 ' + a); if (a.isNull()) return;
    var h = vf(a, 0x18, 'pointer')(a); send('HERO: hero object ' + h + ' vtable static ' + st(h.readPointer())); if (h.isNull()) return;
    var p10 = vf(h, 0x10, 'pointer')(h), p0c = vf(h, 0x0c, 'pointer')(h);
    var out = 'vfn10 ' + p10.readU32() + ':' + p10.add(4).readU32() + ' vfn0c ' + p0c.readU32() + ':' + p0c.add(4).readU32() +
      ' vfn10c ' + vf(h, 0x10c, 'int')(h) + ' vfn108 ' + vf(h, 0x108, 'int')(h);
    for (var i = 0; i < 6; i++) out += ' d0[' + i + '] ' + vf(h, 0xd0, 'int', ['int'])(h, i) + ' dc[' + i + '] ' + vf(h, 0xdc, 'int', ['int'])(h, i);
    send('HERO: ' + out);
    var lp = ptr(0x13d5d5c).add(delta).readPointer(); var me = vf(lp, 0x30, 'pointer')(lp);
    if (!me.isNull()) send('HERO: local player ' + me + ' vtable static ' + st(me.readPointer()) + ' +0x60 ' + me.add(0x60).readS32() +
      ' +0x610 ' + me.add(0x610).readU32() + ':' + me.add(0x614).readU32() + ' +0xa78 ' + me.add(0xa78).readU32() + ':' + me.add(0xa7c).readU32());
  } catch (e) { send('HERO: dump error ' + e); }
}
dbgHook(0x4f454d, function () { heroDump(); });
// ENTERFIX: every spawn arrives as EnterVehicleEvent(player, soldier id, flag 1) (server spawn code 0x530a73 passes 1;
// leaving a jeep passes 0). Remote soldiers stay invisible until their player gets in and out of a vehicle, so on
// this client turn the flag to 0 for other players' events and log what the handler (0x4ef3f8 -> vfn 0x34) is.
var ENTERFIX = false, nEnter = 0;  // off: with the flag forced to 0 the remote player has no soldier set (player vfn 0xcc null) and FireComp 0x794bcf crashes when it shoots
function localPlayerIdx() { try { var pm = ptr(0x13d5d5c).add(delta).readPointer();
  var lp = new NativeFunction(pm.readPointer().add(0x30).readPointer(), 'pointer', ['pointer'], 'thiscall')(pm);
  if (lp.isNull()) return -1; return new NativeFunction(lp.readPointer().add(0x60).readPointer(), 'int', ['pointer'], 'thiscall')(lp); } catch (e) { return -2; } }
dbgHook(0x4ef3c9, function () { var ev = this.context.ecx, pi = ev.add(0xc).readU8(), oid = ev.add(0xe).readU16(), fl = ev.add(0x10).readU8(), me = localPlayerIdx();
  var fix = ENTERFIX && fl === 1 && pi !== me && me >= 0;
  if (fix) ev.add(0x10).writeU8(0);
  if (nEnter++ < 40) send('ENTER: EnterVehicleEvent player ' + pi + ' object id ' + oid + ' flag ' + fl + ' (local player ' + me + ')' + (fix ? ' -> flag set to 0' : '')); });
// (0x4ef3f8 can't be hooked: Frida cannot relocate that call)
// MSGBOX: the 21:38 run froze client 2 on a memory.dll "thread N is deallocating main thread memory" box. Log which
// thread raised it (vs the game thread) and from where, so we can tell if one of our hooks or a game thread did it.
var MSGBOX_DONE = {};
function hookMsgBox() { ['MessageBoxA', 'MessageBoxW', 'MessageBoxExA', 'MessageBoxExW'].forEach(function (nm) {
  if (MSGBOX_DONE[nm]) return; var f = exp('user32.dll', nm); if (f === null) return; MSGBOX_DONE[nm] = true;
  Interceptor.attach(f, { onEnter: function (a) { var t = '';
    try { t = nm.slice(-1) === 'W' ? a[1].readUtf16String() : a[1].readCString(); } catch (e) {}
    send('MSGBOX: ' + nm + ' "' + t + '" thread ' + Process.getCurrentThreadId() + ' (game thread ' + mainTid + ')\nbacktrace ' +
      Thread.backtrace(this.context, Backtracer.FUZZY).slice(0, 16).map(function (x) { return wdName(x); }).join(' <- ')); } }); }); }
hookMsgBox(); setTimeout(hookMsgBox, 15000);  // user32 may load after the script
// PICKUPLOG: HandlePickupEvent process (0x4ef881) looks up kit (+0xe) and soldier (+0x10) by id, gets the player (+0xc),
// checks player vfn 0x54, then calls vfn 0x160(kit, player, soldier, 1). It returns false silently if any step fails,
// which would leave a remote soldier without its kit (invisible / T-posed). Log each step and the result.
var nPick = 0;
if (DEBUG) try { Interceptor.attach(ptr(0x4ef881).add(delta), { onEnter: function () {
  var ev = this.context.ecx; this.n = nPick++; if (this.n >= 60) return;
  try { var pi = ev.add(0xc).readU8(), kid = ev.add(0xe).readU16(), sid = ev.add(0x10).readU16();
    var om = ptr(0x13ba550).add(delta).readPointer(), look = new NativeFunction(ptr(0x851681).add(delta), 'pointer', ['pointer', 'uint'], 'thiscall');
    var kit = look(om, kid), sol = look(om, sid), pm = ptr(0x13d5d5c).add(delta).readPointer();
    var pl = new NativeFunction(pm.readPointer().add(0x20).readPointer(), 'pointer', ['pointer', 'uint'], 'thiscall')(pm, pi);
    var ok54 = pl.isNull() ? 'n/a' : new NativeFunction(pl.readPointer().add(0x54).readPointer(), 'int', ['pointer'], 'thiscall')(pl);
    this.msg = 'PICKUP: HandlePickupEvent player ' + pi + ' kit id ' + kid + ' -> ' + kit + ' soldier id ' + sid + ' -> ' + sol +
      ' player obj ' + pl + ' vfn54 ' + ok54 + ' (local player ' + localPlayerIdx() + ')';
  } catch (e) { this.msg = 'PICKUP: probe error ' + e; } },
  onLeave: function (r) { if (this.n < 60) send(this.msg + ' result ' + (r.toUInt32() & 0xff)); } }); }
catch (e) { send('PICKUP hook failed: ' + e); }
// WATCHDOG: the 17:32 run froze client 2 with no exception. Every 5 s log where the game thread is (eip + ebp chain),
// so a hang shows the loop it is stuck in.
function wdName(a) { var m = Process.findModuleByAddress(a); if (m === null) return String(a);
  return m.name === mainMod.name ? 'exe!' + st(a) : m.name + '+' + a.sub(m.base); }
// Only look at the game thread once it has stalled (network calls stopped for 4+ s): enumerateThreads suspends
// threads, and doing it every 5 s froze the client during load in the 17:53 run.
var wdLastTick = -1, wdQuiet = 0, wdDumps = 0;
setInterval(function () {
  if (!DEBUG || netTick === 0) return;
  if (netTick !== wdLastTick) { wdLastTick = netTick; wdQuiet = 0; return; }
  wdQuiet++; if (wdQuiet !== 2 || wdDumps >= 5 || !mainTid) return; wdDumps++;  // mainTid: game thread, set by the auto-join startup hook
  try { Process.enumerateThreads().forEach(function (t) { if (t.id !== mainTid) return;
    var c = t.context, chain = [], bp = c.ebp;
    for (var i = 0; i < 12 && !bp.isNull(); i++) { try { chain.push(wdName(bp.add(4).readPointer())); bp = bp.readPointer(); } catch (e) { break; } }
    send('WATCHDOG: game stalled, thread eip ' + wdName(c.pc) + ' esp ' + c.esp + ' | ' + chain.join(' <- ')); }); } catch (e) { send('WATCHDOG: error ' + e); } }, 2000);
// --- MODEL (client): why are other players' soldiers invisible? Record every soldier the client creates
// (soldier init 0x725572: ecx = soldier, arg2 = kit, kit stored at +0x264) and whether its kit got a default
// customization (0x75ae09: kit+0x1b0 = itemdb vfn24(team [+0x2c4], kit [+0x2c0]); fail path 0x75ae60 asserts
// "Failed to create default customization"). Every ~3 s compare the soldiers: dword offsets where one is 0 and another isn't.
var SOLDIERS = [], nCust = 0;
dbgHook(0x725572, function () { var sp = this.context.esp, k = sp.add(8).readPointer(), s = this.context.ecx;
  SOLDIERS.push(s); if (SOLDIERS.length > 8) SOLDIERS.shift();
  send('MODEL: soldier init ' + s + ' vt ' + st(s.readPointer()) + ' kit ' + k + (k.isNull() ? '' : ' kit vt ' + st(k.readPointer())) + '\nbacktrace ' + bt(this.context)); });
// soldier release 0x72743b: refcount (+0x1a0) hit 0 -> 0x72744a calls the deleting dtor; drop it from the list
dbgHook(0x72744a, function () { var s = this.context.ecx, i = -1;
  for (var j = 0; j < SOLDIERS.length; j++) if (SOLDIERS[j].equals(s)) i = j;
  if (i >= 0) { SOLDIERS.splice(i, 1); send('MODEL: soldier deleted ' + s); } });
dbgHook(0x75ae55, function () { var c = this.context; if (nCust++ < 40)
  send('MODEL: default customization ok kit ' + c.edi + ' team ' + c.esi.add(0x2c4).readS32() + ' kit ' + c.esi.add(0x2c0).readS32() + ' -> ' + c.ebx); });
dbgHook(0x75ae60, function () { var c = this.context;
  send('MODEL: default customization FAILED kit ' + c.edi + ' team ' + c.esi.add(0x2c4).readS32() + ' kit ' + c.esi.add(0x2c0).readS32()); });
var modelLast = '';
setInterval(function () { if (!DEBUG) return; try {
  var live = SOLDIERS.filter(function (s) { try { return st(s.readPointer()) === '0xf9549c' && s.add(0x1a0).readS32() > 0; } catch (e) { return false; } });
  if (live.length < 1) return;
  var l = 'soldiers ' + live.map(function (s) { var k = s.add(0x264).readPointer(), g = 'n/a';
    try { if (!k.isNull()) g = k.add(0x1b0).readPointer(); } catch (e) {}
    return s + ' [+2a0 ' + s.add(0x2a0).readPointer() + ' kit ' + k + ' kit+1b0 ' + g + ']'; }).join(' ');
  if (live.length >= 2) { var d = [];
    for (var o = 0; o < 0x900 && d.length < 120; o += 4) { var z = 0, v = [];
      live.forEach(function (s) { var x = s.add(o).readU32(); v.push(x.toString(16)); if (x === 0) z++; });
      if (z > 0 && z < live.length) d.push('+' + o.toString(16) + '=' + v.join('/')); }
    l += ' | zero-in-some: ' + d.join(' '); }
  if (l !== modelLast) send('MODEL: ' + l); modelLast = l;
} catch (e) { send('MODEL: probe error ' + e); } }, 3000);
// --- UI (client): every ~3 s on the game thread, log the local player and the HUD manager [0x13bd0c4] state
// (vfn 0x280 = HUD mode, checked against 1/0xc/0xd/0xe/0x12/0x13 by the "press to spawn"/"select spawn point" code 0x4b1ce7).
// HUD setMode 0x8988de(mode, keepPrev) (HUD vtable 0x10092ac slot 0x27c; mode stored at +0x458): log every change and who asked
var hudSets = 0;
dbgHook(0x8988de, function () { var sp = this.context.esp; if (hudSets++ > 200) return;
  send('UI: HUD setMode(' + sp.add(4).readS32() + ', ' + (sp.add(8).readU32() & 0xff) + ') this ' + this.context.ecx + ' from ' + st(this.returnAddress) + '\nbacktrace ' + bt(this.context)); });
var uiN = 0, uiLast = '';
dbgHook(0x525d8e, function () {
  if (++uiN % 500 !== 0) return;
  try {
    function vf(o, off, ret) { return new NativeFunction(o.readPointer().add(off).readPointer(), ret, ['pointer'], 'thiscall'); }
    var pm = ptr(0x13d5d5c).add(delta).readPointer();
    var me = vf(pm, 0x30, 'pointer')(pm);
    var l = 'local player ' + me;
    if (!me.isNull()) l += ' vt ' + st(me.readPointer()) + ' team(+0x60) ' + me.add(0x60).readS32() + ' hero ' + me.add(0x610).readU32() +
      ' persona ' + me.add(0xa78).readU32() + ' vfn220 ' + vf(me, 0x220, 'int')(me) + ' vfn70 ' + (vf(me, 0x70, 'uint8')(me)) + ' vfn168 ' + vf(me, 0x168, 'int')(me);
    var hud = ptr(0x13bd0c4).add(delta).readPointer();
    if (!hud.isNull()) l += ' | HUD ' + hud + ' vt ' + st(hud.readPointer()) + ' mode(vfn280) ' + vf(hud, 0x280, 'int')(hud) + ' vfn2fc ' + vf(hud, 0x2fc, 'pointer')(hud);
    if (!me.isNull()) l += ' +15c ' + me.add(0x15c).readU8() + ' +15d ' + me.add(0x15d).readU8() + ' +6f8 ' + me.add(0x6f8).readU8() + ' spawngroup(+17c) ' + me.add(0x17c).readS32();
    if (!hud.isNull()) { var sel = hud.add(0x100).readPointer(); l += ' hud+294 ' + hud.add(0x294).readU8() + ' +452 ' + hud.add(0x452).readU8() + ' +4a4 ' + hud.add(0x4a4).readFloat().toFixed(1);
      if (!sel.isNull()) { var ix = sel.add(8).readS32(); l += ' sel idx ' + ix + ' [c] ' + sel.add(0xc + ix * 4).readS32() + ' [18] ' + sel.add(0x18 + ix * 4).readS32(); } }
    try { var spm = ptr(0x1397ff8).add(delta).readPointer();
      if (!spm.isNull() && !me.isNull()) { var team = me.add(0x60).readS32();
        var lst = new NativeFunction(spm.readPointer().add(0x28).readPointer(), 'pointer', ['pointer', 'int'], 'thiscall')(spm, team);
        var head = lst.add(4).readPointer(), n = 0, ids = [];
        for (var nd = head.readPointer(); !nd.equals(head) && n < 64; nd = nd.readPointer()) { n++; ids.push(nd.add(8).readS32()); }
        l += ' | spawn groups for team ' + team + ': ' + n + ' [' + ids.join(',') + ']'; } } catch (e) { l += ' | spawn group count error ' + e; }
    if (!me.isNull() && !heroRedone) { heroRedone = true; heroDumped = false; send('HERO: re-dump after local player exists'); heroDump(); }
    if (l !== uiLast) send('UI: ' + l); uiLast = l;
  } catch (e) { send('UI: probe error ' + e); uiN = -1e9; }
});
// --- SPAWN (client): CreateSpawnGroupEvent process 0x4f9c89 (vt 0xedfaec slot 8) -> SpawnPointManager [0x1397ff8] vfn 0x44;
// GameLogic vfn 0x60 = 0x52a5cc(player, spawnGroup) = the spawn request the HUD makes once a second while dead
var nSg = 0, nReq = 0;
dbgHook(0x4f9c89, function () { var e = this.context.ecx; if (nSg++ < 40)
  send('SPAWN: client got CreateSpawnGroupEvent #' + nSg + ' +c ' + e.add(0xc).readU8() + ' +10 ' + e.add(0x10).readS32() + ' +14..18 ' +
    [0x14, 0x15, 0x16, 0x17, 0x18].map(function (o) { return e.add(o).readU8(); }).join(',') + ' +1a ' + e.add(0x1a).readU16()); });
dbgHook(0x52a5cc, function () { var sp = this.context.esp; if (nReq++ < 20 || nReq % 30 === 0)
  send('SPAWN: client spawn request #' + nReq + ' player ' + sp.add(4).readPointer() + ' group ' + sp.add(8).readS32() + ' from ' + st(this.returnAddress)); });
var cglLast = '';
setInterval(function () { if (!DEBUG) return; try {
  var gl = ptr(0x13439a8).add(delta).readPointer(); if (gl.isNull()) return;
  var l = 'state ' + gl.add(0x204).readS32() + ' warmup ' + gl.add(0x4f8).readU8();
  if (l !== cglLast) send('ROUND: client GameLogic ' + l); cglLast = l; } catch (e) {} }, 1000);
// --- what does the client do after Blaze hands it a game? ---
function hookAt(va, fn) { try { Interceptor.attach(ptr(va).add(delta), fn); } catch (e) { send('hook ' + ptr(va) + ' failed: ' + e); } }
// MISSIONPICK (diagnostic, read-only): where does a mission picked in the menu go? The missions tab stores picks in the
// local profile: LocalProfile vtable 0xeff3xx, setSelectedMission 0x4d64a8(slot, id) -> profile +0x24 -> +0xc8 + slot*4,
// getSelectedMission 0x4d6490(slot). Log every set, every caller of get (once per caller), and the first calls of each
// ClientMissionManager method (vtable 0xfe3090) with their caller, to see whether picks reach the server at join.
var MP_GET = {};
function mpCaller(ctx) { try { return ptr(ctx.esp.readPointer()).sub(delta); } catch (e) { return '?'; } }
hookAt(0x4d64a8, function () { var sp = this.context.esp;
  send('MISSIONPICK: setSelectedMission slot ' + sp.add(4).readS32() + ' id ' + sp.add(8).readS32() + ' from ' + mpCaller(this.context)); });
hookAt(0x4d6490, { onEnter: function () { this.slot = this.context.esp.add(4).readS32(); this.from = mpCaller(this.context).toString(); },
  onLeave: function (r) { var k = this.from + ':' + this.slot; if (MP_GET[k]) return; MP_GET[k] = 1;
    send('MISSIONPICK: getSelectedMission slot ' + this.slot + ' = ' + r.toInt32() + ' from ' + this.from); } });
(function () { var vt = ptr(0xfe3090).add(delta), seen = {};
  for (var i = 0; i < 16; i++) (function (i) { var fn = vt.add(i * 4).readPointer(); if (seen[fn]) return; seen[fn] = 1; var n = 0;
    try { Interceptor.attach(fn, function () { if (n++ >= 3) return; var sp = this.context.esp;
      send('MISSIONPICK: ClientMissionManager vfn +0x' + (i * 4).toString(16) + ' (' + fn.sub(delta) + ') call ' + n + ' args ' + sp.add(4).readS32() + ',' + sp.add(8).readS32() + ' from ' + mpCaller(this.context)); }); } catch (e) {}
  })(i); })();
// MISSIONPICK, sending: the client never tells the game server about a mission picked in the menu (no command for it;
// MissionEvent only goes server -> client). The pick lands in 0x7fb2e3(slot, id) (vtable entry 0xfdcd28), which calls
// ClientMissionManager setWished 0x81314f (slot +0xc = wishedMissionId_missionslot<slot>; -1 = slot emptied) and
// marks the profile dirty (+0x58 |= 0x20). Send each pick, with the persona id from the client's own
// /nucleus/wallets/<persona> request, to Python, which posts it to Magma (/bfh/missionpick). Blaze puts it in the
// persona's MissionStats when the game server next downloads them (at join).
var MP_PID = 0;
var mpOpen = exp('winhttp.dll', 'WinHttpOpenRequest');
if (mpOpen) Interceptor.attach(mpOpen, { onEnter: function (a) { try {
  var m = /\/nucleus\/wallets\/(\d+)$/.exec(a[2].isNull() ? '' : a[2].readUtf16String());
  if (m && +m[1] !== MP_PID) { MP_PID = +m[1]; send('MISSIONPICK: persona ' + MP_PID); } } catch (e) {} } });
hookAt(0x7fb2e3, function () { var sp = this.context.esp, slot = sp.add(4).readS32(), id = sp.add(8).readS32();
  send('MISSIONPICK: menu pick slot ' + slot + ' mission ' + id + ' (persona ' + MP_PID + ')');
  send({ mpick: [slot, id], pid: MP_PID }); });
// MPCLEAR: removing a mission from a slot in the menu does not go through 0x7fb2e3: the menu calls 0x7fb323(slot),
// which calls ClientMissionManager vfn +0x8 (0x8133a6: clear the slot, then setWished(slot, -1) directly). Send it
// as mission -1 (slot emptied), which Magma and Blaze already apply at the next join. Mission 0 from 0x7fb2e3 (the
// client clearing every slot's wish when it gets the server's missions at join) is still not a pick.
hookAt(0x7fb323, function () { var slot = this.context.esp.add(4).readS32();
  send('MISSIONPICK: menu removed the mission from slot ' + slot + ' (persona ' + MP_PID + ')');
  send({ mpick: [slot, -1], pid: MP_PID }); });
// NAMETAGS: GameLogic update 0x50955c: when playing and showAllNametagsAtSecondsLeft (+0x494) != -1, it compares the
// time left ([0x13499c4] vfn 0x24, u16) with it and fires HUD event 0x72 (1 = show every name tag, 0 = normal).
// cdm sets it to 60; log the inputs whenever the decision is made, to see why tags show through walls in cdm.
var ntLast = '', ntT = 0;
hookAt(0x50957c, function () { var c = this.context;
  var t = c.eax.toInt32() & 0xffff, at = c.esi.add(0x494).readS32(), on = c.esi.add(0x498).readU8();
  var key = at + '/' + on + '/' + (t < at ? 'below' : 'above'), now = Date.now();
  if (key !== ntLast || now - ntT > 30000) { ntLast = key; ntT = now; send('NAMETAGS: time left ' + t + ' showAllAt ' + at + ' showing ' + on); } });
hookAt(0x5095b4, function () { send('NAMETAGS: show-all-name-tags set to ' + this.context.ebp.add(0xb).readU8()); });
// BFH_CDM_SHOWALL=0: skip cdm's show-all-name-tags-in-the-last-minute check (0x509563 je -> jmp), for testing.
if (!CDM_SHOWALL) { Memory.patchCode(ptr(0x509563).add(delta), 1, function (c) { c.writeU8(0xeb); }); send('NAMETAGS: cdm last-minute show-all turned off (BFH_CDM_SHOWALL=0)'); }
// NAMETAGS2: RendDX9 NametagManager update 0x1018fd58: per tag, after the in-view test. Logs each tag's flag word and
// the force-show bytes the renderer checks before deciding to draw, whenever they change, so cdm can be compared with ctf.
(function () {
  var tagSeen = {}, tries = 0;
  var iv = setInterval(function () {
    var m = Process.findModuleByName('RendDX9.dll'); tries++;
    if (!m) { if (tries > 600) clearInterval(iv); return; }
    clearInterval(iv);
    var at = m.base.add(0x1018fd58 - 0x10000000);
    try {
      Interceptor.attach(at, function () {
        var it = this.context.esi;
        var type = it.add(0xc).readS32(); if (type !== 0) return;
        var f0 = it.add(0xf0).readU32();
        var b = [0x109, 0xfa, 0xfb, 0xfc, 0xfd, 0xf8, 0xf9, 0x10b].map(function (o) { return it.add(o).readU8(); });
        var key = f0.toString(16) + ' ' + b.join(',');
        if (tagSeen[it] !== key) { tagSeen[it] = key;
          send('NAMETAGS2: tag ' + it + ' flags 0x' + f0.toString(16) + ' inView/fa/fb/fc/fd/f8/f9/10b ' + b.join(',')); }
      });
      send('NAMETAGS2: hooked RendDX9 tag update at ' + at);
    } catch (e) { send('NAMETAGS2: hook failed ' + e); }
  }, 100);
})();
var nMsg = 0;
dbgHook(0x42631c, function () { if (nMsg++ < 200) send('engine message id ' + this.context.eax.toInt32()); });
dbgHook(0x41ec91, function () { send('startGame entered\nbacktrace ' + bt(this.context)); });
dbgHook(0x41ef24, function () { send('startGame: server-mode check = ' + (this.context.eax.toUInt32() & 0xff)); });
var netTick = 0;
function traceVtable(label, vtVa, n) {
  var vt = ptr(vtVa).add(delta), seen = {};
  for (var i = 0; i < n; i++) (function (i) {
    var fn = vt.add(i * 4).readPointer();
    if (seen[fn]) return; seen[fn] = 1;
    var cnt = 0;
    try { Interceptor.attach(fn, function () {
      cnt++; netTick++; if (cnt > 3 && cnt !== 100 && cnt !== 1000) return;
      send(label + ' slot ' + i + ' (static ' + st(fn) + ') call #' + cnt + (cnt === 1 ? '\nbacktrace ' + bt(this.context) : '')); }); }
    catch (e) { }
  })(i);
}
if (DEBUG) traceVtable('NetClient', 0xffa45c, 30);
// GHOSTRX: remote soldiers stay invisible on foot and T-pose after leaving a vehicle, as if their network state never
// arrives. Count calls into the two networkable classes a soldier uses (SoldierNetworkable, SimpleObjectNetworkable).
// (removed: hooking all 40 slots of these vtables included tiny shared stubs and coincided with client 2 dying during
// script load; the packet dumps answer the question instead)
if (DEBUG) traceVtable('SocketManager', 0xffc814, 11);
// HTTP requests (demangler, magma): log host and path
var wc = exp('winhttp.dll', 'WinHttpConnect');
if (DEBUG && wc) Interceptor.attach(wc, { onEnter: function (a) { send('WinHttpConnect ' + a[1].readUtf16String() + ':' + a[2].toInt32()); } });
var wo = exp('winhttp.dll', 'WinHttpOpenRequest');
if ((DEBUG || WRCLICK) && wo) Interceptor.attach(wo, { onEnter: function (a) { send('WinHttpOpenRequest ' + (a[1].isNull() ? 'GET' : a[1].readUtf16String()) + ' ' + (a[2].isNull() ? '' : a[2].readUtf16String())); } });
var gh = exp('ws2_32.dll', 'getaddrinfo');
if (DEBUG && gh) Interceptor.attach(gh, { onEnter: function (a) { try { send('getaddrinfo ' + a[0].readCString()); } catch (e) {} } });
var gb = exp('ws2_32.dll', 'gethostbyname');
if (DEBUG && gb) Interceptor.attach(gb, { onEnter: function (a) { try { send('gethostbyname ' + a[0].readCString()); } catch (e) {} } });
var cn = exp('ws2_32.dll', 'connect');
if (DEBUG && cn) Interceptor.attach(cn, { onEnter: function (a) { send('connect ' + sockAddr(a[1])); } });
// Engine asserts: don't int3 + crash on a breaking assert (same as the server's patch 4); log each one.
Memory.patchCode(ptr(0xb1f31b).add(delta), 1, function (c) { c.writeU8(0xeb); });
function msStr(p) { try { var size = p.add(0x14).readU32(), res = p.add(0x18).readU32();
  if (size > 4096) return '?len' + size;
  var b = res >= 16 ? p.add(4).readPointer() : p.add(4);
  return b.readCString(size); } catch (e) { return '?'; } }
var nAssert = 0;
hookAt(0xb1f30a, function () {
  if (nAssert++ > 300) return;
  var e = this.context.esi, brk = 0; try { brk = this.context.ebp.sub(0x4d).readU8(); } catch (x) {}
  send('ASSERT/LOG cat=' + e.readU32() + ' break=' + brk + ' ' + msStr(e.add(4)) + ':' + e.add(0x3c).readU32() + ' ' + JSON.stringify(msStr(e.add(0x20))) +
       (brk ? '\nbacktrace ' + bt(this.context) : ''));
});
// Startup auto-join (0x401fac) runs only once, at startup, before login (Backend state 0), so +joinServer never
// fires on its own. Save its objects, then once the Backend reports state 4 (logged in), call startGame
// (0x41ec91, thiscall on [this], args 0, 1) ourselves from the main thread, exactly as 0x4021a5 would.
var autoThis = null, backend = null, mainTid = 0, t0 = Date.now(), joined = false, lastState = -1;
hookAt(0x401fac, function () { autoThis = this.context.ecx; mainTid = Process.getCurrentThreadId(); send('auto-join: startup check, this=' + autoThis); });
hookAt(0x40217c, function () { backend = this.context.ebx; send('auto-join: Backend ' + backend + ' state ' + this.context.eax.toInt32()); });
var startGame = new NativeFunction(ptr(0x41ec91).add(delta), 'void', ['pointer', 'int', 'int'], { abi: 'thiscall', exceptions: 'propagate', traps: 'all' });
var pm = exp('user32.dll', 'PeekMessageA') || exp('user32.dll', 'PeekMessageW');
if (pm) Interceptor.attach(pm, { onEnter: function () {
  if (joined || !autoThis || !backend || Process.getCurrentThreadId() !== mainTid) return;
  var el = Date.now() - t0; if (el < 15000) return;
  var stv = -1;
  try { stv = new NativeFunction(backend.readPointer().add(0x2c).readPointer(), 'int', ['pointer'], 'thiscall')(backend); } catch (e) {}
  if (stv !== lastState) { send('auto-join: Backend state now ' + stv); lastState = stv; }
  if (stv !== 4 && el < 60000) return;
  joined = true;
  // Frida suppresses all other hooks while we are inside this callback, and it restores PeekMessage's own
  // return address after it, so we can't call startGame from here. Instead, patch the game's message loop:
  // 0x401354  lea eax,[ebp-0x38] / push eax / call edi (PeekMessageA)  ->  call stub / nop.
  // The stub calls startGame once from plain game code, then does the original three instructions.
  var flag = Memory.alloc(4); flag.writeU32(0); KEEP.push(flag);
  var stub = Memory.alloc(Process.pageSize); KEEP.push(stub);
  Memory.protect(stub, Process.pageSize, 'rwx');
  var sg = ptr(0x41ec91).add(delta), thisSlot = autoThis, site = ptr(0x401354).add(delta);
  Memory.patchCode(stub, 128, function (code) {
    var w = new X86Writer(code, { pc: stub });
    w.putPushfx(); w.putPushax();
    w.putMovRegAddress('eax', flag);
    w.putMovRegRegPtr('eax', 'eax'); w.putCmpRegI32('eax', 0);
    w.putJccNearLabel('jne', 'skip', 'no-hint');
    w.putMovRegAddress('eax', flag); w.putMovRegPtrU32('eax', 1);
    w.putMovRegAddress('ecx', thisSlot); w.putMovRegRegPtr('ecx', 'ecx');
    w.putPushU32(1); w.putPushU32(0);
    w.putCallAddress(sg);
    w.putLabel('skip');
    w.putPopax(); w.putPopfx();
    w.putAddRegImm('esp', 4);                  // drop our own return address (site+5)
    w.putLeaRegRegOffset('eax', 'ebp', -0x38);
    w.putPushReg('eax');
    w.putCallReg('edi');
    w.putJmpAddress(site.add(6));
    w.flush();
  });
  Memory.patchCode(site, 6, function (code) {
    var w = new X86Writer(code, { pc: site }); w.putCallAddress(stub); w.putNop(); w.flush(); });
  send('auto-join: patched message loop at static 0x401354 -> stub ' + stub + '; startGame runs on the next loop pass');
} });

// --- client connect inside startGame: client->vfn1c(joinAddress, port, password, timeout, punkbuster) at 0x41f2cc ---
dbgHook(0x41f0e2, function () { send('startGame: client path, arg1=' + this.context.ebp.add(8).readU8() + ' client obj ' + this.context.ebp.sub(0x7c).readPointer()); });
function anyStr(p) { try { var s = msStr(p); if (s !== '?' && s.indexOf('?len') !== 0) return JSON.stringify(s); } catch (e) {} 
  try { return JSON.stringify(p.readCString(64)); } catch (e) { return String(p); } }
var connTraced = false;
hookAt(0x41f2c9, function () {
  var c = this.context, ebp = c.ebp, obj = c.ecx, vt = obj.readPointer(), fn = vt.add(0x1c).readPointer();
  var addr = ebp.sub(0x38).readPointer(), port = ebp.sub(0x3c).readU32(), pw = ebp.sub(0x80).readPointer();
  // +joinServer puts "ip:port" in GSJoinAddress, but the connect code passes the whole string to gethostbyname
  // and takes the port from GSPort (18567). Split it: cut the string at ':' in place and pass the port separately.
  // PLAY NOW (matchmaking): with blazeSockets off the client has no address for the game (the stock client reaches it
  // over the Blaze tunnel), so it connects to "0.0.0.0" and fails with error 15. Use the game server's host instead:
  // BFH_JOIN_HOST, else the +joinServer host, else the +magmaHost host. The port (the game's "port" attribute) is right.
  try { var cur = msStr(addr);
    if ((cur === '0.0.0.0' || cur === '') && JOIN_HOST) {
      var cap0 = addr.add(0x18).readU32(), buf0 = cap0 >= 16 ? addr.add(4).readPointer() : addr.add(4);
      if (JOIN_HOST.length <= (cap0 >= 16 ? cap0 : 15)) {
        buf0.writeUtf8String(JOIN_HOST); addr.add(0x14).writeU32(JOIN_HOST.length);
        send('startGame: PLAY NOW join address ' + JSON.stringify(cur) + ' -> ' + JSON.stringify(JOIN_HOST) + ' port ' + port);
      } else send('startGame: PLAY NOW join host ' + JOIN_HOST + ' too long for the address string'); } }
  catch (e) { send('startGame: PLAY NOW address fix failed: ' + e); }
  try { var full = msStr(addr), ci = full.indexOf(':');
    if (ci > 0) { var newPort = parseInt(full.substring(ci + 1), 10);
      var cap = addr.add(0x18).readU32(), buf = cap >= 16 ? addr.add(4).readPointer() : addr.add(4);
      buf.add(ci).writeU8(0); addr.add(0x14).writeU32(ci);
      if (newPort > 0 && newPort < 65536) { ebp.sub(0x3c).writeU32(newPort); c.esp.writeU32(newPort); port = newPort; }  // port was already pushed at 0x41f2c6
      send('startGame: split GSJoinAddress ' + JSON.stringify(full) + ' -> address ' + JSON.stringify(msStr(addr)) + ' port ' + port); } }
  catch (e) { send('startGame: address split failed: ' + e); }
  send('startGame: CONNECT obj ' + obj + ' vtable static ' + st(vt) + ' fn static ' + st(fn) + ' addr ' + anyStr(addr) + ' port ' + port + ' password ' + anyStr(pw) + ' pb ' + (ebp.sub(0x34).readU8()));
  if (DEBUG && !connTraced) { connTraced = true;
    try { Interceptor.attach(fn, { onEnter: function (a) { send('connect fn entered a0=' + a[0] + ' a1=' + a[1]); },
                                   onLeave: function (r) { send('connect fn returned ' + r.toInt32()); } }); } catch (e) { send('hook connect fn failed: ' + e); } }
});
dbgHook(0x41f2cf, function () { send('startGame: CONNECT returned ' + this.context.eax.toInt32() + ' (1 = ok, other -> error dialog; 15 = unknown code)'); });

dbgHook(0x41f362, function () { send('startGame: leaving'); });
var KEEP = [];
var nBrk = 0;
Process.setExceptionHandler(function (d) {
  var inExe = false; try { inExe = d.address.compare(mainMod.base) >= 0 && d.address.compare(mainMod.base.add(mainMod.size)) < 0; } catch (e) {}
  if (d.type === 'breakpoint' && inExe && d.address.readU8() === 0xcc) {
    // a debug-break (int3) compiled into the game: log it with what precedes it, then step over it
    if (nBrk++ < 50) send('INT3 at static ' + st(d.address) + ' code ' + hexdump(d.address.sub(24), { length: 40, header: false, ansi: false }).replace(/\n/g, ' | ') +
                          '\nbacktrace ' + bt(d.context));
    var next = d.address.add(1);
    // DICE asserts follow the int3 with "mov dword [0], imm32" (c7 05 00 00 00 00 xx xx xx xx): skip that too
    if (next.readU8() === 0xc7 && next.add(1).readU8() === 0x05 && next.add(2).readU32() === 0) next = next.add(10);
    d.context.pc = next;
    return true;
  }
  send('EXCEPTION ' + d.type + ' at ' + d.address + ' (static ' + st(d.address) + ')\nbacktrace ' + bt(d.context)); return false; });
// HEROSWITCH-FIX: the game's own bug, seen with every Blaze server we tried. On "change hero" the client frees its LocalUser
// (UserManager vfn 0xa635b0, after logoutPersona) without taking it off the UserManager's user-listener list (UserManager+0x174),
// where the LocalUser constructor put it (0xa631a8). The next user event (the new hero's UserAdded) calls the freed object;
// once the hero preview reuses that heap block the game dies (access violation, static 0xa5d452 on Windows, 0x0 under wine).
// Here, just before the LocalUser is destroyed (0xa635ec: esi = LocalUser, ebp = UserManager), its entries in that list
// (and in the list's pending-add buffer) are set to null; the dispatcher already skips null entries. Checked against the
// pristine exe bytes first.
(function () {
  try {
    var d = Process.enumerateModules()[0].base.sub(0x400000), at = ptr(0xa635da).add(d);
    var want = '8b34b885f6743a8b4e04518bcde844fcffff6a01e81d03f9ff', got = '';
    var b = new Uint8Array(at.readByteArray(want.length / 2));
    for (var i = 0; i < b.length; i++) got += ('0' + b[i].toString(16)).slice(-2);
    if (got !== want) { send('HEROSWITCH-FIX: exe differs at 0xa635da, not hooked'); return; }
    Interceptor.attach(ptr(0xa635ec).add(d), function () {
      var lu = this.context.esi, list = this.context.ebp.add(0x174), n = 0;
      [[4, 8], [0x40, 0x44]].forEach(function (r) {
        var p = list.add(r[0]).readPointer(), e = list.add(r[1]).readPointer();
        for (; !p.isNull() && p.compare(e) < 0; p = p.add(4)) if (p.readPointer().equals(lu)) { p.writePointer(NULL); n++; }
      });
      send('HEROSWITCH-FIX: took the logged-out LocalUser ' + lu + ' off the user-listener list (' + n + ' entr' + (n === 1 ? 'y' : 'ies') + ')');
    });
    send('HEROSWITCH-FIX: hooked');
  } catch (e) { send('HEROSWITCH-FIX: hook failed ' + e); }
})();
send('hooks installed');
"""
logp = os.path.join(os.path.dirname(os.path.abspath(__file__)), "join_client_log.txt" if client == 1 else "join_client%d_log.txt" % client)
log = open(logp, "a", encoding="utf-8")
def out(line):
    line = time.strftime("%H:%M:%S ") + line
    print(line); log.write(line + "\n"); log.flush()
# PACKETS: every game packet, both directions, full bytes, for the capture decoder: "<unix ms> <in|out> <hex>"
pktp = logp.replace("_log.txt", "_packets.txt")
pkt = open(pktp, "a", encoding="ascii")

# BFH_WARROOM_CLICK=1 (unattended tests; run_test_box.sh turns it on): the end-of-round "war stats" page waits for a
# click on its play button, and a client left on it does not spawn in the next round. The client fetches
# /api/warRoom/getAllTerritories when it opens that page, so a few seconds later click the button (OS mouse input at
# window position BFH_WARROOM_CLICK_XY, default 414,615; nothing in the game is changed). Same code in plain_client.py.
WR_CLICK = os.environ.get("BFH_WARROOM_CLICK") == "1"
WR_GEN = [0]
def warroom_click(pid, who):
    import threading, ctypes, ctypes.wintypes as w
    WR_GEN[0] += 1; gen = WR_GEN[0]  # a newer page open replaces this click run
    def run():
        time.sleep(float(os.environ.get("BFH_WARROOM_CLICK_DELAY", "2")) + 3 * (who - 1))  # clients take turns
        u = ctypes.windll.user32
        u.SetWindowPos.argtypes = [w.HWND, w.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
        u.WindowFromPoint.argtypes = [w.POINT]; u.WindowFromPoint.restype = w.HWND
        TOPMOST, NOTOPMOST = w.HWND(-1), w.HWND(-2)  # flags 0x53: no size, no move, no activate, show
        found = []
        def cb(h, _):
            p = w.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(p))
            if p.value == pid and u.IsWindowVisible(h):
                r = w.RECT(); u.GetWindowRect(h, ctypes.byref(r)); found.append(((r.right - r.left) * (r.bottom - r.top), h, (r.left, r.top)))
            return True
        u.EnumWindows(ctypes.WINFUNCTYPE(ctypes.c_bool, w.HWND, w.LPARAM)(cb), 0)
        if not found: out("WARROOM CLICK: no game window"); return
        _, h, (left, top) = max(found)
        cx, cy = [int(v) for v in os.environ.get("BFH_WARROOM_CLICK_XY", "414,615").split(",")]
        # Every 4 s for about 30 s (BFH_WARROOM_CLICK_FOR): two clicks were not always enough (20261205_031226 soak: the
        # page came back after them and the client missed the round). Stops early when the page opens again.
        for n in range(1, 1 + max(1, int(float(os.environ.get("BFH_WARROOM_CLICK_FOR", "30")) // 4))):
            if WR_GEN[0] != gen: return
            # The box test clients' windows sit on the same spot, and SetForegroundWindow from this process does not
            # always raise the game window: in the 20261205_015628 soak one client's clicks went to the other's window
            # and that client missed the round. So make the window topmost for the click, and click only if the
            # window under the cursor belongs to this client.
            u.ShowWindow(h, 9); u.SetWindowPos(h, TOPMOST, 0, 0, 0, 0, 0x53); u.SetForegroundWindow(h); time.sleep(0.5)
            u.SetCursorPos(left + cx, top + cy); time.sleep(0.3)
            at = u.WindowFromPoint(w.POINT(left + cx, top + cy)); owner = w.DWORD()
            if at: u.GetWindowThreadProcessId(at, ctypes.byref(owner))
            if owner.value == pid:
                u.mouse_event(0x2, 0, 0, 0, 0); time.sleep(0.1); u.mouse_event(0x4, 0, 0, 0, 0)
                out("WARROOM CLICK %d: war stats page open, clicked its play button at screen %d,%d" % (n, left + cx, top + cy))
            else:
                out("WARROOM CLICK %d: not clicking, the window at screen %d,%d belongs to pid %d, not %d" % (n, left + cx, top + cy, owner.value, pid))
            u.SetWindowPos(h, NOTOPMOST, 0, 0, 0, 0, 0x53)
            time.sleep(4)
    threading.Thread(target=run, daemon=True).start()
# MISSIONPICK: a mission picked in the menu goes to Magma (POST http://<+magmaHost>/bfh/missionpick/<persona>/<slot>/<id>),
# since the client itself never sends it anywhere. BFH_MISSION_PICK=0: log the pick only.
def magma_base():
    host = extra[extra.index("+magmaHost") + 1] if "+magmaHost" in extra[:-1] else "127.0.0.1"
    return "http://" + host
def mission_pick(pl):
    slot, mid = pl["mpick"]
    who = pl.get("pid") or soldier  # persona id from the client's wallet request, else the +soldierName name
    if mid == 0:  # the client also clears each slot's wish (id 0) when it gets the server's missions at join: not a pick
        return
    if os.environ.get("BFH_MISSION_PICK") == "0":
        out("MISSIONPICK: BFH_MISSION_PICK=0, slot %d mission %d not sent" % (slot, mid)); return
    import threading, urllib.request, urllib.parse
    url = "%s/bfh/missionpick/%s/%d/%d" % (magma_base(), urllib.parse.quote(str(who)), slot, mid)
    def run():
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=b"", method="POST"), timeout=10) as r:
                out("MISSIONPICK: sent to Magma, %s -> %d %s" % (url, r.status, r.read(300).decode("utf-8", "replace")))
        except Exception as e:
            out("MISSIONPICK: could not send %s: %s" % (url, e))
    threading.Thread(target=run, daemon=True).start()
def on_msg(m, data):
    pl = m.get("payload") if m.get("type") == "send" else None
    if isinstance(pl, dict) and "pkt" in pl:
        pkt.write("%d %s %s\n" % (int(time.time() * 1000), pl["pkt"], (data or b"").hex())); pkt.flush(); return
    if isinstance(pl, dict) and "mpick" in pl:
        mission_pick(pl); return
    out(pl if pl is not None else str(m))
    if WR_CLICK and isinstance(pl, str) and "/api/warRoom/getAllTerritories" in pl: warroom_click(pid, client)
import traceback
try:
    pid = frida.spawn([exe] + extra, cwd=os.path.dirname(exe))
    session = frida.attach(pid)
    session.on("detached", lambda reason, crash: out("detached: %s %s" % (reason, crash.report if crash else "")))
    script = session.create_script(JS.replace('@@DEBUG@@', 'true' if os.environ.get('BFH_DEBUG') == '1' else 'false').replace('@@CDMSHOWALL@@', 'false' if os.environ.get('BFH_CDM_SHOWALL') == '0' else 'true').replace('@@WRCLICK@@', 'true' if WR_CLICK else 'false').replace('@@XPPROBE@@', 'true' if os.environ.get('BFH_XP_PROBE') == '1' else 'false').replace('@@JOINHOST@@', json.dumps(join_host())))
    script.on("message", on_msg)
    script.load()
    frida.resume(pid)
    out("spawned pid %d: %s %s" % (pid, exe, " ".join(extra)))
    try:
        while True: time.sleep(1)
    except KeyboardInterrupt:
        pass
except Exception:
    out("PYTHON ERROR:\n" + traceback.format_exc()); raise
