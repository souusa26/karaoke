import QtQuick
import QtQuick.Layouts
import QtQuick.Effects
import "../theme"
import "../components"

// Fim de musica (FRONTEND.md 7.3). Tela de TV: nada abaixo de 24px.
// Revelacao em sequencia, com ritmo:
//   1. total conta de 0 ao valor em 600 ms (OutBack)
//   2. as cinco dimensoes, escalonadas em 80 ms
//   3. comparacao com o melhor da pessoa nesta musica
//   4. posicao no ranking da sessao
//   5. botoes
Item {
    id: root
    signal goToPerform()
    signal goToQueue()

    readonly property var r: app.result
    readonly property bool has: r.total !== undefined
    readonly property var duo: r.duet || null          // dupla: segunda pessoa e soma
    // fracao da revelacao (0..1), para animar os tres numeros juntos
    readonly property real revealF: r.total ? Math.min(1.2, shownTotal / r.total) : (shownTotal > 0 ? 1 : 0)
    property bool detail: false

    readonly property var dims: [
        { k: "pitch", label: "Afinação" }, { k: "timing", label: "Ritmo" },
        { k: "stability", label: "Estabilidade" }, { k: "dynamics", label: "Dinâmica" },
        { k: "coverage", label: "Cobertura" }
    ]

    // ---- estado da revelacao, todo animado por uma unica sequencia
    property real shownTotal: 0
    property real dimsShown: 0          // 0..5: quantas barras ja apareceram (fracionario)
    property real stepCompare: 0
    property real stepRank: 0
    property real stepButtons: 0

    function mmss(s) {
        s = Math.max(0, Math.round(s))
        var m = Math.floor(s / 60), x = s % 60
        return m + ":" + (x < 10 ? "0" : "") + x
    }
    function noteName(m) {
        var n = ["Dó", "Dó♯", "Ré", "Ré♯", "Mi", "Fá", "Fá♯", "Sol", "Sol♯", "Lá", "Lá♯", "Si"]
        var k = Math.round(m)
        return n[((k % 12) + 12) % 12] + (Math.floor(k / 12) - 1)
    }

    SequentialAnimation {
        id: reveal
        PropertyAction { target: root; property: "detail"; value: false }
        PropertyAction { target: root; properties: "shownTotal,dimsShown,stepCompare,stepRank,stepButtons"; value: 0 }
        PauseAnimation { duration: Theme.smooth }
        NumberAnimation { target: root; property: "shownTotal"; to: root.r.total || 0; duration: Theme.dramatic; easing.type: Theme.easingReveal; easing.overshoot: 1.2 }
        NumberAnimation { target: root; property: "dimsShown"; to: 5; duration: 80 * 5 + Theme.quick }
        NumberAnimation { target: root; property: "stepCompare"; to: 1; duration: Theme.smooth; easing.type: Theme.easing }
        NumberAnimation { target: root; property: "stepRank"; to: 1; duration: Theme.smooth; easing.type: Theme.easing }
        NumberAnimation { target: root; property: "stepButtons"; to: 1; duration: Theme.quick; easing.type: Theme.easing }
    }
    Connections {
        target: app
        function onResultChanged() { reveal.restart() }
    }
    onVisibleChanged: if (visible && has && shownTotal === 0) reveal.restart()

    // ================= sem resultado ainda
    ColumnLayout {
        anchors.centerIn: parent
        visible: !root.has
        spacing: Theme.s4
        Text {
            Layout.alignment: Qt.AlignHCenter
            text: "Ninguém cantou ainda"
            color: Theme.textPrimary
            font.family: Typography.display
            font.pixelSize: Typography.title
            font.weight: Font.Black
        }
        Text {
            Layout.alignment: Qt.AlignHCenter
            text: "A nota aparece aqui quando a música acabar."
            color: Theme.textSecondary
            font.family: Typography.text
            font.pixelSize: Typography.label
        }
    }

    // ================= resultado
    // com o QR a direita, o resultado centraliza no espaco que sobra
    readonly property real qrSpace: qrCard.visible ? qrCard.width + Theme.s6 : 0
    ColumnLayout {
        anchors.centerIn: parent
        anchors.horizontalCenterOffset: -root.qrSpace / 2
        width: Math.min(parent.width - root.qrSpace - Theme.s8 * 2, 1000)
        visible: root.has && !root.detail
        spacing: Theme.s4

        Text {
            Layout.alignment: Qt.AlignHCenter
            text: (root.r.singer || "") + (root.duo ? " & " + root.duo.singer2 : "") + "  ·  " + (root.r.title || "")
            color: Theme.textSecondary
            font.family: Typography.text
            font.pixelSize: Typography.label
            font.weight: Font.DemiBold
            elide: Text.ElideRight
            Layout.maximumWidth: parent.width
        }

        // 1. total. Dupla: as duas notas e a soma no meio
        RowLayout {
            Layout.alignment: Qt.AlignHCenter
            visible: root.duo !== null
            spacing: Theme.s8
            component DuoScore: ColumnLayout {
                property string who: ""
                property real value: 0
                property color tint: Theme.neonMagenta
                property int size: 112
                property string note: ""
                spacing: 0
                Text { Layout.alignment: Qt.AlignHCenter; text: who; color: tint; font.family: Typography.text; font.pixelSize: Typography.label; font.weight: Font.Bold }
                Text {
                    Layout.alignment: Qt.AlignHCenter
                    text: Math.round(value)
                    color: tint
                    font.family: Typography.display
                    font.pixelSize: size
                    font.weight: Font.Black
                    font.features: Typography.tabular
                }
                Text { Layout.alignment: Qt.AlignHCenter; visible: note !== ""; text: note; color: Theme.textMuted; font.family: Typography.text; font.pixelSize: Typography.body }
            }
            DuoScore {
                who: root.r.singer || ""
                value: (root.r.total || 0) * root.revealF
                note: root.r.rejected ? "não entrou no ranking" : ""
            }
            DuoScore {
                who: "Dupla"
                value: root.duo ? root.duo.sum * root.revealF : 0
                tint: Theme.textPrimary
                size: 150
                note: "soma das duas notas"
            }
            DuoScore {
                who: root.duo ? root.duo.singer2 : ""
                value: root.duo ? root.duo.total2 * root.revealF : 0
                tint: Theme.neonCyan
                note: root.duo && root.duo.rejected2 ? "não entrou no ranking" : ""
            }
        }
        Text {
            visible: root.duo === null
            Layout.alignment: Qt.AlignHCenter
            text: Math.round(root.shownTotal)
            color: Theme.neonMagenta
            font.family: Typography.display
            font.pixelSize: 168
            font.weight: Font.Black
            font.features: Typography.tabular
            layer.enabled: true
            layer.effect: MultiEffect {
                shadowEnabled: true
                shadowColor: Theme.withAlpha(Theme.neonMagenta, 0.8)
                shadowBlur: 0.8
                shadowHorizontalOffset: 0
                shadowVerticalOffset: 0
            }
        }

        // vazamento de caixa: claro e sem acusacao
        Text {
            Layout.alignment: Qt.AlignHCenter
            Layout.maximumWidth: 900
            visible: root.r.rejected === true || (root.duo !== null && root.duo.rejected2)
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            text: "O microfone captou a caixa de som, essa não entrou no ranking."
            color: Theme.neonAmber
            font.family: Typography.text
            font.pixelSize: Typography.label
            font.weight: Font.DemiBold
        }

        // 2. as cinco dimensoes
        ColumnLayout {
            Layout.alignment: Qt.AlignHCenter
            Layout.preferredWidth: 820
            spacing: Theme.s2
            Repeater {
                model: root.dims
                delegate: RowLayout {
                    id: dim
                    required property var modelData
                    required property int index
                    readonly property real v: root.r[modelData.k] || 0
                    readonly property real v2: root.duo ? (root.duo.dims2[modelData.k] || 0) : 0
                    // cada barra aparece 80 ms depois da anterior e cresce
                    readonly property real p: Math.max(0, Math.min(1, root.dimsShown - index))
                    Layout.fillWidth: true
                    spacing: Theme.s4
                    opacity: p
                    Text {
                        Layout.preferredWidth: 220
                        text: dim.modelData.label
                        color: Theme.textSecondary
                        font.family: Typography.text
                        font.pixelSize: Typography.label
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 4
                        Rectangle {
                            Layout.fillWidth: true
                            Layout.preferredHeight: root.duo ? 10 : 14
                            radius: height / 2
                            color: Theme.bgElevated
                            Rectangle {
                                width: parent.width * dim.v / 100 * dim.p
                                height: parent.height; radius: height / 2
                                color: root.duo ? Theme.neonMagenta
                                     : dim.v >= 75 ? Theme.neonCyan : dim.v >= 45 ? Theme.neonAmber : Theme.neonRed
                            }
                        }
                        Rectangle {
                            visible: root.duo !== null
                            Layout.fillWidth: true
                            Layout.preferredHeight: 10
                            radius: 5
                            color: Theme.bgElevated
                            Rectangle {
                                width: parent.width * dim.v2 / 100 * dim.p
                                height: parent.height; radius: 5
                                color: Theme.neonCyan
                            }
                        }
                    }
                    Text {
                        Layout.preferredWidth: root.duo ? 120 : 70
                        horizontalAlignment: Text.AlignRight
                        text: Math.round(dim.v * dim.p) + (root.duo ? " / " + Math.round(dim.v2 * dim.p) : "")
                        color: Theme.textPrimary
                        font.family: Typography.text
                        font.pixelSize: Typography.label
                        font.weight: Font.Bold
                        font.features: Typography.tabular
                    }
                }
            }
        }

        // 3. comparacao com o melhor da pessoa nesta musica
        Text {
            Layout.alignment: Qt.AlignHCenter
            Layout.topMargin: Theme.s3
            opacity: root.stepCompare
            visible: root.duo === null || root.r.demo === true
            text: {
                if (root.r.demo) return "Demonstração: não entra no ranking"
                if (!root.r.saved) return ""
                var b = root.r.bestBefore
                if (b < 0) return "Primeira vez de " + root.r.singer + " nesta música"
                var d = Math.round(root.r.total - b)
                if (root.r.rejected) return "Seu melhor nesta música continua " + Math.round(b)
                if (d > 0) return "Novo recorde pessoal: +" + d + " sobre o seu melhor (" + Math.round(b) + ")"
                if (d === 0) return "Igualou o seu melhor nesta música (" + Math.round(b) + ")"
                return "Seu melhor nesta música: " + Math.round(b) + "  (" + d + ")"
            }
            color: root.r.saved && root.r.bestBefore >= 0 && root.r.total > root.r.bestBefore && !root.r.rejected
                   ? Theme.neonCyan : Theme.textPrimary
            font.family: Typography.text
            font.pixelSize: Typography.label
            font.weight: Font.DemiBold
        }

        // 4. posicao no ranking da sessao
        Text {
            Layout.alignment: Qt.AlignHCenter
            opacity: root.stepRank
            visible: root.r.saved === true && root.r.rank > 0
            text: root.duo
                  ? "Ranking da festa: " + root.r.singer + " em " + root.r.rank + "º, "
                    + root.duo.singer2 + " em " + root.duo.rank2 + "º, entre " + root.r.rankOf + " pessoas"
                  : root.r.rank + "º lugar no ranking da festa, entre " + root.r.rankOf
                    + (root.r.rankOf === 1 ? " pessoa" : " pessoas")
            color: root.r.rank === 1 ? Theme.neonAmber : Theme.textSecondary
            font.family: Typography.text
            font.pixelSize: Typography.label
        }
        Text {
            Layout.alignment: Qt.AlignHCenter
            opacity: root.stepRank
            visible: root.duo === null
            text: "nível " + ({"facil": "Fácil", "medio": "Médio", "dificil": "Difícil", "muito_dificil": "Muito difícil"}[root.r.difficulty || "muito_dificil"]) + "   ·   "
                  + "maior combo ×" + (root.r.best_combo || 0) + "   ·   " + (root.r.notes_hit || 0)
                  + " de " + (root.r.notes_total || 0) + " notas acertadas"
            color: Theme.textMuted
            font.family: Typography.text
            font.pixelSize: Typography.label
            font.features: Typography.tabular
        }

        // 5. botoes
        RowLayout {
            Layout.alignment: Qt.AlignHCenter
            Layout.topMargin: Theme.s4
            spacing: Theme.s4
            opacity: root.stepButtons
            enabled: root.stepButtons > 0.5
            NeonButton {
                tv: true
                primary: !app.hasNext
                text: "Cantar de novo"
                onClicked: app.singAgain()
            }
            NeonButton {
                tv: true
                primary: app.hasNext
                accent: app.hasNext ? Theme.neonMagenta : Theme.textMuted
                enabled: app.hasNext
                text: app.hasNext ? "Próximo da fila" : "Fila vazia"
                onClicked: app.startNext()
            }
            NeonButton {
                tv: true
                accent: Theme.neonViolet
                visible: (root.r.worst || []).length > 0
                text: "Ver detalhe"
                onClicked: root.detail = true
            }
        }
    }

    // ================= QR da festa: quem quer cantar pede a musica daqui
    // mesmo, sem ir a tela da fila
    Rectangle {
        id: qrCard
        readonly property var net: app.network
        visible: root.has && !root.detail && net.running
        opacity: root.stepButtons
        anchors { right: parent.right; bottom: parent.bottom; margins: Theme.s6 }
        width: 240
        height: qrCol.implicitHeight + Theme.s5 * 2
        radius: Theme.radiusLg
        color: Theme.withAlpha(Theme.bgSurface, 0.9)
        border.color: Theme.bgElevated
        ColumnLayout {
            id: qrCol
            anchors { fill: parent; margins: Theme.s5 }
            spacing: Theme.s3
            Text {
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                text: "Quer cantar?"
                color: Theme.textPrimary
                font.family: Typography.text
                font.pixelSize: Typography.label
                font.weight: Font.Bold
            }
            Text {
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignHCenter
                text: "aponte a câmera do celular"
                color: Theme.textSecondary
                font.family: Typography.text
                font.pixelSize: Typography.body
            }
            Rectangle {
                Layout.fillWidth: true
                Layout.preferredHeight: width
                color: "white"
                radius: Theme.radiusMd
                Image {
                    anchors { fill: parent; margins: Theme.s2 }
                    source: qrCard.visible ? "image://qr/" + encodeURIComponent(qrCard.net.url) : ""
                    smooth: false
                    fillMode: Image.PreserveAspectFit
                }
            }
            Text {
                Layout.fillWidth: true
                horizontalAlignment: Text.AlignHCenter
                text: "código " + app.sessionCode
                color: Theme.textSecondary
                font.family: Typography.mono
                font.pixelSize: Typography.body
            }
        }
    }

    // ================= detalhe: as cinco notas mais desafinadas
    ColumnLayout {
        anchors.centerIn: parent
        width: Math.min(parent.width - Theme.s8 * 2, 1000)
        visible: root.has && root.detail
        spacing: Theme.s4

        Text {
            Layout.alignment: Qt.AlignHCenter
            text: "Onde mais escapou"
            color: Theme.textPrimary
            font.family: Typography.display
            font.pixelSize: Typography.title
            font.weight: Font.Black
        }
        Text {
            Layout.alignment: Qt.AlignHCenter
            text: "As cinco notas mais longe do tom, no instante em que aparecem na música"
            color: Theme.textSecondary
            font.family: Typography.text
            font.pixelSize: Typography.label
        }
        Repeater {
            model: root.r.worst || []
            delegate: Rectangle {
                id: wrow
                required property var modelData
                Layout.fillWidth: true
                Layout.preferredHeight: 72
                radius: Theme.radiusMd
                color: Theme.bgSurface
                border.color: Theme.bgElevated
                readonly property real c: modelData.cents
                RowLayout {
                    anchors { fill: parent; leftMargin: Theme.s5; rightMargin: Theme.s5 }
                    spacing: Theme.s5
                    Text {
                        text: root.mmss(wrow.modelData.start)
                        color: Theme.textPrimary
                        font.family: Typography.mono
                        font.pixelSize: Typography.label
                        font.features: Typography.tabular
                        Layout.preferredWidth: 110
                    }
                    Text {
                        text: root.noteName(wrow.modelData.midi)
                        color: Theme.textSecondary
                        font.family: Typography.text
                        font.pixelSize: Typography.label
                        Layout.preferredWidth: 120
                    }
                    // seta e palavra, nao so cor (secao 9)
                    Icon {
                        name: wrow.c > 0 ? "arrow-up" : "arrow-down"
                        color: Theme.pitchColor(wrow.c)
                        size: 14
                    }
                    Text {
                        text: (wrow.c > 0 ? "acima" : "abaixo") + " " + Math.abs(Math.round(wrow.c)) + " cents"
                              + (Math.abs(wrow.c) >= 100 ? "  (≈ " + (Math.abs(wrow.c) / 100).toFixed(1) + " semitom)" : "")
                        color: Theme.pitchColor(wrow.c)
                        font.family: Typography.text
                        font.pixelSize: Typography.label
                        font.weight: Font.DemiBold
                        Layout.fillWidth: true
                    }
                }
            }
        }
        NeonButton {
            Layout.alignment: Qt.AlignHCenter
            Layout.topMargin: Theme.s4
            tv: true
            text: "Voltar"
            onClicked: root.detail = false
        }
    }
}
