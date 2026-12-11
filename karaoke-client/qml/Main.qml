import QtQuick
import QtQuick.Window
import QtQuick.Layouts
import QtQuick.Effects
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
        { key: "perform",  label: "Execução",      icon: "play", tv: true  },
        { key: "result",   label: "Fim de música", icon: "star", tv: true  },
        { key: "library",  label: "Biblioteca",    icon: "music", tv: false },
        { key: "queue",    label: "Fila e QR",     icon: "list", tv: true  },
        { key: "settings", label: "Configurações", icon: "settings", tv: false },
        { key: "ranking",  label: "Ranking",       icon: "trophy", tv: false }
    ]
    property int current: 3        // abre na Biblioteca (pedido do usuario, 11/12/2026)
    // Durante a musica a tela e da TV: sem trilho de navegacao.
    readonly property bool immersive: current === 1 && (perform.state === "playing" || perform.state === "paused")
    onCurrentChanged: if (current === 1) performScreen.forceActiveFocus()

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
                ResultScreen {}
                LibraryScreen {}
                QueueScreen {}
                SettingsScreen { onGoToMicTest: win.current = 0 }
                RankingScreen {}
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

    // Atalhos: Ctrl+1..7 trocam de tela, Esc sai de tela cheia
    Shortcut { sequences: ["Ctrl+1"]; onActivated: win.current = 0 }
    Shortcut { sequences: ["Ctrl+2"]; onActivated: win.current = 1 }
    Shortcut { sequences: ["Ctrl+3"]; onActivated: win.current = 2 }
    Shortcut { sequences: ["Ctrl+4"]; onActivated: win.current = 3 }
    Shortcut { sequences: ["Ctrl+5"]; onActivated: win.current = 4 }
    Shortcut { sequences: ["Ctrl+6"]; onActivated: win.current = 5 }
    Shortcut { sequences: ["Ctrl+7"]; onActivated: win.current = 6 }
    Shortcut { sequences: ["F11"]; onActivated: win.visibility = (win.visibility === Window.FullScreen ? Window.Windowed : Window.FullScreen) }
}
