#!/usr/bin/env python3
"""Small client for the game server's admin console (our admin/default.py). Python 3, standard library only.

    python rcon.py [--host 127.0.0.1] [--port 4711] [--password PW] [command ...]

The password comes from --password, else BFH_RCON_PASSWORD, else a prompt. With commands, runs each one and
prints the reply; without, reads commands from the keyboard (help lists them). It logs in with the digest
(md5 of the server's seed + password), so the password itself is never sent.
"""
import argparse
import getpass
import hashlib
import os
import socket
import sys


class Rcon:
    def __init__(self, host, port, timeout=10.0):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.buf = b""
        welcome = self._until(b"\n\n").decode("latin-1")
        self.seed = None
        for line in welcome.splitlines():
            if line.startswith("### Digest seed:"):
                self.seed = line.split(":", 1)[1].strip()
        if not self.seed:
            raise RuntimeError("no digest seed in the welcome: %r" % welcome)

    def _until(self, end):
        while end not in self.buf:
            data = self.sock.recv(4096)
            if not data:
                raise ConnectionError("connection closed by the server")
            self.buf += data
        pos = self.buf.index(end)
        out, self.buf = self.buf[:pos], self.buf[pos + len(end):]
        return out

    def command(self, line):
        """Sends one command in tool mode (\\x02 ... reply ends with \\x04) and returns the reply."""
        self.sock.sendall(b"\x02" + line.encode("latin-1") + b"\n")
        return self._until(b"\x04").decode("latin-1")

    def login(self, password):
        d = hashlib.md5((self.seed + password).encode("latin-1")).hexdigest()
        return self.command("login " + d)

    def close(self):
        self.sock.close()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=4711)
    ap.add_argument("--password", default=os.environ.get("BFH_RCON_PASSWORD"))
    ap.add_argument("commands", nargs="*")
    a = ap.parse_args()
    pw = a.password or getpass.getpass("rcon password: ")
    r = Rcon(a.host, a.port)
    reply = r.login(pw)
    print(reply, end="")
    if not reply.startswith("Authentication successful"):
        sys.exit(1)
    if a.commands:
        for c in a.commands:
            print("> " + c)
            print(r.command(c), end="")
    else:
        try:
            while True:
                line = input("rcon> ").strip()
                if line in ("quit", "exit"):
                    break
                if line:
                    print(r.command(line), end="")
        except (EOFError, KeyboardInterrupt):
            print()
    r.close()


if __name__ == "__main__":
    main()
