import QtQuick
import Ium

// Corium's window: the modules it runs, and its settings
Item {
    id: root
    readonly property var t: i18n.t
    readonly property var c: theme.colors
    property bool fromBottom: true               // the card grows from the tray
    property string panel: ""                    // "" or "settings"
    property bool active: false
    property real shown: 0

    function faded(hex, a) { const q = Qt.color(hex); return Qt.rgba(q.r, q.g, q.b, a) }

    // --- called by the window ---
    function prepare() { closing.stop(); shown = 0; panel = ""; active = true; forceActiveFocus(); opening.restart() }
    function dismiss() { if (!active) return; active = false; opening.stop(); closing.restart() }
    function focusLost() { if (active && shown > 0.5) dismiss() }

    NumberAnimation { id: opening; target: root; property: "shown"; to: 1; duration: 420; easing.type: Easing.OutQuint }
    SequentialAnimation {
        id: closing
        NumberAnimation { target: root; property: "shown"; to: 0; duration: 180; easing.type: Easing.InCubic }
        ScriptAction { script: corium.closed() }
    }

    MouseArea { anchors.fill: parent; onClicked: root.dismiss() }
    Rectangle {
        id: card
        objectName: "card"
        readonly property real wanted: (root.panel ? options.height : body.height) + 32
        width: root.width - 24; height: Math.min(root.height - 24, wanted)
        x: 12; y: root.fromBottom ? root.height - height - 12 + (1 - root.shown) * 30 : 12 - (1 - root.shown) * 30
        opacity: Math.min(1, root.shown * 1.4); scale: 0.93 + 0.07 * root.shown; transformOrigin: root.fromBottom ? Item.Bottom : Item.Top
        radius: 26; border { width: 1; color: root.c.border }
        gradient: Gradient {
            GradientStop { position: 0; color: Qt.tint(root.c.base, root.faded(root.c.accent, 0.12)) }
            GradientStop { position: 0.5; color: root.c.base }
        }
        MouseArea { anchors.fill: parent; onClicked: root.forceActiveFocus() }

        // --- MODULES ---
        Column {
            id: body
            x: 16; y: 16; width: parent.width - 32; spacing: 10
            opacity: root.panel ? 0 : 1; visible: opacity > 0
            Behavior on opacity { NumberAnimation { duration: 160 } }

            Item {
                id: head
                width: parent.width; height: 34
                Label { x: 4; anchors.verticalCenter: parent.verticalCenter; text: system.name; font { pixelSize: 21; weight: Font.Bold } }
                Pill { objectName: "settingsButton"; icon: "settings"; implicitHeight: 32; anchors.right: parent.right; onClicked: root.panel = "settings" }
            }
            Label { id: modulesLabel; x: 4; dim: true; text: root.t.modules }
            Label {
                id: noModules
                x: 4; width: parent.width - 8; visible: modules.entries.length === 0
                wrapMode: Text.Wrap; color: root.c.muted; text: root.t.no_modules
            }
            Flickable {  // the modules; scrolls once there are more than the screen holds
                id: list
                objectName: "moduleList"
                readonly property real room: root.height - 24 - 32 - head.height - modulesLabel.height - 2 * body.spacing
                                             - (noModules.visible ? noModules.height + body.spacing : 0)
                width: parent.width; height: Math.min(rows.height, Math.max(120, room))
                contentHeight: rows.height; clip: contentHeight > height + 1
                interactive: contentHeight > height + 1; boundsBehavior: Flickable.StopAtBounds
                Column {
                    id: rows
                    width: parent.width; spacing: 8
                    Repeater {
                        model: modules.entries
                        Rectangle {
                            required property var modelData
                            objectName: "module_" + modelData.id
                            width: rows.width; height: 56; radius: 18
                            color: root.faded(root.c.surface, 0.85)
                            Column {
                                anchors { left: parent.left; leftMargin: 16; right: toggle.left; rightMargin: 12; verticalCenter: parent.verticalCenter }
                                spacing: 2
                                Label { text: modelData.name + "  " + modelData.version }
                                Label {
                                    width: parent.width; dim: true; elide: Text.ElideRight
                                    color: modelData.state === "broken" ? root.c.accent2 : root.c.muted
                                    text: root.t["state_" + modelData.state] || modelData.state
                                }
                            }
                            Switch {
                                id: toggle
                                anchors { right: parent.right; rightMargin: 16; verticalCenter: parent.verticalCenter }
                                on: modelData.on
                                onToggled: on => modules.setOn(modelData.id, on)
                            }
                        }
                    }
                }
                Rectangle {  // more below
                    parent: list; anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
                    height: 48; radius: 18
                    opacity: list.interactive && !list.atYEnd ? 1 : 0; visible: opacity > 0
                    Behavior on opacity { NumberAnimation { duration: 180 } }
                    gradient: Gradient { GradientStop { position: 0; color: root.faded(root.c.base, 0) } GradientStop { position: 1; color: root.c.base } }
                }
            }
        }

        // --- SETTINGS ---
        Loader {
            id: options
            active: root.panel !== "" || opacity > 0
            x: 16; y: 16; width: parent.width - 32
            opacity: root.panel ? 1 : 0; visible: opacity > 0
            Behavior on opacity { NumberAnimation { duration: 200 } }
            sourceComponent: Column {
                spacing: 22
                Item {
                    width: parent.width; height: 34
                    Pill { objectName: "backButton"; icon: "back"; implicitHeight: 32; onClicked: { root.panel = ""; root.forceActiveFocus() } }
                    Label { x: 46; anchors.verticalCenter: parent.verticalCenter; text: root.t.settings; font { pixelSize: 21; weight: Font.Bold } }
                }
                Column {
                    width: parent.width; spacing: 6
                    Item {
                        width: parent.width; height: 26
                        Label { anchors.verticalCenter: parent.verticalCenter; text: root.t.bar }
                        Switch { objectName: "barSwitch"; anchors.right: parent.right; on: settings.values.bar; onToggled: on => settings.write("bar", on) }
                    }
                    Label { dim: true; width: parent.width; wrapMode: Text.Wrap; text: root.t.bar_hint }
                }
                GeneralSettings { width: parent.width }
            }
        }
    }
    focus: true
    Keys.onEscapePressed: { if (panel) { panel = ""; forceActiveFocus() } else dismiss() }
}
