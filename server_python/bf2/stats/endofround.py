# bf2/stats/endofround.py: shows the end-of-round screen on every client.
#
# Written for this project from the game's behaviour; it contains no code from the original game server.
# The game's bf2/__init__.py imports this module and calls init() at start-up ("Endofround module not found."
# when it is missing), and its bf2/stats/stats.py calls invoke() when the round ends. Without it that handler
# stops with an error before the rest of its end-of-round work.
# invoke() asks the engine to send the end-of-round data to all clients; the engine builds the data itself
# (the argument is unused and left empty).
#
# Copy to <install>/python/bf2/stats/endofround.py on the game server. Python 2.3 (the game's own interpreter).

import host
from bf2 import g_debug


def init():
    if g_debug:
        print "endofround: ready"


def invoke():
    if g_debug:
        print "endofround: sending end-of-round data"
    host.gl_sendEndOfRoundData('')
