# admin/default.py: remote admin console (rcon) for the Battlefield Heroes game server.
#
# Written for this project; it contains no code from the original game. The engine loads it because
# ServerSettings.con has sv.adminScript "default": it imports admin/default.py from the game folder and calls
# init() once, update() every frame and shutdown() at exit. Python 2.3 (the game's own interpreter).
#
# Settings (the first file found wins; NAME=value lines, '#' starts a comment):
#   bfh_rcon.cfg in the game folder (written by bindhook/dedi_crash.py from BFH_RCON_PASSWORD / BFH_RCON_PORT /
#   BFH_RCON_BIND), else admin/default.cfg in the game folder.
#     password=...      required. With no password (or the old sample's "default") rcon stays off.
#     port=4711         TCP port.
#     bind=127.0.0.1    address to listen on; 0.0.0.0 = every interface. Only open it to admins.
#     max_failed=5      failed logins from one address (or one in-game player) before a lockout
#     lockout=600       lockout length in seconds
#
# TCP protocol (the same as the old Battlefield 2/2142/Heroes admin tools): on connect the server sends
#   ### Battlefield Heroes RCON/admin ready.
#   ### Digest seed: <16 letters>
#   <empty line>
# and the client logs in with  login <md5 hex of seed + password>. Then one command per line. A line that starts
# with \x02 is from a tool: its reply ends with \x04. In the game console an admin types  rcon login <password>
# and then  rcon <command>.
#
# Commands: help, players, kick <id|name> [reason], ban <id|name> [reason], unban <key|account id>, banlist,
# say <text>, map <map> <gamemode>, nextmap, restart, exec <console command>, users, logout.
# Every admin command and every login (good or bad) is written to rcon.log in the game folder.

import host
import bf2
import socket
import errno
import md5
import random
import string
import time

CONFIG_FILES = ('bfh_rcon.cfg', 'admin/default.cfg')
LOG_FILE = 'rcon.log'
BANS_FILE = 'bfh_herobans.txt'
HERO_ACCOUNTS_FILE = 'bfh_heroaccounts.txt'
ACCOUNT_BANS_FILE = 'bfh_accountbans.txt'
WELCOME = '### Battlefield Heroes RCON/admin ready.\n'

g_server = None
g_bans = None


def log(text):
	line = '%s %s' % (time.strftime('%Y-%m-%d %H:%M:%S'), text)
	try:
		f = open(LOG_FILE, 'a')
		f.write(line + '\n')
		f.close()
	except:
		pass
	try:
		host.log('rcon: %s\n' % text)
	except:
		pass


def readConfig():
	options = {'password': '', 'port': '4711', 'bind': '127.0.0.1', 'max_failed': '5', 'lockout': '600'}
	for name in CONFIG_FILES:
		try:
			f = open(name, 'r')
		except IOError:
			continue
		for line in f.readlines():
			line = line.strip()
			if not line or line[0] == '#' or line.find('=') < 0:
				continue
			pos = line.find('=')
			options[line[:pos].strip().lower()] = line[pos + 1:].strip()
		f.close()
		options['file'] = name
		return options
	options['file'] = None
	return options


def makeSeed():
	letters = string.ascii_letters
	return ''.join([letters[random.randint(0, len(letters) - 1)] for i in range(16)])


def digest(seed, password):
	m = md5.new()
	m.update(seed)
	m.update(password)
	return m.hexdigest()


def toInt(text, default):
	try:
		return int(text)
	except:
		return default


class HeroBans:
	"""Bans, checked when a player joins (a banned player is kicked 2 s later), whether rcon is on or not. The same
	check refuses a second copy of a hero that is already playing (the same hero started twice): it is kicked with
	"<name> is already playing on this server" and the first one stays.
	  account bans (ban): the player's real user account id, looked up from its hero id in bfh_heroaccounts.txt
	    (written by dedi_crash.py from bfh_accounts.json), kept in bfh_accountbans.txt (account id, hero names,
	    reason, time; tab separated). Every hero of the account is banned, as in the original game. The game's own
	    ban commands are not used: admin.banplayer bans the player's account id slot, which holds the hero id here,
	    while a client connects with its user account id, so it let the player back in (box test 2026-12-09:
	    refused once, then joined twice); admin.addaccountidtobanlist added nothing (same day), and the Forced form
	    is refused over rcon. Accounts on the game's own list are still honoured.
	  hero bans (banhero): one hero only, kept in bfh_herobans.txt (hero id, name, reason, time; tab separated)."""

	def __init__(self):
		self.bans = {}        # hero id (string) -> [name, reason, time]
		self.accountBans = {} # account id (string) -> [hero names, reason, time]
		self.pending = {}     # player index -> time to check it (bans, second copy of a hero)
		self.joinedAt = {}    # player index -> join time
		self.load()
		host.registerHandler('PlayerConnect', self.onPlayerConnect, 1)

	def readTable(self, path):
		table = {}
		try:
			f = open(path, 'r')
		except IOError:
			return table
		for line in f.readlines():
			parts = line.rstrip('\r\n').split('\t')
			if len(parts) >= 2 and parts[0].strip().isdigit():
				table[parts[0].strip()] = (parts[1:] + ['', ''])[:3]
		f.close()
		return table

	def writeTable(self, path, table):
		try:
			f = open(path, 'w')
			for k in table.keys():
				f.write('\t'.join([k] + table[k]) + '\n')
			f.close()
		except:
			log('could not write %s' % path)

	def load(self):
		self.bans = self.readTable(BANS_FILE)
		self.accountBans = self.readTable(ACCOUNT_BANS_FILE)

	def save(self):
		self.writeTable(BANS_FILE, self.bans)
		self.writeTable(ACCOUNT_BANS_FILE, self.accountBans)

	def addAccount(self, account, reason):
		self.accountBans[account] = [self.accountNames(account), reason.replace('\t', ' '),
			time.strftime('%Y-%m-%d %H:%M:%S')]
		self.save()

	def removeAccount(self, account):
		"""Removes an account ban (ours, and the game's own list if it has it); True if there was one."""
		found = self.accountBans.has_key(account)
		if found:
			del self.accountBans[account]
			self.save()
		if account in self.engineBannedAccounts():
			host.rcon_invoke('admin.removeaccountidfrombanlist %s' % account)
			found = 1
		return found

	def accountListing(self):
		lines = []
		for a in self.bannedAccounts():
			entry = self.accountBans.get(a) or [self.accountNames(a), '(game ban list)', '']
			lines.append('%s\t%s\t%s\t%s' % tuple([a] + entry))
		if not lines:
			return 'none'
		return '\n'.join(lines)

	def heroId(self, player):
		try:
			return str(int(player.getProfileId()))
		except:
			return ''

	def heroAccounts(self):
		"""hero id -> [account id, hero name], from bfh_heroaccounts.txt (read fresh: Blaze may add players)."""
		result = {}
		try:
			f = open(HERO_ACCOUNTS_FILE, 'r')
		except IOError:
			return result
		for line in f.readlines():
			parts = line.rstrip('\r\n').split('\t')
			if len(parts) >= 3 and parts[0].isdigit() and parts[1].isdigit():
				result[parts[0]] = [parts[1], parts[2]]
		f.close()
		return result

	def accountOf(self, player):
		"""The player's user account id (string), or '' when its hero is not in bfh_heroaccounts.txt."""
		entry = self.heroAccounts().get(self.heroId(player))
		if entry:
			return entry[0]
		return ''

	def bannedAccounts(self):
		"""Banned account ids: ours and any on the game's own account ban list."""
		result = self.accountBans.keys()
		for a in self.engineBannedAccounts():
			if a not in result:
				result.append(a)
		return result

	def engineBannedAccounts(self):
		"""Account ids on the game's own account ban list."""
		result = []
		try:
			text = host.rcon_invoke('admin.listbannedaccountids') or ''
		except:
			return result
		for line in text.split('\n'):
			pos = line.find('AccountId:')
			if pos >= 0:
				words = line[pos + len('AccountId:'):].split()
				if words and words[0].isdigit():
					result.append(words[0])
		return result

	def accountNames(self, account):
		"""The hero names of an account, for the ban list."""
		accounts = self.heroAccounts()
		names = [accounts[k][1] for k in accounts.keys() if accounts[k][0] == account]
		names.sort()
		return ', '.join(names)

	def banned(self, player):
		"""Why a player is banned ('hero 339' or 'account 22'), or None."""
		k = self.find(player)
		if k is not None:
			return 'hero %s' % k
		account = self.accountOf(player)
		if account and account in self.bannedAccounts():
			return 'account %s' % account
		return None

	def find(self, player):
		"""The hero ban entry for a player: by hero id, else by hero name."""
		hid = self.heroId(player)
		if self.bans.has_key(hid):
			return hid
		try:
			name = player.getName().lower()
		except:
			return None
		for k in self.bans.keys():
			if self.bans[k][0].lower() == name:
				return k
		return None

	def add(self, player, reason):
		hid = self.heroId(player)
		if not hid or hid == '0':
			return None
		self.bans[hid] = [player.getName(), reason.replace('\t', ' '), time.strftime('%Y-%m-%d %H:%M:%S')]
		self.save()
		return hid

	def remove(self, text):
		"""Removes a ban by hero id or (case-insensitive) hero name; returns the hero id, or None."""
		text = text.strip()
		for k in self.bans.keys():
			if k == text or self.bans[k][0].lower() == text.lower():
				del self.bans[k]
				self.save()
				return k
		return None

	def listing(self):
		if not self.bans:
			return 'none'
		return '\n'.join(['%s\t%s\t%s\t%s' % tuple([k] + self.bans[k]) for k in self.bans.keys()])

	def onPlayerConnect(self, player):
		# checked a moment later, not inside the connect event (the hero id is set as the player is created)
		try:
			self.joinedAt[player.index] = time.time()
			self.pending[player.index] = time.time() + 2
		except:
			pass

	def duplicate(self, player):
		"""The player already playing as this player's hero (joined earlier, still connected), or None. A second copy
		of a hero (the same hero started twice) is refused; the first stays."""
		hid = self.heroId(player)
		if not hid or hid == '0':
			return None
		mine = self.joinedAt.get(player.index, 0)
		for q in bf2.playerManager.getPlayers():
			try:
				if q.index != player.index and self.heroId(q) == hid and self.joinedAt.get(q.index, 0) <= mine:
					return q
			except:
				pass
		return None

	def update(self):
		if not self.pending:
			return
		now = time.time()
		for index in self.pending.keys():
			if now < self.pending[index]:
				continue
			del self.pending[index]
			try:
				p = bf2.playerManager.getPlayerByIndex(index)
				name = p.getName().replace('"', "'")
				why = self.banned(p)
				if why is not None:
					host.rcon_invoke('game.sayall "%s is banned from this server"' % name)
					host.rcon_invoke('admin.kickplayer %d' % index)
					log('kicked banned player %s (%s, player %d)' % (p.getName(), why, index))
					continue
				other = self.duplicate(p)
				if other is not None:
					host.rcon_invoke('game.sayall "%s is already playing on this server"' % other.getName().replace('"', "'"))
					host.rcon_invoke('admin.kickplayer %d' % index)
					log('kicked second copy %s of hero %s (player %d; player %d %s plays on)' % (p.getName(),
						self.heroId(p), index, other.index, other.getName()))
			except:
				pass


class Connection:
	"""One TCP admin connection."""

	def __init__(self, sock, addr):
		self.sock = sock
		self.addr = addr
		self.sock.setblocking(0)
		self.inbuf = ''
		self.outbuf = ''
		self.seed = makeSeed()
		self.authed = 0
		self.closing = 0
		self.send(WELCOME + '### Digest seed: %s\n\n' % self.seed)

	def name(self):
		return '%s:%d' % self.addr

	def send(self, text):
		self.outbuf = self.outbuf + text

	def update(self, server):
		"""Reads and runs complete lines, sends what is queued. Returns 0 once the connection is gone."""
		try:
			while 1:
				data = self.sock.recv(1024)
				if not data:
					return 0
				self.inbuf = self.inbuf + data
				if len(self.inbuf) > 4096:
					log('%s: closed (line too long)' % self.name())
					return 0
		except socket.error, e:
			if e[0] not in (errno.EWOULDBLOCK, errno.EAGAIN, 10035):
				return 0
		while not self.closing:
			pos = self.inbuf.find('\n')
			if pos < 0:
				break
			line = self.inbuf[:pos]
			self.inbuf = self.inbuf[pos + 1:]
			server.onTcpLine(self, line.rstrip('\r'))
		while self.outbuf:
			try:
				n = self.sock.send(self.outbuf)
			except socket.error, e:
				if e[0] in (errno.EWOULDBLOCK, errno.EAGAIN, 10035):
					break
				return 0
			self.outbuf = self.outbuf[n:]
		if self.closing and not self.outbuf:
			return 0
		return 1

	def close(self):
		try:
			self.sock.close()
		except:
			pass


class AdminServer:

	def __init__(self, options):
		self.password = options['password']
		self.port = toInt(options['port'], 4711)
		self.bind = options['bind'] or '127.0.0.1'
		self.maxFailed = max(1, toInt(options['max_failed'], 5))
		self.lockout = max(1, toInt(options['lockout'], 600))
		self.sock = None
		self.conns = []
		self.failed = {}        # address or ('player', index) -> [count, locked until]
		self.authedPlayers = {} # in-game player index -> name
		self.commands = {
			'help': self.cmdHelp, 'players': self.cmdPlayers, 'kick': self.cmdKick, 'ban': self.cmdBan, 'banhero': self.cmdBanhero,
			'unban': self.cmdUnban, 'banlist': self.cmdBanlist, 'say': self.cmdSay, 'map': self.cmdMap,
			'nextmap': self.cmdNextmap, 'restart': self.cmdRestart, 'exec': self.cmdExec, 'users': self.cmdUsers,
		}
		try:
			s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
			s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
			s.bind((self.bind, self.port))
			s.listen(4)
			s.setblocking(0)
			self.sock = s
			log('listening on %s:%d (settings from %s)' % (self.bind, self.port, options['file']))
		except socket.error, e:
			log('could not listen on %s:%d: %s; only in-game rcon works' % (self.bind, self.port, e))
		host.registerHandler('RemoteCommand', self.onRemoteCommand, 1)
		host.registerHandler('PlayerDisconnect', self.onPlayerDisconnect, 1)

	# ---- logins and lockouts
	def lockedOut(self, key):
		entry = self.failed.get(key)
		return entry is not None and entry[1] > time.time()

	def loginFailed(self, key, who):
		entry = self.failed.get(key, [0, 0])
		if entry[1] and entry[1] <= time.time():
			entry = [0, 0]
		entry[0] = entry[0] + 1
		if entry[0] >= self.maxFailed:
			entry[1] = time.time() + self.lockout
			log('%s: %d failed logins, locked out for %d s' % (who, entry[0], self.lockout))
		self.failed[key] = entry

	# ---- TCP
	def onTcpLine(self, conn, line):
		tool = 0
		if line[:1] == '\x02':
			line = line[1:]
			tool = 1
		line = line.strip()
		if not line:
			return
		cmd, arg = (line.split(None, 1) + [''])[:2]
		cmd = cmd.lower()
		addr = conn.addr[0]
		if cmd == 'login':
			if self.lockedOut(addr):
				log('%s: login refused (locked out)' % conn.name())
				reply = 'Authentication failed: too many failed logins, try later.\n'
				conn.closing = 1
			elif arg.strip() == digest(conn.seed, self.password):
				conn.authed = 1
				if self.failed.has_key(addr):
					del self.failed[addr]
				log('%s: logged in' % conn.name())
				reply = 'Authentication successful, rcon ready.\n'
			else:
				conn.authed = 0
				log('%s: login FAILED' % conn.name())
				self.loginFailed(addr, conn.name())
				reply = 'Authentication failed.\n'
				if self.lockedOut(addr):
					conn.closing = 1
		elif not conn.authed:
			reply = "error: not authenticated: you can only invoke 'login'\n"
		elif cmd == 'logout':
			conn.authed = 0
			log('%s: logged out' % conn.name())
			reply = 'Logged out.\n'
		else:
			reply = self.run(conn.name(), cmd, arg)
		conn.send(reply + (tool and '\x04' or ''))

	# ---- in-game ("rcon <command>" in the game console)
	def onRemoteCommand(self, playerId, line):
		if type(playerId) != type(0):
			return
		who = 'player %d %s' % (playerId, self.playerName(playerId))
		line = line.strip()
		if line[:1] == '\x02':
			line = line[1:]
		cmd, arg = (line.split(None, 1) + [''])[:2]
		cmd = cmd.lower()
		key = ('player', playerId)
		if cmd == 'login':
			if self.lockedOut(key):
				log('%s: in-game login refused (locked out)' % who)
				reply = 'Authentication failed: too many failed logins, try later.\n'
			elif arg.strip() == self.password:
				self.authedPlayers[playerId] = self.playerName(playerId)
				if self.failed.has_key(key):
					del self.failed[key]
				log('%s: logged in (in game)' % who)
				reply = 'Authentication successful, rcon ready.\n'
			else:
				if self.authedPlayers.has_key(playerId):
					del self.authedPlayers[playerId]
				log('%s: in-game login FAILED' % who)
				self.loginFailed(key, who)
				reply = 'Authentication failed.\n'
		elif not self.authedPlayers.has_key(playerId):
			reply = "error: not authenticated: you can only invoke 'login'\n"
		elif cmd == 'logout':
			del self.authedPlayers[playerId]
			log('%s: logged out' % who)
			reply = 'Logged out.\n'
		else:
			reply = self.run(who, cmd, arg)
		try:
			host.rcon_feedback(playerId, reply)
		except:
			pass

	def onPlayerDisconnect(self, player):
		try:
			index = player.index
		except:
			return
		if self.authedPlayers.has_key(index):
			del self.authedPlayers[index]

	# ---- commands
	def run(self, who, cmd, arg):
		fn = self.commands.get(cmd)
		if fn is None:
			return "unknown command: '%s' (try help)\n" % cmd
		log('%s: %s %s' % (who, cmd, arg))
		try:
			reply = fn(arg.strip())
		except Exception, e:
			reply = 'error: %s\n' % e
		if reply and reply[-1:] != '\n':
			reply = reply + '\n'
		if cmd not in ('help', 'players', 'banlist', 'users'):
			log('%s: -> %s' % (who, reply.strip().replace('\n', ' | ')[:300]))
		return reply

	def invoke(self, command):
		return host.rcon_invoke(command) or ''

	def players(self):
		result = []
		try:
			for p in bf2.playerManager.getPlayers():
				result.append(p)
		except:
			pass
		return result

	def playerName(self, index):
		try:
			return bf2.playerManager.getPlayerByIndex(index).getName()
		except:
			return '?'

	def findPlayer(self, text):
		"""Player index from an index or a (unique, case-insensitive) name or name start."""
		text = text.strip()
		ps = self.players()
		if text.isdigit():
			for p in ps:
				if p.index == int(text):
					return p.index, None
			return None, 'no player with id %s' % text
		exact = [p for p in ps if p.getName().lower() == text.lower()]
		if len(exact) == 1:
			return exact[0].index, None
		starts = [p for p in ps if p.getName().lower().startswith(text.lower())]
		if len(starts) == 1:
			return starts[0].index, None
		if not starts:
			return None, 'no player named %s' % text
		return None, '%s matches %d players: %s' % (text, len(starts), ', '.join([p.getName() for p in starts]))

	def cmdHelp(self, arg):
		return ('players                     id, name, team, ping, address of every player\n'
			'kick <id|name> [reason]     kick a player\n'
			'ban <id|name> [reason]      ban the player account (all its heroes) and kick them\n'
			'banhero <id|name> [reason]  ban only that hero and kick it\n'
			'unban <hero|account>        remove a ban: hero id or name, or account id (see banlist)\n'
			'banlist                     list the account and hero bans\n'
			'say <text>                  message to everyone\n'
			'map <map> <gamemode>        switch to a map now, e.g. map village gpm_ctf\n'
			'nextmap                     go to the next map in the map list\n'
			'restart                     restart the current round\n'
			'exec <console command>      run any server console command\n'
			'users                       admins logged in now\n'
			'logout\n')

	def cmdPlayers(self, arg):
		lines = ['id\tname\tteam\tping\taddress']
		for p in self.players():
			fields = [p.index]
			for getter in ('getName', 'getTeam', 'getPing', 'getAddress'):
				try:
					fields.append(getattr(p, getter)())
				except:
					fields.append('?')
			lines.append('\t'.join(map(str, fields)))
		return '\n'.join(lines) + '\n'

	def cmdKick(self, arg):
		parts = (arg.split(None, 1) + [''])[:2]
		index, err = self.findPlayer(parts[0])
		if err:
			return err
		name = self.playerName(index)
		if parts[1]:
			self.invoke('game.sayall "%s was kicked: %s"' % (name, parts[1].replace('"', "'")))
		out = self.invoke('admin.kickplayer %d' % index)
		return 'kicked %d %s %s' % (index, name, out.strip())

	def cmdBan(self, arg):
		"""Bans the player's whole user account, as the original game did (every hero of it)."""
		parts = (arg.split(None, 1) + [''])[:2]
		index, err = self.findPlayer(parts[0])
		if err:
			return err
		name = self.playerName(index)
		try:
			account = g_bans.accountOf(bf2.playerManager.getPlayerByIndex(index))
		except:
			account = ''
		if not account:
			return 'could not ban %d %s: its account is not in %s (use banhero)' % (index, name, HERO_ACCOUNTS_FILE)
		g_bans.addAccount(account, parts[1])
		if parts[1]:
			self.invoke('game.sayall "%s was banned: %s"' % (name, parts[1].replace('"', "'")))
		out = self.invoke('admin.kickplayer %d' % index)
		return 'banned account %s (heroes %s) and kicked %s %s' % (account, g_bans.accountNames(account), name,
			out.strip())

	def cmdBanhero(self, arg):
		"""Bans one hero only (the other heroes of its account can still play)."""
		parts = (arg.split(None, 1) + [''])[:2]
		index, err = self.findPlayer(parts[0])
		if err:
			return err
		name = self.playerName(index)
		hid = None
		try:
			hid = g_bans.add(bf2.playerManager.getPlayerByIndex(index), parts[1])
		except:
			pass
		if hid is None:
			return 'could not ban %d %s: no hero id' % (index, name)
		if parts[1]:
			self.invoke('game.sayall "%s was banned: %s"' % (name, parts[1].replace('"', "'")))
		out = self.invoke('admin.kickplayer %d' % index)
		return 'banned hero %s %s and kicked it %s' % (hid, name, out.strip())

	def cmdUnban(self, arg):
		"""Removes a hero ban (hero id or name), else an account ban (account id, or the name of one of its heroes),
		else a key on the game's key ban list."""
		arg = arg.strip()
		if not arg:
			return 'usage: unban <hero id|hero name|account id> (see banlist)'
		hid = g_bans.remove(arg)
		if hid is not None:
			return 'unbanned hero %s' % hid
		account = None
		if arg.isdigit():
			account = arg
		else:
			accounts = g_bans.heroAccounts()
			for k in accounts.keys():
				if accounts[k][1].lower() == arg.lower():
					account = accounts[k][0]
		if account is not None and g_bans.removeAccount(account):
			return 'unbanned account %s (heroes %s)' % (account, g_bans.accountNames(account))
		if not arg.isdigit():
			out = self.invoke('admin.removekeyfrombanlist %s' % arg).strip()
			return 'no hero or account ban for %s; key ban list: %s' % (arg, out or 'done')
		return 'no hero or account ban for %s' % arg

	def cmdBanlist(self, arg):
		return 'banned accounts (account id, heroes, reason, time):\n%s\nbanned heroes (id, name, reason, time):\n%s\n' \
			'game key ban list:\n%s' % (g_bans.accountListing(), g_bans.listing(),
			self.invoke('admin.listbannedkeys').strip() or 'none')

	def cmdSay(self, arg):
		if not arg:
			return 'usage: say <text>'
		self.invoke('game.sayall "%s"' % arg.replace('"', "'"))
		return 'said: %s' % arg

	def cmdMap(self, arg):
		parts = arg.split()
		if len(parts) != 2:
			return 'usage: map <map> <gamemode>, e.g. map village gpm_ctf'
		self.invoke('maplist.clear')
		self.invoke('maplist.append "%s" "%s" 16' % (parts[0], parts[1]))
		self.invoke('admin.nextlevel 0')
		out = self.invoke('admin.runnextlevel')
		return 'switching to %s %s %s' % (parts[0], parts[1], out.strip())

	def cmdNextmap(self, arg):
		return 'next map: %s' % (self.invoke('admin.runnextlevel').strip() or 'done')

	def cmdRestart(self, arg):
		return 'restart: %s' % (self.invoke('admin.restartmap').strip() or 'done')

	def cmdExec(self, arg):
		if not arg:
			return 'usage: exec <console command>'
		return self.invoke(arg)

	def cmdUsers(self, arg):
		lines = ['tcp: %s' % c.name() for c in self.conns if c.authed]
		lines = lines + ['in game: %d %s' % (i, n) for i, n in self.authedPlayers.items()]
		return '\n'.join(lines or ['(none)']) + '\n'

	# ---- engine calls
	def update(self):
		if self.sock is not None:
			while 1:
				try:
					sock, addr = self.sock.accept()
				except socket.error:
					break
				if self.lockedOut(addr[0]):
					log('%s:%d: connection refused (locked out)' % addr)
					try:
						sock.close()
					except:
						pass
					continue
				if len(self.conns) >= 8:
					log('%s:%d: connection refused (8 admin connections open)' % addr)
					sock.close()
					continue
				self.conns.append(Connection(sock, addr))
		for c in self.conns[:]:
			if not c.update(self):
				c.close()
				self.conns.remove(c)

	def shutdown(self):
		for c in self.conns:
			c.close()
		self.conns = []
		if self.sock is not None:
			try:
				self.sock.close()
			except:
				pass
			self.sock = None


def init():
	global g_server, g_bans
	try:
		g_bans = HeroBans()
		if g_bans.bans or g_bans.accountBans:
			log('%d account ban(s), %d hero ban(s)' % (len(g_bans.accountBans), len(g_bans.bans)))
	except:
		g_bans = None
		log('hero bans could not start')
	options = readConfig()
	password = options['password']
	if not password or password == 'default':
		log('off: no password set (BFH_RCON_PASSWORD, or password= in %s)' % ' / '.join(CONFIG_FILES))
		return
	g_server = AdminServer(options)


def update():
	if g_bans is not None:
		g_bans.update()
	if g_server is not None:
		g_server.update()


def shutdown():
	global g_server
	if g_server is not None:
		g_server.shutdown()
		log('stopped')
		g_server = None
