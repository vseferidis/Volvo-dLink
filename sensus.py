#!/usr/bin/env python3
"""Make apps for a Volvo Sensus head unit on a Mac, and send them to the car over Wi-Fi.

  ./sensus link            once: makes Dev Link, the app that the car needs, as a file for a USB stick
  ./sensus new "My App"    a new app, in apps/my-app
  ./sensus preview APP     its page in a window, no car needed. H: tile or full screen. It loads again when you save
  ./sensus dev APP         sends it to the car, again each time you save, and shows its log. Ctrl-C ends it
  ./sensus push APP        sends it once
  ./sensus send PACKAGE    sends a finished package made elsewhere (a folder, .zip or .vbf) and shows its log
  ./sensus usb APP         a file for a USB stick instead
  ./sensus test            tests everything here against a made-up car

APP is a folder, such as apps/my-app or my-app."""
import glob
import os
import re
import shutil
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "tools"))
import build  # noqa: E402
import link  # noqa: E402

SECRET = os.path.join(HERE, ".secret", "link")
DEVLINK = os.path.join(HERE, "devlink")


def folder(name):
    for p in (name, os.path.join(HERE, name), os.path.join(HERE, "apps", name)):
        if os.path.isfile(os.path.join(p, "app.conf")):
            return os.path.abspath(p)
    raise build.Mistake("there is no app %s. Make one: ./sensus new \"My App\"" % name)


def say(text):
    print("%s  %s" % (time.strftime("%H:%M:%S"), text), flush=True)


def cmd_link():
    import icons
    addresses = (link.home_addresses() + ["192.168.2.1"])[:8]            # the last: a Mac that shares its own internet connection
    text = link.secret(SECRET).hex() + "\n%d\n" % link.PORT + "\n".join(dict.fromkeys(addresses)) + "\n"
    icons.save(icons.link(), os.path.join(DEVLINK, "assets"))
    pkg, c = build.package(DEVLINK, {"link.conf": text.encode()})
    f = build.vbf(pkg, c, os.path.join(HERE, "build", "usb", "Dev Link"), "CA")
    print("""
Made: %s

1. Copy it into a FOLDER on a USB stick (FAT32), not to its top level.
2. In the car: Homebrew > Repositories > Install from USB, and choose it.
3. Open Dev Link in the car. On the Mac: ./sensus dev APP

It knows this Mac by the addresses %s.
Keep the file to yourself: whoever has it can install software through your Dev Link.""" % (os.path.relpath(f), ", ".join(dict.fromkeys(addresses))))


def cmd_new(name):
    import icons
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
    to = os.path.join(HERE, "apps", slug)
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 +-]{0,30}", name) or not slug:
        raise build.Mistake("a name takes letters, digits, spaces, + and -, at most 31")
    if os.path.exists(to):
        raise build.Mistake("%s is there already" % to)
    used = {0xE8} | {int(build.conf(os.path.dirname(f))["PackageID"], 0) for f in glob.glob(os.path.join(HERE, "apps", "*", "app.conf"))}
    free = [i for i in list(range(0xE9, 0x100)) + list(range(0x50, 0x78)) if i not in used]      # none of these was in a public list in December 2026
    if not free:
        raise build.Mistake("no PackageID is left")
    exe = "".join(w[:1].upper() + w[1:] for w in re.findall(r"[A-Za-z0-9]+", name))
    shutil.copytree(os.path.join(HERE, "template"), to)
    for f in ("app.conf", "qml/main.qml"):
        p = os.path.join(to, f)
        t = open(p, encoding="utf-8").read()
        for a, b in (("@ID@", "0x%08X" % free[0]), ("@PART@", "99535%03d" % free[0]), ("@NAME@", name), ("@EXE@", exe)):
            t = t.replace(a, b)
        open(p, "w", encoding="utf-8").write(t)
    icons.save(icons.letter(name[0].upper(), ["#1f6aa8", "#2c7a5b", "#8a4f9e", "#b5552f"][free[0] % 4]), os.path.join(to, "assets"))
    print("Made apps/%s. Its page is apps/%s/qml/main.qml\nNext: ./sensus preview %s" % (slug, slug, slug))


def stamp(app):
    files = [f for d in (app, build.HOST) for f in glob.glob(os.path.join(d, "**", "*"), recursive=True) if os.path.isfile(f) and not f.startswith(os.path.join(app, "build") + os.sep)]      # .build-number is hidden, so glob leaves it out
    return sorted((f, os.stat(f).st_mtime_ns) for f in files)


def finished(path):
    """(settings, zip) of a package that is not built here"""
    import io
    import subprocess
    import tempfile
    import zipfile
    if not os.path.exists(path):
        raise build.Mistake("there is no %s" % path)
    with tempfile.TemporaryDirectory() as tmp:
        if path.lower().endswith(".vbf"):
            p = subprocess.run([sys.executable, os.path.join(HERE, "tools", "deploy-vbf.py"), "unpack", path, tmp], capture_output=True, text=True)
            found = glob.glob(os.path.join(tmp, "**", "ManifestFile.ini"), recursive=True)
            if p.returncode or len(found) != 1:
                raise build.Mistake("%s holds no app, or is damaged" % path)
            path = os.path.dirname(found[0])
        if os.path.isdir(path):
            data = build.zipped(path)
        else:
            data = open(path, "rb").read()
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            if z.testzip():
                raise build.Mistake("the package is damaged")
            names = z.namelist()
            text = z.read("ManifestFile.ini").decode("utf-16")
    except (zipfile.BadZipFile, KeyError, UnicodeError):
        raise build.Mistake("that is no package: a ManifestFile.ini has to be at its top")
    c = {}
    for k in ("PackageID", "ApplicationName", "ApplicationVersion", "ViewProcessName"):
        m = re.search(r'^%s\s*=\s*"?([^"\r\n]*?)"?\s*$' % k, text, re.M)
        if not m:
            raise build.Mistake("its ManifestFile.ini lacks %s" % k)
        c[k] = m[1]
    if c["ViewProcessName"] not in names or any(n.startswith(("/", "\\")) or ".." in re.split(r"[/\\]", n) or ":" in n for n in names):
        raise build.Mistake("the package lacks its program, or has a file with an unsafe name")
    c["Version"] = c["ApplicationVersion"]
    c["service"] = re.search(r'^ServiceProcessName\d', text, re.M) is not None
    return c, data


def cmd_dev(app, once=False, ready=None):
    names, open_lines = {0xE8: "Dev Link"}, {}

    def log(pid, again, text):
        who = names.get(pid, "0x%02X" % pid)
        if again:
            open_lines.pop(pid, None)
        text = open_lines.pop(pid, "") + text
        *lines, rest = text.replace("\r", "").split("\n")
        if rest:
            open_lines[pid] = rest
        for ln in lines:
            m = re.match(r"\[qt (\d)\] (.*)", ln)
            if pid == names["mine"] or (m and pid != 0xE8):               # of the others only what their pages say
                if not ln.startswith("====") or again:
                    print("          %s | %s" % (who, ("ERROR " if m and int(m[1]) else "") + m[2] if m else ln if not ln.startswith("====") else "--- started ---"), flush=True)

    c = ready[0] if ready else build.conf(app)
    if int(c["PackageID"], 0) == 0xE8:
        raise build.Mistake("Dev Link cannot replace itself. Use ./sensus link and a USB stick")
    names["mine"] = int(c["PackageID"], 0)
    names[names["mine"]] = c["ApplicationName"]
    try:
        l = link.Link(link.secret(SECRET), say, log)
    except OSError as e:
        raise build.Mistake("port %d cannot be used: %s. Is another ./sensus dev running?" % (link.PORT, e.strerror))

    def make():
        pkg, c = build.package(app)
        l.give(int(c["PackageID"], 0), int(c["Version"]), c["ApplicationName"], build.zipped(pkg))
        say("Built %s, build %s" % (c["ApplicationName"], c["Version"]) + ("" if l.wire else ". Waiting for the car: open Dev Link in it"))

    print("This Mac: %s (type the first one in Dev Link if it does not find it)" % (", ".join(link.home_addresses()) or "in no network"))
    if ready:
        l.give(names["mine"], int(c["Version"]), c["ApplicationName"], ready[1])
        say("Ready: %s, build %s%s. Open Dev Link in the car" % (c["ApplicationName"], c["Version"], " (it has a program that starts with the car)" if c["service"] else ""))
        while True:                               # its log, until Ctrl-C
            time.sleep(1)
    if once:
        make()
        l.done.wait()
        time.sleep(0.3)
        sys.exit(0 if l.result[0] else 1)
    seen = None
    while True:
        now = stamp(app)
        if now != seen:
            time.sleep(0.4)                       # an editor may still be writing
            now = stamp(app)
            try:
                make()
            except build.Mistake as e:
                say("Not built, the car keeps what it has:\n" + "\n".join("          " + x for x in str(e).split("\n")))
            except SystemExit as e:
                say("Not built: %s" % e)
            seen = now
        time.sleep(0.5)


def cmd_usb(app):
    pkg, c = build.package(app)
    f = build.vbf(pkg, c, os.path.join(HERE, "build", "usb", c["ApplicationName"]), "CA")
    print("Made: %s\nCopy it into a folder on a USB stick. In the car: Homebrew > Repositories > Install from USB" % os.path.relpath(f))


def main():
    a = sys.argv[1:]
    try:
        if a == ["link"]: cmd_link()
        elif a[:1] == ["test"]: sys.exit(os.spawnv(os.P_WAIT, sys.executable, [sys.executable, os.path.join(HERE, "tests", "run.py")] + a[1:]))
        elif len(a) == 2 and a[0] == "new": cmd_new(a[1])
        elif len(a) == 2 and a[0] == "dev": cmd_dev(folder(a[1]))
        elif len(a) == 2 and a[0] == "push": cmd_dev(folder(a[1]), once=True)
        elif len(a) == 2 and a[0] == "send": cmd_dev(None, ready=finished(a[1]))
        elif len(a) == 2 and a[0] == "usb": cmd_usb(folder(a[1]))
        elif len(a) == 2 and a[0] == "preview":
            import preview
            preview.run(folder(a[1]))
        else: sys.exit(__doc__)
    except (build.Mistake, link.Broken) as e:
        sys.exit(str(e))
    except KeyboardInterrupt:
        print()


if __name__ == "__main__":
    main()
