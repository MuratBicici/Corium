import QtQuick
import Ium

// Corium's window: the modules it runs with the way to their settings, and its own settings: the bar, the look and the updates of them all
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
        readonly property real wanted: (root.panel ? options.wanted : body.height) + 32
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
                Pill { id: gear; objectName: "settingsButton"; icon: "settings"; implicitHeight: 32; anchors.right: parent.right; onClicked: root.panel = "settings" }
                Pill {  // something to decide about; an update that installs itself needs no word
                    objectName: "updatesButton"
                    readonly property int waiting: system.updates.entries.filter(e => ["available", "setup"].indexOf(e.state) >= 0).length
                    visible: waiting > 0; strong: true; implicitHeight: 32; side: 13
                    anchors { right: gear.left; rightMargin: 8 }
                    text: root.t.updates_waiting.replace("{n}", waiting); onClicked: root.panel = "settings"
                }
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
                                anchors { left: parent.left; leftMargin: 16; right: own.visible ? own.left : toggle.left; rightMargin: 12; verticalCenter: parent.verticalCenter }
                                spacing: 2
                                Label { text: modelData.name + "  " + modelData.version }
                                Label {
                                    width: parent.width; dim: true; elide: Text.ElideRight
                                    color: modelData.state === "broken" ? root.c.accent2 : root.c.muted
                                    text: root.t["state_" + modelData.state] || modelData.state
                                }
                            }
                            Pill {  // the module's own settings
                                id: own
                                objectName: "settings_" + modelData.id
                                visible: modelData.settings; icon: "settings"; implicitHeight: 32
                                anchors { right: toggle.left; rightMargin: 12; verticalCenter: parent.verticalCenter }
                                onClicked: { const p = own.mapToGlobal(0, 0); modules.open(modelData.id, "settings", p.x, p.y, own.width, own.height) }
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
        SettingsPage {
            id: options
            objectName: "settingsPage"
            x: 16; y: 16; width: parent.width - 32; height: parent.height - 32
            opacity: root.panel ? 1 : 0; visible: opacity > 0
            Behavior on opacity { NumberAnimation { duration: 200 } }
            onBack: { root.panel = ""; root.forceActiveFocus() }
            SettingsGroup {
                title: root.t.bar
                SettingSwitch { key: "bar"; text: root.t.bar_show; hint: root.t.bar_hint }
                SettingSwitch { key: "strip"; enabled: settings.values.bar; text: root.t.strip; hint: root.t.strip_hint }
            }
        }
    }
    focus: true
    Keys.onEscapePressed: { if (panel) { panel = ""; forceActiveFocus() } else dismiss() }
}
