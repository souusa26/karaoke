import QtQuick
import QtQuick.Layouts
import QtQuick.Effects
import "../theme"

// Letra da execucao (FRONTEND.md 5.4). Um item por SILABA, nunca um Text
// unico com mascara.
//
// Movimento, todo ligado ao audio (regra 4.6: na execucao so anima o que
// representa audio):
//   - cada silaba se acende no tempo em que e cantada (ver Piece abaixo);
//   - a silaba sendo cantada pula um pouco e brilha; nota segurada ganha
//     traco, melisma traco partido, respiro um tique ambar;
//   - na troca de linha, a que acabou sobe e some, a proxima sobe para o
//     lugar dela crescendo, e a nova proxima aparece por baixo;
//   - como karaoke de verdade: a linha cantada some logo depois de acabar
//     quando a proxima demora (3 s ou mais); a proxima aparece no lugar
//     dela uns segundos antes, com uma contagem de bolinhas (uma apaga por
//     segundo) e so comeca a encher quando a voz entra. Em pausa longa
//     (8 s ou mais) nem a proxima fica na tela ate a contagem.
Item {
    id: root
    property var lines: []          // [{start, end, words: [{t, e, w}], pieces: [silabas]}]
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
    // opacidade com que a linha que sai comeca a sumir: se ja tinha sumido
    // (pausa), nao reaparece como fantasma na troca
    property real outFrom: 1

    // Pausas: a partir de quanto a linha cantada some, quanto antes a
    // proxima entra com a contagem e a partir de quanto a tela fica vazia.
    readonly property real pauseGap: 3.0
    readonly property real lead: 4.0
    readonly property real longGap: 8.0

    // Contagem antes de voltar a cantar: a proxima linha ja entra no lugar da
    // ativa (sem encher) enquanto a ponte ainda aponta a anterior.
    readonly property int nextIdx: index + 1 < lines.length ? index + 1 : -1
    readonly property real gapNext: nextIdx < 0 ? 1e9
                                    : lines[nextIdx].start - (index >= 0 ? lines[index].end : 0)
    readonly property bool preroll: nextIdx >= 0 && gapNext >= pauseGap
                                    && lines[nextIdx].start - time <= lead
                                    && (index < 0 || time > lines[index].end + 0.3)
    readonly property int eff: preroll ? nextIdx : index
    readonly property var upcoming: eff + 1 < lines.length ? lines[eff + 1] : null
    // segundos ate a voz entrar na linha mostrada (contagem); <= 0 sem contagem
    readonly property real countdown: shown !== null && shown.words.length && time < shown.words[0].t
                                      && (eff !== index || index < 0) ? shown.words[0].t - time : 0

    onEffChanged: {
        var nxt = eff >= 0 && eff < lines.length ? lines[eff] : null
        if (nxt === shown) return
        outFrom = shown === null ? 0 : activeLine.opacity
        leaving = shown
        shown = nxt
        swap.restart()
    }
    onLinesChanged: { shown = null; leaving = null }

    // Linha ja cantada e a proxima longe: some de vez (nada de legenda velha).
    // Tambem no fim da musica, quando nao ha proxima.
    readonly property bool resting: shown !== null && countdown <= 0 && time > shown.end + 0.8
                                    && (upcoming === null || upcoming.start - shown.end >= pauseGap)
    // pausa longa: nem a proxima fica, ate a contagem
    readonly property bool emptyPause: resting && (upcoming === null || upcoming.start - shown.end >= longGap)

    ParallelAnimation {
        id: swap
        // sai: sobe e some
        NumberAnimation { target: outLine; property: "y"; from: root.activeY; to: root.activeY - root.activeSize; duration: Theme.smooth; easing.type: Theme.easing }
        NumberAnimation { target: outLine; property: "opacity"; from: root.outFrom; to: 0; duration: Theme.quick; easing.type: Theme.easing }  // some antes de cruzar a que entra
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

    // ---- silaba. Componente embutido nao enxerga os ids do arquivo.
    // A linha da tela e uma fila de silabas ("pieces", montadas pela ponte):
    //   - cada silaba se acende (branco -> magenta) no tempo em que e cantada;
    //   - a silaba sendo cantada pula um pouco e brilha;
    //   - nota segurada: um traco depois da silaba, do tamanho da duracao,
    //     que vai enchendo enquanto a nota dura;
    //   - melisma (varias notas na mesma silaba): o traco vem partido, um
    //     pedaco por nota, e cada corte cai na troca de nota;
    //   - respiro: um tique ambar depois da palavra onde a voz original para.
    component Piece: Item {
        id: pc
        required property var modelData
        property real now: 0                       // tempo da letra (linha que sai: tudo aceso)
        readonly property var p: modelData
        readonly property real trailW: p.hold >= 0.6 ? Math.max(40, Math.min(260, (p.hold - 0.3) * 110)) : 0
        readonly property real trailX: txt.implicitWidth + 6
        readonly property real dur: Math.max(0.05, p.e - p.t)
        // com traco: a silaba acende rapido (ataque) e o traco enche no resto da nota
        readonly property real attack: trailW > 0 ? Math.min(0.25, dur * 0.3) : dur
        readonly property real textFrac: Math.max(0, Math.min(1, (now - p.t) / attack))
        readonly property real trailFrac: trailW > 0 ? Math.max(0, Math.min(1, (now - p.t - attack) / Math.max(0.05, dur - attack))) : 0
        readonly property bool singing: now >= p.t && now < p.e
        // pedacos do traco: [inicio, fim] em fracao, cortados nas trocas de nota
        readonly property var segs: {
            // pedaco curto demais para ver (traco pequeno) nao vira corte
            var m = p.marks || [], out = [], a = 0, minF = 18 / Math.max(1, trailW)
            for (var i = 0; i < m.length; i++) {
                if (m[i] - a < minF || 1 - m[i] < minF) continue
                out.push([a, m[i]]); a = m[i]
            }
            out.push([a, 1])
            return out
        }
        width: body.width + (p.end ? 18 : 0)
        height: txt.implicitHeight

        Item {
            id: body
            width: txt.implicitWidth + (pc.trailW > 0 ? pc.trailW + 10 : 0)
            height: parent.height
            // pulo da silaba cantada: sobe um pouco (crescer invadia a vizinha)
            transform: Translate {
                y: pc.singing ? -10 : 0
                Behavior on y { NumberAnimation { duration: Theme.instant; easing.type: Easing.OutBack } }
            }
            // brilho da silaba cantada: a mesma silaba em magenta, maior e
            // translucida por tras (sem efeito de camada: desenha em qualquer placa)
            Text {
                visible: pc.singing
                anchors.centerIn: txt
                textFormat: Text.PlainText
                text: pc.p.s
                color: Theme.withAlpha(Theme.neonMagenta, 0.35)
                font: txt.font
                scale: 1.04
            }
            Text {
                id: txt
                textFormat: Text.PlainText
                text: pc.p.s
                color: pc.singing ? "#FFD6EC" : Theme.textPrimary
                font.family: Typography.display
                font.pixelSize: Typography.lyricActive
                font.weight: Font.ExtraBold
            }
            Item {
                width: txt.implicitWidth * pc.textFrac
                height: parent.height
                clip: true
                Text {
                    textFormat: Text.PlainText
                    text: pc.p.s
                    color: Theme.neonMagenta
                    font: txt.font
                }
            }
            // traco da nota segurada (apagado por baixo, aceso por cima)
            Repeater {
                model: pc.trailW > 0 ? pc.segs : []
                Item {
                    required property var modelData
                    readonly property real a: modelData[0]
                    readonly property real b: modelData[1]
                    x: pc.trailX + a * pc.trailW
                    y: txt.implicitHeight * 0.55
                    width: Math.max(4, (b - a) * pc.trailW - 5)
                    height: 9
                    Rectangle {
                        anchors.fill: parent
                        radius: 4.5
                        color: Theme.withAlpha(Theme.textPrimary, 0.28)
                    }
                    Rectangle {
                        height: parent.height
                        radius: 4.5
                        color: Theme.neonMagenta
                        width: parent.width * Math.max(0, Math.min(1, (pc.trailFrac - parent.a) / Math.max(0.001, parent.b - parent.a)))
                    }
                }
            }
        }
        // respiro: tique ambar no vao depois da palavra
        Rectangle {
            visible: pc.p.breath === true
            width: 5; height: 18; radius: 2.5
            rotation: 20
            color: Theme.neonAmber
            x: body.width + 7
            y: txt.implicitHeight * 0.12
        }
    }

    // ---- linha que esta saindo (ja cantada, toda acesa)
    Item {
        id: outLine
        width: root.width
        opacity: 0
        Row {
            anchors.horizontalCenter: parent.horizontalCenter
            spacing: 0
            scale: Math.min(1, root.width / Math.max(1, implicitWidth))
            Repeater {
                model: root.leaving ? (root.leaving.pieces || []) : []
                Piece { now: 1e9 }
            }
        }
    }

    // ---- linha ativa: silaba por silaba
    Item {
        id: activeLine
        property real entering: 1
        width: root.width
        y: root.activeY
        transformOrigin: Item.Top
        visible: root.shown !== null
        opacity: (0.55 + 0.45 * entering) * (root.resting ? 0 : 1)
        Behavior on opacity { enabled: !swap.running; NumberAnimation { duration: Theme.smooth; easing.type: Theme.easing } }

        Item {
            id: activeRow
            anchors.horizontalCenter: parent.horizontalCenter
            width: baseRow.implicitWidth
            height: baseRow.implicitHeight
            scale: Math.min(1, root.width / Math.max(1, width))

            Row {
                id: baseRow
                spacing: 0
                Repeater {
                    model: root.shown ? (root.shown.pieces || []) : []
                    Piece { now: root.time }
                }
            }
        }
        // contagem para voltar a cantar: bolinhas sobre o comeco da linha,
        // uma apaga por segundo; a ultima some quando a voz entra
        Row {
            id: dots
            visible: root.countdown > 0
            spacing: 14
            x: activeRow.x + 4
            y: -height - Theme.s3
            Repeater {
                model: 4
                Rectangle {
                    required property int index
                    width: 18; height: 18; radius: 9
                    color: root.countdown > index ? Theme.neonAmber : "transparent"
                    border.color: Theme.neonAmber; border.width: 2
                    opacity: root.countdown > index ? 1 : 0.35
                }
            }
        }
    }

    // ---- proxima linha, apagada. O invólucro cuida da pausa longa; a
    // animacao da troca mexe so na opacidade do texto de dentro.
    Item {
        anchors.fill: parent
        opacity: root.emptyPause ? 0 : 1
        Behavior on opacity { NumberAnimation { duration: Theme.smooth; easing.type: Theme.easing } }
        Text {
            id: nextLine
            width: root.width
            y: root.nextY
            horizontalAlignment: Text.AlignHCenter
            elide: Text.ElideRight
            visible: root.upcoming !== null
            textFormat: Text.PlainText
            text: root.upcoming ? root.upcoming.words.map(x => x.w).join(" ") : ""
            color: Theme.textMuted
            font.family: Typography.text
            font.pixelSize: root.nextSize
            font.weight: Font.DemiBold
        }
    }
}
