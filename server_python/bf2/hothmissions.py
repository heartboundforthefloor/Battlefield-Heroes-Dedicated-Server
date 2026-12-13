# bf2/hothmissions.py: rocket captures in Hero of the Hill count for flag-capture missions.
#
# Written for this project; it contains no code from the original game. Mission "Capture Flag" goals (Conquest I-IV
# and others, any game mode) move only when a game-mode script calls bf2.Missions.onFlagCapture. The game's own
# Conquest and CDM scripts do; its Hero of the Hill script (game/gamemodes/gpm_hoth.py, the client install's copy:
# the original game server's files are not available) replaces Conquest's updatePlayerScore with one that only adds
# HotH score and rocketCaptures, so on this server a rocket capture never counts for a mission. Players remember
# those missions completing in HotH on the live servers.
#
# init() (called from our bf2/stats/rank.py at start-up) watches imports, like bf2/killargs.py. As soon as the game
# imports gpm_hoth, HothGameModeController.updatePlayerScore is wrapped: it runs as before, then for a capture tells
# the mission system once per scoring player (a capture, not an assist, as gpm_cq.py does). The game's file is not
# changed.
#
# Copy to <install>/python/bf2/hothmissions.py on the game server. Python 2.3 (the game's own interpreter).

import sys
import __builtin__

MODULES = ('game.gamemodes.gpm_hoth', 'gpm_hoth')

g_import = None


def log(text):
	try:
		f = open('hothmissions.log', 'a')
		f.write(text + '\n')
		f.close()
	except:
		pass


def wrap(original, captureType):
	def updatePlayerScore(self, scoringPlayers, takeoverType, cp):
		result = original(self, scoringPlayers, takeoverType, cp)
		if takeoverType == captureType:
			import bf2.Missions
			for player in scoringPlayers:
				try:
					bf2.Missions.onFlagCapture(player, False)
				except:
					log('hothmissions: onFlagCapture failed: %s' % (sys.exc_info()[1],))
		return result
	updatePlayerScore.hothmissionsOriginal = original
	return updatePlayerScore


def patchLoaded():
	for moduleName in MODULES:
		module = sys.modules.get(moduleName)
		if module is None:
			continue
		cls = getattr(module, 'HothGameModeController', None)
		captureType = getattr(module, 'TAKEOVERTYPE_CAPTURE', None)
		if cls is None or captureType is None:
			continue
		original = cls.__dict__.get('updatePlayerScore')
		if original is None or hasattr(original, 'hothmissionsOriginal'):
			continue
		cls.updatePlayerScore = wrap(original, captureType)
		log('hothmissions: %s rocket captures now count for flag-capture missions' % moduleName)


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
