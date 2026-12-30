"""An app's page in a window on the Mac (needs PySide6-Essentials)."""
import os
import sys

HOME = dict(safeX=8, safeY=320, safeWidth=748, safeHeight=576, freeY=499, layoutState=3)
FULL = dict(safeX=10, safeY=56, safeWidth=748, safeHeight=856, freeY=56, layoutState=4)
BAR = b"""import QtQuick 2.0
Rectangle { x: 8; y: 320; width: 748; height: 179; color: "#2b2f33"
  Text { anchors.centerIn: parent; text: "The car's own bar"; color: "#8a929a"; font.pixelSize: 24 } MouseArea { anchors.fill: parent } }"""


def run(app_dir, pictures=None):
    """pictures: a folder for home.png and full.png, instead of a window"""
    if pictures:
        os.environ["QT_QPA_PLATFORM"], os.environ["QT_QUICK_BACKEND"] = "offscreen", "software"
    from PySide6.QtCore import QTimer, QUrl
    from PySide6.QtGui import QColor, QGuiApplication, QKeySequence, QShortcut
    from PySide6.QtQml import QQmlComponent
    from PySide6.QtQuick import QQuickView
    import build
    app = QGuiApplication(sys.argv[:1])
    view = QQuickView()
    view.setColor(QColor("#405060"))
    view.setResizeMode(QQuickView.ResizeMode.SizeRootObjectToView)
    state = dict(place=HOME, seen=None, bar=None)
    page = QUrl.fromLocalFile(os.path.join(app_dir, "qml", "main.qml"))

    def place():
        root = view.rootObject()
        for k, v in state["place"].items() if root else ():
            root.setProperty(k, v)
        if state["bar"]:
            state["bar"].setProperty("visible", state["place"] is HOME)

    def load():
        try:
            build.lint(app_dir)
        except build.Mistake as e:
            print(e, flush=True)
        state["bar"] = None
        view.setSource(QUrl())
        view.engine().clearComponentCache()
        view.setSource(page)
        if view.rootObject():
            c = QQmlComponent(view.engine())
            c.setData(BAR, QUrl())
            state["bar"], state["keep"] = c.create(), c
            state["bar"].setParentItem(view.rootObject())
        place()

    def look():
        now = sorted((f, os.stat(os.path.join(d, f)).st_mtime_ns) for d, _, fs in os.walk(os.path.join(app_dir, "qml")) for f in fs)
        if now != state["seen"]:
            state["seen"] = now
            load()

    def turn():
        state["place"] = FULL if state["place"] is HOME else HOME
        place()
    look()
    view.resize(768, 1024)
    view.setTitle(os.path.basename(app_dir) + "  (H: tile or full screen)")
    view.show()
    if pictures:
        os.makedirs(pictures, exist_ok=True)

        def shoot():
            view.grabWindow().save(os.path.join(pictures, "home.png"))
            turn()
            QTimer.singleShot(300, lambda: (view.grabWindow().save(os.path.join(pictures, "full.png")), app.quit()))
        QTimer.singleShot(500, shoot)
        app.exec()
        return view.rootObject() is not None
    QShortcut(QKeySequence("H"), view).activated.connect(turn)
    t = QTimer()
    t.timeout.connect(look)
    t.start(500)
    app.exec()
