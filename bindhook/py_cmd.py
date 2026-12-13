# Runs inside the server's Python (dedi_crash.py runs it once a player is in game, and again when this file changes).
# DISTANCE: every 2 s, log each player's soldier position and the distance between the first two players to py_out.txt.
import bf2, host, time, math

import sys
OUT = getattr(sys.stdout, 'name', 'py_out.txt')  # dedi_crash.py points stdout at py_out.txt next to this file

def _pos(p):
    try:
        v = p.getVehicle()
        if v is None: return None
        return v.getPosition()
    except:
        return None

def _tick(data):
    try:
        ps = bf2.playerManager.getPlayers()
        parts = []
        poss = []
        for p in ps:
            pos = _pos(p)
            alive = 0
            try: alive = p.isAlive()
            except: pass
            if pos is not None and alive:
                parts.append('%s team %d at (%.1f, %.1f, %.1f)' % (p.getName(), p.getTeam(), pos[0], pos[1], pos[2]))
                poss.append(pos)
            else:
                parts.append('%s team %d not spawned' % (p.getName(), p.getTeam()))
        line = time.strftime('%H:%M:%S') + ' DISTANCE: ' + '; '.join(parts)
        if len(poss) >= 2:
            a = poss[0]; b = poss[1]
            d = math.sqrt((a[0]-b[0])**2 + (a[1]-b[1])**2 + (a[2]-b[2])**2)
            line = line + ' | apart %.1f m' % d
        f = open(OUT, 'a'); f.write(line + '\n'); f.close()
    except:
        import traceback
        f = open(OUT, 'a'); traceback.print_exc(file=f); f.close()

if getattr(bf2, '_dist_timer', None) is None:
    t = bf2.Timer(_tick, 2, 1)
    t.setRecurring(2)
    bf2._dist_timer = t
    print 'DISTANCE: logging every 2 s'
else:
    print 'DISTANCE: already logging'
