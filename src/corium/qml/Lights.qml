import QtQuick

// A string of lights around the new year: on the bar, behind the capsules, and along the top edge of a module's window (lights.py).
// It takes no mouse. The lights change softly but in a few steps: about four pictures a second are drawn, not two hundred.
Item {
    id: string
    property Item card: null          // the window's card, whose top edge it hangs on; without one it fills its parent
    property var covered: []          // [x, width] of what lies in front: no lights there
    property real wanted: 84          // between two hooks, about
    property real sag: 6
    property real size: 8             // of a bulb
    readonly property bool on: lamps.on
    readonly property real inset: card ? Math.max(28, card.radius || 0) : 0
    readonly property int spans: Math.max(1, Math.round(row.width / wanted))
    readonly property real span: row.width / spans
    readonly property int each: 3     // bulbs between two hooks
    readonly property var colours: ["#ff5b52", "#ffc84a", "#4fd884", "#5fa8ff"]

    x: card ? card.x : 0; y: card ? card.y : 0
    width: card ? card.width : parent ? parent.width : 0; height: card ? card.height : parent ? parent.height : 0
    opacity: card ? card.opacity : 1; scale: card ? card.scale : 1; transformOrigin: card ? card.transformOrigin : Item.Center
    visible: on; enabled: false

    property int tick: 0
    readonly property int steps: 6
    readonly property int turn: Math.floor(tick / steps)
    readonly property real mix: (tick % steps + 1) / steps
    Timer {
        running: string.on && string.visible && string.Window.window !== null && string.Window.window.visible
        repeat: true; interval: string.tick % string.steps === string.steps - 1 ? 1200 : 70
        onTriggered: string.tick = (string.tick + 1) % (string.steps * 12)
    }
    function level(colour, turn) { return [1, 0.35, 0.8, 0.2][(colour * 3 + turn) % 4] }
    readonly property var dark: colours.map(c => bulb(c, false))
    readonly property var lit: colours.map(c => bulb(c, true))
    function middle(i) { return (Math.floor(i / each) + (i % each + 0.5) / each) * span }
    // The ones that are not behind something. As text first: while a capsule grows this is asked at every picture, and only
    // another answer makes the bulbs anew
    readonly property string free: {
        const out = []
        for (let i = 0; i < spans * each; i++) {
            const x = middle(i)
            if (!covered.some(c => x > c[0] - size && x < c[0] + c[1] + size)) out.push(i)
        }
        return out.join()
    }
    readonly property var bulbs: free === "" ? [] : free.split(",").map(n => {
        const i = Number(n), part = (i % each + 0.5) / each
        return { x: middle(i), y: 0.7 + 4 * sag * part * (1 - part), colour: i % colours.length }
    })
    function svg(text) { return "data:image/svg+xml;utf8," + encodeURIComponent('<svg xmlns="http://www.w3.org/2000/svg" ' + text + '</svg>') }
    // The bulb hangs from the middle of the picture's top quarter; the picture is four bulbs wide, for the glow
    function bulb(colour, lit) {
        const glow = '<defs><radialGradient id="g"><stop offset="0" stop-color="' + colour + '" stop-opacity="0.55"/><stop offset="0.45" stop-color="' + colour + '" stop-opacity="0.16"/><stop offset="1" stop-color="' + colour + '" stop-opacity="0"/></radialGradient></defs><circle cx="20" cy="20" r="20" fill="url(#g)"/>'
        const shape = '<path d="M20 14 C24.6 14 25.7 18.6 24.6 22 C23.5 25.2 21.6 27.8 20 27.8 C18.4 27.8 16.5 25.2 15.4 22 C14.3 18.6 15.4 14 20 14 Z" fill='
        const body = shape + '"' + colour + '"/>'
        return svg('viewBox="0 0 40 40">' + (lit ? glow + body + '<ellipse cx="18.4" cy="19.4" rx="1.3" ry="2.3" fill="#ffffff" fill-opacity="0.75"/>'
                                                : body + shape + '"#0b0f16" fill-opacity="0.55"/>')
                   + '<rect x="17.4" y="12.6" width="5.2" height="3.4" rx="1" fill="#2f7a55"/>')
    }

    Item {
        id: row
        x: string.inset; y: string.card ? -2 : 0; width: Math.max(0, string.width - 2 * string.inset)
        Repeater {
            model: string.on ? string.spans : 0
            Image {
                required property int index
                x: index * string.span; width: string.span; height: string.sag + 2
                sourceSize: Qt.size(Math.round(width * Screen.devicePixelRatio), Math.round(height * Screen.devicePixelRatio))
                source: string.svg('viewBox="0 0 ' + width + ' ' + height + '"><path d="M0 0.7 Q' + width / 2 + ' ' + (2 * string.sag + 0.7) + ' ' + width + ' 0.7" fill="none" stroke="#3b8a62" stroke-width="1.2"/>')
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
                    model: string.bulbs.filter(b => group.colour < 0 || b.colour === group.colour)
                    Image {
                        required property var modelData
                        readonly property real side: string.size * 4
                        readonly property int dots: Math.round(side * Screen.devicePixelRatio)
                        x: modelData.x - side / 2; y: modelData.y - side * 0.33; width: side; height: side
                        sourceSize: Qt.size(dots, dots)
                        source: group.colour < 0 ? string.dark[modelData.colour] : string.lit[group.colour]
                    }
                }
            }
        }
    }
}
