import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import QtMultimedia
import QtQuick.Effects
import "../theme"
import "../components"

// Biblioteca (FRONTEND.md 7.4), tela de perto. Modo local: pacotes das
// pastas preparado/ e pacotes/, mais os audios de musicas/ ainda nao
// preparados. Busca remota por nome ou link depende da API do servidor.
Item {
    id: root
    property bool web: false        // false: minha biblioteca; true: buscar na internet
    property int selectedId: -1     // musica escolhida: toca a previa
    readonly property bool listMode: app.libraryView === "list"

    function select(s) {
        if (s.state !== "ready") return
        if (selectedId === s.id) { selectedId = -1; preview.stop(); return }   // clicar de novo para
        selectedId = s.id
        preview.play(s)
    }
    onVisibleChanged: if (!visible) { preview.stop(); selectedId = -1 }
    Connections {
        target: perform
        // so quando o karaoke vai mesmo tocar; carregar a proxima da fila em
        // segundo plano nao corta a previa (antes comparava com "idle", estado
        // que nao existe, e qualquer mudanca cortava)
        function onStateChanged() { if (perform.state === "playing") { preview.stop(); root.selectedId = -1 } }
    }

    // ---- previa: instrumental e voz juntos (= a musica original), a partir
    // de 30% da musica, no volume da barra. Toca no mesmo fone do karaoke
    // (Configuracoes > Microfone > Saida); se ele nao aparecer para o Qt, no
    // padrao do Windows.
    Item {
        id: preview
        property int songId: -1
        readonly property bool playing: inst.playbackState === MediaPlayer.PlayingState
        readonly property bool loading: songId >= 0 && !playing
        // curva suave: 50% na barra = metade do volume percebido, sem o
        // afundamento da escala logaritmica (50% virava 15% e mal se ouvia)
        property real gain: 1.0      // volume nivelado da musica (loudness.json)
        readonly property real vol: Math.min(1.0, app.previewVolume * app.previewVolume * gain)
        property string error: ""
        readonly property var device: {
            var want = audio.outputName
            var outs = mediaDevices.audioOutputs
            for (var i = 0; i < outs.length; i++)
                if (want !== "" && (outs[i].description === want || want.indexOf(outs[i].description) === 0 || outs[i].description.indexOf(want) === 0))
                    return outs[i]
            return mediaDevices.defaultAudioOutput
        }
        MediaDevices { id: mediaDevices }
        function play(s) {
            stop()
            if (!app.previewEnabled || app.previewVolume <= 0) return
            var src = app.previewSources(s.id, s.dir)
            if (!src.inst) return
            songId = s.id
            error = ""
            gain = src.gain || 1.0
            inst.source = src.inst
            voc.source = src.voc
        }
        function stop() {
            songId = -1
            inst.stop(); voc.stop()
            inst.source = ""; voc.source = ""
        }
        function ready(m) { return m.mediaStatus === MediaPlayer.LoadedMedia || m.mediaStatus === MediaPlayer.BufferedMedia }
        function tryStart() {
            if (songId < 0 || playing || !ready(inst) || (voc.source != "" && !ready(voc))) return
            var at = Math.floor(inst.duration * 0.3)
            inst.position = at; voc.position = at
            inst.play(); voc.play()
        }
        MediaPlayer {
            id: inst
            audioOutput: AudioOutput { volume: preview.vol; device: preview.device }
            onMediaStatusChanged: preview.tryStart()
            onErrorOccurred: preview.error = "não consegui tocar"
        }
        MediaPlayer {
            id: voc
            audioOutput: AudioOutput { volume: preview.vol; device: preview.device }
            onMediaStatusChanged: preview.tryStart()
            onErrorOccurred: preview.error = "não consegui tocar"
        }
    }

    function mmss(s) {
        s = Math.max(0, Math.round(s))
        var m = Math.floor(s / 60), r = s % 60
        return m + ":" + (r < 10 ? "0" : "") + r
    }
    function rangeLabel(st) {
        if (!st) return ""
        var tier = st <= 12 ? "fácil" : st <= 18 ? "média" : "difícil"
        return tier + " · extensão " + Math.round(st) + " semitons"
    }
    // banner gerado do titulo enquanto nao ha capa: duas cores do tema
    // estado da letra em uma frase curta ("" = nada a dizer)
    function lyricNote(s) {
        var j = s.lyricsJob || {}
        if (j.state === "running" || j.state === "pending") return (j.stage || "refazendo a letra") + "..."
        if (j.state === "failed") return j.stage === "medindo as sílabas" ? "sílabas: falhou" : "letra: falhou ao refazer"
        if (!s.hasLyrics) return ""
        var st = s.lyricsStatus || {}
        if (!st.version || st.version < 2) return "letra não conferida (refaça)"
        if (st.gapsLeft > 8) return "letra: " + Math.round(st.gapsLeft) + " s de voz sem letra"
        if (st.transcribed > 0) return "letra completa, " + st.transcribed + " linha(s) transcrita(s)"
        return ""
    }
    function lyricWarn(s) {
        var n = lyricNote(s)
        return n !== "" && n.indexOf("completa") < 0
    }
    function hue(s) {
        var h = 0
        for (var i = 0; i < s.length; i++) h = (h * 31 + s.charCodeAt(i)) % 360
        return h
    }

    ColumnLayout {
        anchors { fill: parent; margins: Theme.s6 }
        spacing: Theme.s4

        // ---- topo: titulo e quem canta (manutencao: Configuracoes > Musicas)
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.s4
            Text {
                text: "Biblioteca"
                color: Theme.textPrimary
                font.family: Typography.display
                font.pixelSize: Typography.h1
                font.weight: Font.Black
            }
            Item { Layout.fillWidth: true }
            Text { text: "Quem vai cantar"; color: Theme.textSecondary; font.family: Typography.text; font.pixelSize: Typography.body }
            TextField {
                id: singerField
                Layout.preferredWidth: 220
                implicitHeight: 40
                text: app.singer
                placeholderText: "nome"
                color: Theme.textPrimary
                placeholderTextColor: Theme.textMuted
                font.family: Typography.text
                font.pixelSize: Typography.body
                onEditingFinished: app.setSinger(text)
                background: Rectangle {
                    radius: Theme.radiusMd
                    color: Theme.bgElevated
                    border.width: singerField.activeFocus ? 2 : 1
                    border.color: singerField.activeFocus ? Theme.neonMagenta : Theme.withAlpha(Theme.textMuted, 0.6)
                }
            }
        }

        // ---- onde buscar
        RowLayout {
            spacing: Theme.s2
            Repeater {
                model: ["Minha biblioteca", "Buscar na internet"]
                delegate: Rectangle {
                    id: mb
                    required property string modelData
                    required property int index
                    readonly property bool on: root.web === (index === 1)
                    implicitWidth: mt.implicitWidth + Theme.s6
                    implicitHeight: 40
                    radius: Theme.radiusPill
                    color: on ? Theme.neonMagenta : (mm.containsMouse ? Theme.bgElevated : "transparent")
                    border.color: on ? Theme.neonMagenta : Theme.withAlpha(Theme.textMuted, 0.6)
                    Text { id: mt; anchors.centerIn: parent; text: mb.modelData; color: mb.on ? Theme.textOnNeon : Theme.textPrimary; font.family: Typography.text; font.pixelSize: Typography.body; font.weight: Font.DemiBold }
                    MouseArea {
                        id: mm; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                        onClicked: { root.web = mb.index === 1; searchField.text = root.web ? app.remoteQuery : app.query; searchField.forceActiveFocus() }
                    }
                }
            }
            Item { Layout.fillWidth: true }
            // previa: ligar/desligar e volume
            Rectangle {
                visible: !root.web
                implicitWidth: 40; implicitHeight: 40; radius: 20
                color: spk.containsMouse ? Theme.bgElevated : "transparent"
                border.color: app.previewEnabled ? Theme.neonCyan : Theme.withAlpha(Theme.textMuted, 0.6)
                Icon {
                    anchors.centerIn: parent
                    name: app.previewEnabled && app.previewVolume > 0 ? "volume" : "volume-off"
                    size: 20
                    color: Theme.textPrimary
                }
                MouseArea {
                    id: spk; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor
                    onClicked: { app.setPreviewEnabled(!app.previewEnabled); if (!app.previewEnabled) { preview.stop(); root.selectedId = -1 } }
                }
                ToolTip.visible: spk.containsMouse
                ToolTip.text: app.previewEnabled ? "Prévia ligada: clique numa música para ouvir" : "Prévia desligada"
            }
            Text { visible: !root.web; text: "Prévia"; color: Theme.textSecondary; font.family: Typography.text; font.pixelSize: Typography.body }
            NeonSlider {
                visible: !root.web
                Layout.preferredWidth: 160
                accent: Theme.neonCyan
                enabled: app.previewEnabled
                from: 0; to: 1
                value: app.previewVolume
                onMoved: app.setPreviewVolume(value)
            }
            Item { visible: !root.web; implicitWidth: Theme.s4 }
            // blocos ou lista
            Repeater {
                model: root.web ? [] : [{ k: "grid", i: "grid", t: "Blocos" }, { k: "list", i: "list", t: "Lista" }]
                delegate: Rectangle {
                    id: vb
                    required property var modelData
                    readonly property bool on: app.libraryView === modelData.k
                    implicitWidth: vrow.implicitWidth + Theme.s6
                    implicitHeight: 40
                    radius: Theme.radiusPill
                    color: on ? Theme.neonViolet : (vm.containsMouse ? Theme.bgElevated : "transparent")
                    border.color: on ? Theme.neonViolet : Theme.withAlpha(Theme.textMuted, 0.6)
                    Row {
                        id: vrow
                        anchors.centerIn: parent
                        spacing: Theme.s2
                        Icon { anchors.verticalCenter: parent.verticalCenter; name: vb.modelData.i; size: 16; color: Theme.textPrimary }
                        Text { text: vb.modelData.t; color: Theme.textPrimary; font.family: Typography.text; font.pixelSize: Typography.body; font.weight: Font.DemiBold }
                    }
                    MouseArea { id: vm; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: app.setLibraryView(vb.modelData.k) }
                }
            }
        }

        // ---- busca unica e, ao lado, a ordem das musicas
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.s2
            TextField {
                id: searchField
                Layout.fillWidth: true
                implicitHeight: 52
                placeholderText: root.web ? "Nome da música ou artista, e Enter para buscar na internet"
                                          : "Buscar por título ou artista"
                color: Theme.textPrimary
                placeholderTextColor: Theme.textMuted
                font.family: Typography.text
                font.pixelSize: 18
                leftPadding: Theme.s5
                onTextChanged: if (!root.web) searchDelay.restart()
                onAccepted: if (root.web) app.remoteSearch(text)
                Timer { id: searchDelay; interval: 150; onTriggered: app.search(searchField.text) }
                background: Rectangle {
                    radius: Theme.radiusPill
                    color: Theme.bgSurface
                    border.width: searchField.activeFocus ? 2 : 1
                    border.color: searchField.activeFocus ? Theme.neonMagenta : Theme.bgElevated
                }
            }
            Text {
                visible: !root.web
                Layout.leftMargin: Theme.s3
                text: "Ordenar por"
                color: Theme.textSecondary
                font.family: Typography.text
                font.pixelSize: Typography.body
            }
            Repeater {
                model: root.web ? [] : [{ k: "artist", t: "Artista" }, { k: "title", t: "Título" }, { k: "recent", t: "Recentes" }]
                delegate: Rectangle {
                    id: ob
                    objectName: "orderButton"
                    required property var modelData
                    readonly property bool on: app.libraryOrder === modelData.k
                    signal clicked()
                    onClicked: app.setLibraryOrder(modelData.k)
                    Keys.onReturnPressed: clicked()
                    Keys.onSpacePressed: clicked()
                    activeFocusOnTab: true          // as setas do celular chegam aqui
                    implicitWidth: ot.implicitWidth + Theme.s6
                    implicitHeight: 40
                    radius: Theme.radiusPill
                    color: on ? Theme.neonViolet : (om.containsMouse ? Theme.bgElevated : "transparent")
                    border.color: on ? Theme.neonViolet : Theme.withAlpha(Theme.textMuted, 0.6)
                    Rectangle {
                        anchors { fill: parent; margins: -4 }
                        radius: Theme.radiusPill
                        color: "transparent"
                        border { color: Theme.textPrimary; width: 3 }
                        visible: ob.activeFocus
                    }
                    Text { id: ot; anchors.centerIn: parent; text: ob.modelData.t; color: Theme.textPrimary; font.family: Typography.text; font.pixelSize: Typography.body; font.weight: Font.DemiBold }
                    MouseArea { id: om; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: ob.clicked() }
                }
            }
        }
        Text {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            text: root.web
                  ? (app.remoteBusy ? "Buscando..." : app.remoteNote)
                    + ". Busca no YouTube e baixa em MP3. Ao baixar, o app separa a voz, sincroniza a letra e busca a capa sozinho."
                  : (app.canPrepare
                     ? "Arraste arquivos de áudio para a janela para preparar."
                     : "Esta máquina não tem o ambiente do servidor: arquivos arrastados ficam em " + app.inboxDir + " até serem preparados.")
                    + (app.bannerStatus ? "   Capas: " + app.bannerStatus : "")
            color: Theme.textMuted
            font.family: Typography.text
            font.pixelSize: Typography.caption
        }

        // ---- grade
        // ---- resultados da internet
        ListView {
            id: remoteList
            visible: root.web
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: Theme.s2
            model: app.remoteResults
            ScrollBar.vertical: NeonScrollBar { area: remoteList }
            delegate: Rectangle {
                id: rr
                required property var modelData
                readonly property var r: modelData
                width: remoteList.width - Theme.s3
                height: 84
                radius: Theme.radiusMd
                color: Theme.bgSurface
                border.color: Theme.bgElevated
                RowLayout {
                    anchors { fill: parent; leftMargin: Theme.s5; rightMargin: Theme.s4 }
                    spacing: Theme.s4
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 2
                        Text { textFormat: Text.PlainText; Layout.fillWidth: true; text: rr.r.title; color: Theme.textPrimary; font.family: Typography.text; font.pixelSize: 18; font.weight: Font.Bold; elide: Text.ElideRight }
                        Text {
                            Layout.fillWidth: true
                            textFormat: Text.PlainText
                            text: (rr.r.artist || "artista não informado") + "   ·   " + (rr.r.duration > 0 ? root.mmss(rr.r.duration) + "   ·   " : "")
                                  + rr.r.source + "   ·   " + rr.r.license
                            color: Theme.textSecondary; font.family: Typography.text; font.pixelSize: Typography.caption; elide: Text.ElideRight
                        }
                        Text {
                            Layout.fillWidth: true
                            visible: text !== ""
                            text: rr.r.state === "preparing" ? (rr.r.stage || "na fila de preparo") + " " + Math.round(rr.r.fraction * 100) + "%"
                                : rr.r.state === "downloading" ? "baixando..."
                                : rr.r.state === "ready" ? "pronta na biblioteca"
                                : rr.r.stage
                            color: rr.r.state === "error" ? Theme.neonRed : rr.r.state === "ready" ? Theme.neonCyan : Theme.neonAmber
                            font.family: Typography.text; font.pixelSize: Typography.caption; elide: Text.ElideRight
                        }
                    }
                    NeonButton {
                        visible: rr.r.state === "" || rr.r.state === "error"
                        enabled: rr.r.allowed
                        accent: rr.r.state === "error" ? Theme.neonRed : Theme.neonCyan
                        text: !rr.r.allowed ? "Download não autorizado" : rr.r.state === "error" ? "Tentar de novo" : "Baixar"
                        onClicked: app.download(rr.r.key)
                    }
                    NeonButton {
                        visible: rr.r.state === "ready"
                        primary: true
                        text: "Ver na biblioteca"
                        onClicked: { root.web = false; searchField.text = ""; app.search("") }
                    }
                }
            }
        }
        Text {
            Layout.alignment: Qt.AlignHCenter
            visible: root.web && remoteList.count === 0
            textFormat: Text.PlainText
            text: app.remoteBusy ? "Buscando..."
                  : app.remoteError !== "" ? app.remoteError
                  : app.remoteQuery !== "" ? "Nada encontrado para \"" + app.remoteQuery + "\" nas fontes livres" : "Digite o nome e aperte Enter"
            color: Theme.textSecondary
            font.family: Typography.text
            font.pixelSize: 18
        }

        GridView {
            id: grid
            visible: !root.web && !root.listMode
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            readonly property int cols: Math.max(1, Math.floor(width / 330))
            cellWidth: (width - Theme.s3) / cols        // sobra a faixa da barra de rolagem
            cellHeight: 430
            model: app.songs
            ScrollBar.vertical: NeonScrollBar { area: grid }

            delegate: Item {
                id: cell
                required property var modelData
                width: grid.cellWidth
                height: grid.cellHeight
                readonly property var s: modelData

                Rectangle {
                    id: card
                    anchors { fill: parent; margins: Theme.s2 }
                    radius: Theme.radiusLg
                    color: Theme.bgSurface
                    readonly property bool sel: root.selectedId === cell.s.id
                    border.color: sel ? Theme.neonCyan : hov.hovered ? Theme.neonViolet : Theme.bgElevated
                    border.width: sel || hov.hovered ? 2 : 1
                    clip: true
                    HoverHandler { id: hov }
                    // clicar no cartao (fora dos botoes) escolhe a musica e toca a previa
                    MouseArea { anchors.fill: parent; cursorShape: cell.s.state === "ready" ? Qt.PointingHandCursor : Qt.ArrowCursor; onClicked: root.select(cell.s) }

                    // forma do banner: cantos de cima arredondados como o cartao, base reta.
                    // Fica fora do banner (mascara precisa ser irma, nao filha).
                    Item {
                        id: bannerMask
                        anchors { left: parent.left; right: parent.right; top: parent.top }
                        height: 180
                        visible: false
                        layer.enabled: true
                        Rectangle { anchors.fill: parent; radius: Theme.radiusLg; color: "black" }
                        Rectangle { anchors { left: parent.left; right: parent.right; bottom: parent.bottom }
                                    height: Theme.radiusLg; color: "black" }
                    }

                    ColumnLayout {
                        anchors.fill: parent
                        spacing: 0

                        // banner
                        Rectangle {
                            Layout.fillWidth: true
                            Layout.preferredHeight: 180
                            layer.enabled: true
                            layer.effect: MultiEffect {
                                maskEnabled: true
                                maskSource: bannerMask
                                maskThresholdMin: 0.5
                                maskSpreadAtMin: 1.0
                            }
                            gradient: Gradient {
                                orientation: Gradient.Horizontal
                                GradientStop { position: 0; color: Qt.hsva(root.hue(cell.s.title) / 360, 0.75, 0.55, 1) }
                                GradientStop { position: 1; color: Qt.hsva(((root.hue(cell.s.title) + 70) % 360) / 360, 0.8, 0.25, 1) }
                            }
                            // fundo: a propria capa em 48 px ampliada (fica desfocada) e escurecida
                            Image {
                                anchors.fill: parent
                                source: cell.s.banner || ""
                                visible: cover.visible
                                fillMode: Image.PreserveAspectCrop
                                sourceSize.width: 48
                                smooth: true
                                asynchronous: true
                            }
                            Rectangle {
                                anchors.fill: parent
                                visible: cover.visible
                                color: Theme.withAlpha(Theme.bgDeep, 0.6)
                            }
                            // a capa inteira, sem cortar (capas de album sao quadradas)
                            Image {
                                id: cover
                                anchors.fill: parent
                                anchors.margins: Theme.s2
                                source: cell.s.banner || ""
                                visible: status === Image.Ready
                                fillMode: Image.PreserveAspectFit
                                sourceSize.height: 360
                                smooth: true
                                asynchronous: true
                            }
                            Icon {
                                visible: !cover.visible
                                anchors { left: parent.left; bottom: parent.bottom; margins: Theme.s4 }
                                name: "music"
                                color: Theme.withAlpha(Theme.textPrimary, 0.5)
                                size: 40
                            }
                            // previa tocando
                            Rectangle {
                                visible: card.sel && app.previewEnabled
                                anchors { left: parent.left; top: parent.top; margins: Theme.s3 }
                                width: pvt.implicitWidth + Theme.s5; height: 30; radius: 15
                                color: Theme.withAlpha(Theme.bgDeep, 0.8)
                                border.color: Theme.neonCyan
                                Text {
                                    id: pvt
                                    anchors.centerIn: parent
                                    text: preview.error !== "" ? "prévia: " + preview.error : preview.playing ? "tocando a prévia" : "carregando a prévia..."
                                    color: Theme.neonCyan
                                    font.family: Typography.text
                                    font.pixelSize: Typography.caption
                                    font.weight: Font.Bold
                                }
                            }
                            StateBadge {
                                anchors { right: parent.right; top: parent.top; margins: Theme.s3 }
                                state: cell.s.needsNet ? "idle" : cell.s.state === "ready" && !cell.s.hasLyrics ? "working" : cell.s.state   // sem letra: ambar
                                text: cell.s.needsNet ? "só com internet"
                                    : cell.s.state === "ready" ? (cell.s.hasLyrics ? "pronta" : "sem letra")
                                    : cell.s.state === "working" ? "processando " + Math.round(cell.s.fraction * 100) + "%"
                                    : cell.s.state === "error" ? "falhou" : "não preparada"
                            }
                        }

                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            Layout.margins: Theme.s4
                            spacing: Theme.s1
                            Text {
                                Layout.fillWidth: true
                                textFormat: Text.PlainText
                                text: cell.s.title
                                color: Theme.textPrimary
                                font.family: Typography.text
                                font.pixelSize: 18
                                font.weight: Font.Bold
                                elide: Text.ElideRight
                                maximumLineCount: 2
                                wrapMode: Text.WordWrap
                            }
                            Text {
                                Layout.fillWidth: true
                                textFormat: Text.PlainText
                                text: cell.s.artist || (cell.s.state === "ready" ? "" : "arquivo em musicas/")
                                color: Theme.textSecondary
                                font.family: Typography.text
                                font.pixelSize: Typography.body
                                elide: Text.ElideRight
                            }
                            Text {
                                Layout.fillWidth: true
                                visible: cell.s.state === "ready"
                                text: root.mmss(cell.s.duration) + "   ·   " + root.rangeLabel(cell.s.range)
                                color: Theme.textMuted
                                font.family: Typography.text
                                font.pixelSize: Typography.caption
                                elide: Text.ElideRight
                            }
                            Text {
                                Layout.fillWidth: true
                                visible: cell.s.state === "ready" && text !== ""
                                text: root.lyricNote(cell.s)
                                color: root.lyricWarn(cell.s) ? Theme.neonAmber : Theme.textMuted
                                font.family: Typography.text
                                font.pixelSize: Typography.caption
                                elide: Text.ElideRight
                            }
                            // processando
                            ColumnLayout {
                                Layout.fillWidth: true
                                visible: cell.s.state === "working"
                                spacing: Theme.s1
                                Rectangle {
                                    Layout.fillWidth: true
                                    height: 6; radius: 3
                                    color: Theme.bgDeep
                                    Rectangle {
                                        width: parent.width * cell.s.fraction
                                        height: parent.height; radius: 3
                                        color: Theme.neonAmber
                                        Behavior on width { NumberAnimation { duration: Theme.smooth } }
                                    }
                                }
                                Text { textFormat: Text.PlainText; text: cell.s.stage || ""; color: Theme.neonAmber; font.family: Typography.text; font.pixelSize: Typography.caption }
                            }
                            Text {
                                Layout.fillWidth: true
                                visible: cell.s.state === "error"
                                textFormat: Text.PlainText
                                text: cell.s.error
                                color: Theme.neonRed
                                font.family: Typography.mono
                                font.pixelSize: 11
                                wrapMode: Text.WrapAnywhere
                                maximumLineCount: 3
                                elide: Text.ElideRight
                            }
                            Item { Layout.fillHeight: true }

                            RowLayout {
                                Layout.fillWidth: true
                                spacing: Theme.s2
                                NeonButton {
                                    visible: cell.s.state === "ready"
                                    enabled: !cell.s.needsNet
                                    primary: true
                                    text: "Cantar agora"
                                    onClicked: whoDialog.ask(cell.s.id, cell.s.title, false)
                                }
                                NeonButton {
                                    visible: cell.s.state === "ready"
                                    accent: Theme.neonCyan
                                    text: "Pôr na fila"
                                    onClicked: whoDialog.ask(cell.s.id, cell.s.title, true)
                                }
                                NeonButton {
                                    visible: cell.s.state === "idle" || cell.s.state === "error"
                                    enabled: app.canPrepare
                                    accent: cell.s.state === "error" ? Theme.neonRed : Theme.neonAmber
                                    text: cell.s.state === "error" ? "Tentar de novo" : "Preparar"
                                    onClicked: app.prepare(cell.s.source)
                                }
                            }
                            // acoes discretas numa linha propria: nao empurram os botoes
                            RowLayout {
                                Layout.fillWidth: true
                                Layout.topMargin: Theme.s2
                                visible: cell.s.state === "ready"
                                spacing: Theme.s4
                                Text {
                                    text: "Letra"
                                    color: lyHover.hovered ? Theme.neonCyan : Theme.textMuted
                                    font.family: Typography.text
                                    font.pixelSize: Typography.caption
                                    font.underline: lyHover.hovered
                                    HoverHandler { id: lyHover; cursorShape: Qt.PointingHandCursor }
                                    MouseArea { anchors.fill: parent; anchors.margins: -6; onClicked: lyricsDialog.ask(cell.s) }
                                }
                                // letra passando silaba por silaba (mede o tempo de cada silaba na voz)
                                Text {
                                    visible: cell.s.hasLyrics
                                    text: (cell.s.lyricsStatus || {}).syllables ? "Sílabas: ativas" : "Sílabas"
                                    color: syHover.hovered ? Theme.neonCyan
                                         : (cell.s.lyricsStatus || {}).syllables ? Theme.neonViolet : Theme.textMuted
                                    font.family: Typography.text
                                    font.pixelSize: Typography.caption
                                    font.underline: syHover.hovered
                                    HoverHandler { id: syHover; cursorShape: Qt.PointingHandCursor }
                                    MouseArea { anchors.fill: parent; anchors.margins: -6; onClicked: app.syllablesFor(cell.s.id) }
                                }
                                Text {
                                    text: "Renomear"
                                    color: rnHover.hovered ? Theme.neonCyan : Theme.textMuted
                                    font.family: Typography.text
                                    font.pixelSize: Typography.caption
                                    font.underline: rnHover.hovered
                                    HoverHandler { id: rnHover; cursorShape: Qt.PointingHandCursor }
                                    MouseArea { anchors.fill: parent; anchors.margins: -6; onClicked: renameDialog.ask(cell.s) }
                                }
                                // remover: discreto, pede PIN
                                Text {
                                    text: "Remover"
                                    color: rmHover.hovered ? Theme.neonRed : Theme.textMuted
                                    font.family: Typography.text
                                    font.pixelSize: Typography.caption
                                    font.underline: rmHover.hovered
                                    HoverHandler { id: rmHover; cursorShape: Qt.PointingHandCursor }
                                    MouseArea { anchors.fill: parent; anchors.margins: -6; onClicked: removeDialog.ask(cell.s.id, cell.s.title) }
                                }
                                Item { Layout.fillWidth: true }
                            }
                        }
                    }
                }
            }
        }

        // ---- lista: uma linha por musica
        ListView {
            id: list
            visible: !root.web && root.listMode
            Layout.fillWidth: true
            Layout.fillHeight: true
            clip: true
            spacing: Theme.s2
            model: app.songs
            ScrollBar.vertical: NeonScrollBar { area: list }
            delegate: Rectangle {
                id: lr
                required property var modelData
                readonly property var s: modelData
                readonly property bool sel: root.selectedId === s.id
                width: list.width - Theme.s3
                height: 76
                radius: Theme.radiusMd
                color: lh.hovered ? Theme.bgElevated : Theme.bgSurface
                border.color: sel ? Theme.neonCyan : Theme.bgElevated
                border.width: sel ? 2 : 1
                HoverHandler { id: lh }
                MouseArea { anchors.fill: parent; cursorShape: lr.s.state === "ready" ? Qt.PointingHandCursor : Qt.ArrowCursor; onClicked: root.select(lr.s) }
                RowLayout {
                    anchors { fill: parent; leftMargin: Theme.s3; rightMargin: Theme.s4 }
                    spacing: Theme.s4
                    Rectangle {
                        Layout.preferredWidth: 60; Layout.preferredHeight: 60
                        radius: Theme.radiusMd
                        clip: true
                        color: Qt.hsva(root.hue(lr.s.title) / 360, 0.7, 0.45, 1)
                        Image { id: lcov; anchors.fill: parent; source: lr.s.banner || ""; visible: status === Image.Ready; fillMode: Image.PreserveAspectCrop; sourceSize.width: 120; asynchronous: true }
                        Icon { anchors.centerIn: parent; visible: !lcov.visible; name: "music"; color: Theme.withAlpha(Theme.textPrimary, 0.5); size: 24 }
                        Rectangle {
                            anchors.fill: parent
                            visible: lr.sel && app.previewEnabled
                            color: Theme.withAlpha(Theme.bgDeep, 0.6)
                            Icon { anchors.centerIn: parent; name: preview.playing ? "volume" : "music"; color: Theme.neonCyan; size: 26; opacity: preview.playing ? 1 : 0.6 }
                        }
                    }
                    ColumnLayout {
                        Layout.fillWidth: true
                        spacing: 2
                        Text { textFormat: Text.PlainText; Layout.fillWidth: true; text: lr.s.title; color: Theme.textPrimary; font.family: Typography.text; font.pixelSize: 18; font.weight: Font.Bold; elide: Text.ElideRight }
                        Text {
                            Layout.fillWidth: true
                            textFormat: Text.PlainText
                            text: (lr.s.artist || (lr.s.state === "ready" ? "" : "arquivo em musicas/"))
                                  + (lr.s.state === "ready" ? "   ·   " + root.mmss(lr.s.duration) + "   ·   " + root.rangeLabel(lr.s.range) : "")
                                  + (lr.s.state === "ready" && root.lyricNote(lr.s) !== "" ? "   ·   " + root.lyricNote(lr.s) : "")
                            color: lr.s.state === "ready" && root.lyricWarn(lr.s) ? Theme.neonAmber : Theme.textSecondary
                            font.family: Typography.text; font.pixelSize: Typography.caption; elide: Text.ElideRight
                        }
                    }
                    StateBadge {
                        state: lr.s.needsNet ? "idle" : lr.s.state === "ready" && !lr.s.hasLyrics ? "working" : lr.s.state   // sem letra: ambar
                        text: lr.s.needsNet ? "só com internet"
                            : lr.s.state === "ready" ? (lr.s.hasLyrics ? "pronta" : "sem letra")
                            : lr.s.state === "working" ? "processando " + Math.round(lr.s.fraction * 100) + "%"
                            : lr.s.state === "error" ? "falhou" : "não preparada"
                    }
                    NeonButton { visible: lr.s.state === "ready"; enabled: !lr.s.needsNet; primary: true; text: "Cantar agora"; onClicked: whoDialog.ask(lr.s.id, lr.s.title, false) }
                    NeonButton { visible: lr.s.state === "ready"; accent: Theme.neonCyan; text: "Pôr na fila"; onClicked: whoDialog.ask(lr.s.id, lr.s.title, true) }
                    Text {
                        visible: lr.s.state === "ready"
                        text: "Letra"
                        color: lly.containsMouse ? Theme.neonCyan : Theme.textMuted
                        font.family: Typography.text
                        font.pixelSize: Typography.caption
                        font.underline: lly.containsMouse
                        MouseArea { id: lly; anchors.fill: parent; anchors.margins: -6; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: lyricsDialog.ask(lr.s) }
                    }
                    Text {
                        visible: lr.s.state === "ready" && lr.s.hasLyrics
                        text: (lr.s.lyricsStatus || {}).syllables ? "Sílabas: ativas" : "Sílabas"
                        color: lsy.containsMouse ? Theme.neonCyan
                             : (lr.s.lyricsStatus || {}).syllables ? Theme.neonViolet : Theme.textMuted
                        font.family: Typography.text
                        font.pixelSize: Typography.caption
                        font.underline: lsy.containsMouse
                        MouseArea { id: lsy; anchors.fill: parent; anchors.margins: -6; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: app.syllablesFor(lr.s.id) }
                    }
                    Text {
                        visible: lr.s.state === "ready"
                        text: "Renomear"
                        color: lrn.containsMouse ? Theme.neonCyan : Theme.textMuted
                        font.family: Typography.text
                        font.pixelSize: Typography.caption
                        font.underline: lrn.containsMouse
                        MouseArea { id: lrn; anchors.fill: parent; anchors.margins: -6; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: renameDialog.ask(lr.s) }
                    }
                    Text {
                        visible: lr.s.state === "ready"
                        text: "Remover"
                        color: lrm.containsMouse ? Theme.neonRed : Theme.textMuted
                        font.family: Typography.text
                        font.pixelSize: Typography.caption
                        font.underline: lrm.containsMouse
                        MouseArea { id: lrm; anchors.fill: parent; anchors.margins: -6; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: removeDialog.ask(lr.s.id, lr.s.title) }
                    }
                    NeonButton {
                        visible: lr.s.state === "idle" || lr.s.state === "error"
                        enabled: app.canPrepare
                        accent: lr.s.state === "error" ? Theme.neonRed : Theme.neonAmber
                        text: lr.s.state === "error" ? "Tentar de novo" : "Preparar"
                        onClicked: app.prepare(lr.s.source)
                    }
                }
            }
        }

        Text {
            Layout.alignment: Qt.AlignHCenter
            Layout.maximumWidth: parent.width
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            visible: !root.web && grid.count === 0
            textFormat: Text.PlainText
            text: app.query !== "" ? "Nada encontrado para \"" + app.query + "\""
                  : "Biblioteca vazia. Se já copiou músicas para a pasta, use Atualizar biblioteca em Configurações > Músicas"
            color: Theme.textSecondary
            font.family: Typography.text
            font.pixelSize: 18
        }
    }

    // ================= renomear musica: titulo, artista e PIN
    Popup {
        id: renameDialog
        objectName: "renameDialog"
        property int songId: -1
        property string error: ""
        function ask(s) {
            songId = s.id; error = ""; rnPin.text = ""
            rnTitle.text = s.title || ""; rnArtist.text = s.artist || ""
            open(); rnTitle.forceActiveFocus(); rnTitle.selectAll()
        }
        function confirm() {
            if (rnTitle.text.trim() === "") { error = "Escreva o nome da música."; rnTitle.forceActiveFocus(); return }
            var msg = app.renameSong(songId, rnTitle.text, rnArtist.text, rnPin.text)
            if (msg === "") close()
            else { error = msg; rnPin.text = ""; rnPin.forceActiveFocus() }
        }
        anchors.centerIn: parent
        width: 560
        modal: true
        focus: true
        padding: Theme.s6
        background: Rectangle { radius: Theme.radiusLg; color: Theme.bgSurface; border.color: Theme.neonCyan; border.width: 1 }
        Overlay.modal: Rectangle { color: Theme.withAlpha(Theme.bgDeep, 0.75) }
        contentItem: ColumnLayout {
            spacing: Theme.s3
            Text {
                Layout.fillWidth: true
                text: "Renomear música"
                color: Theme.textPrimary
                font.family: Typography.text
                font.pixelSize: 20
                font.weight: Font.Bold
            }
            Text {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: "O novo nome aparece na biblioteca, na fila, no ranking e na página do celular. Precisa do PIN."
                color: Theme.textSecondary
                font.family: Typography.text
                font.pixelSize: Typography.body
            }
            Text { text: "Nome da música"; color: Theme.textSecondary; font.family: Typography.text; font.pixelSize: Typography.caption }
            TextField {
                id: rnTitle
                Layout.fillWidth: true
                implicitHeight: 48
                maximumLength: 120
                color: Theme.textPrimary
                font.family: Typography.text
                font.pixelSize: 18
                onAccepted: rnArtist.forceActiveFocus()
                background: Rectangle { radius: Theme.radiusMd; color: Theme.bgElevated
                    border.width: rnTitle.activeFocus ? 2 : 1
                    border.color: rnTitle.activeFocus ? Theme.neonCyan : Theme.withAlpha(Theme.textMuted, 0.6) }
            }
            Text { text: "Artista (opcional)"; color: Theme.textSecondary; font.family: Typography.text; font.pixelSize: Typography.caption }
            TextField {
                id: rnArtist
                Layout.fillWidth: true
                implicitHeight: 48
                maximumLength: 120
                color: Theme.textPrimary
                font.family: Typography.text
                font.pixelSize: 18
                onAccepted: rnPin.forceActiveFocus()
                background: Rectangle { radius: Theme.radiusMd; color: Theme.bgElevated
                    border.width: rnArtist.activeFocus ? 2 : 1
                    border.color: rnArtist.activeFocus ? Theme.neonCyan : Theme.withAlpha(Theme.textMuted, 0.6) }
            }
            TextField {
                id: rnPin
                Layout.fillWidth: true
                Layout.topMargin: Theme.s2
                implicitHeight: 48
                placeholderText: "PIN"
                echoMode: TextInput.Password
                inputMethodHints: Qt.ImhDigitsOnly
                validator: RegularExpressionValidator { regularExpression: /[0-9]{0,8}/ }
                color: Theme.textPrimary
                placeholderTextColor: Theme.textMuted
                font.family: Typography.mono
                font.pixelSize: 22
                horizontalAlignment: Text.AlignHCenter
                onAccepted: renameDialog.confirm()
                background: Rectangle { radius: Theme.radiusMd; color: Theme.bgElevated
                    border.width: rnPin.activeFocus ? 2 : 1
                    border.color: rnPin.activeFocus ? Theme.neonCyan : Theme.withAlpha(Theme.textMuted, 0.6) }
            }
            Text {
                Layout.fillWidth: true
                visible: renameDialog.error !== ""
                wrapMode: Text.WordWrap
                text: renameDialog.error
                color: Theme.neonRed
                font.family: Typography.text
                font.pixelSize: Typography.body
            }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                spacing: Theme.s3
                NeonButton { text: "Cancelar"; accent: Theme.textMuted; onClicked: renameDialog.close() }
                NeonButton { text: "Renomear"; primary: true; enabled: rnPin.text.length >= 4 && rnTitle.text.trim() !== ""; onClicked: renameDialog.confirm() }
            }
        }
    }

    // ================= remover musica: pede o PIN
    Popup {
        id: removeDialog
        property int songId: -1
        property string songTitle: ""
        property string error: ""
        function ask(id, title) {
            songId = id; songTitle = title; error = ""; pinField.text = ""
            open(); pinField.forceActiveFocus()
        }
        function confirm() {
            var msg = app.removeSong(songId, pinField.text)
            if (msg === "") close()
            else { error = msg; pinField.text = ""; pinField.forceActiveFocus() }
        }
        anchors.centerIn: parent
        width: 520
        modal: true
        focus: true
        padding: Theme.s6
        background: Rectangle { radius: Theme.radiusLg; color: Theme.bgSurface; border.color: Theme.neonRed; border.width: 1 }
        Overlay.modal: Rectangle { color: Theme.withAlpha(Theme.bgDeep, 0.75) }
        contentItem: ColumnLayout {
            spacing: Theme.s4
            Text {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                textFormat: Text.PlainText
                text: "Remover \"" + removeDialog.songTitle + "\" da biblioteca?"
                color: Theme.textPrimary
                font.family: Typography.text
                font.pixelSize: 20
                font.weight: Font.Bold
            }
            Text {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: "A música sai da lista e da fila. A pasta vai para a lixeira do karaokê (pasta \"lixeira\") e pode ser recuperada de lá; as notas já cantadas continuam no histórico."
                color: Theme.textSecondary
                font.family: Typography.text
                font.pixelSize: Typography.body
            }
            TextField {
                id: pinField
                Layout.fillWidth: true
                implicitHeight: 48
                placeholderText: "PIN"
                echoMode: TextInput.Password
                inputMethodHints: Qt.ImhDigitsOnly
                validator: RegularExpressionValidator { regularExpression: /[0-9]{0,8}/ }
                color: Theme.textPrimary
                placeholderTextColor: Theme.textMuted
                font.family: Typography.mono
                font.pixelSize: 22
                horizontalAlignment: Text.AlignHCenter
                onAccepted: removeDialog.confirm()
                background: Rectangle {
                    radius: Theme.radiusMd
                    color: Theme.bgElevated
                    border.width: pinField.activeFocus ? 2 : 1
                    border.color: pinField.activeFocus ? Theme.neonRed : Theme.withAlpha(Theme.textMuted, 0.6)
                }
            }
            Text {
                Layout.fillWidth: true
                visible: removeDialog.error !== ""
                text: removeDialog.error
                color: Theme.neonRed
                font.family: Typography.text
                font.pixelSize: Typography.body
            }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                spacing: Theme.s3
                NeonButton { text: "Cancelar"; accent: Theme.textMuted; onClicked: removeDialog.close() }
                NeonButton { text: "Remover"; accent: Theme.neonRed; enabled: pinField.text.length >= 4; onClicked: removeDialog.confirm() }
            }
        }
    }

    // ================= quem canta: 1 ou 2 pessoas
    Popup {
        id: whoDialog
        property int songId: -1
        property string songTitle: ""
        property bool toQueue: false
        property bool duo: false
        function ask(id, title, queue) {
            songId = id; songTitle = title; toQueue = queue; duo = false
            name1.text = app.singer; name2.text = ""
            open(); name1.forceActiveFocus(); name1.selectAll()     // digitar troca o nome de quem cantou antes
        }
        readonly property bool valid: name1.text.trim() !== ""
            && (!duo || (name2.text.trim() !== "" && name2.text.trim().toLowerCase() !== name1.text.trim().toLowerCase()))
        function confirm() {
            if (!valid) return
            var p = duo ? name2.text : ""
            if (toQueue) app.enqueueWith(songId, name1.text, p)
            else app.sing(songId, name1.text, p)
            close()
        }
        anchors.centerIn: parent
        width: 560
        modal: true
        focus: true
        padding: Theme.s6
        background: Rectangle { radius: Theme.radiusLg; color: Theme.bgSurface; border.color: Theme.neonViolet; border.width: 1 }
        Overlay.modal: Rectangle { color: Theme.withAlpha(Theme.bgDeep, 0.75) }
        component NameField: TextField {
            id: nf
            property color accent: Theme.neonMagenta
            Layout.fillWidth: true
            implicitHeight: 48
            color: Theme.textPrimary
            placeholderTextColor: Theme.textMuted
            font.family: Typography.text
            font.pixelSize: 20
            background: Rectangle {
                radius: Theme.radiusMd
                color: Theme.bgElevated
                border.width: nf.activeFocus ? 2 : 1
                border.color: nf.activeFocus ? nf.accent : Theme.withAlpha(Theme.textMuted, 0.6)
            }
        }
        contentItem: ColumnLayout {
            spacing: Theme.s4
            Text {
                Layout.fillWidth: true
                elide: Text.ElideRight
                textFormat: Text.PlainText
                text: (whoDialog.toQueue ? "Pôr na fila: " : "Cantar agora: ") + whoDialog.songTitle
                color: Theme.textPrimary
                font.family: Typography.text
                font.pixelSize: 20
                font.weight: Font.Bold
            }
            Text { text: "Quantas pessoas vão cantar?"; color: Theme.textSecondary; font.family: Typography.text; font.pixelSize: Typography.body }
            RowLayout {
                spacing: Theme.s3
                NeonButton { text: "1 pessoa"; primary: !whoDialog.duo; accent: Theme.neonMagenta; onClicked: whoDialog.duo = false }
                NeonButton { text: "2 pessoas (dupla)"; primary: whoDialog.duo; accent: Theme.neonCyan; onClicked: { whoDialog.duo = true; name2.forceActiveFocus() } }
            }
            NameField { id: name1; placeholderText: whoDialog.duo ? "nome da pessoa 1" : "nome"; accent: Theme.neonMagenta; onAccepted: whoDialog.duo ? name2.forceActiveFocus() : whoDialog.confirm() }
            NameField { id: name2; visible: whoDialog.duo; placeholderText: "nome da pessoa 2"; accent: Theme.neonCyan; onAccepted: whoDialog.confirm() }
            Text {
                Layout.fillWidth: true
                visible: whoDialog.duo
                wrapMode: Text.WordWrap
                text: audio.hasMic2
                      ? "Cada pessoa no seu microfone: pessoa 1 no microfone principal (cor rosa), pessoa 2 no microfone 2 (cor azul). Cada uma ganha a própria nota, e a dupla ganha a soma."
                      : "Dupla precisa de um segundo microfone. Escolha em Configurações > Microfone > Microfone 2." + (whoDialog.toQueue ? " Dá para pôr na fila agora e escolher o microfone antes da vez de vocês." : "")
                color: audio.hasMic2 ? Theme.textSecondary : Theme.neonAmber
                font.family: Typography.text
                font.pixelSize: Typography.caption
            }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                spacing: Theme.s3
                NeonButton { text: "Cancelar"; accent: Theme.textMuted; onClicked: whoDialog.close() }
                NeonButton {
                    text: whoDialog.toQueue ? "Pôr na fila" : "Cantar"
                    primary: true
                    enabled: whoDialog.valid && (whoDialog.toQueue || !whoDialog.duo || audio.hasMic2)
                    onClicked: whoDialog.confirm()
                }
            }
        }
    }

    // ================= letra: conferir e corrigir
    Popup {
        id: lyricsDialog
        objectName: "lyricsDialog"
        property var song: ({})
        property var info: ({})
        // "edit": texto da letra; "versions": outras versoes do LRCLIB
        property string mode: "edit"
        property var versions: []
        property bool searching: false
        property string versionsError: ""
        function ask(s) {
            song = s
            info = app.lyricsInfo(s.id)
            editor.text = info.text || ""
            mode = "edit"; versions = []; versionsError = ""; searching = false
            open()
        }
        function findVersions() {
            mode = "versions"; versions = []; versionsError = ""; searching = true
            app.lyricsVersions(song.id)
        }
        // quanto a versao bate com a voz (pares de palavras ouvidas na voz)
        function matchText(h) {
            if (h === null || h === undefined) return "sem conferir com a voz"
            if (h >= 0.25) return "bate com a voz (" + Math.round(h * 100) + "%)"
            if (h >= 0.15) return "bate em parte com a voz (" + Math.round(h * 100) + "%)"
            return "não bate com a voz (" + Math.round(h * 100) + "%): outra música?"
        }
        function matchColor(h) {
            if (h === null || h === undefined) return Theme.textMuted
            return h >= 0.25 ? Theme.neonCyan : (h >= 0.15 ? Theme.neonAmber : Theme.textMuted)
        }
        Connections {
            target: app
            function onLyricsVersionsReady(songId, list, err) {
                if (songId !== lyricsDialog.song.id) return
                lyricsDialog.searching = false
                lyricsDialog.versions = list
                lyricsDialog.versionsError = err
            }
        }
        function mmss(t) { return root.mmss(t) }
        anchors.centerIn: parent
        width: Math.min(parent.width - 80, 860)
        height: Math.min(parent.height - 60, 720)
        modal: true
        focus: true
        padding: Theme.s6
        background: Rectangle { radius: Theme.radiusLg; color: Theme.bgSurface; border.color: Theme.neonCyan; border.width: 1 }
        Overlay.modal: Rectangle { color: Theme.withAlpha(Theme.bgDeep, 0.75) }
        contentItem: ColumnLayout {
            spacing: Theme.s3
            Text {
                Layout.fillWidth: true
                elide: Text.ElideRight
                textFormat: Text.PlainText
                text: "Letra: " + (lyricsDialog.song.title || "")
                color: Theme.textPrimary
                font.family: Typography.text
                font.pixelSize: 20
                font.weight: Font.Bold
            }
            Text {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                color: Theme.textSecondary
                font.family: Typography.text
                font.pixelSize: Typography.body
                text: {
                    var i = lyricsDialog.info
                    if (!i.lines) return "Esta música ainda não tem letra. Cole a letra abaixo (uma linha por linha) e o app sincroniza sozinho."
                    if (!i.measured) return i.lines + " linhas. Letra feita antes da conferência de trechos sem letra: use \"Refazer automático\" para conferir e completar."
                    var t = i.lines + " linhas, " + Math.round((i.coverage || 0) * 100) + "% da voz com letra."
                    if (i.transcribed.length) t += " " + i.transcribed.length + " linha(s) transcrita(s) do áudio (confira)."
                    if (i.gaps.length) t += " Voz sem letra em: " + i.gaps.map(g => lyricsDialog.mmss(g[0]) + " a " + lyricsDialog.mmss(g[1])).join(", ")
                         + ". Pode ser vocalize, coro sem palavra ou instrumento; se for letra, acrescente no texto."
                    return t
                }
            }
            // ---- outras versoes do LRCLIB
            Text {
                visible: lyricsDialog.mode === "versions"
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                color: lyricsDialog.versionsError ? Theme.neonRed : Theme.textSecondary
                font.family: Typography.text
                font.pixelSize: Typography.body
                textFormat: Text.PlainText
                text: lyricsDialog.versionsError
                      ? lyricsDialog.versionsError
                      : lyricsDialog.searching
                        ? "Procurando as letras que o LRCLIB tem para esta música e comparando com a voz. Na primeira vez leva alguns segundos."
                        : lyricsDialog.versions.length
                          ? lyricsDialog.versions.length + " versão(ões). Escolha a que bate com o que é cantado; o app sincroniza sozinho."
                          : "O LRCLIB não tem outra letra para esta música. Cole a letra certa em \"Voltar ao texto\"."
            }
            ListView {
                id: versionList
                visible: lyricsDialog.mode === "versions"
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                spacing: Theme.s2
                model: lyricsDialog.versions
                delegate: Rectangle {
                    required property var modelData
                    width: versionList.width
                    height: vrow.implicitHeight + Theme.s3 * 2
                    radius: Theme.radiusMd
                    color: Theme.bgElevated
                    border.color: modelData.current ? Theme.neonCyan : "transparent"
                    border.width: 1
                    RowLayout {
                        id: vrow
                        anchors.fill: parent
                        anchors.margins: Theme.s3
                        spacing: Theme.s3
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 2
                            Text {
                                Layout.fillWidth: true
                                elide: Text.ElideRight
                                textFormat: Text.PlainText
                                text: modelData.artist + " · " + modelData.title
                                color: Theme.textPrimary
                                font.family: Typography.text
                                font.pixelSize: 17
                                font.weight: Font.DemiBold
                            }
                            Text {
                                Layout.fillWidth: true
                                elide: Text.ElideRight
                                textFormat: Text.PlainText
                                text: [modelData.album, modelData.duration > 0 ? root.mmss(modelData.duration) : "",
                                       modelData.synced ? "com tempos" : "só texto", modelData.lines + " linhas"]
                                      .filter(x => x).join(" · ")
                                color: Theme.textMuted
                                font.family: Typography.text
                                font.pixelSize: Typography.caption
                            }
                            Text {
                                Layout.fillWidth: true
                                elide: Text.ElideRight
                                textFormat: Text.PlainText
                                text: modelData.preview.join(" / ")
                                color: Theme.textSecondary
                                font.family: Typography.text
                                font.pixelSize: Typography.caption
                                font.italic: true
                            }
                            Text {
                                text: lyricsDialog.matchText(modelData.heard)
                                color: lyricsDialog.matchColor(modelData.heard)
                                font.family: Typography.text
                                font.pixelSize: Typography.caption
                                font.weight: Font.DemiBold
                            }
                        }
                        NeonButton {
                            text: modelData.current ? "Em uso" : "Usar esta"
                            enabled: !modelData.current
                            accent: Theme.neonCyan
                            onClicked: { app.useLyricsVersion(lyricsDialog.song.id, modelData.id); lyricsDialog.close() }
                        }
                    }
                }
            }
            ScrollView {
                visible: lyricsDialog.mode === "edit"
                Layout.fillWidth: true
                Layout.fillHeight: true
                TextArea {
                    id: editor
                    wrapMode: TextEdit.Wrap
                    color: Theme.textPrimary
                    selectByMouse: true
                    font.family: Typography.text
                    font.pixelSize: 17
                    placeholderText: "uma linha da letra por linha"
                    placeholderTextColor: Theme.textMuted
                    background: Rectangle { radius: Theme.radiusMd; color: Theme.bgElevated; border.color: editor.activeFocus ? Theme.neonCyan : Theme.bgElevated }
                }
            }
            Text {
                visible: lyricsDialog.mode === "edit"
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: "Salvar e sincronizar usa este texto, sem os tempos do LRCLIB: o app acha sozinho onde cada linha é cantada. Refazer automático busca de novo no LRCLIB e transcreve o que faltar. Letra errada? \"Buscar outra versão\" mostra as outras letras do LRCLIB para você escolher."
                color: Theme.textMuted
                font.family: Typography.text
                font.pixelSize: Typography.caption
            }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                spacing: Theme.s3
                NeonButton { text: "Cancelar"; accent: Theme.textMuted; onClicked: lyricsDialog.close() }
                NeonButton {
                    visible: lyricsDialog.mode === "versions"
                    text: "Voltar ao texto"; accent: Theme.neonViolet
                    onClicked: lyricsDialog.mode = "edit"
                }
                NeonButton {
                    objectName: "otherVersionButton"
                    visible: lyricsDialog.mode === "edit"
                    text: "Buscar outra versão"; accent: Theme.neonViolet
                    onClicked: lyricsDialog.findVersions()
                }
                NeonButton { visible: lyricsDialog.mode === "edit"; text: "Refazer automático"; accent: Theme.neonCyan; onClicked: { app.fixLyrics(lyricsDialog.song.id, ""); lyricsDialog.close() } }
                NeonButton {
                    visible: lyricsDialog.mode === "edit"
                    text: "Salvar e sincronizar"
                    primary: true
                    enabled: editor.text.trim() !== "" && editor.text !== (lyricsDialog.info.text || "")
                    onClicked: { app.fixLyrics(lyricsDialog.song.id, editor.text); lyricsDialog.close() }
                }
            }
        }
    }
}
