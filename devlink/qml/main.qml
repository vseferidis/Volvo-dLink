// Dev Link's page. src/link.c sets the properties below.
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

    property string status: "Starting"
    property string detail: ""
    property string last: ""
    property string address: ""
    property string wrong: ""
    property int online: 0
    property int percent: -1
    property int paused: 0
    signal asked(string what, string value)

    property bool typing: false
    property string typed: ""

    function press(key) {
        if (key === "<") typed = typed.substring(0, typed.length - 1)
        else if (typed.length < 15) typed += key
        wrong = ""
    }

    Rectangle {
        x: screen.safeX; y: screen.safeY; width: screen.safeWidth; height: screen.safeHeight
        color: "#12171c"
        MouseArea { anchors.fill: parent }
    }

    Item {
        id: place
        x: screen.safeX + 32; width: screen.safeWidth - 64
        y: screen.freeY + 24; height: screen.safeY + screen.safeHeight - screen.freeY - 48

        Item {                                    // the state
            anchors.fill: parent
            visible: !screen.typing

            Rectangle { id: lamp; width: 22; height: 22; radius: 11; y: 14; color: screen.online ? "#4cc38a" : screen.paused ? "#6b7885" : "#e0a340" }
            Text { id: head; anchors.left: lamp.right; anchors.leftMargin: 16; anchors.right: parent.right; text: screen.status; color: "white"; font.pixelSize: 38; elide: Text.ElideRight }
            Text { id: more; anchors.top: head.bottom; anchors.topMargin: 10; width: parent.width; height: 68; text: screen.detail; textFormat: Text.PlainText; color: "#b4c1cd"; font.pixelSize: 25; wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight }

            Rectangle {
                id: bar
                anchors.top: more.bottom; anchors.topMargin: 14; width: parent.width; height: 10; radius: 5
                color: "#27313b"; opacity: screen.percent >= 0 ? 1 : 0
                Rectangle { width: parent.width * Math.max(0, screen.percent) / 100; height: parent.height; radius: 5; color: "#4a9be8" }
            }
            Text { anchors.top: bar.bottom; anchors.topMargin: 14; width: parent.width; text: screen.last === "" ? "" : "Last installed: " + screen.last; textFormat: Text.PlainText; color: "#b4c1cd"; font.pixelSize: 23; elide: Text.ElideRight }

            Row {
                anchors.bottom: parent.bottom; spacing: 16
                Rectangle {
                    objectName: "pause"
                    width: (place.width - 16) / 2; height: 84; radius: 10; color: a.pressed ? "#3a4753" : "#27313b"
                    Text { anchors.centerIn: parent; text: screen.paused ? "Go on" : "Pause"; color: "white"; font.pixelSize: 27 }
                    MouseArea { id: a; anchors.fill: parent; onClicked: screen.asked("pause", "") }
                }
                Rectangle {
                    objectName: "address"
                    width: (place.width - 16) / 2; height: 84; radius: 10; color: b.pressed ? "#3a4753" : "#27313b"
                    Text { anchors.centerIn: parent; text: screen.address === "" ? "Mac's address" : "Mac: " + screen.address; color: "white"; font.pixelSize: 27 }
                    MouseArea { id: b; anchors.fill: parent; onClicked: { screen.typed = screen.address; screen.wrong = ""; screen.typing = true } }
                }
            }
        }

        Item {                                    // typing the Mac's address
            anchors.fill: parent
            visible: screen.typing

            Text { id: field; text: screen.typed === "" ? "Address of the Mac" : screen.typed; color: screen.typed === "" ? "#7f8d9a" : "white"; font.pixelSize: 34 }
            Text { anchors.top: field.bottom; anchors.topMargin: 2; text: screen.wrong !== "" ? screen.wrong : "./sensus dev shows it"; color: screen.wrong !== "" ? "#ff9d8a" : "#b4c1cd"; font.pixelSize: 22 }

            Grid {
                id: keys
                anchors.bottom: parent.bottom; columns: 6; spacing: 10
                property real cell: (place.width - 50) / 6
                Repeater {
                    model: ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0", ".", "<"]
                    Rectangle {
                        objectName: "key" + modelData
                        width: keys.cell; height: 76; radius: 10; color: k.pressed ? "#3a4753" : "#27313b"
                        Text { anchors.centerIn: parent; text: modelData === "<" ? "Del" : modelData; color: "white"; font.pixelSize: 30 }
                        MouseArea { id: k; anchors.fill: parent; onClicked: screen.press(modelData) }
                    }
                }
                Rectangle {
                    objectName: "cancel"
                    width: keys.cell; height: 76; radius: 10; color: c.pressed ? "#3a4753" : "#27313b"
                    Text { anchors.centerIn: parent; text: "Back"; color: "white"; font.pixelSize: 26 }
                    MouseArea { id: c; anchors.fill: parent; onClicked: screen.typing = false }
                }
                Rectangle {
                    objectName: "connect"
                    width: keys.cell; height: 76; radius: 10; color: d.pressed ? "#2f7fc4" : "#1f6aa8"
                    Text { anchors.centerIn: parent; text: "Use"; color: "white"; font.pixelSize: 26 }
                    MouseArea { id: d; anchors.fill: parent; onClicked: { screen.asked("address", screen.typed); if (screen.wrong === "") screen.typing = false } }
                }
            }
        }
    }
}
