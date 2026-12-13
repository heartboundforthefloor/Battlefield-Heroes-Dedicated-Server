# bf2/stats/rank.py: in-round XP and level-ups on the game server.
#
# The game's bf2/__init__.py imports this module ("failed to load rank.py module" when it is missing) and the stock
# server shipped it, but the client install does not. Without it nothing handles the engine's 'PlayerXP' event, so:
#   - player.stats.roundXP stays 0, and the end-of-round personal stats page shows "XP earned 0";
#   - nobody levels up during the round: the HUD XP ring runs past the level's XP and no level-up message appears.
# This module puts that back. Blaze still does the saved level-up from the round report (same level table), so the
# saved level matches what players see in the round.
#
# Copy to <install>/python/bf2/stats/rank.py on the game server. Python 2.3 (the game's own interpreter).

import host
import bf2

g_log = None


def log(text):
	global g_log
	try:
		if g_log is None:
			g_log = open('rank_xp.log', 'a')
		g_log.write(text + '\n')
		g_log.flush()
	except:
		pass


def init():
	host.registerHandler('PlayerXP', onPlayerXP, 1)
	log('rank.py: PlayerXP handler registered')
	# Our bf2/killargs.py (loaded from here, since the game imports this module at start-up): lets the game's
	# CTF script handle the 6-value kill event.
	try:
		import bf2.killargs
		bf2.killargs.init()
	except Exception, e:
		log('killargs not set up: %s' % e)
	# Our bf2/hothmissions.py: Hero of the Hill rocket captures count for flag-capture missions.
	try:
		import bf2.hothmissions
		bf2.hothmissions.init()
	except Exception, e:
		log('hothmissions not set up: %s' % e)
	try:
		initMissionLog()
	except Exception, e:
		log('mission log not set up: %s' % e)


# ---- mission log (rank_xp.log): which missions a player has at join, completions and failures. The engine loads
# them from the player's Blaze MissionStats; bf2/stats/stats.py makes the script objects (player.missions).
g_timers = []


def missionText(player):
	parts = []
	for slot in range(3):
		try:
			active = player.isMissionActive(slot)
			mid = player.getMissionId(slot)
			crits = []
			for i in range(6):
				crits.append(str(player.getMissionCriteria(slot, i)))
			parts.append('slot %d active %s id %s crit %s' % (slot, active, mid, ','.join(crits)))
		except Exception, e:
			parts.append('slot %d ? (%s)' % (slot, e))
	try:
		script = []
		for k in player.missions.keys():
			m = player.missions[k]
			script.append('%s=%d %s' % (k, m.template.id, [c.progress for c in m.crits]))
		parts.append('script missions {%s}' % ', '.join(script))
	except Exception, e:
		parts.append('script missions ? (%s)' % e)
	return '; '.join(parts)


def onMissionPlayerConnect(player):
	# stats.onPlayerConnect loads the missions; log a moment later
	t = bf2.Timer(onMissionLogTimer, 3, 1, player)
	g_timers.append(t)


def onMissionLogTimer(player):
	try:
		log('missions at join: %s: %s' % (player.getName(), missionText(player)))
	except Exception, e:
		log('missions at join: failed %s' % e)


def initMissionLog():
	import bf2.Missions
	host.registerHandler('PlayerConnect', onMissionPlayerConnect, 1)
	M = bf2.Missions.Mission
	origReward = M.rewardAndNotify
	origFail = M.fail

	def rewardAndNotify(self, player):
		log('mission completed: %s mission %d (%s) slot %d: %d XP, %d VP, %d HP' % (player.getName(), self.template.id,
			self.template.name, self.slot, self.template.xp, self.template.valorPoints, self.template.heroPoints))
		return origReward(self, player)

	def fail(self, player, criteria=-1):
		log('mission failed: %s mission %d slot %d criteria %s' % (player.getName(), self.template.id, self.slot, criteria))
		return origFail(self, player, criteria)

	M.rewardAndNotify = rewardAndNotify
	M.fail = fail
	log('rank.py: mission log on')


def xpNeeded(level):
	# XP needed to go from this level to the next (the same table the HUD ring and Blaze use; 0 = unknown)
	try:
		return int(host.pers_getRankExperience(level))
	except:
		return 0


def maxLevel():
	try:
		return int(host.pers_getNumRanks())
	except:
		return 30


g_argsLogged = 0


def onPlayerXP(player, xp, bonus=0, *rest):
	# Fired by the engine's giveXP (0x6e4890) BEFORE it adds xp to the player's XP into the level
	# (player.score.experienceScore). xp includes the XP Booster part; bonus is that part.
	global g_argsLogged
	try:
		if g_argsLogged < 3:
			g_argsLogged += 1
			log('PlayerXP args: player %s xp %s bonus %s rest %s' % (player.getName(), xp, bonus, rest))
		xp = int(xp)
		bonus = int(bonus)
		if xp <= 0:
			return
		stats = player.stats
		stats.roundXP += xp
		stats.roundBonusXP += bonus
		# Not stats.xp / stats.rank: stats.onPushCriticalPersistentData puts stats.xp into the round report
		# ("+xp"/"@xp", report PRG1), and the dedi already reports the round's XP (PRG2); Blaze adds both, so
		# 1025 XP was saved as 2050 (box, 2026-12-07). Blaze does the saved level-up itself.

		level = int(player.score.rank)
		cur = int(player.score.experienceScore)
		total = cur + xp
		top = maxLevel()
		gained = 0
		hp = 0
		while level < top:
			need = xpNeeded(level)
			if need <= 0 or total < need:
				break
			total = total - need
			level = level + 1
			gained = gained + 1
			if level % 2 == 0:
				hp = hp + 1  # one Hero Point per even level (Blaze credits it with the saved level-up)
		if gained:
			# the engine adds xp after this handler returns: leave experienceScore at (total - xp)
			player.score.rank = level
			player.score.experienceScore = total - xp
			stats.roundHP += hp  # shown on the end-of-round page; the wallet credit is Blaze's (not stats.heroPoints)
			bf2.gameLogic.sendRankEvent(player, level, int(player.score.score), 0, hp)
			log('level up: %s level %d -> %d, XP into level %d, +%d Hero Point(s)' % (player.getName(), level - gained, level, total, hp))
	except Exception, e:
		log('PlayerXP failed: %s' % e)
