import QtQuick

// A string of lights around the new year (lights.py): along the top edge of a module's window in short bows, and on the bar in
// one long bow from one capsule to the next (Bar.qml).
// It takes no mouse. The lights change softly but in a few steps: about four pictures a second are drawn, not two hundred.
Item {
    id: string
    property Item card: null          // the window's card, whose top edge it hangs on; without one it fills its parent
    property bool rope: false         // one bow from end to end
    property bool room: true          // there is a place for it
    property Item leader: null        // another string, to change together with
    property real wanted: 84          // between two hooks, about
    property real sag: 6
    property real size: 8             // of a bulb
    readonly property bool on: lamps.on
    readonly property real inset: card ? Math.max(28, card.radius || 0) : 0
    // The wire is drawn and the bulbs are counted for this width. While the width moves the string only gives way
    property real settled: 0
    Timer { id: settle; interval: 180; onTriggered: string.settled = row.width }
    readonly property int spans: rope ? 1 : Math.max(1, Math.round(settled / wanted))
    readonly property real span: row.width / spans
    readonly property int each: rope ? Math.max(1, Math.round(settled / 28)) : 3   // bulbs between two hooks
    readonly property var colours: ["#ff5a5a", "#ffcd52", "#62d488", "#58adff", "#ff8ad0"]   // Groovium's, in its order

    x: card ? card.x : 0; y: card ? card.y : 0
    width: card ? card.width : parent ? parent.width : 0; height: card ? card.height : parent ? parent.height : 0
    opacity: card ? card.opacity : 1; scale: card ? card.scale : 1; transformOrigin: card ? card.transformOrigin : Item.Center
    visible: on && room; enabled: false

    property int tick: 0
    readonly property int steps: 6
    readonly property bool led: leader !== null && leader.visible
    readonly property int now: led ? leader.tick : tick
    readonly property int turn: Math.floor(now / steps)
    readonly property real mix: (now % steps + 1) / steps
    Timer {
        running: string.on && string.visible && !string.led && string.Window.window !== null && string.Window.window.visible
        repeat: true; interval: string.tick % string.steps === string.steps - 1 ? 1200 : 70
        onTriggered: string.tick = (string.tick + 1) % (string.steps * 10)
    }
    function level(colour, turn) { return [1, 0.35, 0.8, 0.2, 0.55][(colour * 2 + turn) % 5] }
    readonly property var dark: colours.map(c => bulb(c, false))
    readonly property var lit: colours.map(c => bulb(c, true))
    function whole(x) { const d = Screen.devicePixelRatio, from = string.x + row.x; return Math.round((from + x) * d) / d - from }
    function svg(text) { return "data:image/svg+xml;utf8," + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" ' + text + '</svg>') }
    // The bulb hangs from the middle of the picture's top quarter; the picture is four bulbs wide, for the glow (smaller on the bar, which would cut it off)
    function bulb(colour, lit) {
        const c = Qt.color(colour), edge = lit ? colour : Qt.rgba(c.r * 0.55, c.g * 0.55, c.b * 0.55, 1).toString()
        const paint = '<defs><radialGradient id="g"><stop offset="0" stop-color="' + colour + '" stop-opacity="0.55"/><stop offset="0.45" stop-color="' + colour + '" stop-opacity="0.16"/><stop offset="1" stop-color="' + colour + '" stop-opacity="0"/></radialGradient>'
            // The glass as Groovium paints it: white in the middle, then the colour, unlit darker towards the edge
            + '<radialGradient id="b" gradientUnits="userSpaceOnUse" cx="20" cy="19.4" r="9" fx="18.3" fy="20.6"><stop offset="0" stop-color="' + Qt.tint(colour, lit ? "#ffffffff" : "#59ffffff").toString()
            + '"/><stop offset="0.35" stop-color="' + colour + '"/><stop offset="1" stop-color="' + edge + '"/></radialGradient></defs>'
        const glow = '<circle cx="20" cy="20" r="' + (rope ? 14 : 20) + '" fill="url(#g)"/>'
        return svg('viewBox="0 0 40 40">' + paint + (lit ? glow : "")
                   + '<path d="M20 14 C24.6 14 25.7 18.6 24.6 22 C23.5 25.2 21.6 27.8 20 27.8 C18.4 27.8 16.5 25.2 15.4 22 C14.3 18.6 15.4 14 20 14 Z" fill="url(#b)"/>'
                   + '<rect x="17.4" y="12.6" width="5.2" height="3.4" rx="1" fill="#2f7a55"/>')
    }

    Item {
        id: row
        x: string.inset; y: string.card ? -2 : 0; width: Math.max(0, string.width - 2 * string.inset)
        onWidthChanged: if (string.settled > 0) settle.restart(); else string.settled = width
        Repeater {
            model: string.on ? string.spans : 0
            Image {
                required property int index
                readonly property real drawn: string.settled / string.spans
                x: index * string.span; width: string.span; height: string.sag + 2
                sourceSize: Qt.size(Math.round(drawn * Screen.devicePixelRatio), Math.round(height * Screen.devicePixelRatio))
                source: string.svg('viewBox="0 0 ' + drawn + ' ' + height + '"><path d="M0 0.7 Q' + drawn / 2 + ' ' + (2 * string.sag + 0.7) + ' ' + drawn + ' 0.7" fill="none" stroke="#3b8a62" stroke-width="1.2"/>')
            }
        }
        // One layer for the dark bulbs, and one for the glow of each colour: a layer changes as a whole, so the bulbs themselves
        // stay as they are and are drawn in one go
        Repeater {
            model: string.on ? 1 + string.colours.length : 0
            Item {
                id: group
                required property int index
                readonly property int colour: index - 1   // -1: the dark bulbs, of every colour
                opacity: colour < 0 ? 1 : string.level(colour, string.turn) * (1 - string.mix) + string.level(colour, string.turn + 1) * string.mix
                Repeater {
                    readonly property int all: string.spans * string.each
                    model: group.colour < 0 ? all : Math.ceil((all - group.colour) / string.colours.length)
                    Image {
                        required property int index
                        readonly property int bulb: group.colour < 0 ? index : group.colour + index * string.colours.length
                        readonly property real part: (bulb % string.each + 0.5) / string.each   // of the way between its two hooks
                        readonly property real side: string.size * 4
                        readonly property int dots: Math.round(side * Screen.devicePixelRatio)
                        x: string.whole((Math.floor(bulb / string.each) + part) * string.span - side / 2)
                        y: 0.7 + 4 * string.sag * part * (1 - part) - side * 0.33; width: side; height: side
                        sourceSize: Qt.size(dots, dots)
                        source: group.colour < 0 ? string.dark[bulb % string.colours.length] : string.lit[group.colour]
                    }
                }
            }
        }
    }
}
