// Shown when main.qml cannot be loaded, so that a mistake in it is a sentence and not a black tile. Only the plainest items here.
import QtQuick 2.0

Item {
    id: screen
    width: 768; height: 1024
    property int safeX: 0
    property int safeY: 0
    property int safeWidth: 0
    property int safeHeight: 0
    property int freeY: 0
    property int layoutState: 0
    signal asked(string what, string value)

    Rectangle { x: screen.safeX; y: screen.safeY; width: screen.safeWidth; height: screen.safeHeight; color: "#12171c" }
    Text {
        x: screen.safeX + 32; y: screen.freeY + 32; width: screen.safeWidth - 64
        wrapMode: Text.WordWrap; color: "white"; font.pixelSize: 28
        text: "This app's page has a mistake and could not be loaded. The reason is in its log on the Mac."
    }
}
