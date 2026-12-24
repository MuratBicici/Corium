import QtQuick
import Ium

// Corium's own button, at the start of the bar: opens Corium's window under it
Item {
    id: button
    objectName: "coriumButton"
    readonly property color ink: hover.hovered ? theme.colors.accent : theme.colors.text
    readonly property string inkText: String(Qt.rgba(ink.r, ink.g, ink.b, 1))
    implicitWidth: 30
    height: bar.height
    HoverHandler { id: hover }
    Crisp {
        anchors.centerIn: parent
        size: 18
        // Corium's mark as SVG: a centre and three modules on a ring
        source: "data:image/svg+xml;utf8," + encodeURIComponent(
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
            + '<circle cx="12" cy="13" r="7.2" fill="none" stroke="' + button.inkText + '" stroke-opacity="0.35" stroke-width="1.6"/>'
            + '<circle cx="12" cy="13" r="3.6" fill="' + button.inkText + '"/>'
            + '<circle cx="12" cy="5.8" r="2.3" fill="' + button.inkText + '"/>'
            + '<circle cx="5.8" cy="16.6" r="2.3" fill="' + button.inkText + '"/>'
            + '<circle cx="18.2" cy="16.6" r="2.3" fill="' + button.inkText + '"/></svg>')
        scale: mouse.pressed ? 0.88 : 1
        Behavior on scale { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
    }
    MouseArea {
        id: mouse
        anchors.fill: parent
        cursorShape: Qt.PointingHandCursor
        onClicked: {
            const p = button.mapToGlobal(0, 0)
            module.open("show", p.x, p.y, button.width, button.height)
        }
    }
}
