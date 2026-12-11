import QtQuick
import QtQuick.Shapes
import QtQuick.Effects
import "../theme"

// Pista de afinacao da execucao (FRONTEND.md 5.3 e 7.2).
//
// As barras da referencia sao criadas UMA vez (Repeater sobre noteModel) numa
// faixa larga. Por quadro so muda strip.x (uma translacao), o y do indicador,
// o rastro curto de 800 ms e o brilho da nota em curso. Nada de Canvas.
Item {
    id: lane
    property var notes: []          // [{s, d, m}] vindos da ponte, uma vez
    property real time: 0           // instante ouvido agora
    property real midiLow: 48
    property real midiHigh: 72
    property real userMidi: 0       // 0 = sem voz
    property real cents: 0
    property int currentNote: -1
    property real glow: 0           // 0..1, acerto sustentado
    property var trail: []          // [[segundos atras, midi]]
    property real pps: 220          // pixels por segundo
    property color backdrop: Theme.bgDeep   // translucido quando ha papel de parede
    // ---- dupla: segunda pessoa, cada uma com sua cor
    property bool duet: false
    property var trail2: []
    property real userMidi2: 0
    property real cents2: 0
    property color color1: Theme.neonMagenta
    property color color2: Theme.neonCyan
    readonly property real nowX: width / 3          // "agora" a um terco
    readonly property real low: Math.floor(midiLow) - 3
    readonly property real high: Math.ceil(midiHigh) + 3
    readonly property real semitone: height / Math.max(1, high - low)
    function yFor(m) { return height - (m - low) * semitone }

    clip: true

    // ---- modelo das notas: montado uma vez por musica
    ListModel { id: noteModel }
    onNotesChanged: {
        noteModel.clear()
        for (var i = 0; i < notes.length; i++)
            noteModel.append({ s: notes[i].s, d: notes[i].d, m: notes[i].m, q: -1, hit: false, who: -1 })
    }
    // Na dupla cada nota e julgada duas vezes (uma por microfone): fica a
    // melhor, na cor de quem cantou melhor.
    function judge(k, q, hit, who) {
        if (k < 0 || k >= noteModel.count) return
        var cur = noteModel.get(k)
        if (cur.q >= 0 && cur.q >= q) return
        noteModel.setProperty(k, "q", q); noteModel.setProperty(k, "hit", hit)
        noteModel.setProperty(k, "who", who === undefined ? 0 : who)
    }

    Rectangle { anchors.fill: parent; color: lane.backdrop }

    // ---- grade: linha por semitom, Do mais forte. Estatica durante a musica.
    Repeater {
        model: Math.max(0, lane.high - lane.low + 1)
        Rectangle {
            required property int index
            readonly property int pc: (((lane.low + index) % 12) + 12) % 12
            width: lane.width; height: 1
            y: lane.yFor(lane.low + index)
            color: pc === 0 ? Theme.withAlpha(Theme.neonViolet, 0.35) : Theme.withAlpha(Theme.textMuted, 0.10)
        }
    }

    // ---- faixa com as barras da referencia: so translada
    Item {
        id: strip
        x: lane.nowX - lane.time * lane.pps
        width: 1; height: lane.height
        Repeater {
            model: noteModel
            delegate: Rectangle {
                required property real s
                required property real d
                required property real m
                required property real q
                required property bool hit
                required property int who
                x: s * lane.pps
                width: Math.max(6, d * lane.pps - 3)
                height: Math.max(12, lane.semitone * 0.8)
                y: lane.yFor(m) - height / 2
                radius: height / 2
                // Pendente: violeta. Acerto: ciano. Quase: ambar. Erro: apagada.
                // A posicao vertical ja diz a altura; a cor so reforca.
                color: q < 0 ? Theme.withAlpha(Theme.neonViolet, 0.75)
                     : lane.duet ? (hit ? (who === 1 ? lane.color2 : lane.color1)
                                        : Theme.withAlpha(Theme.textMuted, 0.45))
                     : hit && q >= 0.6 ? Theme.neonCyan
                     : hit ? Theme.neonAmber
                     : Theme.withAlpha(Theme.textMuted, 0.45)
                border.width: q < 0 ? 0 : 0
            }
        }
    }

    // ---- brilho crescente na nota em curso quando o acerto se sustenta
    Item {
        id: glowBox
        readonly property var n: lane.currentNote >= 0 && lane.currentNote < lane.notes.length ? lane.notes[lane.currentNote] : null
        visible: n !== null && lane.glow > 0
        x: n ? lane.nowX + (n.s - lane.time) * lane.pps : 0
        width: n ? Math.max(6, n.d * lane.pps - 3) : 0
        height: Math.max(12, lane.semitone * 0.8)
        y: n ? lane.yFor(n.m) - height / 2 : 0
        RectangularShadow {
            anchors.fill: parent
            radius: height / 2
            blur: Theme.glowSm.blur + (Theme.glowLg.blur - Theme.glowSm.blur) * lane.glow
            spread: 4 * lane.glow
            color: Theme.withAlpha(Theme.neonCyan, Theme.glowLg.alpha * lane.glow)
        }
        Rectangle { anchors.fill: parent; radius: height / 2; color: Theme.neonCyan; opacity: 0.5 + 0.5 * lane.glow }
    }

    // ---- linha do "agora"
    Rectangle {
        x: lane.nowX - 1
        width: 2; height: lane.height
        color: Theme.withAlpha(Theme.textPrimary, 0.5)
    }

    // ---- rastro de ~800 ms, em quatro faixas de idade que vao apagando
    component Trail: Shape {
        id: tr
        property var points: []
        property color tint: Theme.neonMagenta
        // componente embutido nao enxerga ids do arquivo: a geometria vem por propriedade
        property real nowX: 0
        property real pps: 220
        property real low: 0
        property real semitone: 1
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath { strokeColor: Theme.withAlpha(tr.tint, 0.15); strokeWidth: 5; fillColor: "transparent"; capStyle: ShapePath.RoundCap; PathMultiline { id: age3 } }
        ShapePath { strokeColor: Theme.withAlpha(tr.tint, 0.35); strokeWidth: 5; fillColor: "transparent"; capStyle: ShapePath.RoundCap; PathMultiline { id: age2 } }
        ShapePath { strokeColor: Theme.withAlpha(tr.tint, 0.6);  strokeWidth: 5; fillColor: "transparent"; capStyle: ShapePath.RoundCap; PathMultiline { id: age1 } }
        ShapePath { strokeColor: tr.tint;                         strokeWidth: 5; fillColor: "transparent"; capStyle: ShapePath.RoundCap; PathMultiline { id: age0 } }
        onPointsChanged: {
            var buckets = [[], [], [], []], segs = [[], [], [], []]
            for (var i = 0; i < points.length; i++) {
                var ago = points[i][0], m = points[i][1]
                var b = Math.min(3, Math.max(0, Math.floor(ago / 0.2)))
                if (m > 0) {
                    segs[b].push(Qt.point(nowX - ago * pps, height - (m - low) * semitone))
                } else if (segs[b].length) {
                    if (segs[b].length > 1) buckets[b].push(segs[b])
                    segs[b] = []
                }
            }
            for (var k = 0; k < 4; k++) if (segs[k].length > 1) buckets[k].push(segs[k])
            age0.paths = buckets[0]; age1.paths = buckets[1]; age2.paths = buckets[2]; age3.paths = buckets[3]
        }
    }
    Trail { points: lane.trail; tint: lane.color1; nowX: lane.nowX; pps: lane.pps; low: lane.low; semitone: lane.semitone }
    Trail { visible: lane.duet; points: lane.duet ? lane.trail2 : []; tint: lane.color2
            nowX: lane.nowX; pps: lane.pps; low: lane.low; semitone: lane.semitone }

    // ---- indicador do usuario: so muda de y
    Item {
        id: dot
        visible: lane.userMidi > 0
        width: 26; height: 26
        x: lane.nowX - width / 2
        y: lane.yFor(lane.userMidi) - height / 2
        readonly property color c: lane.duet ? lane.color1 : Theme.pitchColor(lane.cents)
        RectangularShadow { anchors.fill: core; radius: core.radius; blur: Theme.glowMd.blur; color: Theme.withAlpha(dot.c, Theme.glowMd.alpha) }
        Rectangle { id: core; anchors.fill: parent; radius: width / 2; color: dot.c; border.color: Theme.textPrimary; border.width: 2 }
    }

    // ---- indicador da segunda pessoa (dupla), na cor dela
    Item {
        visible: lane.duet && lane.userMidi2 > 0
        width: 26; height: 26
        x: lane.nowX - width / 2
        y: lane.yFor(lane.userMidi2) - height / 2
        RectangularShadow { anchors.fill: core2; radius: core2.radius; blur: Theme.glowMd.blur; color: Theme.withAlpha(lane.color2, Theme.glowMd.alpha) }
        Rectangle { id: core2; anchors.fill: parent; radius: width / 2; color: lane.color2; border.color: Theme.textPrimary; border.width: 2 }
    }
}
