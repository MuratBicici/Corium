import QtQuick
import Ium

// Corium's window: the modules it runs with the way to their settings, adding and removing modules, and its own settings: the bar, the look
// and the updates of them all
Item {
    id: root
    readonly property var t: i18n.t
    readonly property var c: theme.colors
    property bool fromBottom: true               // the card grows from the tray
    property string panel: ""                    // "", "settings" or "add"
    property bool active: false
    property real shown: 0

    function faded(hex, a) { const q = Qt.color(hex); return Qt.rgba(q.r, q.g, q.b, a) }

    function room(bytes) { return bytes > 0 ? Math.round(bytes / 1048576) + " MB" : "…" }

    // Something to say above the modules, with what can be done about it
    component Word: Rectangle {
        id: word
        property string text: ""
        property string yes: ""
        property string no: ""
        signal agreed()
        signal declined()
        width: parent ? parent.width : 0; height: said.height + 28; radius: 18
        color: Qt.tint(root.c.surface, root.faded(root.c.accent, 0.16))
        Column {
            id: said
            x: 16; y: 14; width: parent.width - 32; spacing: 10
            Label { width: parent.width; wrapMode: Text.Wrap; text: word.text }
            Flow {
                width: parent.width; spacing: 8; visible: word.yes !== "" || word.no !== ""
                Pill { objectName: word.objectName + "_yes"; visible: text !== ""; implicitHeight: 32; side: 14; strong: true; text: word.yes; onClicked: word.agreed() }
                Pill { objectName: word.objectName + "_no"; visible: text !== ""; implicitHeight: 32; side: 14; text: word.no; onClicked: word.declined() }
            }
        }
    }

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
        readonly property real wanted: (root.panel === "add" ? adding.wanted : root.panel ? options.wanted : body.height) + 32
        width: root.width - 24; height: Math.min(root.height - 20, wanted)
        x: 12; y: root.fromBottom ? root.height - height - 8 + (1 - root.shown) * 30 : 8 - (1 - root.shown) * 30
        Behavior on height { enabled: root.shown === 1; NumberAnimation { duration: 260; easing.type: Easing.OutCubic } }
        opacity: Math.min(1, root.shown * 1.4); scale: 0.93 + 0.07 * root.shown; transformOrigin: root.fromBottom ? Item.Bottom : Item.Top
        radius: 26; border { width: 1; color: root.c.border }
        gradient: Gradient {
            GradientStop { position: 0; color: Qt.tint(root.c.base, root.faded(root.c.accent, theme.light ? 0.035 : 0.12)) }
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
            Column {
                id: words
                readonly property var apart: modules.apart
                width: parent.width; spacing: 8
                visible: corium.came.length > 0 || apart.moving !== "" || apart.stuck.length > 0 || apart.names.length > 0
                Word {
                    objectName: "came"
                    visible: corium.came.length > 0; text: root.t.came.replace("{names}", corium.came.join(", "))
                    yes: settings.values.bar ? "" : root.t.came_bar; no: root.t.came_ok
                    onAgreed: { settings.write("bar", true); corium.greeted() }
                    onDeclined: corium.greeted()
                }
                Word { objectName: "moving"; visible: words.apart.moving !== ""; text: root.t.apart_moving.replace("{name}", words.apart.moving) }
                Word {
                    objectName: "stuck"
                    visible: words.apart.stuck.length > 0 && !words.apart.moving; text: root.t.apart_stuck.replace("{names}", words.apart.stuck.join(", "))
                    no: root.t.came_ok; onDeclined: modules.seen()
                }
                Word {
                    objectName: "apart"
                    visible: words.apart.names.length > 0 && !words.apart.moving
                    text: root.t.apart.replace("{names}", words.apart.names.join(", ")).replace("{size}", root.room(words.apart.size))
                    yes: root.t.apart_go; no: root.t.apart_keep
                    onAgreed: modules.moveIn(); onDeclined: modules.keepApart()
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
                readonly property real room: root.height - 20 - 32 - head.height - modulesLabel.height - addButton.height - 3 * body.spacing
                                             - (words.visible ? words.height + body.spacing : 0)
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
                            color: root.faded(press.containsMouse ? root.c.hover : root.c.surface, 0.85)
                            Behavior on color { ColorAnimation { duration: 140 } }
                            MouseArea {
                                id: press
                                anchors.fill: parent; enabled: modelData.state === "hosted"; hoverEnabled: true
                                cursorShape: Qt.PointingHandCursor; onClicked: modules.open(modelData.id, "show")
                            }
                            Column {
                                anchors { left: parent.left; leftMargin: 16; right: own.visible ? own.left : take.visible ? take.left : toggle.left; rightMargin: 12; verticalCenter: parent.verticalCenter }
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
                            Pill {  // it runs on its own: in here with it
                                id: take
                                objectName: "take_" + modelData.id
                                visible: modelData.state === "alone"; text: root.t.take; implicitHeight: 32; side: 13
                                anchors { right: toggle.left; rightMargin: 12; verticalCenter: parent.verticalCenter }
                                onClicked: modules.take(modelData.id)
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
                Edges { parent: list; x: 0; y: 0; flick: list; depth: 48 }  // inside: the column would give it a place of its own
            }
            Row {
                anchors.horizontalCenter: parent.horizontalCenter; spacing: 8
                Pill { id: addButton; objectName: "addButton"; icon: "plus"; text: root.t.add; implicitHeight: 38; onClicked: root.panel = "add" }
                Pill { objectName: "quitButton"; text: root.t.tray_quit; implicitHeight: 38; onClicked: corium.leave() }
            }
        }

        // --- ADDING AND REMOVING MODULES ---
        SettingsPage {
            id: adding
            objectName: "addPage"
            x: 16; y: 16; width: parent.width - 32; height: parent.height - 32; shared: false; title: root.t.add_title
            opacity: root.panel === "add" ? 1 : 0; visible: opacity > 0
            Behavior on opacity { NumberAnimation { duration: 200 } }
            onBack: { root.panel = ""; root.forceActiveFocus() }
            Label { x: 4; width: parent.width - 8; wrapMode: Text.Wrap; dim: true; text: root.t.add_hint }
            Column {
                width: parent.width; spacing: 8
                Repeater {
                    model: catalog.entries
                    Rectangle {
                        id: offerRow
                        required property var modelData
                        readonly property string state_: modelData.state
                        readonly property string what: ["failed", "unpublished", "newer"].indexOf(state_) >= 0 ? "again" : state_
                        objectName: "catalog_" + modelData.id
                        width: parent.width; height: about.height + 24; radius: 18; color: root.faded(root.c.surface, 0.85)
                        Column {
                            id: about
                            anchors { left: parent.left; leftMargin: 16; right: act.visible ? act.left : parent.right; rightMargin: 12; verticalCenter: parent.verticalCenter }
                            spacing: 2
                            Label { text: offerRow.modelData.name }
                            Label { width: parent.width; dim: true; wrapMode: Text.Wrap; text: offerRow.modelData.summary[i18n.language] || offerRow.modelData.summary.en }
                            Label {
                                width: parent.width; dim: true; wrapMode: Text.Wrap; visible: text !== ""
                                color: offerRow.state_ === "failed" ? root.c.accent2 : root.c.accent
                                text: (root.t["is_" + offerRow.state_] || "").replace("{part}", Math.round(offerRow.modelData.part * 100))
                            }
                        }
                        Pill {
                            id: act
                            objectName: "act_" + offerRow.modelData.id
                            property bool sure: false
                            anchors { right: parent.right; rightMargin: 14; verticalCenter: parent.verticalCenter }
                            visible: text !== ""; implicitHeight: 32; side: 14; strong: offerRow.state_ === "get" || sure
                            text: sure ? root.t.do_sure : root.t["do_" + offerRow.what] || ""
                            onClicked: {
                                const id = offerRow.modelData.id
                                if (offerRow.state_ === "ours") { if (sure) catalog.remove(id); else { sure = true; doubt.restart() } }
                                else if (offerRow.state_ === "apart") modules.moveIn(id)
                                else if (offerRow.state_ === "alone") modules.take(id)
                                else catalog.add(id)
                            }
                            Timer { id: doubt; interval: 3000; onTriggered: act.sure = false }
                        }
                    }
                }
            }
        }

        // --- SETTINGS ---
        SettingsPage {
            id: options
            objectName: "settingsPage"
            x: 16; y: 16; width: parent.width - 32; height: parent.height - 32
            opacity: root.panel === "settings" ? 1 : 0; visible: opacity > 0
            Behavior on opacity { NumberAnimation { duration: 200 } }
            onBack: { root.panel = ""; root.forceActiveFocus() }
            SettingsGroup {
                title: root.t.bar
                SettingSwitch { key: "bar"; text: root.t.bar_show; hint: root.t.bar_hint }
                SettingSwitch { key: "strip"; enabled: settings.values.bar; text: root.t.strip; hint: root.t.strip_hint }
                SettingSwitch { key: "lights"; visible: lamps.season; text: root.t.lights; hint: root.t.lights_hint }
                Item {   // the pieces the user has moved, back to where they were at first
                    id: orderRow
                    readonly property var arranged: settings.values.arranged || {}
                    width: parent.width; height: Math.max(putBack.height, orderWords.height); enabled: settings.values.bar; opacity: enabled ? 1 : 0.5
                    Column {
                        id: orderWords
                        anchors { left: parent.left; right: putBack.left; rightMargin: 12; verticalCenter: parent.verticalCenter }
                        spacing: 2
                        Label { width: parent.width; wrapMode: Text.Wrap; text: root.t.order }
                        Label { width: parent.width; wrapMode: Text.Wrap; dim: true; text: root.t.order_hint }
                    }
                    Pill {
                        id: putBack
                        objectName: "putBack"
                        anchors { right: parent.right; verticalCenter: parent.verticalCenter }
                        implicitHeight: 32; side: 14; text: root.t.order_back
                        enabled: orderRow.enabled && Object.keys(orderRow.arranged).length > 0
                        onClicked: settings.write("arranged", {})
                    }
                }
            }
        }
    }
    focus: true
    Keys.onEscapePressed: { if (panel) { panel = ""; forceActiveFocus() } else dismiss() }
}
