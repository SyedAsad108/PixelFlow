"""Linux-only ECS probe using a container-local abstract socket, no open TCP port."""

import socket
import sys
import time
from threading import Thread

ADDRESS = "\0pixelflow-worker-liveness"


class Liveness:
    def __init__(self):
        self.tick()

    def tick(self):
        self.last = time.monotonic()

    def healthy(self):
        return time.monotonic() - self.last < 180

    def start(self):
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        server.bind(ADDRESS)
        server.listen(4)

        def respond():
            with server:
                while True:
                    conn, _ = server.accept()
                    with conn:
                        try:
                            conn.sendall(b"1" if self.healthy() else b"0")
                        except OSError:
                            continue

        Thread(target=respond, daemon=True).start()


def check():
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
        probe.settimeout(2)
        probe.connect(ADDRESS)
        return probe.recv(1) == b"1"


if __name__ == "__main__":
    sys.exit(0 if check() else 1)
