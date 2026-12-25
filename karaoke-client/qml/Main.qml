import QtQuick
import QtQuick.Window
import QtQuick.Layouts
import QtQuick.Effects
import QtQuick.Controls
import "theme"
import "components"
import "screens"

Window {
    id: win
    width: 1440
    height: 900
    minimumWidth: 1100
    minimumHeight: 720
    visible: true
    color: Theme.bgDeep
    title: "Karaokê"

    // Destinos. A ordem segue a ordem de implementacao, com a tela de teste
    // de microfone primeiro (FRONTEND.md, secao 6).
    readonly property var destinations: [
        { key: "mic",      label: "Teste de mic",  icon: "mic", tv: false },
        { key: "perform",  label: "Cantar",        icon: "play", tv: true  },
        { key: "result",   label: "Resultado",     icon: "star", tv: true  },
        { key: "library",  label: "Biblioteca",    icon: "music", tv: false },
        { key: "queue",    label: "Fila e QR",     icon: "list", tv: true  },
        { key: "settings", label: "Configurações", icon: "settings", tv: false },
        { key: "ranking",  label: "Ranking",       icon: "trophy", tv: false }
    ]
    property int current: 3        // abre na Biblioteca (pedido do usuario, 11/12/2026)
    // Durante a musica a tela e da TV: sem trilho de navegacao.
    readonly property bool immersive: current === 1 && (perform.state === "playing" || perform.state === "paused")
    onCurrentChanged: {
        if (current === 1) performScreen.forceActiveFocus()
        app.reportScreen(destinations[current].key)
    }

    // ===== controle remoto pelo celular (aba "Controle", so com PIN) =====
    // Setas: move a selecao para o botao mais proximo naquela direcao, na tela
    // atual e no menu lateral (ou so na janela aberta por cima, se houver).
    // OK aperta o selecionado. Voltar pausa a musica ou volta para a Biblioteca.
    readonly property Item overlayLayer: Overlay.overlay
    function shown(it) {
        for (var p = it; p; p = p.parent)
            if (!p.visible || p.opacity < 0.05) return false
        if (it.width <= 0 || it.height <= 0) return false
        // dentro de lista ou grade: so o que esta na parte visivel dela
        var f = flickOf(it)
        if (f) {
            var a = it.mapToItem(f, 0, 0)
            if (a.y + it.height < 2 || a.y > f.height - 2 || a.x + it.width < 2 || a.x > f.width - 2) return false
        }
        return true
    }
    function under(it, root) {
        for (var p = it; p; p = p.parent) if (p === root) return true
        return false
    }
    function collect(root, out) {
        if (!root || !root.visible) return
        var kids = root.children
        for (var i = 0; i < kids.length; i++) {
            var k = kids[i]
            if (k.activeFocusOnTab && k.enabled && shown(k)) out.push(k)
            collect(k, out)
        }
    }
    function focusables() {
        var pop = []
        collect(overlayLayer, pop)
        if (pop.length) return pop                    // janela aberta: so ela
        var out = []
        collect(win.contentItem, out)
        return out.filter(k => !under(k, overlayLayer))
    }
    function rectOf(it) {
        // os dois cantos: a tela de TV pode estar encolhida (FitScreen)
        var p = it.mapToItem(null, 0, 0), q = it.mapToItem(null, it.width, it.height)
        return { l: p.x, t: p.y, r: q.x, b: q.y }
    }
    function reveal(it) {
        // dentro de lista ou grade com rolagem: rola ate o item aparecer
        for (var p = it.parent; p; p = p.parent) {
            if (p.contentY !== undefined && p.contentHeight !== undefined && p.flick !== undefined) {
                var y = it.mapToItem(p.contentItem, 0, 0).y
                if (y < p.contentY) p.contentY = Math.max(0, y - Theme.s4)
                else if (y + it.height > p.contentY + p.height)
                    p.contentY = Math.min(Math.max(0, p.contentHeight - p.height), y + it.height - p.height + Theme.s4)
                return
            }
        }
    }
    function flickOf(it) {
        for (var p = it ? it.parent : null; p; p = p.parent)
            if (p.contentY !== undefined && p.contentHeight !== undefined && p.flick !== undefined) return p
        return null
    }
    function remoteNav(dir, retried) {
        var all = focusables()
        if (!all.length) return
        var cur = win.activeFocusItem
        if (!cur || all.indexOf(cur) < 0) {
            // primeira seta: comeca no conteudo da tela (nao no menu), no alto a esquerda
            var content = all.filter(k => under(k, stack))
            var pool = content.length ? content : all
            pool.sort((a, b) => { var ra = rectOf(a), rb = rectOf(b); return (ra.t - rb.t) || (ra.l - rb.l) })
            pool[0].forceActiveFocus(); reveal(pool[0]); return
        }
        // Pelas bordas, como controle de TV: so conta quem esta inteiro do lado
        // pedido; distancia na direcao mais 3x o desvio para o lado (zero se
        // as faixas se sobrepoem). Item largo (busca) nao atrapalha.
        var c = rectOf(cur)
        var inContent = under(cur, stack), vertical = dir === "up" || dir === "down"
        function pick(cands) {
            var best = null, bestScore = 1e9
            for (var i = 0; i < cands.length; i++) {
                var k = cands[i]
                if (k === cur) continue
                var q = rectOf(k), main, side
                if (dir === "down")       { main = q.t - c.b; side = Math.max(0, q.l - c.r, c.l - q.r) }
                else if (dir === "up")    { main = c.t - q.b; side = Math.max(0, q.l - c.r, c.l - q.r) }
                else if (dir === "right") { main = q.l - c.r; side = Math.max(0, q.t - c.b, c.t - q.b) }
                else                      { main = c.l - q.r; side = Math.max(0, q.t - c.b, c.t - q.b) }
                if (main < -4) continue
                var score = Math.max(0, main) + side * 3
                if (score < bestScore) { bestScore = score; best = k }
            }
            return best
        }
        // menu lateral e conteudo sao colunas: cima e baixo nao trocam de coluna
        var cands = vertical ? all.filter(k => under(k, stack) === inContent) : all
        var f = flickOf(cur)
        if (vertical && f) {
            // dentro de lista ou grade: anda por ela (rolando) antes de sair dela
            var best = pick(cands.filter(k => under(k, f)))
            if (best) { best.forceActiveFocus(); reveal(best); return }
            var maxY = Math.max(0, f.contentHeight - f.height)
            var y = Math.max(0, Math.min(maxY, f.contentY + (dir === "down" ? 1 : -1) * f.height * 0.6))
            if (!retried && Math.abs(y - f.contentY) > 1) { f.contentY = y; navRetry.dir = dir; navRetry.restart(); return }
        }
        var b = pick(cands)
        if (b) { b.forceActiveFocus(); reveal(b) }
    }
    Timer {
        id: navRetry
        property string dir: ""
        interval: 120          // a grade cria os itens novos depois de rolar
        onTriggered: win.remoteNav(dir, true)
    }
    function remoteOk() {
        var it = win.activeFocusItem
        if (!it) { remoteNav("down"); return }
        if (typeof it.activate === "function") it.activate()
        else if (it.popup && typeof it.popup.open === "function") it.popup.open()
        else if (typeof it.toggle === "function") { it.toggle(); if (it.clicked) it.clicked() }
        else if (it.clicked) it.clicked()
    }
    function typedText(t, erase) {
        var it = win.activeFocusItem
        if (it && it.text !== undefined && it.selectAll !== undefined && it.echoMode !== TextInput.Password)
            it.text = erase ? "" : t
    }
    function goScreen(key) {
        for (var i = 0; i < destinations.length; i++)
            if (destinations[i].key === key) current = i
    }
    Connections {
        target: app
        function onRemoteCommand(cmd, arg) {
            var st = perform.state
            if (cmd === "screen") win.goScreen(arg.key || "")
            else if (cmd === "up" || cmd === "down" || cmd === "left" || cmd === "right") win.remoteNav(cmd)
            else if (cmd === "ok") win.remoteOk()
            else if (cmd === "type") win.typedText(String(arg.text || ""), false)
            else if (cmd === "erase") win.typedText("", true)
            else if (cmd === "pause") { if (st === "playing") perform.togglePause() }
            else if (cmd === "resume" || cmd === "start") {
                if (st === "paused" || st === "ready") { win.current = 1; performScreen.go() }
            }
            else if (cmd === "finish") { if (st === "playing" || st === "paused") perform.finishNow() }
            else if (cmd === "restart") { if (st === "playing" || st === "paused" || st === "finished") perform.restart() }
            else if (cmd === "key") {
                var n = perform.key + (arg.delta > 0 ? 1 : -1)
                if (st === "ready" && Math.abs(n) <= perform.keyMax) perform.setKey(n)
            }
            else if (cmd === "back") {
                if (st === "playing") perform.togglePause()
                else if (win.focusables().some(k => win.under(k, win.overlayLayer)))
                    app.escapeKey()          // janela aberta: Esc fecha a de cima
                else if (win.current !== 1) win.current = 3
            }
        }
    }

    // Le o motor de audio uma vez por quadro de video, no ritmo do vsync.
    FrameAnimation {
        running: audio.running
        onTriggered: audio.tick()
    }

    // Profundidade no fundo: brilho violeta muito sutil no canto. Estatico.
    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            orientation: Gradient.Vertical
            GradientStop { position: 0.0; color: "#160B2B" }
            GradientStop { position: 0.55; color: Theme.bgDeep }
        }
    }

    RowLayout {
        anchors.fill: parent
        spacing: 0

        // ---- trilho de navegacao
        Rectangle {
            visible: !win.immersive
            Layout.fillHeight: true
            Layout.preferredWidth: 220
            color: Theme.withAlpha(Theme.bgSurface, 0.85)

            Rectangle { anchors.right: parent.right; width: 1; height: parent.height; color: Theme.bgElevated }

            ColumnLayout {
                anchors { fill: parent; margins: Theme.s4 }
                spacing: Theme.s1

                Text {
                    text: "KARAOKÊ"
                    color: Theme.neonMagenta
                    font.family: Typography.display
                    font.pixelSize: 26
                    font.weight: Font.Black
                    font.letterSpacing: 2
                    Layout.bottomMargin: Theme.s5
                    Layout.leftMargin: Theme.s2
                    layer.enabled: true
                    layer.effect: MultiEffect {
                        shadowEnabled: true
                        shadowColor: Theme.withAlpha(Theme.neonMagenta, 0.7)
                        shadowBlur: 0.6
                        shadowHorizontalOffset: 0
                        shadowVerticalOffset: 0
                    }
                }

                Repeater {
                    model: win.destinations
                    delegate: Rectangle {
                        id: navItem
                        required property var modelData
                        required property int index
                        readonly property bool selected: win.current === index
                        activeFocusOnTab: true
                        function activate() { win.current = index }
                        Keys.onReturnPressed: activate()
                        Keys.onSpacePressed: activate()
                        border.color: Theme.textPrimary
                        border.width: activeFocus ? 2 : 0
                        Layout.fillWidth: true
                        Layout.preferredHeight: 44
                        radius: Theme.radiusMd
                        color: selected ? Theme.bgElevated : (hover.containsMouse ? Theme.withAlpha(Theme.bgElevated, 0.5) : "transparent")
                        Behavior on color { ColorAnimation { duration: Theme.quick } }

                        Rectangle {
                            visible: navItem.selected
                            width: 4; height: 22; radius: 2
                            anchors.verticalCenter: parent.verticalCenter
                            color: Theme.neonMagenta
                        }
                        RowLayout {
                            anchors { fill: parent; leftMargin: Theme.s4; rightMargin: Theme.s3 }
                            spacing: Theme.s3
                            Icon {
                                name: navItem.modelData.icon
                                color: navItem.selected ? Theme.neonMagenta : Theme.textSecondary
                                size: 18
                                Layout.preferredWidth: 22
                            }
                            Text {
                                text: navItem.modelData.label
                                color: navItem.selected ? Theme.textPrimary : Theme.textSecondary
                                font.family: Typography.text
                                font.pixelSize: Typography.body
                                font.weight: navItem.selected ? Font.DemiBold : Font.Normal
                                Layout.fillWidth: true
                            }
                            Text {
                                visible: navItem.modelData.tv
                                text: "TV"
                                color: Theme.textMuted
                                font.family: Typography.mono
                                font.pixelSize: 10
                            }
                        }
                        MouseArea {
                            id: hover
                            anchors.fill: parent
                            hoverEnabled: true
                            cursorShape: Qt.PointingHandCursor
                            onClicked: win.current = navItem.index
                        }
                    }
                }

                Item { Layout.fillHeight: true }

                // Estado do microfone, visivel de qualquer tela
                RowLayout {
                    Layout.leftMargin: Theme.s2
                    spacing: Theme.s2
                    Rectangle {
                        width: 8; height: 8; radius: 4
                        color: audio.error !== "" ? Theme.neonRed : audio.running ? Theme.neonCyan : Theme.textMuted
                    }
                    Text {
                        text: audio.error !== "" ? "erro no microfone" : audio.running ? "microfone ativo" : "microfone parado"
                        color: Theme.textMuted
                        font.family: Typography.text
                        font.pixelSize: Typography.caption
                    }
                }
            }
        }

        // ---- conteudo
        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true

            StackLayout {
                id: stack
                anchors.fill: parent
                currentIndex: win.current
                MicTestScreen {}
                PerformScreen {
                    id: performScreen
                    onGoToMicTest: win.current = 0
                    onGoToLibrary: win.current = 3
                    onGoToResult: win.current = 2
                }
                FitScreen { ResultScreen { anchors.fill: parent } }
                LibraryScreen {}
                FitScreen { QueueScreen { id: queueScreen; anchors.fill: parent } }
                SettingsScreen { onGoToMicTest: win.current = 0 }
                FitScreen { RankingScreen { anchors.fill: parent } }
            }

            // Transicao de tela (smooth, 280 ms): so opacidade
            Rectangle {
                id: veil
                anchors.fill: parent
                color: Theme.bgDeep
                opacity: 0
                NumberAnimation on opacity { id: fade; from: 0.6; to: 0; duration: Theme.smooth; easing.type: Theme.easing; running: false }
            }
            Connections {
                target: win
                function onCurrentChanged() { fade.restart() }
            }
        }
    }

    // A ponte pede troca de tela (fim de musica, proximo da fila...)
    Connections {
        target: app
        function onNavigate(key) {
            for (var i = 0; i < win.destinations.length; i++)
                if (win.destinations[i].key === key) win.current = i
        }
        function onToast(msg) { toastText.text = msg; toastAnim.restart() }
        function onGuestQueued(info) { joinCard.info = info; joinCard.place(); joinAnim.restart() }
    }

    // Convidado entrou na fila pelo celular: cartao com a foto no canto da TV.
    // Na tela da fila fica embaixo, ao lado do QR: no canto de cima tapava dois
    // dos tres cantos que a camera procura, bem na hora em que mais gente aponta.
    Rectangle {
        id: joinCard
        objectName: "joinCard"
        property var info: null
        property real slide: 0               // entrada: vem da borda ate o lugar
        property real qrLeft: 0              // onde comeca o painel do QR; 0 = outra tela
        function place() {
            var onQueue = win.destinations[win.current].key === "queue"
            qrLeft = onQueue ? queueScreen.qrPanel.mapToItem(parent, 0, 0).x : 0
        }
        Connections { target: win; function onCurrentChanged() { joinCard.place() } }
        readonly property real edge: qrLeft > 0 ? qrLeft - Theme.s4 : parent.width - Theme.s6
        // nome comprido encolhe no meio: antes a dupla passava da janela
        readonly property real textMax: Math.min(620, edge - (win.immersive ? 0 : 220) - Theme.s6 - faces.width - Theme.s4 - Theme.s5 * 2)
        x: edge - width
        y: qrLeft > 0 ? parent.height - height - Theme.s6 + slide : Theme.s6 - slide
        width: joinRow.implicitWidth + Theme.s5 * 2
        height: joinRow.implicitHeight + Theme.s4 * 2
        radius: Theme.radiusLg
        color: Theme.bgElevated
        border.color: info ? info.color : Theme.neonMagenta
        border.width: 2
        opacity: 0
        visible: opacity > 0
        z: 50
        MouseArea { anchors.fill: parent; onClicked: joinAnim.complete() }     // o clique fecha, e nao vai para o botao de tras
        Row {
            id: joinRow
            anchors.centerIn: parent
            spacing: Theme.s4
            Row {
                id: faces
                anchors.verticalCenter: parent.verticalCenter
                spacing: -14
                Avatar {
                    width: 72; ringWidth: 3
                    name: joinCard.info ? joinCard.info.singer : ""
                    photo: joinCard.info ? joinCard.info.photo : ""
                    tint: joinCard.info ? joinCard.info.color : Theme.neonMagenta
                }
                Avatar {
                    visible: joinCard.info !== null && joinCard.info.partner !== ""
                    width: 72; ringWidth: 3
                    name: joinCard.info ? joinCard.info.partner : ""
                    photo: joinCard.info ? joinCard.info.partnerPhoto : ""
                    tint: joinCard.info ? joinCard.info.partnerColor : Theme.neonCyan
                }
            }
            Column {
                anchors.verticalCenter: parent.verticalCenter
                spacing: 2
                Text {
                    width: Math.min(implicitWidth, joinCard.textMax)
                    elide: Text.ElideMiddle
                    textFormat: Text.PlainText
                    text: joinCard.info ? joinCard.info.singer + (joinCard.info.partner ? " & " + joinCard.info.partner + " entraram" : " entrou") + " na fila" : ""
                    color: Theme.textPrimary
                    font.family: Typography.display
                    font.pixelSize: 24
                    font.weight: Font.Black
                }
                Text {
                    width: Math.min(implicitWidth, 420, joinCard.textMax)
                    elide: Text.ElideRight
                    textFormat: Text.PlainText
                    text: joinCard.info ? joinCard.info.title + (joinCard.info.artist ? " · " + joinCard.info.artist : "") : ""
                    color: Theme.textSecondary
                    font.family: Typography.text
                    font.pixelSize: 18
                }
                Text {
                    text: joinCard.info ? (joinCard.info.place === 1 ? "próxima pessoa a cantar" : joinCard.info.place + "º na fila") : ""
                    color: joinCard.info ? joinCard.info.color : Theme.neonMagenta
                    font.family: Typography.text
                    font.pixelSize: 16
                    font.weight: Font.Bold
                }
            }
        }
        SequentialAnimation {
            id: joinAnim
            ParallelAnimation {
                NumberAnimation { target: joinCard; property: "opacity"; to: 1; duration: Theme.quick }
                NumberAnimation { target: joinCard; property: "slide"; from: Theme.s6 + 40; to: 0; duration: Theme.smooth; easing.type: Easing.OutBack }
            }
            PauseAnimation { duration: 4500 }
            NumberAnimation { target: joinCard; property: "opacity"; to: 0; duration: Theme.smooth }
        }
    }

    // Abriu o app dias depois: a festa aberta e a antiga? Pergunta uma vez
    ConfirmDialog {
        id: oldParty
        objectName: "oldPartyDialog"
        title: "É uma festa nova?"
        text: "A última festa, de " + app.party.since + ", ainda está aberta. Começando uma nova, a fila e o ranking \"Esta festa\" recomeçam do zero. As notas antigas continuam em \"Sempre\"."
        confirmText: "Sim, festa nova"
        cancelText: "Não, é a mesma"
        onAccepted: app.newSession()
        // no modo servidor a festa so e conhecida quando a conexao chega
        readonly property bool old: app.party.old
        property bool asked: false
        function review() { if (old && !asked) { asked = true; open() } else if (!old) close() }
        onOldChanged: Qt.callLater(review)
        Component.onCompleted: Qt.callLater(review)
    }

    // Chamar outra pessoa com musica tocando ou em pausa: pergunta antes de cortar.
    // Pelo celular a pergunta aparece la, e nao em cima da letra de quem canta.
    ConfirmDialog {
        id: cutDialog
        objectName: "cutDialog"
        confirmText: "Parar e chamar"
        cancelText: "Deixar cantar"
        onAccepted: app.cutNow()
        Connections {
            target: app
            function onAskCut(q) { cutDialog.title = q.title; cutDialog.text = q.text; cutDialog.open() }
        }
        Connections {
            target: perform
            function onStateChanged() { if (perform.state !== "playing" && perform.state !== "paused") cutDialog.close() }
        }
    }

    // Aviso curto no rodape, de qualquer tela
    Rectangle {
        id: toastBox
        anchors { horizontalCenter: parent.horizontalCenter; bottom: parent.bottom; bottomMargin: Theme.s6 }
        width: toastText.implicitWidth + Theme.s6 * 2
        height: 52
        radius: Theme.radiusPill
        color: Theme.bgElevated
        border.color: Theme.neonViolet
        opacity: 0
        visible: opacity > 0
        Text {
            id: toastText
            textFormat: Text.PlainText
            anchors.centerIn: parent
            color: Theme.textPrimary
            font.family: Typography.text
            font.pixelSize: 18
            font.weight: Font.DemiBold
        }
        SequentialAnimation {
            id: toastAnim
            NumberAnimation { target: toastBox; property: "opacity"; to: 1; duration: Theme.quick }
            PauseAnimation { duration: 2600 }
            NumberAnimation { target: toastBox; property: "opacity"; to: 0; duration: Theme.smooth }
        }
    }

    // Arrastar arquivos de audio em qualquer tela: entram na biblioteca
    DropArea {
        anchors.fill: parent
        enabled: !win.immersive
        onEntered: (drag) => { drag.accepted = drag.hasUrls; dropHint.visible = drag.hasUrls }
        onExited: dropHint.visible = false
        onDropped: (drop) => {
            dropHint.visible = false
            if (drop.hasUrls) { app.importFiles(drop.urls); win.current = 3 }
        }
    }
    Rectangle {
        id: dropHint
        anchors.fill: parent
        visible: false
        color: Theme.withAlpha(Theme.bgDeep, 0.85)
        border.color: Theme.neonCyan
        border.width: 4
        Text {
            anchors.centerIn: parent
            text: "Solte para pôr na biblioteca"
            color: Theme.neonCyan
            font.family: Typography.display
            font.pixelSize: Typography.title
            font.weight: Font.Black
        }
    }

    // Atalhos: Ctrl+1..7 trocam de tela, F11 entra e sai da tela cheia
    Shortcut { sequences: ["Ctrl+1"]; onActivated: win.current = 0 }
    Shortcut { sequences: ["Ctrl+2"]; onActivated: win.current = 1 }
    Shortcut { sequences: ["Ctrl+3"]; onActivated: win.current = 2 }
    Shortcut { sequences: ["Ctrl+4"]; onActivated: win.current = 3 }
    Shortcut { sequences: ["Ctrl+5"]; onActivated: win.current = 4 }
    Shortcut { sequences: ["Ctrl+6"]; onActivated: win.current = 5 }
    Shortcut { sequences: ["Ctrl+7"]; onActivated: win.current = 6 }
    Shortcut { sequences: ["F11"]; onActivated: win.visibility = (win.visibility === Window.FullScreen ? Window.Windowed : Window.FullScreen) }
}
