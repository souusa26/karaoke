import QtQuick
import QtQuick.Layouts
import QtQuick.Effects
import "../theme"

// Letra da execucao (FRONTEND.md 5.4). Um item por palavra, nunca um Text
// unico com mascara.
//
// Movimento, todo ligado ao audio (regra 4.6: na execucao so anima o que
// representa audio):
//   - cada palavra se preenche da esquerda para a direita durante o tempo
//     em que e cantada (inicio -> fim medidos pelo lyrics.py);
//   - a palavra sendo cantada cresce um pouco e brilha;
//   - na troca de linha, a que acabou sobe e some, a proxima sobe para o
//     lugar dela crescendo, e a nova proxima aparece por baixo;
//   - numa pausa longa entre linhas a linha cantada esmaece.
//
// Linha que o lyrics.py nao confirmou leva um ponto ambar ao lado.
Item {
    id: root
    property var lines: []          // [{start, end, ok, words: [{t, e, w}]}]
    property int index: -1          // linha ativa (vem da ponte)
    property real time: 0           // tempo da letra, ja com o ajuste fino

    readonly property real activeSize: Typography.lyricActive
    readonly property real nextSize: Typography.lyricNext
    readonly property real gap: Theme.s5
    readonly property real activeY: height / 2 - activeSize * 0.9
    readonly property real nextY: activeY + activeSize * 1.25 + gap

    // A linha mostrada e guardada aqui, e nao ligada direto a index: assim a
    // que esta saindo ainda existe para animar a saida.
    property var shown: null
    property var leaving: null
    readonly property var upcoming: index + 1 < lines.length ? lines[index + 1] : null

    onIndexChanged: {
        var nxt = index >= 0 && index < lines.length ? lines[index] : null
        if (nxt === shown) return
        leaving = shown
        shown = nxt
        swap.restart()
    }
    onLinesChanged: { shown = null; leaving = null }

    // Pausa longa depois da linha: esmaece ate a proxima chegar perto
    readonly property bool resting: shown !== null && time > shown.end + 1.0
                                    && (upcoming === null || upcoming.start - time > 1.5)

    ParallelAnimation {
        id: swap
        // sai: sobe e some
        NumberAnimation { target: outLine; property: "y"; from: root.activeY; to: root.activeY - root.activeSize; duration: Theme.smooth; easing.type: Theme.easing }
        NumberAnimation { target: outLine; property: "opacity"; from: 1; to: 0; duration: Theme.quick; easing.type: Theme.easing }  // some antes de cruzar a que entra
        // entra: vem da posicao de "proxima", crescendo
        NumberAnimation { target: activeLine; property: "y"; from: root.nextY; to: root.activeY; duration: Theme.smooth; easing.type: Theme.easing }
        NumberAnimation { target: activeLine; property: "scale"; from: root.nextSize / root.activeSize; to: 1; duration: Theme.smooth; easing.type: Theme.easing }
        NumberAnimation { target: activeLine; property: "entering"; from: 0; to: 1; duration: Theme.smooth; easing.type: Theme.easing }
        // nova proxima: aparece por baixo, com um atraso curto
        SequentialAnimation {
            PropertyAction { target: nextLine; property: "opacity"; value: 0 }
            PauseAnimation { duration: Theme.instant }
            ParallelAnimation {
                NumberAnimation { target: nextLine; property: "opacity"; to: 1; duration: Theme.smooth; easing.type: Theme.easing }
                NumberAnimation { target: nextLine; property: "y"; from: root.nextY + root.gap; to: root.nextY; duration: Theme.smooth; easing.type: Theme.easing }
            }
        }
    }

    // ---- palavra. Componente embutido nao enxerga os ids do arquivo.
    component Word: Text {
        required property var modelData
        property real size: Typography.lyricActive
        text: modelData.w
        color: Theme.textPrimary
        font.family: Typography.display
        font.pixelSize: size
        font.weight: Font.ExtraBold
    }

    // Posicao do preenchimento na linha, em pixels, para o instante t.
    // Varredura continua: dentro de uma palavra anda do inicio ao fim dela no
    // tempo em que ela e cantada; entre duas palavras desliza do fim de uma
    // ao comeco da seguinte durante o intervalo. Nunca salta.
    // Fim efetivo da palavra: no minimo 80 ms, mas nunca depois do inicio da
    // seguinte. Sem esse teto, uma palavra curtissima "invadia" a proxima e o
    // preenchimento saltava ~85 px num quadro (medido na simulacao).
    function wordEnd(ws, i) {
        var b = Math.max(ws[i].e, ws[i].t + 0.08)
        if (i + 1 < ws.length && ws[i + 1].t > ws[i].t) b = Math.min(b, ws[i + 1].t)
        return b
    }

    function lineFill(t) {
        var ws = root.shown ? root.shown.words : []
        var n = Math.min(ws.length, baseRep.count)
        if (n === 0) return 0
        var first = baseRep.itemAt(0)
        if (!first || t <= ws[0].t) return first ? first.x : 0
        for (var i = 0; i < n; i++) {
            var it = baseRep.itemAt(i)
            if (!it) return 0
            var a = ws[i].t, b = wordEnd(ws, i)
            if (t < a) {
                var prev = baseRep.itemAt(i - 1)
                var pe = wordEnd(ws, i - 1)
                var x0 = prev.x + prev.width, x1 = it.x
                var f = a > pe ? Math.max(0, Math.min(1, (t - pe) / (a - pe))) : 1
                return x0 + (x1 - x0) * f
            }
            if (t < b) return it.x + it.width * (t - a) / (b - a)
        }
        return baseRow.width
    }

    // ---- linha que esta saindo (ja cantada, toda acesa)
    Item {
        id: outLine
        width: root.width
        opacity: 0
        Row {
            anchors.horizontalCenter: parent.horizontalCenter
            spacing: 18
            scale: Math.min(1, root.width / Math.max(1, implicitWidth))
            Repeater {
                model: root.leaving ? root.leaving.words : []
                Word { color: Theme.neonMagenta }
            }
        }
    }

    // ---- linha ativa: base branca e, por cima, a mesma linha em magenta
    // recortada ate o ponto do preenchimento.
    Item {
        id: activeLine
        property real entering: 1
        width: root.width
        y: root.activeY
        transformOrigin: Item.Top
        visible: root.shown !== null
        opacity: (0.55 + 0.45 * entering) * (root.resting ? 0.4 : 1)
        Behavior on opacity { enabled: !swap.running; NumberAnimation { duration: Theme.smooth; easing.type: Theme.easing } }

        readonly property real fill: root.shown ? root.lineFill(root.time) : 0

        Item {
            id: activeRow
            anchors.horizontalCenter: parent.horizontalCenter
            width: baseRow.implicitWidth
            height: baseRow.implicitHeight
            scale: Math.min(1, root.width / Math.max(1, width))

            Row {
                id: baseRow
                spacing: 18
                Repeater {
                    id: baseRep
                    model: root.shown ? root.shown.words : []
                    Word {}
                }
            }
            Item {
                width: activeLine.fill
                height: parent.height
                clip: true
                Row {
                    spacing: 18
                    layer.enabled: true
                    layer.effect: MultiEffect {
                        shadowEnabled: true
                        shadowColor: Theme.withAlpha(Theme.neonMagenta, 0.6)
                        shadowBlur: 0.5
                        shadowHorizontalOffset: 0
                        shadowVerticalOffset: 0
                    }
                    Repeater {
                        model: root.shown ? root.shown.words : []
                        Word { color: Theme.neonMagenta }
                    }
                }
            }
            // ponta do preenchimento: um brilho estreito que corre com a voz
            Rectangle {
                visible: activeLine.fill > 0 && activeLine.fill < baseRow.width
                x: activeLine.fill - width / 2
                width: 4; height: parent.height * 0.8
                y: parent.height * 0.1
                radius: 2
                color: Theme.neonMagenta
                opacity: 0.9
            }
        }
        Rectangle {
            visible: root.shown !== null && root.shown.ok === false
            width: 14; height: 14; radius: 7
            color: Theme.neonAmber
            x: activeRow.x - width - Theme.s4
            y: activeRow.height / 2 - height / 2
        }
    }

    // ---- proxima linha, apagada
    Text {
        id: nextLine
        width: root.width
        y: root.nextY
        horizontalAlignment: Text.AlignHCenter
        elide: Text.ElideRight
        visible: root.upcoming !== null
        text: root.upcoming ? root.upcoming.words.map(x => x.w).join(" ") : ""
        color: Theme.textMuted
        font.family: Typography.text
        font.pixelSize: root.nextSize
        font.weight: Font.DemiBold
    }
}
