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
    // alguem foi chamado (pela fila ou pela biblioteca) e a musica ainda nao comecou
    readonly property bool calling: (st === "loading" || st === "ready") && perform.singer !== "" && perform.singer !== "Você"

    // Introducao: "prepare-se" com a primeira linha ja a mostra. Sai quando a letra
    // assume, 4 s antes da voz, com a contagem dela; sem letra, ou com voz antes da
    // primeira linha, sai junto com a primeira nota. Introducao curta: a letra aparece
    // direto. Antes a linha so vinha 0,3 s antes da primeira nota (23/12/2026).
    readonly property real voiceAt: perform.firstNoteStart - 0.3
    readonly property real lineAt: lyric.lines.length > 0 ? lyric.lines[0].start + perform.lyricOffsetMs / 1000 - lyric.lead : 1e9
    readonly property real introEnd: perform.firstNoteStart > 2 && lineAt > 2 ? Math.min(voiceAt, lineAt) : 0
    readonly property bool intro: live && perform.time < introEnd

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

    // Sair da tela no meio da musica pausa; no meio da contagem, cancela
    onVisibleChanged: if (!visible) {
        cancelResume()
        if (st === "playing") perform.togglePause()
    }

    // Contagem de 3 s antes do som, ao comecar e ao voltar da pausa, para quem
    // canta se preparar: em 7 das 40 musicas a letra comeca antes dos 2 s.
    property int resumeLeft: 0
    readonly property bool resuming: resumeLeft > 0
    function go() {
        if (resuming || (st !== "paused" && st !== "ready")) return
        // som que parou: abre de novo antes de contar. Se ainda nao deu, o texto do
        // painel diz por que, e pisca para mostrar que tentou
        if (!perform.reopen()) { triedAgain.restart(); return }
        resumeLeft = 3; resumeTimer.restart()
    }
    function cancelResume() { resumeLeft = 0; resumeTimer.stop() }
    onStChanged: {
        cancelResume()
        if (st === "loading") { speakerSaid = false; speakerTimer.stop(); micTimer.stop() }
    }
    Timer {
        id: resumeTimer
        interval: 1000; repeat: true
        onTriggered: {
            root.resumeLeft -= 1
            if (root.resumeLeft <= 0) { stop(); perform.play() }
        }
    }

    Keys.onSpacePressed: {
        if (resuming) cancelResume()
        else if (st === "playing") perform.togglePause()
        else go()
    }
    Keys.onReturnPressed: if (!resuming) go()
    Keys.onEscapePressed: {
        if (resuming) cancelResume()
        else if (st === "playing") perform.togglePause()
    }
    // [ adianta a letra, ] atrasa. Salvo por musica.
    // - e + (ou =) mudam o tom antes de comecar
    Keys.onPressed: (e) => {
        if (st === "ready" && e.key === Qt.Key_Minus) { perform.setKey(perform.key - 1); e.accepted = true; return }
        if (st === "ready" && (e.key === Qt.Key_Plus || e.key === Qt.Key_Equal)) { perform.setKey(perform.key + 1); e.accepted = true; return }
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

    // ===== "a seguir": quem canta depois, no canto (fila da festa). Nos ultimos
    // 20 s fica em destaque para a pessoa se preparar. Sem animacao (regra 4.6).
    Rectangle {
        id: nextChip
        readonly property var n: app.nextUp
        readonly property bool soon: perform.duration > 0 && perform.duration - perform.time < 20
        visible: root.live && n.singer !== undefined && n.singer !== ""
        z: 5
        anchors { right: parent.right; top: parent.top; rightMargin: Theme.s6; topMargin: root.height * 0.10 + Theme.s3 }
        // largura pelo conteudo, sem depender de si mesma (antes dava laco e
        // largura negativa com as fontes de verdade: o aviso sumia)
        readonly property real maxW: root.width * 0.42
        width: nextRow.implicitWidth + Theme.s6
        height: 40
        radius: Theme.radiusPill
        color: Theme.withAlpha(Theme.bgDeep, soon ? 0.9 : 0.7)
        border.color: soon ? Theme.neonCyan : Theme.withAlpha(Theme.textMuted, 0.5)
        border.width: soon ? 2 : 1
        Row {
            id: nextRow
            anchors.centerIn: parent
            spacing: Theme.s2
            Icon { anchors.verticalCenter: parent.verticalCenter; name: "mic"; size: 16
                   color: nextChip.soon ? Theme.neonCyan : Theme.textSecondary }
            Text {
                id: nextLabel
                anchors.verticalCenter: parent.verticalCenter
                text: "A seguir:"
                color: nextChip.soon ? Theme.neonCyan : Theme.textSecondary
                font.family: Typography.text
                font.pixelSize: Typography.body
            }
            Text {
                anchors.verticalCenter: parent.verticalCenter
                width: Math.min(implicitWidth, nextChip.maxW - Theme.s6 - Theme.s2 * 2 - 16 - nextLabel.implicitWidth)
                elide: Text.ElideRight
                textFormat: Text.PlainText
                text: (nextChip.n.singer || "") + (nextChip.n.partner ? " & " + nextChip.n.partner : "")
                      + (nextChip.n.title ? "  ·  " + nextChip.n.title : "")
                color: Theme.textPrimary
                font.family: Typography.text
                font.pixelSize: Typography.body
                font.weight: Font.DemiBold
            }
        }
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
                    textFormat: Text.PlainText
                    text: perform.singer
                    color: Theme.neonMagenta
                    font.family: Typography.display
                    font.pixelSize: Typography.label + 4
                    font.weight: Font.Black
                }
                Text {
                    visible: perform.duet
                    textFormat: Text.PlainText
                    text: "&  " + perform.singer2
                    color: Theme.neonCyan
                    font.family: Typography.display
                    font.pixelSize: Typography.label + 4
                    font.weight: Font.Black
                }
                Text {
                    Layout.fillWidth: true
                    horizontalAlignment: Text.AlignHCenter
                    textFormat: Text.PlainText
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

            // Introducao: barra de preenchimento e a primeira linha, sem
            // contagem regressiva gigante.
            ColumnLayout {
                objectName: "introPanel"
                anchors.centerIn: parent
                width: parent.width - Theme.s8 * 2
                visible: root.intro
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
                    Layout.alignment: Qt.AlignHCenter
                    Layout.preferredWidth: 520; Layout.preferredHeight: 10
                    radius: 5; color: Theme.bgElevated
                    Rectangle {
                        width: parent.width * Math.min(1, perform.time / Math.max(0.1, root.introEnd))
                        height: parent.height; radius: 5; color: Theme.neonMagenta
                    }
                }
                Text {
                    objectName: "introLine"
                    Layout.fillWidth: true
                    visible: text !== ""
                    horizontalAlignment: Text.AlignHCenter
                    elide: Text.ElideRight
                    textFormat: Text.PlainText
                    text: lyric.lines.length > 0 ? lyric.lines[0].words.map(w => w.w).join(" ") : ""
                    color: Theme.textPrimary
                    font.family: Typography.text
                    font.pixelSize: Typography.lyricNext
                    font.weight: Font.DemiBold
                }
                // contagem nos ultimos 4 s: um ponto apaga por segundo. Quando a letra
                // assume antes da voz, quem conta e ela
                Row {
                    Layout.alignment: Qt.AlignHCenter
                    visible: root.introEnd === root.voiceAt
                    spacing: Theme.s3
                    opacity: perform.firstNoteStart - perform.time <= 4.0 ? 1 : 0.25
                    Repeater {
                        model: 4
                        Rectangle {
                            required property int index
                            width: 16; height: 16; radius: 8
                            color: perform.firstNoteStart - perform.time > index ? Theme.neonMagenta : "transparent"
                            border.color: Theme.neonMagenta; border.width: 2
                        }
                    }
                }
            }

            // Trecho instrumental (solo de CUE_GAP_S ou mais): no lugar da letra
            // aparece quanto falta e a proxima linha. Sai 4 s antes da voz
            // voltar: dai a propria letra (LyricBlock) mostra a proxima linha
            // com a contagem de bolinhas.
            ColumnLayout {
                id: cue
                readonly property real lead: 4.0
                readonly property var c: {
                    var cs = perform.cues, t = perform.time
                    for (var i = 0; i < cs.length; i++)
                        if (t >= cs[i].from + 1.5 && t < cs[i].to - lead - 0.6) return cs[i]
                    return null
                }
                readonly property real remain: c ? c.to - perform.time : 0
                readonly property string nextText: {
                    if (!c) return ""
                    var ls = perform.lyricLines
                    for (var i = 0; i < ls.length; i++)
                        if (ls[i].start > c.from + 0.5) return ls[i].words.map(w => w.w).join(" ")
                    return ""
                }
                anchors.centerIn: parent
                width: parent.width - Theme.s8 * 2
                visible: opacity > 0
                opacity: root.live && c !== null ? 1 : 0
                Behavior on opacity { NumberAnimation { duration: Theme.smooth; easing.type: Theme.easing } }
                z: 2
                spacing: Theme.s4
                RowLayout {
                    Layout.alignment: Qt.AlignHCenter
                    spacing: Theme.s3
                    Icon {
                        name: "music"
                        size: 30
                        color: Theme.neonViolet
                    }
                    Text {
                        text: "trecho instrumental"
                        color: Theme.textSecondary
                        font.family: Typography.text
                        font.pixelSize: Typography.lyricNext
                        font.weight: Font.DemiBold
                    }
                }
                Rectangle {
                    Layout.alignment: Qt.AlignHCenter
                    Layout.preferredWidth: 520; Layout.preferredHeight: 10
                    radius: 5; color: Theme.bgElevated
                    Rectangle {
                        readonly property real span: cue.c ? Math.max(0.1, cue.c.to - cue.lead - 0.6 - cue.c.from - 1.5) : 1
                        width: parent.width * Math.max(0, Math.min(1, 1 - (cue.remain - cue.lead - 0.6) / span))
                        height: parent.height; radius: 5
                        color: Theme.neonViolet
                    }
                }
                Text {
                    Layout.fillWidth: true
                    visible: cue.nextText !== ""
                    horizontalAlignment: Text.AlignHCenter
                    elide: Text.ElideRight
                    text: cue.nextText
                    color: Theme.textMuted
                    font.family: Typography.text
                    font.pixelSize: Typography.lyricNext
                    font.weight: Font.DemiBold
                }
            }

            LyricBlock {
                id: lyric
                objectName: "lyric"
                anchors.fill: parent
                visible: opacity > 0
                opacity: root.live && perform.hasLyrics && cue.c === null && !root.intro ? 1 : 0
                Behavior on opacity { NumberAnimation { duration: Theme.smooth; easing.type: Theme.easing } }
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
                visible: root.live && !perform.hasLyrics && cue.c === null && !root.intro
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
                objectName: "scoreBar"
                anchors { fill: parent; leftMargin: Theme.s6; rightMargin: Theme.s6 }
                visible: root.st !== "loading" && root.st !== "ready"     // so depois que a musica comeca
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
    // aparecer durante a musica, mas uma vez so e por 6 s: a nota vale e o sinal
    // sai no fim. Antes ficava em cima das barras ate a musica acabar.
    readonly property bool hearsSpeaker: perform.bleedWarn || perform.bleedWarn2
    property bool speakerSaid: false
    onHearsSpeakerChanged: if (hearsSpeaker && !speakerSaid) { speakerSaid = true; speakerTimer.restart() }
    Timer { id: speakerTimer; objectName: "speakerTimer"; interval: 6000 }
    // Dupla: um dos microfones nao trouxe som nenhum. Dito cedo, da para ligar e
    // salvar a nota; antes so se descobria no fim, e as duas pessoas ficavam sem
    readonly property string micWarning: perform.micWarning
    onMicWarningChanged: if (micWarning !== "") micTimer.restart()
    Timer { id: micTimer; objectName: "micTimer"; interval: 8000 }

    component Warning: Rectangle {
        id: pill
        property string icon: ""
        property string message: ""
        property real room: 1000             // largura maxima (componente embutido nao enxerga o root)
        anchors.horizontalCenter: parent ? parent.horizontalCenter : undefined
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
            Icon { anchors.verticalCenter: parent.verticalCenter; name: pill.icon; color: Theme.neonAmber; size: 24 }
            Text {
                width: Math.min(implicitWidth, pill.room - Theme.s7 - 24 - Theme.s2)
                elide: Text.ElideMiddle      // nome comprido: o que fazer, no fim da frase, continua a vista
                textFormat: Text.PlainText
                text: pill.message
                color: Theme.neonAmber
                font.family: Typography.text
                font.pixelSize: Typography.label
                font.weight: Font.Bold
            }
        }
    }
    Column {
        anchors { horizontalCenter: parent.horizontalCenter; top: parent.top; topMargin: parent.height * 0.12 }
        spacing: Theme.s3
        Warning {
            objectName: "speakerWarning"
            visible: root.live && speakerTimer.running
            room: root.width - Theme.s6 * 2
            icon: "speaker"
            message: "O microfone ouve a caixa de som. A nota vale, com um sinal."
        }
        Warning {
            objectName: "micWarning"
            visible: root.live && micTimer.running && root.micWarning !== ""
            room: root.width - Theme.s6 * 2
            icon: "mic"
            message: root.micWarning
        }
    }

    // ================= sobreposicoes de estado =================
    Rectangle {
        anchors.fill: parent
        visible: root.st !== "playing"
        color: root.st === "paused" || root.st === "finished" ? Theme.bgOverlay : "transparent"
    }

    // contagem ao comecar e ao voltar da pausa
    Column {
        anchors.centerIn: parent
        visible: root.resuming
        spacing: Theme.s3
        Text {
            id: resumeNum
            anchors.horizontalCenter: parent.horizontalCenter
            text: root.resumeLeft
            color: Theme.neonMagenta
            font.family: Typography.display
            font.pixelSize: 200
            font.weight: Font.Black
            style: Text.Outline
            styleColor: Theme.withAlpha(Theme.neonMagenta, 0.35)
            onTextChanged: if (root.resuming) beat.restart()
            NumberAnimation on scale { id: beat; from: 1.35; to: 1; duration: 450; easing.type: Easing.OutCubic; running: false }
        }
        Text {
            anchors.horizontalCenter: parent.horizontalCenter
            text: "prepare-se · espaço cancela"
            color: Theme.textSecondary
            font.family: Typography.text
            font.pixelSize: Typography.label
        }
    }

    // vazio / carregando / pronto / erro / calculando
    ColumnLayout {
        anchors.centerIn: parent
        width: Math.min(parent.width - Theme.s8 * 2, root.calling ? 1300 : 900)
        visible: !root.resuming && ["empty", "loading", "ready", "error", "finishing", "paused", "finished"].indexOf(root.st) >= 0
        spacing: Theme.s5

        Rectangle {
            Layout.alignment: Qt.AlignHCenter
            Layout.preferredWidth: box.implicitWidth + Theme.s8
            Layout.preferredHeight: box.implicitHeight + Theme.s7
            radius: Theme.radiusLg
            color: Theme.withAlpha(Theme.bgSurface, 0.96)
            readonly property bool lost: perform.soundLost !== ""
            border.color: root.st === "error" ? Theme.neonRed : lost ? Theme.neonAmber : Theme.bgElevated
            border.width: root.st === "error" || lost ? 2 : 1

            ColumnLayout {
                id: box
                anchors.centerIn: parent
                spacing: Theme.s4
                width: Math.min(root.calling ? nameMax : 820, implicitWidth)
                readonly property real nameMax: Math.min(1200, root.width - Theme.s8 * 3)

                // quem foi chamado: rosto e nome para ler do outro lado da sala
                Row {
                    Layout.alignment: Qt.AlignHCenter
                    visible: root.calling
                    spacing: Theme.s4
                    Avatar { width: 128; name: perform.singer; photo: root.calling ? app.photoUrl(perform.singer) : ""; tint: Theme.neonMagenta }
                    Avatar { visible: perform.duet; width: 128; name: perform.singer2; photo: root.calling && perform.duet ? app.photoUrl(perform.singer2) : ""; tint: Theme.neonCyan }
                }
                ColumnLayout {
                    Layout.alignment: Qt.AlignHCenter
                    visible: root.calling
                    spacing: 0
                    Text {
                        Layout.alignment: Qt.AlignHCenter
                        text: "é a vez de"
                        color: Theme.textSecondary
                        font.family: Typography.text
                        font.pixelSize: Typography.label
                    }
                    Text {
                        objectName: "calledName"
                        Layout.alignment: Qt.AlignHCenter
                        Layout.preferredWidth: Math.min(implicitWidth, box.nameMax)
                        horizontalAlignment: Text.AlignHCenter
                        verticalAlignment: Text.AlignVCenter        // nome comprido encolhe no meio do lugar dele
                        textFormat: Text.PlainText
                        text: perform.singer + (perform.duet ? " & " + perform.singer2 : "")
                        color: Theme.textPrimary
                        font.family: Typography.display
                        font.pixelSize: Typography.hero
                        fontSizeMode: Text.HorizontalFit
                        minimumPixelSize: 24
                        elide: Text.ElideRight
                        font.weight: Font.Black
                    }
                }
                Text {
                    Layout.alignment: Qt.AlignHCenter
                    visible: !(root.calling && root.st === "ready")
                    text: ({ empty: "Pronto para cantar?", loading: perform.key !== 0 ? "Ajustando o tom…" : "Carregando a música…", ready: "Tudo pronto",
                             error: "Algo deu errado", finishing: "Calculando a nota…",
                             paused: perform.soundLost !== "" ? "O som parou" : "Pausado",
                             finished: "Música encerrada" })[root.st] || ""
                    color: root.st === "error" ? Theme.neonRed : perform.soundLost !== "" ? Theme.neonAmber : Theme.textPrimary
                    font.family: Typography.display
                    font.pixelSize: root.calling ? Typography.label : Typography.title
                    font.weight: Font.Black
                }
                Text {
                    Layout.alignment: Qt.AlignHCenter
                    Layout.maximumWidth: 780
                    horizontalAlignment: Text.AlignHCenter
                    wrapMode: Text.WordWrap
                    visible: text !== ""
                    textFormat: Text.PlainText
                    text: root.st === "error" ? perform.error
                        : root.st === "ready" ? perform.title + (perform.artist ? "  ·  " + perform.artist : "") + (perform.hasLyrics ? "" : "\nSem letra")
                        : root.st === "empty" ? "Escolha uma música na biblioteca ou chame o próximo da fila"
                        : root.st === "paused" ? perform.soundLost || "Espaço para continuar"
                        : root.st === "loading" && perform.key !== 0 ? "Na primeira vez em cada tom leva alguns segundos; depois fica guardado."
                        : ""
                    color: root.st === "error" || perform.soundLost !== "" || root.calling ? Theme.textPrimary : Theme.textSecondary
                    font.family: Typography.text
                    font.pixelSize: Typography.label + (root.calling && root.st === "ready" ? 8 : 0)
                    NumberAnimation on opacity { id: triedAgain; from: 0; to: 1; duration: Theme.smooth; running: false }
                }
                // ajuste de tom: so antes de comecar (o audio e refeito no tom novo)
                RowLayout {
                    Layout.alignment: Qt.AlignHCenter
                    visible: root.st === "ready"
                    spacing: Theme.s3
                    Text {
                        text: "Tom"
                        color: Theme.textSecondary
                        font.family: Typography.text
                        font.pixelSize: Typography.label
                    }
                    NeonButton {
                        tv: true
                        accent: Theme.neonCyan
                        text: "−"
                        Layout.preferredWidth: 72
                        enabled: perform.key > -perform.keyMax
                        onClicked: perform.setKey(perform.key - 1)
                    }
                    Text {
                        Layout.preferredWidth: 150
                        horizontalAlignment: Text.AlignHCenter
                        text: perform.key === 0 ? "original"
                            : (perform.key > 0 ? "+" : "−") + Math.abs(perform.key)
                              + (Math.abs(perform.key) === 1 ? " semitom" : " semitons")
                        color: perform.key === 0 ? Theme.textPrimary : Theme.neonCyan
                        font.family: Typography.text
                        font.pixelSize: Typography.label
                        font.weight: Font.Bold
                    }
                    NeonButton {
                        tv: true
                        accent: Theme.neonCyan
                        text: "+"
                        Layout.preferredWidth: 72
                        enabled: perform.key < perform.keyMax
                        onClicked: perform.setKey(perform.key + 1)
                    }
                }
                Text {
                    Layout.alignment: Qt.AlignHCenter
                    visible: root.st === "ready"
                    text: "Espaço ou Enter para começar"
                    color: Theme.textSecondary
                    font.family: Typography.text
                    font.pixelSize: Typography.label
                }
                // deu erro com gente esperando: a festa segue daqui mesmo
                NeonButton {
                    objectName: "callOther"
                    Layout.alignment: Qt.AlignHCenter
                    Layout.topMargin: Theme.s3
                    visible: root.st === "error" && app.otherNext
                    tv: true
                    primary: true
                    text: "Chamar a próxima pessoa"
                    onClicked: app.startNext()
                }
                RowLayout {
                    Layout.alignment: Qt.AlignHCenter
                    Layout.topMargin: Theme.s3
                    visible: root.st !== "loading" && root.st !== "finishing"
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
                        onClicked: root.go()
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
                        visible: root.st === "empty" || root.st === "error"
                        accent: Theme.textMuted
                        text: "Outra pasta…"
                        onClicked: folderDialog.open()
                    }
                }
            }
        }
    }
}
