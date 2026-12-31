import QtQuick
import Ium

// The bar window: see-through, with three capsules. Corium puts the modules' pieces into the rows;
// a capsule without pieces folds away. When a window leans against the bar (strip.py), the gaps between the
// capsules fill with the theme's colour, growing out of the capsules, and a light runs along the bottom.
// The pieces of the left and the right capsule can be pulled to another place (BarMover.qml).
Window {
    id: bar
    readonly property Item left: leftCapsule.row
    readonly property Item center: centerCapsule.row
    readonly property Item right: rightCapsule.row
    readonly property Item movement: mover   // for bar.py
    property real over: 0   // how much of the window lies beyond the right edge of the screen (bar.py, `whole`)
    readonly property var c: theme.colors
    // How wide the left capsule's pieces may be together before they run into the middle one (BarTasks gets narrower)
    readonly property real leftRoom: (centerCapsule.used ? centerCapsule.x : rightCapsule.used ? rightCapsule.x : capsules.width) - 12 - 12

    function faded(hex, a) { const q = Qt.color(hex); return Qt.rgba(q.r, q.g, q.b, a) }

    // A picture of one piece, for the place kept for it at the next start (bar.py)
    function still(piece, file) { piece.grabToImage(shot => shot.saveToFile(file)) }

    // ----- the strip -----
    property bool filled: false     // set by Corium
    property bool instant: false    // the first look: no animation
    property real fill: 0           // 0 empty, 1 full
    property real light: 0          // the light along the bottom, left to right, while it fills
    onFilledChanged: {
        lightRun.stop(); lightSoon.stop(); light = 0
        fillRun.stop()
        if (instant) { fill = filled ? 1 : 0; return }
        strip.tohum = Math.random() * 50
        fillRun.to = filled ? 1 : 0
        fillRun.duration = Math.max(80, 520 * Math.abs(fillRun.to - fill))
        fillRun.start()
        if (filled) { lightSoon.interval = fillRun.duration * 0.55; lightSoon.start() }
    }
    NumberAnimation { id: fillRun; target: bar; property: "fill"; easing.type: Easing.InOutCubic }
    Timer { id: lightSoon; onTriggered: lightRun.restart() }   // the light sets off while the gaps are still filling
    NumberAnimation { id: lightRun; target: bar; property: "light"; from: 0; to: 1; duration: 620; easing.type: Easing.InOutSine; onFinished: bar.light = 0 }
    readonly property bool moving: fillRun.running || lightSoon.running || lightRun.running

    // Not focusable: a click on the bar leaves the focus where it was
    flags: Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
    color: "transparent"
    visible: false
    title: "Corium"

    component Capsule: Rectangle {
        id: capsule
        property bool fixed: false   // its pieces cannot be moved
        readonly property bool holding: mover.held !== null && mover.held.parent === row
        readonly property alias row: row
        readonly property bool used: row.implicitWidth > 0
        objectName: "capsule"
        height: 28; radius: 14
        width: used ? row.implicitWidth + 12 : 0
        visible: width > 0.5 || mover.held !== null   // the hand may have taken the last piece out: the press belongs to this capsule
        clip: !mover.busy
        z: holding ? 1 : 0
        color: bar.faded(hover.hovered ? bar.c.hover : bar.c.surface, 0.92)
        border { width: 1; color: bar.faded(bar.c.border, 0.7) }
        // No animation of its own: a piece that grows animates itself, and the capsule follows it frame by frame.
        // Two animations on the same width made the capsule lag behind its content.
        // Only while a piece is moved: there the pieces slide with the same time and curve, so the edge stays with them
        Behavior on width { enabled: mover.busy; NumberAnimation { duration: mover.time; easing.type: Easing.OutCubic } }
        Behavior on color { ColorAnimation { duration: 160 } }
        HoverHandler { id: hover }
        DragHandler {
            enabled: !capsule.fixed
            target: null
            acceptedButtons: Qt.LeftButton
            dragThreshold: 6
            yAxis.enabled: false   // a click that slips up or down stays a click
            grabPermissions: PointerHandler.CanTakeOverFromItems | PointerHandler.CanTakeOverFromHandlersOfDifferentType | PointerHandler.ApprovesTakeOverByAnything
            cursorShape: mover.held !== null ? Qt.ClosedHandCursor : undefined
            onActiveChanged: active ? mover.take(capsule, mover.mapFromItem(null, centroid.scenePressPosition).x) : mover.drop()
            onCentroidChanged: if (active) mover.follow(mover.mapFromItem(null, centroid.scenePosition).x)
        }
        Row { id: row; x: 6; height: parent.height; spacing: 4 }
    }

    Rectangle {   // the strip at rest: plain, so nothing is drawn again and again
        objectName: "strip"
        anchors.fill: parent
        color: bar.c.base
        visible: strip.broken ? bar.fill > 0 : bar.fill >= 1 && !bar.moving   // without the shader it simply fades
        opacity: strip.broken ? bar.fill : 1
    }
    ShaderEffect {   // filling and emptying: the gallery's strip shader (strip/strip.frag); only while it moves
        id: strip
        readonly property bool broken: status === ShaderEffect.Error
        anchors.fill: parent
        visible: bar.moving && !broken && (bar.fill > 0 || bar.light > 0)
        property real t: bar.fill
        property real isik: bar.light
        property real tohum: 3
        property color zemin: bar.c.base
        property color vurgu: bar.c.accent
        property color vurgu2: bar.c.accent2
        property size boyut: Qt.size(width, height)
        property vector2d dikey: Qt.vector2d(capsules.y + leftCapsule.y, capsules.y + leftCapsule.y + leftCapsule.height)
        property vector4d k1: Qt.vector4d(capsules.x + leftCapsule.x, capsules.x + leftCapsule.x + leftCapsule.width,
                                          capsules.x + centerCapsule.x, capsules.x + centerCapsule.x + centerCapsule.width)
        property vector4d k2: Qt.vector4d(capsules.x + rightCapsule.x, capsules.x + rightCapsule.x + rightCapsule.width, 0, 0)
        fragmentShader: Qt.resolvedUrl("strip/strip.qsb")
    }

    // Around the new year (lights.py): a string of lights from the side of one capsule to the side of the next
    component Rope: Lights {
        property Item from
        property Item to
        rope: true; room: from.used && to.used && width > 70
        x: capsules.x + from.x + from.width - 3.3; width: Math.max(0, to.x - from.x - from.width + 6.6)   // where the round sides are at this height
        y: capsules.y + from.y + 5; height: 27
        sag: Math.min(10, width * 0.05)
    }
    Rope { id: rope; from: leftCapsule; to: centerCapsule.used ? centerCapsule : rightCapsule }
    Rope { from: centerCapsule; to: rightCapsule; leader: rope }

    Item {
        id: capsules
        anchors { fill: parent; topMargin: 4; bottomMargin: 4; leftMargin: 10; rightMargin: 10 + bar.over }
        Capsule { id: leftCapsule; anchors { left: parent.left; verticalCenter: parent.verticalCenter } }
        Capsule { id: centerCapsule; fixed: true; anchors.centerIn: parent }
        Capsule { id: rightCapsule; anchors { right: parent.right; verticalCenter: parent.verticalCenter } }
        BarMover { id: mover; anchors.fill: parent; leftSide: leftCapsule; rightSide: rightCapsule }
    }
}
