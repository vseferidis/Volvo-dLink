"""Makes an app's folder and its package for the car. Needs ziglang (the compiler)."""
import glob
import hashlib
import io
import os
import re
import shutil
import subprocess
import sys
import zipfile

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VENDOR, HOST = os.path.join(HERE, "vendor"), os.path.join(HERE, "host")
sys.path.insert(0, os.path.join(VENDOR, "ihu"))
import manifest  # noqa: E402

BR = os.path.join(VENDOR, "bearssl")
# what a Mac's Qt knows and the car's Qt 5.1 does not: one of them, and the tile stays black
LACKING = [(r"import\s+QtQuick\s+2\.[1-9]|import\s+QtQuick\s*$", "write: import QtQuick 2.0"),
           (r"import\s+Qt(?!Quick\s)\S*|import\s+QtQuick\.\S+", "only QtQuick 2.0 is there"),
           (r"=>", "no arrow functions: write function() { }"), (r"`", "no template strings: use + instead"),
           (r"(^|[;{(]\s*|\s)(let|const)\s+\w+\s*=", "write var"),
           (r"\bDropArea\b|\bDrag\b|\bdrag\s*[.{]|\bCanvas\b|\bmipmap\b", "the car's Qt lacks this")]


class Mistake(Exception):
    """something the person can put right; its text is all there is to say"""


def conf(app):
    path = os.path.join(app, "app.conf")
    if not os.path.isfile(path):
        raise Mistake("%s is not an app: it has no app.conf" % app)
    c = manifest.read_conf(path)
    for k in ("PackageID", "PartNumber", "ApplicationName", "ViewProcess", "Version", "VersionName"):
        if not c.get(k):
            raise Mistake("app.conf lacks %s" % k)
    try:
        pid = int(c["PackageID"], 0)
        int(c["Version"])
    except ValueError:
        raise Mistake("app.conf: PackageID or Version is not a number")
    if not 0x50 <= pid <= 0xFF:
        raise Mistake("app.conf: PackageID has to be from 0x50 to 0xFF")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 +-]{0,30}", c["ApplicationName"]) or not re.fullmatch(r"\w+\.exe", c["ViewProcess"]):
        raise Mistake("app.conf: ApplicationName takes letters, digits, spaces, + and -; ViewProcess is one word and .exe")
    return c


def strip_comments(text):
    """the same lines without comments and without what is in quotes"""
    def blank(m):
        t = m.group(0)
        return '""' if t[0] in "\"'" else "\n" * t.count("\n")
    return re.sub(r"\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'|//[^\n]*|/\*.*?\*/", blank, text, flags=re.S)


def lint(app):
    wrong = []
    for path in sorted(glob.glob(os.path.join(app, "qml", "**", "*.qml"), recursive=True) + glob.glob(os.path.join(app, "qml", "**", "*.js"), recursive=True)):
        for i, ln in enumerate(strip_comments(open(path, encoding="utf-8").read()).split("\n"), 1):
            for what, say in LACKING:
                if re.search(what, ln):
                    wrong.append("%s:%d: %s" % (os.path.relpath(path, app), i, say))
    if not os.path.isfile(os.path.join(app, "qml", "main.qml")):
        wrong.append("qml/main.qml is missing")
    if wrong:
        raise Mistake("\n".join(wrong))


def program(app, c):
    """the .exe; made anew only when something in it has changed"""
    own = sorted(glob.glob(os.path.join(app, "src", "*.c")))
    h = hashlib.sha256(repr((c["ApplicationName"], c["ViewProcess"])).encode())
    for f in own + sorted(sum((glob.glob(os.path.join(d, "**", "*"), recursive=True) for d in (os.path.join(app, "src"), HOST, VENDOR)), [])) + [os.path.abspath(__file__)]:
        if os.path.isfile(f) and "__pycache__" not in f:
            h.update(os.path.basename(f).encode() + open(f, "rb").read())
    out = os.path.join(app, "build", "ihu")
    exe, mark = os.path.join(out, c["ViewProcess"]), os.path.join(out, "made-from")
    if os.path.isfile(exe) and os.path.isfile(mark) and open(mark).read() == h.hexdigest():
        return exe
    import toolchain
    shutil.rmtree(out, ignore_errors=True)
    os.makedirs(out)
    sdk, ihu = os.path.join(VENDOR, "sdk"), os.path.join(VENDOR, "ihu")
    tc = toolchain.Ihu(sdk, out)
    tc.imports("coredll", [os.path.join(sdk, "spec", "coredll.spec"), os.path.join(ihu, "coredll_more.spec")])
    tc.imports("ws2", [os.path.join(ihu, "ws2.spec")])
    tc.cxx_imports("qt", os.path.join(HOST, "qt.imports"))
    flags = ["-ffile-prefix-map=%s=." % HERE, "-Wall", '-DAPP_NAME=L"%s"' % c["ApplicationName"], "-I", HOST, "-I", ihu]
    br = ["-I", os.path.join(ihu, "libc"), "-I", os.path.join(BR, "inc")]
    kind = os.path.join(out, "kind.c")
    with open(kind, "w") as f:
        f.write('#include "app.h"\nconst int app_has_code = %d;\n' % bool(own))
        if not own:
            f.write("void app_start(void) {}\nvoid app_tick(void) {}\nvoid app_command(const wchar_t *what, const wchar_t *value) {}\n")
    objs, todo = [], [(f, tc.cxx + tc.cflags + tc.cxxflags + flags) for f in (os.path.join(HOST, "main.cpp"), os.path.join(HOST, "shell.cpp"))]
    todo += [(f, tc.cc + tc.cflags + br + flags + ["-Wframe-larger-than=3900"]) for f in [kind] + own]
    if own:
        off = ["-w", "-DBR_USE_WIN32_RAND=0", "-DBR_USE_WIN32_TIME=0", "-DBR_USE_UNIX_TIME=0", "-DBR_USE_URANDOM=0", "-DBR_USE_GETENTROPY=0", "-DBR_LE_UNALIGNED=0", "-DBR_BE_UNALIGNED=0"]
        todo += [(f, tc.cc + tc.cflags + br + off + ["-I", os.path.join(BR, "src")]) for f in sorted(glob.glob(os.path.join(BR, "src", "*.c")))]
    for i, (f, cc) in enumerate(todo):
        objs.append(os.path.join(out, "%d-%s.o" % (i, os.path.basename(f))))
        if subprocess.call(cc + ["-c", "-o", objs[-1], f]):
            raise Mistake("%s does not compile (see above)" % os.path.relpath(f, HERE))
    made = tc.link(c["ViewProcess"], objs, ["coredll", "ws2", "qt"])
    with open(mark, "w") as f:
        f.write(h.hexdigest())
    return made


def next_version(app, c):
    """a number that goes up with every build: the car tells builds apart by it"""
    path = os.path.join(app, ".build-number")
    last = int(open(path).read()) if os.path.isfile(path) else 0
    n = max(last + 1, int(c["Version"]))
    with open(path, "w") as f:
        f.write(str(n))
    return n


def package(app, extra=None):
    """(folder, settings) of a new build. extra: {name: bytes} to put beside the program"""
    c = conf(app)
    lint(app)
    exe = program(app, c)
    c["Version"] = str(next_version(app, c))
    pkg = os.path.join(app, "build", "pkg")
    shutil.rmtree(pkg, ignore_errors=True)
    shutil.copytree(os.path.join(app, "qml"), os.path.join(pkg, "qml"), ignore=shutil.ignore_patterns(".*"))
    if not os.path.isfile(os.path.join(pkg, "qml", "Rescue.qml")):
        shutil.copy(os.path.join(HOST, "Rescue.qml"), os.path.join(pkg, "qml"))
    for n in ("app_pane", "icon", "mini", "tile_icon"):
        f = os.path.join(app, "assets", n + ".png")
        if not os.path.isfile(f):
            raise Mistake("assets/%s.png is missing" % n)
        shutil.copy(f, pkg)
    shutil.copy(exe, pkg)
    lic = os.path.join(pkg, "licenses")
    os.makedirs(lic)
    shutil.copy(os.path.join(VENDOR, "sdk", "LICENSE"), os.path.join(lic, "openihu.txt"))
    shutil.copy(os.path.join(BR, "LICENSE.txt"), os.path.join(lic, "bearssl.txt"))
    for n, b in (extra or {}).items():
        with open(os.path.join(pkg, n), "wb") as f:
            f.write(b)
    manifest.write_manifest(c, os.path.join(pkg, "ManifestFile.ini"))
    return pkg, c


def zipped(pkg):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for d, dirs, files in os.walk(pkg):
            dirs.sort()
            for f in sorted(files):
                path = os.path.join(d, f)
                info = zipfile.ZipInfo(os.path.relpath(path, pkg).replace(os.sep, "/"), (2026, 1, 1, 0, 0, 0))
                z.writestr(info, open(path, "rb").read(), zipfile.ZIP_STORED if f.endswith(".png") else zipfile.ZIP_DEFLATED)
    return buf.getvalue()


def vbf(pkg, c, out, letters):
    """a file for a USB stick -> its path"""
    tool = os.path.join(HERE, "build", "lzss")
    if not os.path.isfile(tool):
        os.makedirs(os.path.dirname(tool), exist_ok=True)
        if not shutil.which("cc"):
            raise Mistake("the Mac's compiler is missing: xcode-select --install")
        part = "%s.%d" % (tool, os.getpid())
        subprocess.check_call(["cc", "-O2", "-w", "-o", part, os.path.join(HERE, "tools", "lzss.c")])
        os.replace(part, tool)                    # so that half a file is never taken for the tool
    shutil.rmtree(out, ignore_errors=True)
    subprocess.check_call([sys.executable, os.path.join(HERE, "tools", "deploy-vbf.py"), "pack", pkg, out, "--lzss", tool, "--sw-version", letters, "--app-version", c["VersionName"]],
                          stdout=subprocess.DEVNULL)
    return glob.glob(os.path.join(out, "*.vbf"))[0]
