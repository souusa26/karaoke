import QtQuick
import QtQuick.Shapes
import QtQuick.Effects
import "../theme"

// Pista de afinacao, modo sem referencia (tela de teste de microfone).
//
// history: alturas em MIDI na grade de 10 ms, mais antiga primeiro; 0 = sem voz.
// A grade de semitons so muda quando o centro muda; a trilha e um Shape com
// PathMultiline (sem Canvas), e o indicador so muda de y.
//
// Na tela de execucao (Fase 3) o mesmo componente ganha a faixa de notas da
// referencia, criada uma vez por Repeater e animada so por translacao.
Item {
    id: root
    property var history: []
    property real currentMidi: 0          // 0 = sem voz agora
    property real currentCents: 0
    property real span: 20                // semitons visiveis
    property real centerMidi: 57          // A3, recentrada pela voz
    property bool showLabels: true

    readonly property real semitone: height / span
    function yFor(m) { return height / 2 - (m - centerMidi) * semitone }

    clip: true

    // Recentra quando a voz sai do terco central. Assim a grade fica parada
    // a maior parte do tempo.
    onCurrentMidiChanged: {
        if (currentMidi > 0 && Math.abs(currentMidi - centerMidi) > span * 0.3)
            centerMidi = Math.round(currentMidi)
    }
    Behavior on centerMidi { NumberAnimation { duration: Theme.smooth; easing.type: Theme.easing } }

    Rectangle { anchors.fill: parent; color: Theme.bgDeep; radius: Theme.radiusMd }

    // Grade: uma linha por semitom, mais forte nas notas naturais e no Do.
    Repeater {
        model: Math.ceil(root.span) + 2
        Item {
            required property int index
            readonly property int midiNote: Math.round(root.centerMidi - root.span / 2) + index - 1
            readonly property int pc: ((midiNote % 12) + 12) % 12
            readonly property bool natural: [0, 2, 4, 5, 7, 9, 11].indexOf(pc) >= 0
            width: root.width
            y: root.yFor(midiNote)
            Rectangle {
                width: parent.width; height: 1
                color: parent.pc === 0 ? Theme.withAlpha(Theme.neonViolet, 0.55)
                     : parent.natural ? Theme.withAlpha(Theme.textMuted, 0.35)
                     : Theme.withAlpha(Theme.textMuted, 0.12)
            }
            Text {
                visible: root.showLabels && parent.natural
                x: Theme.s2; y: -height / 2
                text: ["C","C#","D","D#","E","F","F#","G","G#","A","A#","B"][parent.pc] + (Math.floor(parent.midiNote / 12) - 1)
                color: parent.pc === 0 ? Theme.textSecondary : Theme.textMuted
                font.family: Typography.mono
                font.pixelSize: 11
            }
        }
    }

    // Trilha cantada. Segmentos separados onde nao houve voz.
    Shape {
        id: trail
        anchors.fill: parent
        anchors.leftMargin: root.showLabels ? 36 : 0
        anchors.rightMargin: Theme.s5
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeColor: Theme.neonMagenta
            strokeWidth: 4
            fillColor: "transparent"
            capStyle: ShapePath.RoundCap
            joinStyle: ShapePath.RoundJoin
            PathMultiline { id: lines }
        }
    }

    function rebuild() {
        var h = history, n = h.length
        if (n < 2) { lines.paths = []; return }
        var w = trail.width, dx = w / (n - 1)
        var out = [], seg = []
        for (var i = 0; i < n; i++) {
            var m = h[i]
            if (m > 0) {
                seg.push(Qt.point(i * dx, yFor(m)))
            } else if (seg.length) {
                if (seg.length > 1) out.push(seg)
                seg = []
            }
        }
        if (seg.length > 1) out.push(seg)
        lines.paths = out
    }
    onHistoryChanged: rebuild()

    // "Agora": borda direita da trilha
    Rectangle {
        x: trail.x + trail.width - 1
        width: 2; height: parent.height
        color: Theme.withAlpha(Theme.textSecondary, 0.35)
    }

    // Indicador do usuario: so muda de y. A cor reforca, a posicao informa.
    Item {
        id: dot
        visible: root.currentMidi > 0
        x: trail.x + trail.width - width / 2
        y: root.yFor(root.currentMidi) - height / 2
        width: 22; height: 22
        readonly property color c: Theme.pitchColor(root.currentCents)
        RectangularShadow {
            anchors.fill: core
            radius: core.radius
            blur: Theme.glowMd.blur
            color: Theme.withAlpha(dot.c, Theme.glowMd.alpha)
        }
        Rectangle { id: core; anchors.fill: parent; radius: width / 2; color: dot.c }
    }
}
