#!/usr/bin/env python3
"""./sensus test: the Mac's side against Dev Link's own ARM program on a made-up car (car.py). Every line has to say ok."""
import os
import re
import shutil
import socket
import struct
import sys
import tempfile
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
import subprocess

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "tools"), os.path.join(HERE, "tests")]
import build  # noqa: E402
import icons  # noqa: E402
import link  # noqa: E402
from car import Car  # noqa: E402

link.PING = 0.3
SECRET = bytes(range(32))
failed = []


def check(what, ok):
    print(("ok    " if ok else "FAIL  ") + what, flush=True)
    if not ok:
        failed.append(what)


def story(fn):
    print("\n" + fn.__doc__, flush=True)
    try:
        fn()
    except Exception:
        traceback.print_exc()
        failed.append(fn.__name__)


def new_app(name, pid, to):
    shutil.copytree(os.path.join(HERE, "template"), to)
    for f in ("app.conf", "qml/main.qml"):
        p = os.path.join(to, f)
        t = open(p).read()
        for a, b in (("@ID@", "0x%08X" % pid), ("@PART@", "99535%03d" % pid), ("@NAME@", name), ("@EXE@", name.replace(" ", ""))):
            t = t.replace(a, b)
        open(p, "w").write(t)
    icons.save(icons.letter(name[0], "#1f6aa8"), os.path.join(to, "assets"))
    return to


# made once by the first process, then used by one process for each story
if "SENSUS_TEST" in os.environ:
    TMP = os.environ["SENSUS_TEST"]
else:
    TMP = tempfile.mkdtemp(prefix="sensus-test-")
DEV, APP = os.path.join(TMP, "devlink"), os.path.join(TMP, "test-app")
if "SENSUS_TEST" not in os.environ:                # a copy of Dev Link: the real one's build number stays as it is
    shutil.copytree(os.path.join(HERE, "devlink"), DEV, ignore=shutil.ignore_patterns("build", ".build-number"))
    if not os.path.isfile(os.path.join(DEV, "assets", "icon.png")):
        icons.save(icons.link(), os.path.join(DEV, "assets"))
    new_app("Test App", 0xF9, APP)
    with ThreadPoolExecutor(2) as pool:
        list(pool.map(build.package, (DEV, APP)))
DEVPKG, PKG = os.path.join(DEV, "build", "pkg"), os.path.join(APP, "build", "pkg")
CONF = dict(build.conf(APP), Version=open(os.path.join(APP, ".build-number")).read())
count = 0


class Rig:
    """a car with Dev Link in it, and the Mac"""

    def __init__(self, car_secret=SECRET, addresses=("192.168.1.20",), start=True, **kw):
        global count
        count += 1
        self.root = os.path.join(TMP, "car%d-%d" % (os.getpid(), count))
        app = os.path.join(self.root, "HDD3", "Qt", "0x000000E8", "app")
        shutil.copytree(DEVPKG, app)
        os.makedirs(os.path.join(self.root, "HDD7", "Qt"))
        self.said, self.logs = [], []
        self.mac = link.Link(SECRET, self.said.append, lambda pid, again, text: self.logs.append((pid, again, text)), port=0)
        with open(os.path.join(app, "link.conf"), "w") as f:
            f.write(car_secret.hex() + "\n%d\n" % self.mac.port + "\n".join(addresses) + "\n")
        self.car = Car(self.root, 0xE8, hosts={"192.168.1.20": "127.0.0.1"}, **kw) if start else None

    def give(self, pkg=None, c=None, data=None, **over):
        c = dict(c or CONF, **over)
        self.data = data or build.zipped(pkg or PKG)
        self.mac.give(int(c["PackageID"], 0), int(c["Version"]), c["ApplicationName"], self.data)

    def result(self, seconds=30):
        self.car.run(self.mac.done.is_set, seconds)
        self.car.run(lambda: self.car.props.get("status") in ("Installed", "Not installed"), 5)
        return self.mac.result

    def file(self, *p): return os.path.join(self.root, *p)


def tree(d): return {os.path.relpath(os.path.join(a, f), d): open(os.path.join(a, f), "rb").read() for a, _, fs in os.walk(d) for f in fs}


def t_whole(cpu="A9"):
    """From the Mac to the car: a new app, a new build of it, and its log"""
    r = Rig(cpu=cpu)
    car = r.car
    check("Dev Link starts, draws in its place and asks for no full screen", car.sources[-1].endswith("\\main.qml") and [car.props.get(k) for k in ("safeX", "freeY", "layoutState")] == [8, 499, 3] and "requestFullScreenView" not in "".join(car.names))
    car.run(lambda: car.props.get("online") == 1)
    check("it connects by itself: %s" % car.props["status"], car.props["status"] == "Connected" and car.props["address"] == "192.168.1.20" and r.said[0].startswith("The car is connected"))
    check("only its own port is opened, and the unit's framework is left alone", car.permits == [(6, r.mac.port, 8)] and car.wanted is None)
    r.give()
    ok, text = r.result()
    check("a new app: %s" % text, ok and text == "Test App, build %s" % CONF["Version"] and car.props["last"] == text)
    check("handed to QtArbiter as a new app, from its own data folder", car.notified == [(1, "0x000000F9", "\\HDD3\\Qt\\0x000000E8\\data\\0x000000f9.zip")])
    check("every file is there as it was built", tree(r.file("HDD3", "Qt", "0x000000F9", "app")) == tree(PKG))
    check("the zip is gone", not [f for f in os.listdir(r.file("HDD3", "Qt", "0x000000E8", "data")) if f.endswith(".zip")])

    os.makedirs(r.file("HDD3", "Qt", "0x000000F9", "data"))
    app = Car(r.root, 0xF9, cpu=cpu)                      # the app itself, started from what has been installed
    check("the installed app starts", app.sources[-1].endswith("0x000000F9\\app\\qml\\main.qml") and app.props["layoutState"] == 3 and not app.unknown)
    text = lambda: "".join(t for p, _, t in r.logs if p == 0xF9)
    car.run(lambda: "event loop" in text())
    check("its log comes to the Mac", "[view] Test App starting" in text() and [a for p, a, _ in r.logs if p == 0xF9][0] == 1)
    before = len(text())
    app.files[max(app.files)].flush()
    with open(r.file("HDD3", "Qt", "0x000000F9", "data", "view.log"), "a") as f: f.write("[qt 0] hello\r\n")
    car.run(lambda: "hello" in text())
    check("and what is added to it, once", text()[before:] == "[qt 0] hello\r\n")
    with open(r.file("HDD3", "Qt", "0x000000F9", "data", "view.log"), "w") as f: f.write("==== 999999\r\n[view] another start, longer than the log before it" + "." * 2000 + "\r\n")
    car.run(lambda: "another start" in text())
    check("a new start is seen as one", [a for p, a, _ in r.logs if p == 0xF9].count(1) == 2)

    mine = os.path.join(TMP, "again-" + cpu)
    shutil.copytree(APP, mine)
    pkg, c = build.package(mine)
    r.give(pkg, c)
    ok, text2 = r.result()
    again = time.time() + 1
    check("a new build: %s" % text2, ok and car.notified[-1][0] == 0 and int(c["Version"]) > int(CONF["Version"]))
    car.run(lambda: False if time.time() < again else True)
    check("an update does not send the old log again", [a for p, a, _ in r.logs if p == 0xF9].count(1) == 2)
    check("no call without a stand-in %s" % (sorted(car.unknown) or ""), not car.unknown)
    own = "\\HDD3\\Qt\\0x000000E8\\data"
    check("it writes to its own data folder only", all(w.startswith(own) or w == "\\HDD3\\Qt\\0x000000F9\\data" for w in car.written))
    car.emit("asked(QString,QString)", "pause", "")
    car.run(lambda: car.props.get("status") == "Paused")
    check("Pause ends the connection", car.props["online"] == 0 and car.props["paused"] == 1)
    car.emit("asked(QString,QString)", "pause", "")
    car.run(lambda: car.props.get("online") == 1)
    check("Go on brings it back", True)


def t_a15():
    """The same on the processor of an IHU 3.2"""
    t_whole("A15")


def t_firewall():
    """A firewall that wants the Mac registered as well"""
    r = Rig(firewall="register")
    r.car.run(lambda: r.car.props.get("online") == 1)
    check("refused first, then registered and let through", [ok for _, _, ok in r.car.connects][:2] == [False, True])
    r.car.emit("asked(QString,QString)", "pause", "")
    r.car.run(lambda: r.car.registered is None and r.car.props.get("paused") == 1)
    check("the registration is given back when the connection ends", True)


def t_refused():
    """Builds that must not go in"""
    r = Rig()
    r.car.run(lambda: r.car.props.get("online") == 1)
    other = r.file("HDD3", "Qt", "0x000000F9", "app")
    os.makedirs(other)
    c = dict(CONF, ApplicationName="Somebody Else")
    build.manifest.write_manifest(c, os.path.join(other, "ManifestFile.ini"))
    for what, part, over in (("an ID that another app has", "another app", {}), ("Homebrew's ID", "Homebrew", dict(PackageID="0xC1")), ("Dev Link's own", "itself", dict(PackageID="0xE8")), ("one of Volvo's", "0x50 to 0xFF", dict(PackageID="0x12"))):
        r.give(**over)
        ok, text = r.result()
        check("%s: %s" % (what, text), not ok and part in text)
    check("QtArbiter was not asked", not r.car.notified)


def t_damaged():
    """A package that is not what was announced"""
    r = Rig()
    real = link.hashlib.sha256
    r.car.run(lambda: r.car.props.get("online") == 1)

    class Lie:
        def __init__(self, b): self.b = b
        def digest(self): return bytes(32)
    link.hashlib.sha256 = lambda b=b"": Lie(b) if len(b) > 9000 else real(b)      # only the package's own sum
    try:
        r.give()
        ok, text = r.result()
    finally:
        link.hashlib.sha256 = real
    check("not installed: %s" % text, not ok and "damaged" in text and not r.car.notified)


def t_arbiter():
    """An app manager that does not do what it is asked"""
    for how, part in (("refuses", "refused"), ("silent", "did not start"), ("rollback", "kept what was there")):
        r = Rig(arbiter=how)
        r.give()
        ok, text = r.result(40)
        check("%s: %s" % (how, text), not ok and part in text and r.car.props["online"] == 1 and not [f for f in os.listdir(r.file("HDD3", "Qt", "0x000000E8", "data")) if f.endswith(".zip")])


def t_strangers():
    """Somebody else in the same Wi-Fi"""
    r = Rig(car_secret=bytes(32))
    r.give()
    r.car.run(lambda: "not the Mac" in r.car.props.get("detail", ""))
    check("a car with another secret takes nothing: %s" % r.car.props["detail"], r.car.props["online"] == 0 and not r.car.notified)
    time.sleep(0.3)
    check("and the Mac does not take it for ours: %s" % r.said[0], not any("is connected" in s for s in r.said))

    r = Rig()                                      # a silent stranger must not keep the car out
    silent = socket.create_connection(("127.0.0.1", r.mac.port))
    r.car.run(lambda: r.car.props.get("online") == 1, 5)
    check("somebody who connects and says nothing does not keep the car out", True)
    silent.close()

    # a man in the middle who changes one byte of what the Mac sends
    r = Rig(start=False)
    mid = socket.create_server(("127.0.0.1", 0))
    flip = {}

    def pump(a, b, change):
        n = 0
        try:
            while True:
                d = bytearray(a.recv(65536))
                if not d: break
                if change and n + len(d) > 5000 and not flip: d[-1] ^= 1; flip[1] = 1
                n += len(d); b.sendall(d)
        except OSError: pass
        for s in (a, b):
            try: s.shutdown(2)
            except OSError: pass

    def middle():
        while True:
            a, _ = mid.accept()
            b = socket.create_connection(("127.0.0.1", r.mac.port))
            threading.Thread(target=pump, args=(a, b, False), daemon=True).start()
            threading.Thread(target=pump, args=(b, a, True), daemon=True).start()
    threading.Thread(target=middle, daemon=True).start()
    p = r.file("HDD3", "Qt", "0x000000E8", "app", "link.conf")
    t = open(p).read().split("\n"); t[1] = str(mid.getsockname()[1]); open(p, "w").write("\n".join(t))
    r.give()
    r.car = Car(r.root, 0xE8, hosts={"192.168.1.20": "127.0.0.1"})
    ok, text = r.result()
    check("a changed byte ends the connection; the next one brings the build", flip and ok and sum("is connected" in s for s in r.said) == 2 and len(r.car.notified) == 1)


def t_address():
    """Finding the Mac"""
    r = Rig(addresses=("10.0.0.5", "192.168.1.20"))
    r.car.run(lambda: r.car.props.get("online") == 1)
    check("the second address is tried when nobody is at the first", [c[0] for c in r.car.connects] == ["10.0.0.5", "192.168.1.20"])
    r = Rig(addresses=("10.0.0.5",))
    for bad in ("8.8.8.8", "192.168.1", "192.168.1.999", "1.2.3.4.5", "x"):
        r.car.emit("asked(QString,QString)", "address", bad)
        check("%s is refused" % bad, "no address" in r.car.props["wrong"])
    r.car.emit("asked(QString,QString)", "address", "192.168.1.20")
    r.car.run(lambda: r.car.props.get("online") == 1)
    check("a typed address works", r.car.props["wrong"] == "")
    again = Car(r.root, 0xE8, hosts={"192.168.1.20": "127.0.0.1"})
    again.run(lambda: again.props.get("online") == 1)
    check("and is remembered", again.connects[0][0] == "192.168.1.20")


def sensus_zip(data):
    import io
    import zipfile
    return zipfile.ZipFile(io.BytesIO(data))


def t_mac():
    """The Mac's own side"""
    bad = {"let x = 1": "let", "var f = () => 1": "arrow", "import QtQuick 2.15": "2.0", "import QtQuick.Controls 2.0": "only QtQuick"}
    mine = os.path.join(TMP, "lint")
    shutil.copytree(APP, mine)
    page = os.path.join(mine, "qml", "main.qml")
    good = open(page).read()
    for line, part in bad.items():
        open(page, "w").write(line + "\n" + good)
        try: build.lint(mine); say = ""
        except build.Mistake as e: say = str(e)
        check("found before the car sees it: %s" % line, "main.qml:1:" in say)
    open(page, "w").write('// let x = 1 => `\n' + good.replace("Tap me", "let me => in"))
    try: build.lint(mine); ok = True
    except build.Mistake as e: ok = False; print(e)
    check("comments and texts are left alone", ok)
    open(page, "w").write(good)
    f = build.vbf(PKG, CONF, os.path.join(TMP, "usb"), "CA")
    out = os.path.join(TMP, "unpacked")
    subprocess.check_call([sys.executable, os.path.join(HERE, "tools", "deploy-vbf.py"), "unpack", f, out], stdout=subprocess.DEVNULL)
    import sensus
    for what, path in (("a folder", PKG), ("a .vbf", f)):
        c, data = sensus.finished(path)
        with sensus_zip(data) as z: same = {n: z.read(n) for n in z.namelist()} == tree(PKG)
        check("a finished package is taken from %s" % what, same and (c["ApplicationName"], int(c["PackageID"], 0), c["Version"], c["service"]) == ("Test App", 0xF9, CONF["Version"], False))
    try: sensus.finished(os.path.join(HERE, "README.md")); ok = False
    except build.Mistake: ok = True
    check("anything else is refused", ok)
    got = {os.path.basename(k): v for k, v in tree(out).items()}
    check("the USB file holds the same files", all(got.get(os.path.basename(k)) == v for k, v in tree(PKG).items()))


def t_page():
    """Dev Link's page and the starter's, in the Mac's Qt"""
    os.environ["QT_QPA_PLATFORM"], os.environ["QT_QUICK_BACKEND"] = "offscreen", "software"
    from PySide6.QtCore import QPointF, Qt, QUrl
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtQuick import QQuickView
    from PySide6.QtTest import QTest
    app = QGuiApplication(sys.argv[:1])
    build.lint(DEV)
    pictures = os.path.join(HERE, "build", "pictures")
    os.makedirs(pictures, exist_ok=True)
    views = {}
    for name, d in (("devlink", DEV), ("starter", APP)):
        view = views[name] = QQuickView()
        view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
        view.setSource(QUrl.fromLocalFile(os.path.join(d, "qml", "main.qml")))
        check("%s loads" % name, not view.errors())
        view.resize(768, 1024); view.show()
        for k, v in dict(safeX=8, safeY=320, safeWidth=748, safeHeight=576, freeY=499, layoutState=3).items(): view.rootObject().setProperty(k, v)
        QTest.qWait(150)
        view.grabWindow().save(os.path.join(pictures, name + ".png"))
    view, root = views["devlink"], views["devlink"].rootObject()
    asked = []
    root.asked.connect(lambda a, b: asked.append((a, b)))

    def find(item, name):
        return item if item.objectName() == name else next((f for c in item.childItems() for f in [find(c, name)] if f), None)

    def tap(name):
        b = find(root, name)
        a, z = b.mapToScene(QPointF(0, 0)), b.mapToScene(QPointF(b.width(), b.height()))
        if a.x() < 8 or a.y() < 499 or z.x() > 756 or z.y() > 896 or b.height() < 60: check("%s is in the free part of the tile and big enough" % name, False)
        QTest.mouseClick(view, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, b.mapToScene(QPointF(b.width() / 2, b.height() / 2)).toPoint())
        QTest.qWait(20)
    for k, v in dict(status="Receiving", detail="Hello Volvo", last="Hello Volvo, build 7", address="192.168.1.20", online=1, percent=60).items(): root.setProperty(k, v)
    QTest.qWait(50); view.grabWindow().save(os.path.join(pictures, "devlink-receiving.png"))
    tap("pause"); tap("address")
    for _ in range(12): tap("key<")
    for k in "10.0.0.7": tap("key" + k)
    view.grabWindow().save(os.path.join(pictures, "devlink-typing.png"))
    tap("connect")
    check("its buttons say what they should: %s" % asked, asked == [("pause", ""), ("address", "10.0.0.7")])
    check("and the keys go away", not root.property("typing"))
    for v in views.values(): v.close()
    app.quit()


STORIES = (t_whole, t_a15, t_firewall, t_refused, t_damaged, t_arbiter, t_strangers, t_address, t_mac, t_page)
if "SENSUS_TEST" in os.environ:
    story(next(t for t in STORIES if t.__name__[2:] == sys.argv[1]))
    sys.stdout.flush()
    os._exit(1 if failed else 0)
names = [t.__name__[2:] for t in STORIES if not sys.argv[1:] or t.__name__[2:] in sys.argv[1:]]


def child(name):
    try:
        p = subprocess.run([sys.executable, os.path.abspath(__file__), name], env=dict(os.environ, SENSUS_TEST=TMP), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=150)
        return p.returncode, p.stdout
    except subprocess.TimeoutExpired as e:
        return 1, "%s took more than 150 seconds\n%s" % (name, (e.stdout or b"").decode("utf-8", "replace"))


with ThreadPoolExecutor(max(2, min(5, (os.cpu_count() or 4) // 2))) as pool:      # half of the processors: the stories measure time
    results = list(pool.map(child, names))
for code, text in results:
    print(text, end="")
bad = [n for n, (code, _) in zip(names, results) if code]
shutil.rmtree(TMP, ignore_errors=True)
print("\nFAILED: %s" % ", ".join(bad) if bad else "\nAll ok. This says nothing about a real car.")
sys.exit(1 if bad else 0)
