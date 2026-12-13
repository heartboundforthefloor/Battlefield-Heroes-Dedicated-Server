# gpm_tdm.py: Team Deathmatch for the game server.
#
# Written for this project from the game's behaviour; it contains no code from the original game server.
# The client install has no script for this mode, and without one the game runs TDM maps with gpm_cq.py
# (Conquest). This module reuses the game's own gpm_cq.py for everything that is the same (flags, capture
# scoring, time limit, end of round) and changes only how teams lose tickets:
#   - a kill by another player takes the killer's team's ticket multiplier (the engine's 'ticketMultiplyer',
#     from the flags that team holds) off the victim's team. The game keeps whole tickets only and drops the
#     fraction, so a multiplier up to 1 costs 1 ticket, above 1 (up to 2) costs 2, and 0 costs nothing;
#   - suicides and falls (no other player) cost nothing;
#   - holding flags never drains tickets over time (no Conquest bleed).
# These are the rules the original game server's TDM played by. (It also gave a ticket back on a revive;
# this game has no revive, so that is left out.)
#
# Optional setting, read at each round start from bfh_tdm_settings.txt in the install folder (a NAME=value line).
# bindhook/dedi_crash.py writes that file from this environment variable (the game's Python cannot read the
# environment itself); without dedi_crash.py, write the file by hand:
#   BFH_TDM_TICKETS=N      each team starts with N tickets instead of the map's number (ranked too).
#
# Copy to <install>/mods/bfheroes/python/game/gamemodes/gpm_tdm.py on the game server.
# Python 2.3 (the game's own interpreter).

import host
import bf2
import gpm_cq
from bf2 import g_debug
from bf2.stats.stats import getGameStats

TEAMS = (1, 2)




def _log(msg):
    if g_debug:
        print "gpm_tdm: " + msg


def _unregister(event, handler):
    try:
        host.unregisterHandler(event, handler)
    except Exception:
        pass


def _setTickets(team, value):
    # the game stores whole tickets; int() drops the fraction the same way it does
    bf2.gameLogic.setTickets(team, int(value))


SETTINGS_FILE = 'bfh_tdm_settings.txt'   # in the install folder, the game server's working folder


def _setting(name):
    # A whole number from bfh_tdm_settings.txt (NAME=value lines), or 0 when missing or not a number. The game's
    # Python has no os.environ, so the server starter (bindhook/dedi_crash.py) writes the environment values there.
    try:
        f = open(SETTINGS_FILE)
        try:
            for line in f.readlines():
                key, value = _split(line.strip())
                if key.strip() == name:
                    return max(0, int(value.strip() or '0'))
        finally:
            f.close()
    except Exception:
        pass
    return 0


def _split(text):
    # 'NAME=value' -> ('NAME', 'value'); str.partition is newer than the game's Python 2.3
    i = text.find('=')
    if i < 0:
        return text, ''
    return text[:i], text[i + 1:]


def _stopBleed():
    for team in TEAMS:
        bf2.gameLogic.setTicketChangePerSecond(team, 0.0)


def init():
    gpm_cq.setGameModeController(gpm_cq.GameModeController())
    host.registerGameStatusHandler(onStatus)
    host.sh_setEnableCommander(1)
    host.registerHandler('TimeLimitReached', gpm_cq.onTimeLimitReached, 1)
    _log("loaded")


def deinit():
    gpm_cq.shutdownControlPoints()
    host.unregisterGameStatusHandler(onStatus)
    _unregister('TimeLimitReached', gpm_cq.onTimeLimitReached)
    for event, handler in roundHandlers():
        _unregister(event, handler)
    _log("unloaded")


def roundHandlers():
    return [('ControlPointChangedOwner', onFlagOwner),
            ('TicketLimitReached', gpm_cq.onTicketLimitReached),
            ('PlayerKilled', onKilled),
            ('PlayerDeath', onDeath),
            ('PlayerSpawn', onSpawn)]


def onStatus(status):
    if status != bf2.GameStatus.Playing:
        gpm_cq.shutdownControlPoints()
        return

    gpm_cq.initControlPoints()
    # initControlPoints hooks Conquest's flag handler, which also starts the Conquest ticket drain; ours replaces it.
    _unregister('ControlPointChangedOwner', gpm_cq.onCPStatusChange)

    tickets = _setting('BFH_TDM_TICKETS')
    for team in TEAMS:
        if tickets:
            start = tickets
        else:
            start = gpm_cq.calcStartTickets(bf2.gameLogic.getDefaultTickets(team))
        bf2.gameLogic.setTickets(team, start)
        bf2.gameLogic.setTicketState(team, 0)
        # limit 1 ends the round at 0 tickets; 2-4 drive the "running low" warnings
        for limitId, value in ((1, 0), (2, 10), (3, int(start * 0.1)), (4, int(start * 0.2))):
            bf2.gameLogic.setTicketLimit(team, limitId, value)
    _stopBleed()

    for event, handler in roundHandlers():
        _unregister(event, handler)
        host.registerHandler(event, handler)
    _log("round started")


def onFlagOwner(cp, top):
    gpm_cq.onCPStatusChange(cp, top)
    _stopBleed()


def onKilled(victim, attacker, *rest):
    # This game sends PlayerKilled with 6 values (victim, attacker, attacker's active ability, weapon, assists,
    # object), like its stats.py; gpm_cq.py's own handler still takes the older 5 (no ability). Accept both.
    if len(rest) == 4:
        weapon, assists, obj = rest[1], rest[2], rest[3]
    else:
        weapon, assists, obj = (tuple(rest) + (None, None, None))[:3]
    if victim and attacker and attacker.index != victim.index:
        team = victim.getTeam()
        cost = bf2.gameLogic.getTicketMultiplyer(attacker.getTeam())
        _setTickets(team, bf2.gameLogic.getTickets(team) - cost)
        if attacker.getTeam() != team:
            getGameStats().onPlayerKilledByEnemy()
        _log("team %d lost a kill at multiplier %s" % (team, cost))
    gpm_cq.onPlayerKilledCQ(victim, attacker, weapon, assists, obj)


def onDeath(victim, vehicle):
    if victim:
        victim.setClosestCPSpawn()


def onSpawn(player, soldier):
    gpm_cq.onPlayerSpawn(player, soldier)
