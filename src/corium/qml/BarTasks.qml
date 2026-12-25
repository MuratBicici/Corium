import QtQuick
import Ium

// Corium's own bar piece: the open windows and the pinned apps, as on the Windows taskbar.
// Left click brings a window to the front, puts the front one down, or starts a pinned app.
// Right click: pin, new window, close. Dragging an icon moves it, and its app keeps the place.
Row {
    id: tasksPiece
    objectName: "tasks"
    height: bar.height
    readonly property var c: theme.colors
    // An icon's place: 30 wide, less when there are so many that they would run into the middle of the bar
    readonly property real room: {
        const left = Window.window && Window.window.leftRoom
        if (left === undefined || left <= 0 || !parent) return Infinity  // the bar is not laid out yet
        let others = 0
        for (const piece of parent.children) if (piece !== tasksPiece && piece.visible) others += piece.width + 4
        return left - others
    }
    readonly property int slot: Math.max(19, Math.min(30, Math.floor(room / Math.max(1, icons.count))))
    width: Math.min(implicitWidth, Math.max(slot, room))
    clip: implicitWidth > width + 0.5
    // The icons of the start are simply there; those that come and go later grow and fold away. Without this the first moments, when
    // the modules start one after another, would be spent on drawing the growing icons
    property bool lively: false
    Timer { interval: 1500; running: true; onTriggered: tasksPiece.lively = true }
    // While icons are being rearranged, one that changes place slides there from where it was
    readonly property bool arranging: tasks.dragging || settle.running
    Timer { id: settle; interval: 400 }  // the last moves after letting go

    Repeater {
        id: icons
        model: tasks
        delegate: Item {
            id: task
            objectName: "task"
            required property string uid
            required property string title
            required property string icon
            required property bool active
            required property bool leaving
            required property bool running
            property bool shown: false
            property real slide: 0      // drawn this far from its place, coming back to 0
            property real lastX: NaN
            Component.onCompleted: { shown = true; lastX = x }

            // Comes in and folds away by its width, so the capsule follows it
            width: shown && !leaving ? tasksPiece.slot : 0
            height: tasksPiece.height
            clip: width < tasksPiece.slot - 0.5
            z: mouse.dragging ? 2 : slide !== 0 ? 1 : 0
            Behavior on width { enabled: tasksPiece.lively; NumberAnimation { duration: 220; easing.type: Easing.OutCubic } }

            // The row puts it in its new place at once; it is drawn where it was and slides over
            onXChanged: {
                if (tasksPiece.arranging && !mouse.dragging && !isNaN(lastX) && shown && !leaving) {
                    slide += lastX - x
                    back.restart()
                }
                lastX = x
            }
            NumberAnimation { id: back; target: task; property: "slide"; to: 0; duration: 200; easing.type: Easing.OutCubic }

            Item {
                anchors.fill: parent
                // A dragged icon stays under the pointer, inside the piece
                transform: Translate {
                    x: mouse.dragging ? Math.max(0, Math.min(mouse.pointerX - mouse.startX, tasksPiece.width - tasksPiece.slot)) - task.x : task.slide
                }
                Rectangle {
                    anchors.centerIn: parent
                    width: Math.min(26, tasksPiece.slot - 2); height: 24; radius: 8
                    color: tasksPiece.c.accent
                    opacity: mouse.dragging ? 0.16 : task.active ? 0.22 : hover.hovered && !tasksPiece.arranging ? 0.12 : 0
                    Behavior on opacity { NumberAnimation { duration: 140 } }
                }
                Crisp {
                    anchors.centerIn: parent
                    size: 16
                    source: task.icon
                    opacity: task.leaving ? 0 : 1
                    scale: mouse.dragging ? 1.12 : mouse.pressed ? 0.85 : 1
                    Behavior on opacity { NumberAnimation { duration: 160 } }
                    Behavior on scale { NumberAnimation { duration: 120; easing.type: Easing.OutCubic } }
                }
                Rectangle {  // a running window; wider for the front one, none for a pinned app that is closed
                    anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: 2 }
                    height: 2; radius: 1
                    width: !task.running || mouse.dragging ? 0 : task.active ? 10 : 4
                    color: task.active ? tasksPiece.c.accent : tasksPiece.c.muted
                    Behavior on width { NumberAnimation { duration: 180; easing.type: Easing.OutCubic } }
                }
            }

            HoverHandler {
                id: hover
                onHoveredChanged: {
                    if (hovered && !tasksPiece.arranging) {
                        const p = task.mapToGlobal(0, task.height + 6)
                        tasks.tip(task.title, p.x, p.y)
                    } else {
                        tasks.tip("", 0, 0)
                    }
                }
            }
            MouseArea {
                id: mouse
                property real startX: 0     // where in the icon it was taken
                property real pointerX: 0   // the pointer, in the piece
                property bool dragging: false
                property bool dragged: false
                anchors.fill: parent
                enabled: !task.leaving
                preventStealing: true
                acceptedButtons: Qt.LeftButton | Qt.RightButton
                cursorShape: dragging ? Qt.ClosedHandCursor : Qt.PointingHandCursor
                onPressed: event => { startX = event.x; dragged = false }
                onPositionChanged: event => {
                    if (!(event.buttons & Qt.LeftButton))
                        return
                    pointerX = mapToItem(tasksPiece, event.x, 0).x
                    if (!dragging && Math.abs(event.x - startX) > 6) {
                        dragging = true
                        tasks.tip("", 0, 0)
                    }
                    if (!dragging)
                        return
                    // It changes place when its middle is well inside a neighbour's place, so it does not flicker on the line
                    const middle = Math.max(0, Math.min(pointerX - startX, tasksPiece.width - tasksPiece.slot)) + tasksPiece.slot / 2
                    if (Math.abs(middle - (task.x + tasksPiece.slot / 2)) > tasksPiece.slot / 2 + 4)
                        tasks.drag(task.uid, Math.floor(middle / tasksPiece.slot))
                }
                onReleased: {
                    if (!dragging)
                        return
                    // From under the pointer back into its place
                    task.slide = Math.max(0, Math.min(pointerX - startX, tasksPiece.width - tasksPiece.slot)) - task.x
                    dragging = false
                    dragged = true
                    back.restart()
                    settle.restart()
                    tasks.drop()
                }
                onClicked: event => {
                    if (dragged)
                        return
                    tasks.tip("", 0, 0)
                    if (event.button === Qt.RightButton)
                        tasks.menu(task.uid)
                    else
                        tasks.toggle(task.uid)
                }
            }
        }
    }
}
