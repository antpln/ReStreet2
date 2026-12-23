"""A stand-in for the game in launcher tests: records each start's environment, talks to the control port, quits when asked.

OUT/run-N.json: the environment of the Nth start. OUT/crash: the running game exits with code 1 (the file is removed).
OUT/quit: the running game exits by itself with code 0 (the player quit). The control port's `quit` line: exit 0.
"""
import json
import os
import socket
import sys
import time
from pathlib import Path

out = Path(sys.argv[1])
port, secret = os.environ["RESTREET_LOBBY"].split(":")
sock = socket.create_connection(("127.0.0.1", int(port)))
sock.sendall(f"secret {secret}\n".encode())
buf = sock.recv(4096)  # the lobby's state: from here on a `quit` line reaches this game (one sent before is lost, and the loop waits 10 s)
n = len(list(out.glob("run-*.json"))) + 1
tmp = out / f".run-{n}.tmp"  # written whole, then renamed: the test never reads half a file
tmp.write_text(json.dumps({k: v for k, v in os.environ.items() if k.startswith(("PS2_", "RESTREET_"))}))
os.replace(tmp, out / f"run-{n}.json")
sock.settimeout(0.05)
while True:
    if (out / "crash").exists():
        (out / "crash").unlink()
        sys.exit(1)
    if (out / "quit").exists():
        sys.exit(0)
    try:
        chunk = sock.recv(4096)
        if not chunk:
            sys.exit(0)
        buf += chunk
    except socket.timeout:
        continue
    if b"\nquit " in b"\n" + buf:
        sys.exit(0)
