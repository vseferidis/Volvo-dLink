"""A made-up head unit: runs an app's .exe, the very file for the car, in an ARM emulator (unicorn).

Windows CE, Qt, the HMI, the firewall, the drives and QtArbiter are stand-ins written here; the network is the Mac's own. The threads take turns
whenever one waits. What passes here shows that the program does what it should with a unit that behaves as described. It does NOT show that a real one does."""
import errno
import os
import select
import socket
import struct
import time
import zipfile

from unicorn import Uc, UcError, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_THUMB
from unicorn.arm_const import *

STUBS, HEAP, HEAP_SIZE, STACKS, BACK = 0x70000000, 0x20000000, 0x04000000, 0x60000000, 0x700FFF00
R = [UC_ARM_REG_R0, UC_ARM_REG_R1, UC_ARM_REG_R2, UC_ARM_REG_R3]


class Car:
    """root: a folder with HDD3/Qt/<id>/app in it. arbiter: installs | refuses | silent | rollback. firewall: permit | register (needs the framework too)"""

    def __init__(self, root, pid, cpu="A9", speed=8, arbiter="installs", firewall="permit", hosts=None):
        self.root, self.pid, self.speed, self.arbiter, self.firewall, self.hosts = root, pid, speed, arbiter, firewall, hosts or {}
        self.app = "\\HDD3\\Qt\\0x%08X\\app\\" % pid
        m = open(self.path(self.app + "ManifestFile.ini"), "rb").read().decode("utf-16")
        self.exe_name = m.split('ViewProcessName         = "')[1].split('"')[0]
        uc = self.uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB)
        uc.ctl_set_cpu_model(UC_CPU_ARM_CORTEX_A9 if cpu == "A9" else UC_CPU_ARM_CORTEX_A15)
        uc.reg_write(UC_ARM_REG_C1_C0_2, uc.reg_read(UC_ARM_REG_C1_C0_2) | (0xF << 20))
        uc.reg_write(UC_ARM_REG_FPEXC, 0x40000000)
        uc.mem_map(HEAP, HEAP_SIZE); uc.mem_map(STUBS, 0x100000); uc.mem_map(STACKS, 0x400000)
        self.heap = HEAP
        self.names, self.by_name, self.unknown = [], {}, set()
        self.log, self.props, self.links, self.timers, self.sources, self.written, self.told = [], {}, {}, {}, [], [], []
        self.files, self.socks, self.threads, self.jobs = {}, {}, [], []
        self.permits, self.registered, self.wanted, self.connects, self.notified = [], None, None, [], []
        self.error = self.made = 0
        self.layout, self.held, self.frees, self.allocs = (8, 320, 748, 576, 8, 499, 3), None, 0, 0
        self.t0 = time.time()
        self.load()
        uc.hook_add(UC_HOOK_CODE, self.on_call, begin=STUBS, end=STUBS + 0xEFFF)
        self.event = self.alloc(16)
        self.main = self.thread(self.entry, None)
        uc.context_restore(self.main["ctx"])
        self.start(self.main, self.entry, 0x1000, 0, self.text('0x00000004 0x%08x "" "" 0:3:1:0:0x0a:2' % pid), 5)
        assert self.main["state"] == "exec", "\n".join(self.log)

    # ---- memory ----
    def u32(self, a): return struct.unpack("<I", self.uc.mem_read(a, 4))[0]
    def w32(self, a, *v): self.uc.mem_write(a, struct.pack("<%dI" % len(v), *[x & 0xFFFFFFFF for x in v]))

    def cstr(self, a):
        b = b""
        while b"\0" not in b: b += bytes(self.uc.mem_read(a + len(b), 16))
        return b[:b.index(b"\0")].decode("latin-1")

    def wstr(self, a, n=None):
        out = b""
        while n is None or len(out) < 2 * n:
            c = bytes(self.uc.mem_read(a + len(out), 2))
            if n is None and c == b"\0\0": break
            out += c
        return out.decode("utf-16le")

    def alloc(self, n):
        a, self.heap = self.heap, self.heap + max(8, (n + 7) & ~7)
        assert self.heap < HEAP + HEAP_SIZE
        return a

    def text(self, s):
        a = self.alloc(2 * len(s) + 2); self.uc.mem_write(a, s.encode("utf-16le") + b"\0\0"); return a

    def path(self, p): return os.path.join(self.root, *[x for x in p.split("\\") if x])
    def now(self): return int((time.time() - self.t0) * 1000 * self.speed) + 1000

    def load(self):
        exe = open(self.path(self.app + self.exe_name), "rb").read()
        pe = struct.unpack_from("<I", exe, 0x3C)[0]
        opt = pe + 24
        entry, base = struct.unpack_from("<I", exe, opt + 16)[0], struct.unpack_from("<I", exe, opt + 28)[0]
        self.uc.mem_map(base, (struct.unpack_from("<I", exe, opt + 56)[0] + 0xFFF) & ~0xFFF)
        for i in range(struct.unpack_from("<H", exe, pe + 6)[0]):
            vs, va, rs, ro = struct.unpack_from("<4I", exe, opt + struct.unpack_from("<H", exe, pe + 20)[0] + 40 * i + 8)
            self.uc.mem_write(base + va, exe[ro:ro + min(rs, vs)])
        self.entry = base + entry
        o = base + struct.unpack_from("<I", exe, opt + 104)[0]
        while self.u32(o + 12):
            ilt, iat, k = base + (self.u32(o) or self.u32(o + 16)), base + self.u32(o + 16), 0
            while self.u32(ilt + 4 * k):
                n = self.cstr(base + self.u32(ilt + 4 * k) + 2)
                self.w32(iat + 4 * k, self.alloc(32) if n.startswith("?staticMetaObject") else self.stub(n)); k += 1
            o += 20

    def stub(self, name):
        if name not in self.by_name:
            self.by_name[name] = STUBS + 4 * len(self.names)
            self.uc.mem_write(self.by_name[name], b"\x70\x47\x00\xbf")      # bx lr
            self.names.append(name)
        return self.by_name[name] | 1

    # ---- threads ----
    def thread(self, fn, arg):
        t = dict(fn=fn, arg=arg, sp=STACKS + 0x3FFF00 - 0x40000 * (len(self.threads) % 15), ctx=self.uc.context_save(), state="new", wait=None, handle=5000 + len(self.threads))
        self.threads.append(t)
        return t

    def start(self, t, fn, *args):
        for r, v in zip(R, args): self.uc.reg_write(r, v & 0xFFFFFFFF)
        self.uc.reg_write(UC_ARM_REG_SP, t["sp"]); self.uc.reg_write(UC_ARM_REG_LR, BACK | 1)
        self.go(t, fn)

    def go(self, t, at):
        self.current, self.stopped = t, None
        t["state"] = "running"
        try: self.uc.emu_start(at, BACK)
        except UcError as e:
            raise AssertionError("CRASH: %s at %x, r0-r3 %s, sp %x, last call %s\n%s" % (e, self.uc.reg_read(UC_ARM_REG_PC), [hex(self.uc.reg_read(r)) for r in R], self.uc.reg_read(UC_ARM_REG_SP), self.last, "\n".join(self.log[-20:])))
        t["state"] = self.stopped or "ended"
        if self.stopped == "waiting": assert self.held is None, "a thread waits while it holds the mutex"
        t["ctx"] = self.uc.context_save()

    def call(self, fn, *args):
        """on the main thread, as Qt's event loop would"""
        self.uc.context_restore(self.main["ctx"])
        saved = self.main["ctx"]
        self.start(self.main, fn, *args)
        assert self.main["state"] == "ended", "the main thread waited in " + str(self.main["state"])
        self.main["state"], self.main["ctx"] = "exec", saved
        return self.uc.reg_read(R[0])

    def turn(self):
        """everything that is due"""
        now = self.now()
        for j in [j for j in self.jobs if j[0] <= now]: self.jobs.remove(j); j[1]()
        for i, t in list(self.timers.items()):
            if i in self.timers and t[1] <= now: t[1] = now + t[0]; self.w32(self.event, i); self.call(self.u32(self.u32(t[2]) + 4 * 6), t[2], self.event)
        for t in list(self.threads[1:]):
            if t["state"] == "new": self.uc.context_restore(t["ctx"]); self.start(t, t["fn"], t["arg"])
            elif t["state"] == "waiting":
                r = t["wait"]()
                if r is not None:
                    self.uc.context_restore(t["ctx"]); self.uc.reg_write(R[0], r & 0xFFFFFFFF); self.go(t, t["back"])

    def run(self, until, seconds=30):
        end = time.time() + seconds
        while not until():
            if time.time() > end: raise AssertionError("waited %d s in vain. The car's log:\n%s" % (seconds, "\n".join(self.log[-25:])))
            self.turn(); time.sleep(0.002)

    def wait(self, test):
        """the running thread waits until test() is not None, which is then what the call returns"""
        r = test()
        if r is not None: return r
        t = self.current
        t["wait"], t["back"] = test, self.uc.reg_read(UC_ARM_REG_LR)
        self.stopped = "waiting"; self.uc.emu_stop()
        return 0

    # ---- the screen ----
    def emit(self, signal, *values):
        """as Qt does it: the slot is found by its name and types in the program's hand-written meta-object"""
        receiver, slot = self.links[signal]
        u32 = self.u32
        meta = self.call(u32(u32(receiver)), receiver)
        strings, data = u32(meta + 4), u32(meta + 8)
        say = lambda i: bytes(self.uc.mem_read(strings + 16 * i + struct.unpack("<i", self.uc.mem_read(strings + 16 * i + 12, 4))[0], u32(strings + 16 * i + 4))).decode()
        got = []
        for i in range(u32(data + 16)):
            name, argc, at = (u32(data + 4 * (u32(data + 20) + 5 * i + k)) for k in range(3))
            assert u32(data + 4 * at) == 43 and all(say(u32(data + 4 * (at + 1 + argc + k))) == "" for k in range(argc))
            got.append("%s(%s)" % (say(name), ",".join({10: "QString"}[u32(data + 4 * (at + 1 + k))] for k in range(argc))))
        a = self.alloc(4 + 4 * len(values)); self.w32(a, 0)
        for k, v in enumerate(values): q = self.alloc(4); self.w32(q, self.text(v)); self.w32(a + 4 + 4 * k, q)
        self.call(u32(meta + 12), receiver, 0, got.index(slot), a)

    # ---- QtArbiter ----
    def install(self, kind, pid, zip_path):
        self.notified.append((kind, pid, zip_path))
        unpack, app, z = self.path("\\HDD7\\Qt\\" + pid), self.path("\\HDD3\\Qt\\%s\\app" % pid), self.path(zip_path)
        if self.arbiter == "refuses": return 5
        if self.arbiter == "silent": return 0
        def begin(): os.makedirs(unpack)
        def end():
            if self.arbiter == "installs":
                import shutil
                shutil.rmtree(app, ignore_errors=True); os.makedirs(app)
                with zipfile.ZipFile(z) as f: assert f.testzip() is None; f.extractall(app)
                os.remove(z)
            os.rmdir(unpack)
        self.jobs += [(self.now() + 1500, begin), (self.now() + 5000, end)]
        return 0

    # ---- every call of the program ----
    def arg(self, i): return self.uc.reg_read(R[i]) if i < 4 else self.u32(self.uc.reg_read(UC_ARM_REG_SP) + 4 * (i - 4))

    def on_call(self, _uc, at, _size, _):
        n = self.names[(at - STUBS) // 4]
        self.last = n
        r = self.answer(n, self.arg)
        if r is None: r = 0
        self.uc.reg_write(R[0], r & 0xFFFFFFFF)

    def sock_error(self, e):
        self.error = {errno.EAGAIN: 10035, errno.EWOULDBLOCK: 10035, errno.EINPROGRESS: 10035, errno.ECONNREFUSED: 10061, errno.ECONNRESET: 10054, errno.EPIPE: 10054, errno.ENOTCONN: 10057}.get(e, 10050)
        return -1

    def select(self, a):
        sets = [[self.u32(p + 4 + 4 * i) for i in range(self.u32(p))] if p else [] for p in (a(1), a(2), a(3))]
        where, t = (a(1), a(2), a(3)), a(4)
        end = self.now() + self.u32(t) * 1000 + self.u32(t + 4) // 1000

        def test():
            ready = select.select(*[[self.socks[h] for h in s] for s in sets], 0)
            if not any(ready) and self.now() < end: return None
            for p, s, k in zip(where, sets, ready):
                if p: hs = [h for h in s if self.socks[h] in k]; self.w32(p, len(hs), *hs)
            return sum(map(len, ready))
        return self.wait(test)

    def answer(self, n, a):
        uc, wstr, w32, u32 = self.uc, self.wstr, self.w32, self.u32
        if n == "LocalAlloc": r = self.alloc(a(1)); uc.mem_write(r, bytes(a(1))); self.allocs += 1; return r
        if n == "LocalFree": self.frees += 1; return 0
        if n == "GetTickCount": return self.now()
        if n == "GetLastError": return 126
        if n == "Sleep":
            end = self.now() + a(0); first = [1]
            def slept():
                if first: first.clear(); return None      # always gives the others a turn
                return 0 if self.now() >= end else None
            return self.wait(slept)
        if n == "CeGenRandom": uc.mem_write(a(1), os.urandom(a(0))); return 1
        if n == "OutputDebugStringW": self.log.append(wstr(a(0)).rstrip()); return
        if n == "GetModuleFileNameW": t = self.app + self.exe_name; uc.mem_write(a(1), t.encode("utf-16le") + b"\0\0"); return len(t)
        # files
        if n == "CreateFileW":
            p, write = wstr(a(0)), a(1) & 0x40000000
            if write: self.written.append(p)
            try:
                if write: f = open(self.path(p), "r+b" if a(4) == 4 and os.path.exists(self.path(p)) else "w+b")
                else: f = open(self.path(p), "rb")
            except OSError: return -1
            h = 100 + len(self.files); self.files[h] = f; return h
        if n == "GetFileSize": f = self.files[a(0)]; at = f.tell(); r = f.seek(0, 2); f.seek(at); return r
        if n == "ReadFile": b = self.files[a(0)].read(a(2)); uc.mem_write(a(1), b); w32(a(3), len(b)); return 1
        if n == "WriteFile": self.files[a(0)].write(bytes(uc.mem_read(a(1), a(2)))); w32(a(3), a(2)); return 1
        if n == "SetFilePointer": return self.files[a(0)].seek(a(1), a(3))
        if n == "FlushFileBuffers": self.files[a(0)].flush(); return 1
        if n == "CloseHandle":
            if a(0) in self.files: self.files[a(0)].close()
            return 1
        if n == "CreateDirectoryW": p = wstr(a(0)); self.written.append(p); os.makedirs(self.path(p), exist_ok=True); return 1
        if n == "DeleteFileW":
            p = wstr(a(0)); self.written.append(p)
            try: os.remove(self.path(p)); return 1
            except OSError: return 0
        if n == "GetFileAttributesW": return 0x80 if os.path.exists(self.path(wstr(a(0)))) else 0xFFFFFFFF
        if n == "FindFirstFileW": return -1
        # threads
        if n == "CreateThread":
            ctx = uc.context_save(); t = self.thread(a(2), a(3)); t["ctx"] = ctx; return t["handle"]
        if n == "CreateMutexW": return 4000
        if n == "WaitForSingleObject":
            if a(0) == 4000: assert self.held is None; self.held = self.current["handle"]; return 0
            t, end = self.threads[a(0) - 5000], self.now() + a(1)
            return self.wait(lambda: 0 if t["state"] == "ended" else 258 if self.now() > end else None)
        if n == "ReleaseMutex": assert self.held == self.current["handle"]; self.held = None; return 1
        if n == "LoadLibraryW": return 104
        if n == "GetProcAddressW": return self.stub(wstr(a(1)))
        if n == "WideCharToMultiByte":
            assert a(3) == 0xFFFFFFFF; b = wstr(a(2)).encode("utf-8") + b"\0"
            if a(5): assert len(b) <= a(5); uc.mem_write(a(4), b)
            return len(b)
        if n == "MultiByteToWideChar":
            t = bytes(uc.mem_read(a(2), 128)).split(b"\0")[0].decode("utf-8") + "\0"; assert len(t) <= a(5); uc.mem_write(a(4), t.encode("utf-16le")); return len(t)
        if n == "wsprintfW":
            f, k, out, i = wstr(a(1)), 2, "", 0
            while i < len(f):
                if f[i] == "%":
                    v, c = a(k), f[i + 1]
                    out += wstr(v) if c == "s" else "%x" % v if c == "x" else str(v - (v >> 31 << 32) if c == "d" else v); k += 1; i += 2
                else: out += f[i]; i += 1
            uc.mem_write(a(0), out.encode("utf-16le") + b"\0\0"); return len(out)
        # the network framework and the firewall
        if n.startswith("?GetInstance@QVICIFStreamCore"): return 0x7000E000
        if n.startswith("?SetOnEventCallback"): assert self.current is self.main; return 0xABCD0001
        if n.startswith("?RequestStreamConnection"): self.wanted = self.cstr(u32(a(1))); assert len(self.wanted) == u32(a(1) + 4); return 1
        if n.startswith("?RequestStreamControl"): self.registered = self.wanted if a(1) == 0 else None; return 1
        if n.startswith("?SetOffEventCallback"): return 1
        if n == "FwpmEngineOpen0": w32(a(4), 0xF1); return 0
        if n == "FwpmSubLayerAdd0": return 0
        if n == "FwpmFilterAdd0": f = a(1); c = u32(f + 84); self.permits.append((u32(c + 24), u32(c + 28 + 24), u32(f + 24))); return 0
        # Winsock
        if n == "WSAStartup": return 0
        if n == "WSAGetLastError": return self.error
        if n == "socket": s = socket.socket(); h = 200 + len(self.socks); self.socks[h] = s; return h
        if n == "ioctlsocket": assert a(1) == 0x8004667E and u32(a(2)) == 1; self.socks[a(0)].setblocking(False); return 0
        if n == "connect":
            fam, port, ip = struct.unpack(">2sH4s", uc.mem_read(a(1), 8)); ip = socket.inet_ntoa(ip); assert fam == b"\2\0" and a(2) == 16
            ok = (6, port, 8) in self.permits and (self.firewall == "permit" or self.registered == "http://%s:%d/" % (ip, port))
            self.connects.append((ip, port, ok))
            if not ok: self.error = 10013; return -1
            e = self.socks[a(0)].connect_ex((self.hosts.get(ip, "127.0.0.2"), port))      # .2: nobody is there
            return self.sock_error(e) if e else 0
        if n == "getsockopt": e = self.socks[a(0)].getsockopt(socket.SOL_SOCKET, socket.SO_ERROR); w32(a(3), 0 if not e else (self.sock_error(e), self.error)[1]); return 0
        if n == "select": return self.select(a)
        if n in ("send", "recv"):
            s = self.socks[a(0)]
            try:
                if n == "send": return s.send(bytes(uc.mem_read(a(1), a(2))))
                b = s.recv(a(2)); uc.mem_write(a(1), b); return len(b)
            except OSError as e: return self.sock_error(e.errno)
        if n == "closesocket": self.socks[a(0)].close(); return 0
        # QtArbiter
        if n == "??0NString@@QAA@PB_W@Z": w32(a(0), self.text(wstr(a(1))), 0); return a(0)
        if n.startswith("?GetInstance@IPI_"): return 1 if "??_FIPI_ExternalInterface@@QAAXXZ" in self.told else 0
        if n.startswith("??_FIPI_"): self.told.append(n); return
        if n.startswith("?NotifyInstall@"): return self.install(a(0), wstr(u32(a(1))), wstr(u32(a(1) + 8)))
        # Qt
        if n.startswith("?fromWCharArray"): w32(a(0), self.text(wstr(a(1), a(2)))); return a(0)
        if n.startswith("?utf16@"): return u32(a(0))
        if n.startswith("?fromLocalFile"): w32(a(0), u32(a(1))); return a(0)
        if n.startswith("?setSource"): self.sources.append(wstr(u32(a(1)))); return
        if n == "??0QVariant@@QAA@H@Z": w32(a(0), a(1), 0); return a(0)
        if n == "??0QVariant@@QAA@ABVQString@@@Z": w32(a(0), u32(a(1)), 1); return a(0)
        if n.startswith("?setProperty"):
            assert self.current is self.main; v = u32(a(2)); self.props[self.cstr(a(1))] = wstr(v) if u32(a(2) + 4) == 1 else v - (v >> 31 << 32); return 1
        if n.startswith("?timerId"): return u32(a(0))
        if n.startswith("?rootObject"): return 0x7000F000
        if n.startswith("?connect@"): self.links[self.cstr(a(2))[1:]] = (a(3), self.cstr(a(4))[1:]); w32(a(0), 1); return a(0)
        if n.startswith("?startTimer"): self.made += 1; self.timers[self.made] = [a(1), self.now() + a(1), a(0)]; return self.made
        if n.startswith("?killTimer"): self.timers.pop(a(1), None); return
        if n.startswith(("?show@", "?hide@")): self.told.append(n[1:5]); return
        if n.startswith("?exec@"): self.stopped = "exec"; uc.emu_stop(); return
        if n.startswith("?getWidgetAttribute"): w32(a(1), *self.layout); return a(1)
        if n.startswith("?requestGetStartUp"): w32(a(1), 0, 0, 0, 0); return a(1)
        if n.startswith("??0"): return a(0)
        if not n.startswith("?"): self.unknown.add(n)
