import QtQuick
import QtQuick.Layouts
import QtQuick.Effects
import QtMultimedia
import "../theme"
import "../components"

// Fim de musica (FRONTEND.md 7.3). Tela de TV: nada abaixo de 24px.
// Revelacao em sequencia, com ritmo:
//   1. total conta de 0 ao valor em 600 ms (OutBack)
//   2. as quatro barras, escalonadas em 80 ms
//   3. comparacao com o melhor da pessoa nesta musica
//   4. posicao no ranking da sessao
//   5. botoes
Item {
    id: root
    signal goToPerform()
    signal goToQueue()

    readonly property var r: app.result
    readonly property var info: app.resultInfo         // recorde e lugar no ranking (chega depois da nota)
    readonly property bool has: r.total !== undefined
    readonly property var duo: r.duet || null          // dupla: segunda pessoa e soma
    // dupla: o microfone de uma das pessoas nao trouxe som nenhum. A nota e so da
    // outra: antes as duas ficavam sem (23/12/2026)
    readonly property bool mute1: duo !== null && r.silent === true
    readonly property bool mute2: duo !== null && duo.silent2 === true
    readonly property bool muted: mute1 || mute2
    // fracao da revelacao (0..1), para animar os tres numeros juntos
    readonly property real goal: duo ? (duo.sum || 0) : (r.total || 0)
    readonly property real revealF: goal ? Math.min(1.2, shownTotal / goal) : 0
    property bool detail: false

    // "Dinamica" conta na nota (8%) mas nao aparece: ficou entre 0 e 38 nas 24
    // musicas cantadas de verdade, barra vermelha para todo mundo (22/12/2026)
    readonly property var dims: [
        { k: "pitch", label: "Afinação" }, { k: "timing", label: "Ritmo" },
        { k: "stability", label: "Estabilidade" }, { k: "coverage", label: "Cobertura" }
    ]
    // o microfone ouviu a caixa de som: a nota vale, com uma marca no ranking
    readonly property bool speaker: r.heard_speaker === true
    readonly property bool speaker2: duo !== null && duo.speaker2 === true

    // ---- estado da revelacao, todo animado por uma unica sequencia
    property real shownTotal: 0
    property real dimsShown: 0          // quantas barras ja apareceram (fracionario)
    property real stepCompare: 0
    property real stepRank: 0
    property real stepButtons: 0
    property real lockPulse: 0          // 0..1..0 quando a nota trava (prato)
    property real confettiT: 0          // 0..1: queda do confete (nota alta)
    // com som: a nota conta durante o rufar e trava no prato
    readonly property bool rolling: app.endSound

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

    // nota que decide a frase e o som: na dupla, a media das duas
    readonly property real headline: duo && !muted ? goal / 2 : goal
    // frase de efeito pela faixa da nota; varia com a nota para nao repetir sempre
    readonly property string phrase: {
        if (!has) return ""
        var t = headline, k = Math.round(t)
        var pick = function (l) { return l[k % l.length] }
        if (t >= 90) return pick(["Você é um astro!", "Show de bola, que apresentação!", "Arrasou do começo ao fim!"])
        if (t >= 75) return pick(["Mandou muito bem!", "Que voz, hein!", "Afinadíssimo!"])
        if (t >= 60) return pick(["Muito bem!", "Boa! Tá no caminho certo", "Bonito de ouvir!"])
        if (t >= 40) return pick(["Foi bonito! Bora de novo?", "Tá esquentando a voz!", "Quase lá, tenta outra vez!"])
        return pick(["Valeu a coragem!", "Tente outra vez!", "O importante é cantar!"])
    }

    // vinheta do fim (engine/sfx.py), na mesma saida de audio da musica
    MediaDevices { id: sfxDevices }
    MediaPlayer {
        id: sfx
        audioOutput: AudioOutput {
            volume: 0.8
            device: {
                var want = audio.outputName, outs = sfxDevices.audioOutputs
                for (var i = 0; i < outs.length; i++)
                    if (want !== "" && (outs[i].description === want || want.indexOf(outs[i].description) === 0 || outs[i].description.indexOf(want) === 0))
                        return outs[i]
                return sfxDevices.defaultAudioOutput
            }
        }
    }
    function playEndSound() {
        if (!app.endSound || !root.has || !root.visible) return
        var u = app.endSoundFor(root.headline)
        if (u === "") return
        sfx.stop(); sfx.source = u; sfx.play()
    }

    SequentialAnimation {
        id: reveal
        PropertyAction { target: root; property: "detail"; value: false }
        PropertyAction { target: root; properties: "shownTotal,dimsShown,stepCompare,stepRank,stepButtons"; value: 0 }
        PauseAnimation { duration: Theme.smooth }
        PropertyAction { target: root; properties: "lockPulse,confettiT"; value: 0 }
        ScriptAction { script: root.playEndSound() }
        NumberAnimation { target: root; property: "shownTotal"; to: root.goal
                          duration: root.rolling ? app.endRollMs : Theme.dramatic
                          easing.type: root.rolling ? Easing.OutCubic : Theme.easingReveal; easing.overshoot: 1.2 }
        ScriptAction { script: { lockAnim.restart(); if (root.headline >= 60) confettiAnim.restart() } }
        NumberAnimation { target: root; property: "dimsShown"; to: root.dims.length; duration: 80 * root.dims.length + Theme.quick }
        NumberAnimation { target: root; property: "stepCompare"; to: 1; duration: Theme.smooth; easing.type: Theme.easing }
        NumberAnimation { target: root; property: "stepRank"; to: 1; duration: Theme.smooth; easing.type: Theme.easing }
        NumberAnimation { target: root; property: "stepButtons"; to: 1; duration: Theme.quick; easing.type: Theme.easing }
    }
    SequentialAnimation {
        id: lockAnim
        NumberAnimation { target: root; property: "lockPulse"; from: 0; to: 1; duration: 90; easing.type: Easing.OutQuad }
        NumberAnimation { target: root; property: "lockPulse"; to: 0; duration: 700; easing.type: Easing.OutCubic }
    }
    NumberAnimation { id: confettiAnim; target: root; property: "confettiT"; from: 0; to: 1; duration: 3200 }

    // clarao rapido quando a nota trava
    Rectangle {
        anchors.fill: parent
        z: 20
        color: root.headline >= 75 ? Theme.neonCyan : Theme.neonMagenta
        opacity: 0.18 * root.lockPulse
        visible: opacity > 0
    }
    // confete (so retangulos e circulos, nada de emoji), so em nota alta
    Item {
        anchors.fill: parent
        z: 21
        visible: root.confettiT > 0 && root.confettiT < 1
        Repeater {
            model: 56
            Rectangle {
                required property int index
                readonly property real seed: Math.abs(Math.sin(index * 12.9898) * 43758.5453) % 1
                readonly property real seed2: Math.abs(Math.sin(index * 78.233) * 12543.123) % 1
                readonly property real seed3: Math.abs(Math.sin(index * 37.719) * 24634.634) % 1
                readonly property real t: root.confettiT
                width: 8 + seed2 * 8
                height: index % 3 === 0 ? width : width * 0.45
                radius: index % 3 === 0 ? width / 2 : 1
                color: [Theme.neonMagenta, Theme.neonCyan, Theme.neonAmber, Theme.neonViolet][index % 4]
                x: seed * parent.width + Math.sin(t * 6 + index) * 30
                // comeca espalhado acima da tela e cai em velocidades diferentes
                y: -30 - seed3 * parent.height * 0.7 + t * (parent.height * 1.7 + 60) * (0.75 + seed2 * 0.35)
                rotation: t * 720 * (seed2 - 0.5)
                opacity: 1 - Math.max(0, t - 0.85) * 6.6
            }
        }
    }

    Connections {
        target: app
        function onResultChanged() { reveal.restart() }
    }
    onVisibleChanged: {
        if (!visible) sfx.stop()
        else if (has && shownTotal === 0) reveal.restart()
    }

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
        objectName: "resultColumn"
        anchors.centerIn: parent
        // as linhas de aviso variam (sem internet, recorde, lugar): se nao couber, encolhe
        scale: Math.min(1, (parent.height - Theme.s4 * 2) / Math.max(1, implicitHeight))
        anchors.horizontalCenterOffset: -root.qrSpace / 2
        width: Math.min(parent.width - root.qrSpace - Theme.s8 * 2, 1000)
        visible: root.has && !root.detail
        spacing: Theme.s4

        // quem cantou: foto (ou inicial) e nome, com a musica
        Row {
            Layout.alignment: Qt.AlignHCenter
            spacing: Theme.s4
            Avatar {
                anchors.verticalCenter: parent.verticalCenter
                width: 96; ringWidth: 3
                name: root.r.singer || ""
                photo: root.r.photo || ""
                tint: Theme.neonMagenta
            }
            Avatar {
                anchors.verticalCenter: parent.verticalCenter
                visible: root.duo !== null
                width: 96; ringWidth: 3
                name: root.duo ? root.duo.singer2 : ""
                photo: root.duo ? (root.duo.photo2 || "") : ""
                tint: Theme.neonCyan
            }
            Column {
                anchors.verticalCenter: parent.verticalCenter
                Text {
                    width: Math.min(implicitWidth, 700)
                    textFormat: Text.PlainText
                    text: (root.r.singer || "") + (root.duo ? " & " + root.duo.singer2 : "")
                    color: Theme.textPrimary
                    font.family: Typography.display
                    font.pixelSize: 40
                    font.weight: Font.Black
                    elide: Text.ElideRight
                }
                Text {
                    width: Math.min(implicitWidth, 700)
                    textFormat: Text.PlainText
                    text: (root.r.title || "") + (root.r.artist ? "  ·  " + root.r.artist : "")
                    color: Theme.textSecondary
                    font.family: Typography.text
                    font.pixelSize: Typography.label
                    font.weight: Font.DemiBold
                    elide: Text.ElideRight
                }
            }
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
                property bool mute: false
                spacing: 0
                Text { textFormat: Text.PlainText; Layout.alignment: Qt.AlignHCenter; text: who; color: tint; font.family: Typography.text; font.pixelSize: Typography.label; font.weight: Font.Bold }
                Text {
                    Layout.alignment: Qt.AlignHCenter
                    text: mute ? "sem nota" : Math.round(value)
                    color: mute ? Theme.textMuted : tint
                    font.family: Typography.display
                    font.pixelSize: mute ? Typography.title : size
                    font.weight: Font.Black
                    font.features: Typography.tabular
                    scale: 1 + 0.12 * root.lockPulse
                }
                Text { Layout.alignment: Qt.AlignHCenter; text: note || " "; color: Theme.textMuted; font.family: Typography.text; font.pixelSize: Typography.body }
            }
            DuoScore {
                who: root.r.singer || ""
                value: (root.r.total || 0) * root.revealF
                mute: root.mute1
                note: root.speaker ? "com caixa de som" : ""
            }
            DuoScore {
                visible: !root.muted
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
                mute: root.mute2
                note: root.speaker2 ? "com caixa de som" : ""
            }
        }
        Text {
            visible: root.duo === null
            Layout.alignment: Qt.AlignHCenter
            text: Math.round(root.shownTotal)
            color: Theme.neonMagenta
            font.family: Typography.display
            font.pixelSize: 168
            scale: 1 + 0.12 * root.lockPulse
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

        // frase de efeito, logo depois da nota
        Text {
            Layout.alignment: Qt.AlignHCenter
            visible: root.phrase !== ""
            opacity: Math.max(0, Math.min(1, root.dimsShown))
            text: root.phrase
            color: root.headline >= 75 ? Theme.neonCyan : Theme.textPrimary
            font.family: Typography.display
            font.pixelSize: 40
            font.weight: Font.Black
        }

        // dupla com um microfone mudo: diz de quem e a nota
        RowLayout {
            objectName: "muteNote"
            Layout.alignment: Qt.AlignHCenter
            Layout.fillWidth: false
            Layout.maximumWidth: parent.width
            visible: root.muted
            spacing: Theme.s3
            Icon { name: "mic"; color: Theme.neonAmber; size: 26 }
            Text {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                text: root.duo ? "O microfone de " + (root.mute1 ? root.r.singer : root.duo.singer2)
                                 + " não trouxe som: a nota é só de " + (root.mute1 ? root.duo.singer2 : root.r.singer) : ""
                color: Theme.neonAmber
                font.family: Typography.text
                font.pixelSize: Typography.label
                font.weight: Font.DemiBold
            }
        }

        // caixa de som: claro e sem acusacao. O sinal e o mesmo do ranking
        RowLayout {
            objectName: "speakerNote"
            Layout.alignment: Qt.AlignHCenter
            Layout.fillWidth: false                  // so o tamanho do texto, para ficar no centro
            Layout.maximumWidth: parent.width
            visible: (root.speaker || root.speaker2) && root.r.demo !== true
            spacing: Theme.s3
            Icon { name: "speaker"; color: Theme.neonAmber; size: 26 }
            Text {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: "O microfone ouviu a caixa: a nota vale, com este sinal no ranking"
                color: Theme.neonAmber
                font.family: Typography.text
                font.pixelSize: Typography.label
                font.weight: Font.DemiBold
            }
        }

        // 2. as quatro barras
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
                            visible: !root.mute1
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
                            visible: root.duo !== null && !root.mute2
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
                        text: root.mute1 ? Math.round(dim.v2 * dim.p)
                              : Math.round(dim.v * dim.p) + (root.duo && !root.mute2 ? " / " + Math.round(dim.v2 * dim.p) : "")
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
                if (root.info.pending || root.info.error || !root.info.saved) return ""
                var b = root.info.bestBefore
                if (b < 0) return "Primeira vez de " + root.r.singer + " nesta música"
                var d = Math.round(root.r.total - b)
                if (d > 0) return "Novo recorde pessoal: +" + d + " sobre o seu melhor (" + Math.round(b) + ")"
                if (d === 0) return "Igualou o seu melhor nesta música (" + Math.round(b) + ")"
                return "Seu melhor nesta música: " + Math.round(b) + "  (" + d + ")"
            }
            color: root.info.saved && root.info.bestBefore >= 0 && root.r.total > root.info.bestBefore
                   ? Theme.neonCyan : Theme.textPrimary
            font.family: Typography.text
            font.pixelSize: Typography.label
            font.weight: Font.DemiBold
        }

        // sem internet a nota nao se perde: fica aqui e sobe quando a conexao voltar
        Text {
            Layout.alignment: Qt.AlignHCenter
            Layout.maximumWidth: parent.width
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            opacity: root.stepCompare
            visible: text !== ""
            textFormat: Text.PlainText
            text: root.info.pending ? "Sem internet agora: a nota está guardada e entra no ranking quando a conexão voltar"
                  : root.info.error ? "Atenção: " + root.info.error : ""
            color: Theme.neonAmber
            font.family: Typography.text
            font.pixelSize: Typography.label
            font.weight: Font.DemiBold
        }

        // 4. posicao no ranking da sessao
        Text {
            Layout.alignment: Qt.AlignHCenter
            opacity: root.stepRank
            visible: root.info.saved === true && Math.max(root.info.rank, root.info.rank2) > 0
            textFormat: Text.PlainText
            text: root.muted
                  ? "Ranking da festa: " + (root.mute1 ? root.duo.singer2 : root.r.singer) + " em "
                    + Math.max(root.info.rank, root.info.rank2) + "º, entre " + root.info.rankOf
                    + (root.info.rankOf === 1 ? " pessoa" : " pessoas")
                  : root.duo
                  ? "Ranking da festa: " + root.r.singer + " em " + root.info.rank + "º, "
                    + root.duo.singer2 + " em " + root.info.rank2 + "º, entre " + root.info.rankOf + " pessoas"
                  : root.info.rank + "º lugar no ranking da festa, entre " + root.info.rankOf
                    + (root.info.rankOf === 1 ? " pessoa" : " pessoas")
                    + (root.info.level ? " no nível " + root.info.level : "")
            color: root.info.rank === 1 ? Theme.neonAmber : Theme.textSecondary
            font.family: Typography.text
            font.pixelSize: Typography.label
        }
        Text {
            Layout.alignment: Qt.AlignHCenter
            opacity: root.stepRank
            visible: root.duo === null
            text: "nível " + ({"muito_facil": "Muito fácil", "facil": "Fácil", "medio": "Médio", "dificil": "Difícil", "muito_dificil": "Muito difícil"}[root.r.difficulty || "muito_dificil"]) + "   ·   "
                  + (root.r.transpose ? "tom " + (root.r.transpose > 0 ? "+" : "−") + Math.abs(root.r.transpose) + "   ·   " : "")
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
        objectName: "resultQr"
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
