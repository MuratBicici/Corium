import QtQuick

// Moves the modules' pieces on the bar. A piece that is pressed and pulled lifts and follows the pointer; the others make room, each
// drawn where it was and sliding over. The pieces know nothing of it: their own mouse areas lose the press once it becomes a pull,
// so a click stays a click, and what a pull ends on is not clicked. The middle capsule and the window icons stay where they are;
// the icons keep the press for themselves (BarTasks.qml).
// Corium does the ordering: `wanted` asks it to put a piece before or after another one, `settled` says that it was let go.
Item {
    id: mover
    property Item leftSide    // the two capsules
    property Item rightSide
    property Item held: null  // the piece in the hand; gone by itself when its module stops
    property bool pulling: false  // from the pull to letting go, also when the piece is gone by then
    property real pointer: 0  // where the pointer is, and where in the piece it took it
    property real grip: 0
    readonly property bool busy: held !== null || calm.running
    readonly property int time: 200
    signal wanted(Item piece, string side, Item before, Item after)
    signal settled()

    onHeldChanged: if (held === null) calm.restart()
    property Item last: null  // the one that was let go: over the others until it lies in its place
    Timer { id: calm; interval: mover.time + 40; onTriggered: if (mover.last !== null && mover.last !== mover.held) { mover.last.z = 0; mover.last = null } }

    Rectangle {   // the piece in the hand lies on a plate of its own, over the others
        parent: mover.held !== null ? mover.held : mover
        visible: mover.held !== null
        z: -1
        x: -2; width: (parent ? parent.width : 0) + 4; height: 28; radius: 14
        color: theme.colors.hover
        border { width: 1; color: theme.colors.accent }
    }

    function movable(piece) { return piece && piece.objectName !== "tasks" && piece.objectName !== "gap" }
    function pieces(capsule) {
        const found = []
        for (const piece of capsule.row.children) if (piece.visible && piece.width > 0 && piece !== held) found.push(piece)
        return found.sort((a, b) => a.x - b.x)
    }

    // ----- how a piece is drawn away from its place -----
    Component {
        id: shiftMaker
        Translate {
            id: shift
            property Item piece
            property real slide: 0
            readonly property bool inHand: mover.held !== null && mover.held === piece
            readonly property real place: piece && piece.parent && piece.parent.parent ? piece.parent.parent.x + piece.parent.x + piece.x : 0
            // In the hand: under the pointer, wherever its row and its capsule are just now. At rest: on whole screen pixels
            x: inHand ? mover.dot(mover.pointer - mover.grip) - place : mover.busy ? slide : mover.dot(place) - place
            property NumberAnimation back: NumberAnimation { target: shift; property: "slide"; to: 0; duration: mover.time; easing.type: Easing.OutCubic }
            function from(offset) { back.stop(); slide = offset; back.start() }
        }
    }
    function shiftOf(piece) {
        for (let i = 0; i < piece.transform.length; ++i) if (piece.transform[i].inHand !== undefined) return piece.transform[i]
        const made = shiftMaker.createObject(piece, { piece: piece })
        piece.transform = [made]
        return made
    }

    function dot(x) { const ratio = Screen.devicePixelRatio, from = mover.parent.x; return Math.round((from + x) * ratio) / ratio - from }   // the nearest whole pixel
    function know() { for (const side of [leftSide, rightSide]) for (const piece of side.row.children) if (movable(piece)) shiftOf(piece) }   // called for every new order

    // ----- the pull -----
    function take(capsule, x) {
        const at = x - capsule.x - capsule.row.x
        const piece = pieces(capsule).find(p => at >= p.x && at < p.x + p.width)
        if (!movable(piece)) return
        grip = at - piece.x
        pointer = x
        shiftOf(piece)
        if (last !== null) last.z = 0
        last = piece
        piece.z = 1
        held = piece
        pulling = true
    }
    function follow(x) {
        if (held === null) return
        pointer = Math.max(6, Math.min(x - grip, width - held.width - 6)) + grip   // no further than the capsules reach
        find()
    }
    function drop() {
        if (!pulling) return
        pulling = false
        if (held !== null) {
            const shift = shiftOf(held), offset = shift.x
            held = null
            shift.from(offset)
        }
        settled()
    }

    // The place whose middle is nearest to the middle of the piece in the hand. Counted without that piece, so its own place does not matter
    property var now: null
    function find() {
        const middleOf = pointer - grip + held.width / 2, gap = leftSide.row.spacing
        let best = null, here = null
        for (const side of ["left", "right"]) {
            const capsule = side === "left" ? leftSide : rightSide, others = pieces(capsule)
            const whole = others.reduce((sum, p) => sum + p.width + gap, 0) + held.width
            let x = side === "left" ? 6 : width - 6 - whole
            for (let i = 0; i <= others.length; ++i) {
                const place = { side: side, before: others[i] || null, after: others[i - 1] || null, far: Math.abs(x + held.width / 2 - middleOf) }
                if (best === null || place.far < best.far) best = place
                // where it is now: between the same two
                if (held.parent === capsule.row && (!place.after || place.after.x < held.x) && (!place.before || place.before.x > held.x)) here = place
                if (others[i]) x += others[i].width + gap
            }
        }
        if (best === null || here && here.far - best.far < 6) return   // on the line between two places it stays
        wanted(held, best.side, best.before, best.after)
    }

    // ----- around every change of the order (bar.py), also when it is not the hand that moves the pieces -----
    property var was: null
    function note() {
        if (held === null) calm.restart()
        was = new Map()
        for (const capsule of [leftSide, rightSide]) for (const piece of pieces(capsule)) was.set(piece, { x: piece.x, row: piece.parent })
    }
    function glide() {
        leftSide.row.forceLayout()
        rightSide.row.forceLayout()
        for (const [piece, old] of was) {
            const across = piece.parent === old.row ? 0 : old.row.parent.x - piece.parent.parent.x   // to the other side, only when put back
            if (Math.abs(old.x + across - piece.x) > 0.1) { const shift = shiftOf(piece); shift.from(shift.slide + old.x + across - piece.x) }
        }
        was = null
    }
}
