"""The Mac's end of the connection to Dev Link in the car. The format is described in devlink/src/wire.h and link.c."""
import hashlib
import hmac
import ipaddress
import os
import re
import secrets
import socket
import struct
import subprocess
import threading
import time

PORT = 8017
PIECE = 32768
PING = 5                                          # seconds


def home_addresses():
    """this Mac's addresses in home networks; those of real network ports first"""
    text = subprocess.run(["ifconfig"], capture_output=True, text=True).stdout
    found, port = [], ""
    for ln in text.splitlines():
        if not ln[:1].isspace():
            port = ln.split(":")[0]
        m = re.match(r"\s+inet (\S+)", ln)
        if m and ipaddress.ip_address(m[1]).is_private and not m[1].startswith("127."):
            found.append((not port.startswith("en"), port, m[1]))
    return [a for _, _, a in sorted(found)]


def mac_of(key, *parts):
    return hmac.new(key, b"".join(parts), hashlib.sha256).digest()


class Broken(Exception):
    pass


class Wire:
    """one signed connection"""

    def __init__(self, sock, secret):
        self.sock, self.nin, self.nout, self.lock = sock, 0, 0, threading.Lock()
        sock.settimeout(10)
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        first = self.read(20)
        if first[:4] != b"SDL1":
            raise Broken("something that is not Dev Link")
        both = first[4:] + secrets.token_bytes(16)
        sock.sendall(both[16:] + mac_of(secret, b"mac", both))
        if not hmac.compare_digest(self.read(32), mac_of(secret, b"car", both)):
            raise Broken("a Dev Link with another secret. Make it anew: ./sensus link")
        self.kin, self.kout = mac_of(secret, b"c2m", both), mac_of(secret, b"m2c", both)
        sock.settimeout(20)                       # the car says something at least every 5 seconds

    def read(self, n):
        b = b""
        while len(b) < n:
            try:
                k = self.sock.recv(n - len(b))
            except OSError as e:
                raise Broken("no answer from the car" if isinstance(e, TimeoutError) else str(e))
            if not k:
                raise Broken("the car closed the connection")
            b += k
        return b

    def recv(self):
        head = self.read(5)
        n = struct.unpack(">I", head[1:])[0]
        if n > PIECE + 64:
            raise Broken("a frame that is too long")
        body, sign = self.read(n), self.read(32)
        if not hmac.compare_digest(sign, mac_of(self.kin, struct.pack(">I", self.nin), head, body)):
            raise Broken("a frame with a wrong signature")
        self.nin += 1
        return head[:1].decode("latin-1"), body

    def send(self, kind, body=b""):
        head = kind.encode() + struct.pack(">I", len(body))
        with self.lock:                           # the pings come from another thread
            try:
                self.sock.sendall(head + body + mac_of(self.kout, struct.pack(">I", self.nout), head, body))
            except OSError as e:
                raise Broken(str(e))
            self.nout += 1


class Link:
    """Listens for the car and gives it the newest build. say(text) prints a line; log(id, again, text) gets the apps' logs."""

    def __init__(self, secret, say, log, port=PORT):
        self.secret, self.say, self.log = secret, say, log
        self.offer = None                         # (id, version, name, zip)
        self.done = threading.Event()             # set when the car has answered to the newest build
        self.result = None                        # (installed or not, text)
        self.change, self.wire = threading.Condition(), None
        self.server = socket.create_server(("", port))
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self.listen, daemon=True).start()

    def give(self, pid, version, name, data):
        with self.change:
            self.offer, self.result = (pid, version, name, data), None
            self.done.clear()
            self.change.notify_all()

    def listen(self):
        while True:
            sock, who = self.server.accept()
            threading.Thread(target=self.serve, args=(sock, who[0]), daemon=True).start()      # one that says nothing must not keep the car out

    def serve(self, sock, who):
        w = None
        try:
            w = Wire(sock, self.secret)
            with self.change:
                old, self.wire = self.wire, w
                self.change.notify_all()
            if old:
                old.sock.close()
            self.say("The car is connected (%s)" % who)
            threading.Thread(target=self.feed, args=(w,), daemon=True).start()
            while True:
                kind, body = w.recv()
                if kind == "L" and len(body) >= 5:
                    self.log(struct.unpack(">I", body[:4])[0], body[4], body[5:].decode("ascii", "replace"))
                elif kind == "P":
                    self.say("  " + body.decode("utf-8", "replace") + " ...")
                elif kind == "R" and body:
                    with self.change:
                        w.answer = body[0], body[1:].decode("utf-8", "replace")
                        self.change.notify_all()
        except Broken as e:
            if w:
                self.say("The connection to the car ended: %s" % e)
            else:
                self.say("Refused a connection from %s: %s" % (who, e))
        finally:
            with self.change:
                if self.wire is w:
                    self.wire = None
                self.change.notify_all()
            sock.close()

    def wait_answer(self, w, seconds):
        """the car's next answer; the lock is held"""
        end = time.time() + seconds
        while self.wire is w and w.answer is None and time.time() < end:
            self.change.wait(1)
        a, w.answer = w.answer, None
        if self.wire is not w:
            raise Broken("")
        return a or (2, "the car did not answer in time")

    def feed(self, w):
        """sends each new build, and a sign of life in between"""
        w.answer, given = None, None
        threading.Thread(target=self.ping, args=(w,), daemon=True).start()
        try:
            while True:
                with self.change:
                    while self.wire is w and (self.offer is None or self.offer is given or self.done.is_set()):
                        self.change.wait(5)
                    if self.wire is not w:
                        return
                    given = self.offer
                    w.answer = None
                pid, version, name, data = given
                self.say("Sending %s, build %d (%d kB)" % (name, version, len(data) // 1024 or 1))
                w.send("O", struct.pack(">III", pid, version, len(data)) + hashlib.sha256(data).digest() + name.encode())
                with self.change:
                    code, text = self.wait_answer(w, 30)
                if code == 1:
                    for i in range(0, len(data), PIECE):
                        w.send("D", data[i:i + PIECE])
                    with self.change:
                        code, text = self.wait_answer(w, 260)
                self.say("Installed: %s. Open it in the car" % text if code == 0 else "NOT installed: %s" % text)
                with self.change:
                    if given is self.offer:       # no newer one has come meanwhile
                        self.result = code == 0, text
                        self.done.set()
        except Broken:
            pass                                  # serve() says so; the build is sent again to the next connection

    def ping(self, w):
        try:
            while self.wire is w:
                w.send(".")
                time.sleep(PING)
        except Broken:
            pass


def secret(path):
    """the secret that this Mac shares with its Dev Link; made once"""
    if not os.path.isfile(path):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
            f.write(secrets.token_hex(32))
    b = bytes.fromhex(open(path).read().strip())
    if len(b) != 32:
        raise Broken("%s is damaged" % path)
    return b
