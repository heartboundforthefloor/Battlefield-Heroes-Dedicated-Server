# bf2/killargs.py: lets the game's own CTF script handle kills again.
#
# Written for this project; it contains no code from the original game. This game sends the 'PlayerKilled' event
# with 6 values (victim, attacker, the attacker's active ability, weapon, assists, object); the game's own CTF
# script (game/gamemodes/gpm_ctf.py) still registers a handler that takes the older 5 (no ability). Every kill
# then stops in that handler with a TypeError, so CTF never runs the Conquest kill step it hands kills to: no
# flag-defend score or "defend" event for killing an enemy near your own flag, and no flag-defense mission progress.
#
# init() (called from our bf2/stats/rank.py at start-up) watches imports. As soon as the game imports gpm_ctf, its
# kill handler is swapped for one that takes either form and passes the 5 values on, before the game mode registers
# it. The game mode registers and unregisters it by name, so only the new one is ever registered, once.
# The game's file is not changed.
#
# Copy to <install>/python/bf2/killargs.py on the game server. Python 2.3 (the game's own interpreter).

import sys
import __builtin__

# module -> name of its 5-value kill handler: CTF and Hero of the Hill. gpm_cq.onPlayerKilledCQ has the same
# 5-value form and would take one line here (no installed map runs Conquest).
HANDLERS = {'game.gamemodes.gpm_ctf': 'onPlayerKilledCtf', 'gpm_ctf': 'onPlayerKilledCtf',
	'game.gamemodes.gpm_hoth': 'onPlayerKilledHOTH', 'gpm_hoth': 'onPlayerKilledHOTH'}

g_import = None


def log(text):
	try:
		f = open('killargs.log', 'a')
		f.write(text + '\n')
		f.close()
	except:
		pass


def adapt(handler):
	def onPlayerKilled(victim, attacker, *rest):
		# 6 values: (ability, weapon, assists, object); drop the ability. 5 values pass through as they are.
		if len(rest) == 4:
			rest = rest[1:]
		return handler(victim, attacker, *rest)
	onPlayerKilled.killargsOriginal = handler
	return onPlayerKilled


def patchLoaded():
	for moduleName, handlerName in HANDLERS.items():
		module = sys.modules.get(moduleName)
		if module is None:
			continue
		handler = getattr(module, handlerName, None)
		if handler is None or hasattr(handler, 'killargsOriginal'):
			continue
		setattr(module, handlerName, adapt(handler))
		log('killargs: %s.%s now takes the 6-value kill event' % (moduleName, handlerName))


def importAndPatch(*args):
	module = g_import(*args)
	patchLoaded()
	return module


def init():
	global g_import
	if g_import is None:
		g_import = __builtin__.__import__
		__builtin__.__import__ = importAndPatch
	patchLoaded()
