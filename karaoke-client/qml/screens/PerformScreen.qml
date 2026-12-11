import QtQuick
import QtQuick.Layouts
import QtQuick.Dialogs
import QtQuick.Effects
import "../theme"
import "../components"

// Tela de execucao (FRONTEND.md 7.2). Tela de TV: nada abaixo de 24px.
// Nada anima aqui alem do que representa audio.
Item {
    id: root
    focus: true
    signal goToMicTest()
    signal goToLibrary()
    signal goToResult()

    readonly property string st: perform.state
    readonly property bool live: st === "playing" || st === "paused"

    function mmss(s) {
        s = Math.max(0, Math.round(s))
        var m = Math.floor(s / 60), r = s % 60
        return m + ":" + (r < 10 ? "0" : "") + r
    }

    // Le o motor uma vez por quadro de video, so enquanto toca.
    FrameAnimation {
        running: root.st === "playing"
        onTriggered: perform.tick()
    }

    Connections {
        target: perform
        function onNoteJudged(k, q, hit, who) { lane.judge(k, q, hit, who) }
    }

    // Sair da tela no meio da musica pausa
    onVisibleChanged: if (!visible && st === "playing") perform.togglePause()

    Keys.onSpacePressed: perform.togglePause()
    Keys.onReturnPressed: if (st === "ready" || st === "paused") perform.play()
    Keys.onEscapePressed: if (st === "playing") perform.togglePause()
    // [ adianta a letra, ] atrasa. Salvo por musica.
    Keys.onPressed: (e) => {
        if (!perform.hasLyrics) return
        if (e.key === Qt.Key_BracketLeft)  { perform.nudgeLyrics(-50); toastAnim.restart(); e.accepted = true }
        if (e.key === Qt.Key_BracketRight) { perform.nudgeLyrics(50);  toastAnim.restart(); e.accepted = true }
    }

    // ===== papel de parede: a capa da musica, desfocada, atras de tudo.
    // Imagem parada: o desfoque e calculado uma vez, nao a cada quadro.
    readonly property string wallSrc: app.wallpaperEnabled
        ? app.bannerFor(perform.packageDir, app.bannerRev) : ""
    readonly property bool hasWall: wallSrc !== "" && app.wallpaperOpacity > 0
    Image {
        id: wallImg
        anchors.fill: parent
        source: root.wallSrc
        fillMode: Image.PreserveAspectCrop
        sourceSize.width: 640          // desfocada, mais resolucao nao aparece
        asynchronous: true
        cache: true
        visible: false
    }
    MultiEffect {
        anchors.fill: parent
        source: wallImg
        visible: root.hasWall && wallImg.status === Image.Ready
        opacity: app.wallpaperOpacity
        blurEnabled: true
        blur: 1.0
        blurMax: 64
        saturation: -0.2
        Behavior on opacity { NumberAnimation { duration: Theme.smooth } }
    }

    FolderDialog {
        id: folderDialog
        title: "Escolha a pasta do pacote preparado"
        onAccepted: perform.loadFrom(selectedFolder.toString())
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        // ===== topo, 10%: cantor, musica, tempo restante
        Item {
            Layout.fillWidth: true
            Layout.preferredHeight: root.height * 0.10
            RowLayout {
                anchors { fill: parent; leftMargin: Theme.s6; rightMargin: Theme.s6 }
                spacing: Theme.s5
                Text {
                    text: perform.singer
                    color: Theme.neonMagenta
                    font.family: Typography.display
                    font.pixelSize: Typography.label + 4
                    font.weight: Font.Black
                }
                Text {
                    visible: perform.duet
                    text: "&  " + perform.singer2
                    color: Theme.neonCyan
                    font.family: Typography.display
                    font.pixelSize: Typography.label + 4
                    font.weight: Font.Black
                }
                Text {
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignHCenter
                    text: perform.title + (perform.artist ? "  ·  " + perform.artist : "")
                    color: Theme.textSecondary
                    font.family: Typography.text
                    font.pixelSize: Typography.label
                    font.weight: Font.DemiBold
                    elide: Text.ElideRight
                }
                Text {
                    text: perform.duration > 0 ? "−" + mmss(perform.duration - perform.time) : ""
                    color: Theme.textPrimary
                    font.family: Typography.text
                    font.pixelSize: Typography.label + 4
                    font.weight: Font.Bold
                    font.features: Typography.tabular
                }
            }
            // progresso da musica, fino, no pe do topo
            Rectangle {
                anchors.bottom: parent.bottom
                width: parent.width * (perform.duration > 0 ? perform.time / perform.duration : 0)
                height: 3
                color: Theme.neonViolet
            }
        }

        // ===== pista, 50%
        PerformLane {
            id: lane
            Layout.fillWidth: true
            Layout.preferredHeight: root.height * 0.50
            notes: perform.notes
            time: perform.time
            midiLow: perform.midiLow
            midiHigh: perform.midiHigh
            userMidi: perform.voiced ? perform.userMidi : 0
            cents: perform.cents
            currentNote: perform.currentNote
            glow: perform.glow
            trail: perform.trail
            duet: perform.duet
            trail2: perform.trail2
            userMidi2: perform.userMidi2
            cents2: perform.cents2
            backdrop: root.hasWall ? Theme.withAlpha(Theme.bgDeep, 0.45) : Theme.bgDeep
        }

        // ===== letra, 30%
        Item {
            Layout.fillWidth: true
            Layout.preferredHeight: root.height * 0.30

            // Introducao: barra de preenchimento ate a primeira nota, sem
            // contagem regressiva gigante.
            ColumnLayout {
                anchors.centerIn: parent
                visible: root.live && perform.time < perform.firstNoteStart - 0.3 && perform.firstNoteStart > 2
                spacing: Theme.s4
                Text {
                    Layout.alignment: Qt.AlignHCenter
                    text: "prepare-se"
                    color: Theme.textSecondary
                    font.family: Typography.text
                    font.pixelSize: Typography.lyricNext
                    font.weight: Font.DemiBold
                }
                Rectangle {
                    Layout.preferredWidth: 520; Layout.preferredHeight: 10
                    radius: 5; color: Theme.bgElevated
                    Rectangle {
                        width: parent.width * Math.min(1, perform.time / Math.max(0.1, perform.firstNoteStart))
                        height: parent.height; radius: 5; color: Theme.neonMagenta
                    }
                }
            }

            LyricBlock {
                anchors.fill: parent
                visible: root.live && perform.hasLyrics && !(perform.time < perform.firstNoteStart - 0.3 && perform.firstNoteStart > 2)
                lines: perform.lyricLines
                index: perform.lyricIndex
                time: perform.time - perform.lyricOffsetMs / 1000
            }

            // Ajuste fino da letra: [ e ] movem 50 ms. Aviso some sozinho.
            Text {
                id: offsetToast
                anchors { right: parent.right; bottom: parent.bottom; margins: Theme.s5 }
                opacity: 0
                text: "letra " + (perform.lyricOffsetMs >= 0 ? "+" : "−") + Math.abs(perform.lyricOffsetMs) + " ms"
                color: Theme.neonAmber
                font.family: Typography.text
                font.pixelSize: Typography.label
                font.weight: Font.Bold
                font.features: Typography.tabular
                SequentialAnimation {
                    id: toastAnim
                    NumberAnimation { target: offsetToast; property: "opacity"; to: 1; duration: Theme.instant }
                    PauseAnimation { duration: 1500 }
                    NumberAnimation { target: offsetToast; property: "opacity"; to: 0; duration: Theme.smooth }
                }
            }

            Text {
                anchors.centerIn: parent
                width: parent.width - Theme.s8 * 2
                visible: root.live && !perform.hasLyrics && !(perform.time < perform.firstNoteStart - 0.3 && perform.firstNoteStart > 2)
                horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap
                text: "Letra ainda não disponível para esta música"
                color: Theme.textMuted
                font.family: Typography.text
                font.pixelSize: Typography.label + 4
                font.weight: Font.DemiBold
            }
        }

        // ===== rodape, 10%: pontuacao ao vivo e combo
        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true
            RowLayout {
                anchors { fill: parent; leftMargin: Theme.s6; rightMargin: Theme.s6 }
                spacing: Theme.s5
                Rectangle {
                    Layout.preferredWidth: root.width * 0.35
                    Layout.preferredHeight: 16
                    radius: 8
                    color: Theme.bgElevated
                    Rectangle {
                        id: scoreFill
                        property real v: perform.liveScore
                        Behavior on v { NumberAnimation { duration: 400; easing.type: Theme.easing } }
                        width: parent.width * Math.max(0, Math.min(1, v / 100))
                        height: parent.height; radius: 8
                        color: Theme.neonMagenta
                    }
                }
                ScoreCounter {
                    value: perform.liveScore
                    size: Typography.title
                }
                Item { Layout.fillWidth: true }
                // dupla: a segunda pessoa espelhada a direita, na cor dela
                ScoreCounter {
                    visible: perform.duet
                    value: perform.liveScore2
                    size: Typography.title
                }
                Rectangle {
                    visible: perform.duet
                    Layout.preferredWidth: root.width * 0.35
                    Layout.preferredHeight: 16
                    radius: 8
                    color: Theme.bgElevated
                    Rectangle {
                        property real v: perform.liveScore2
                        Behavior on v { NumberAnimation { duration: 400; easing.type: Theme.easing } }
                        anchors.right: parent.right
                        width: parent.width * Math.max(0, Math.min(1, v / 100))
                        height: parent.height; radius: 8
                        color: Theme.neonCyan
                    }
                }
                Text {
                    visible: !perform.duet && perform.combo >= 2
                    text: "combo ×" + perform.combo
                    color: Theme.neonCyan
                    font.family: Typography.display
                    font.pixelSize: Typography.label + 8
                    font.weight: Font.Black
                    font.features: Typography.tabular
                }
            }
        }
    }

    // Aviso ao vivo: microfone ouvindo a caixa. Representa audio, entao pode
    // aparecer durante a musica. Fica fixo enquanto a condicao durar.
    Rectangle {
        anchors { horizontalCenter: parent.horizontalCenter; top: parent.top; topMargin: parent.height * 0.12 }
        visible: root.live && (perform.bleedWarn || perform.bleedWarn2)
        width: warnText.implicitWidth + Theme.s7
        height: 64
        radius: Theme.radiusPill
        color: Theme.withAlpha(Theme.bgDeep, 0.92)
        border.color: Theme.neonAmber
        border.width: 2
        Row {
            id: warnText
            anchors.centerIn: parent
            spacing: Theme.s2
            Icon { anchors.verticalCenter: parent.verticalCenter; name: "alert"; color: Theme.neonAmber; size: 20 }
            Text {
                text: "O microfone está ouvindo a música. Use fone de ouvido."
                color: Theme.neonAmber
                font.family: Typography.text
                font.pixelSize: Typography.label
                font.weight: Font.Bold
            }
        }
    }

    // ================= sobreposicoes de estado =================
    Rectangle {
        anchors.fill: parent
        visible: root.st !== "playing"
        color: root.st === "paused" || root.st === "finished" ? Theme.bgOverlay : "transparent"
    }

    // vazio / carregando / pronto / erro / calculando
    ColumnLayout {
        anchors.centerIn: parent
        width: Math.min(parent.width - Theme.s8 * 2, 900)
        visible: ["empty", "loading", "ready", "error", "finishing", "paused", "finished"].indexOf(root.st) >= 0
        spacing: Theme.s5

        Rectangle {
            Layout.alignment: Qt.AlignHCenter
            Layout.preferredWidth: box.implicitWidth + Theme.s8
            Layout.preferredHeight: box.implicitHeight + Theme.s7
            radius: Theme.radiusLg
            color: Theme.withAlpha(Theme.bgSurface, 0.96)
            border.color: root.st === "error" ? Theme.neonRed : Theme.bgElevated
            border.width: root.st === "error" ? 2 : 1

            ColumnLayout {
                id: box
                anchors.centerIn: parent
                spacing: Theme.s4
                width: Math.min(820, implicitWidth)

                Text {
                    Layout.alignment: Qt.AlignHCenter
                    text: ({ empty: "Pronto para cantar?", loading: "Carregando a música…", ready: "Tudo pronto",
                             error: "Algo deu errado", finishing: "Calculando a nota…", paused: "Pausado",
                             finished: "Música encerrada" })[root.st] || ""
                    color: root.st === "error" ? Theme.neonRed : Theme.textPrimary
                    font.family: Typography.display
                    font.pixelSize: Typography.title
                    font.weight: Font.Black
                }
                Text {
                    Layout.alignment: Qt.AlignHCenter
                    Layout.maximumWidth: 780
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                    visible: text !== ""
                    text: root.st === "error" ? perform.error
                        : root.st === "ready" ? perform.title + (perform.hasLyrics
                              ? "\nLetra: " + perform.lyricCheck.linesOk + " de " + perform.lyricCheck.lines + " linhas com sincronia confirmada"
                              : "\nSem letra")
                        : root.st === "empty" ? "Escolha uma música na biblioteca ou chame o próximo da fila"
                        : root.st === "paused" ? "Espaço para continuar"
                        : ""
                    color: root.st === "error" ? Theme.textPrimary : Theme.textSecondary
                    font.family: Typography.text
                    font.pixelSize: Typography.label
                }
                Row {
                    Layout.alignment: Qt.AlignHCenter
                    visible: root.st === "ready"
                    spacing: Theme.s2
                    Icon { anchors.verticalCenter: parent.verticalCenter; name: "headphones"; color: Theme.neonAmber; size: 20 }
                    Text {
                        text: "Fone no ouvido. Espaço ou Enter para começar."
                        color: Theme.neonAmber
                        font.family: Typography.text
                        font.pixelSize: Typography.label
                        font.weight: Font.DemiBold
                    }
                }
                RowLayout {
                    Layout.alignment: Qt.AlignHCenter
                    Layout.topMargin: Theme.s3
                    spacing: Theme.s4
                    NeonButton {
                        tv: true
                        visible: root.st === "empty"
                        primary: true
                        text: "Biblioteca"
                        onClicked: root.goToLibrary()
                    }
                    NeonButton {
                        tv: true
                        visible: root.st === "finished"
                        primary: true
                        text: "Ver a nota"
                        onClicked: root.goToResult()
                    }
                    NeonButton {
                        tv: true
                        visible: root.st === "finished"
                        accent: Theme.neonViolet
                        text: "Cantar de novo"
                        onClicked: perform.restart()
                    }
                    NeonButton {
                        tv: true
                        visible: root.st === "ready" || root.st === "paused"
                        primary: true
                        text: root.st === "paused" ? "Continuar" : "Começar"
                        onClicked: perform.play()
                    }
                    NeonButton {
                        tv: true
                        visible: root.st === "paused"
                        accent: Theme.neonCyan
                        text: "Encerrar e ver nota"
                        onClicked: perform.finishNow()
                    }
                    NeonButton {
                        tv: true
                        visible: root.st === "paused" || root.st === "error"
                        accent: Theme.neonViolet
                        text: "Recomeçar"
                        onClicked: perform.restart()
                    }
                    NeonButton {
                        tv: true
                        visible: root.st === "error"
                        accent: Theme.neonAmber
                        text: "Teste de microfone"
                        onClicked: root.goToMicTest()
                    }
                    NeonButton {
                        tv: true
                        visible: ["empty", "ready", "error"].indexOf(root.st) >= 0
                        accent: Theme.textMuted
                        text: "Outra pasta…"
                        onClicked: folderDialog.open()
                    }
                }
            }
        }
    }
}
