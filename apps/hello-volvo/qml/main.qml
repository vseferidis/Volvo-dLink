// The whole screen of the car, see-through. Draw only inside `place`. The unit's Qt is 5.1:
// import QtQuick 2.0 only, no QtQuick.Controls, no `let`, `const` or arrow functions.
import QtQuick 2.0

Item {
    id: screen
    width: 768; height: 1024

    // set by the car's side (host/shell.cpp): never write these numbers into the page
    property int safeX: 0
    property int safeY: 0
    property int safeWidth: 0
    property int safeHeight: 0
    property int freeY: 0                 // below the car's own bar
    property int layoutState: 0           // 3: a tile on the home screen, 4: full screen

    property int taps: 0
    property string clock: ""

    Timer {
        interval: 1000; running: true; repeat: true; triggeredOnStart: true
        onTriggered: screen.clock = Qt.formatTime(new Date(), "hh:mm")
    }
    Component.onCompleted: console.log("Hello Volvo is up")      // console.log shows on the Mac, in `sensus dev`

    Rectangle {                           // the background, also behind the car's own bar
        x: screen.safeX; y: screen.safeY; width: screen.safeWidth; height: screen.safeHeight
        color: "#12171c"
    }

    Item {
        id: place
        x: screen.safeX + 32; width: screen.safeWidth - 64
        y: screen.freeY + 28; height: screen.safeY + screen.safeHeight - screen.freeY - 56

        Text { id: title; text: "Hello Volvo"; color: "white"; font.pixelSize: 40 }
        Text { anchors.right: parent.right; anchors.baseline: title.baseline; text: screen.clock; color: "#9fb0bf"; font.pixelSize: 32 }

        Rectangle {
            anchors.top: title.bottom; anchors.topMargin: 32
            width: parent.width; height: 120; radius: 10
            color: touch.pressed ? "#2f7fc4" : "#1f6aa8"
            Text { anchors.centerIn: parent; color: "white"; font.pixelSize: 30; text: screen.taps ? "Tapped " + screen.taps + (screen.taps === 1 ? " time" : " times") : "Tap me" }
            MouseArea {
                id: touch; anchors.fill: parent
                onClicked: { screen.taps += 1; console.log("tapped", screen.taps) }
            }
        }
    }
}
