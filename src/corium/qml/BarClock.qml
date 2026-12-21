import QtQuick
import Ium

// Corium's own bar piece: the day and the time
Item {
    id: clock
    property date now: new Date()
    readonly property var locale: Qt.locale(i18n.language === "tr" ? "tr_TR" : "en_GB")

    implicitWidth: label.implicitWidth + 16
    height: bar.height
    Timer { interval: 1000; running: true; repeat: true; onTriggered: clock.now = new Date() }
    Label {
        id: label
        anchors.centerIn: parent
        text: clock.now.toLocaleString(clock.locale, "ddd d MMM   HH:mm")
    }
    MouseArea {
        anchors.fill: parent
        cursorShape: Qt.PointingHandCursor
        onClicked: {
            const p = clock.mapToGlobal(0, 0)
            module.open("show", p.x, p.y, clock.width, clock.height)
        }
    }
}
