import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import "../theme"
import "../components"

// Fila da sessao (FRONTEND.md 7.5). Tela de TV, fica entre as musicas.
// Esquerda: proximo e fila. Direita: QR grande, endereco e codigo.
// Arrastar na vertical reordena; deslizar para o lado remove. O notebook e a
// autoridade: a pagina dos convidados so pede.
Item {
    id: root
    readonly property var q: app.queue                 // so quem ainda vai cantar
    readonly property var now: app.nowSinging.id !== undefined ? app.nowSinging : null
    readonly property var hist: app.queueHistory
    readonly property var next: q.length > 0 ? q[0] : null
    readonly property var rest: q.slice(1)
    readonly property var net: app.network
    readonly property int rowH: 76
    property alias qrPanel: qrBox          // o cartao "entrou na fila" (Main.qml) desvia dele

    ColumnLayout {
        anchors { fill: parent; margins: Theme.s6 }
        spacing: Theme.s5

        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: Theme.s7

            // ================= fila
            ColumnLayout {
                Layout.fillWidth: true
                Layout.fillHeight: true
                spacing: Theme.s4

                // quem esta cantando agora (da fila ou pela biblioteca)
                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: 84
                    visible: root.now !== null
                    radius: Theme.radiusLg
                    color: Theme.withAlpha(Theme.neonCyan, 0.08)
                    border.color: Theme.neonCyan
                    border.width: 2
                    RowLayout {
                        anchors { fill: parent; leftMargin: Theme.s5; rightMargin: Theme.s5 }
                        spacing: Theme.s4
                        Icon { name: "mic"; color: Theme.neonCyan; size: 28 }
                        Text {
                            text: "CANTANDO AGORA"
                            color: Theme.neonCyan
                            font.family: Typography.text
                            font.pixelSize: Typography.label
                            font.weight: Font.Black
                            font.letterSpacing: 3
                        }
                        Avatar { width: 48; Layout.preferredWidth: 48; Layout.preferredHeight: 48; ringWidth: 2; name: root.now ? root.now.singer : ""; photo: root.now ? root.now.photo : ""; tint: root.now ? root.now.color : Theme.neonCyan }
                        Text {
                            Layout.fillWidth: true
                            textFormat: Text.PlainText
                            text: root.now ? root.now.singer + (root.now.partner ? " & " + root.now.partner : "")
                                             + "  ·  " + root.now.title : ""
                            color: Theme.textPrimary
                            font.family: Typography.text
                            font.pixelSize: Typography.label
                            font.weight: Font.Bold
                            elide: Text.ElideRight
                        }
                    }
                }

                Text {
                    text: "PRÓXIMO"
                    color: Theme.neonMagenta
                    font.family: Typography.text
                    font.pixelSize: Typography.label
                    font.weight: Font.Black
                    font.letterSpacing: 4
                }
                Rectangle {
                    Layout.fillWidth: true
                    Layout.preferredHeight: root.rest.length > 0 ? 184 : 170     // com o botao Passar a vez
                    radius: Theme.radiusLg
                    color: Theme.bgSurface
                    border.color: root.next ? Theme.neonMagenta : Theme.bgElevated
                    border.width: 2
                    RowLayout {
                        anchors { fill: parent; margins: Theme.s5 }
                        spacing: Theme.s5
                        visible: root.next !== null
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: Theme.s2
                            Text {
                                textFormat: Text.PlainText
                                text: root.next ? root.next.singer + (root.next.partner ? " & " + root.next.partner : "") : ""
                                color: Theme.textPrimary
                                font.family: Typography.display
                                font.pixelSize: Typography.title
                                font.weight: Font.Black
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                            Text {
                                textFormat: Text.PlainText
                                text: root.next ? root.next.title + (root.next.artist ? "  ·  " + root.next.artist : "") : ""
                                color: Theme.textSecondary
                                font.family: Typography.text
                                font.pixelSize: Typography.label
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                            Text {
                                visible: root.next !== null && !(root.next.playable && root.next.hasLyrics)
                                text: root.next !== null && root.next.playable ? "sem letra" : "ainda processando"
                                color: Theme.neonAmber
                                font.family: Typography.text
                                font.pixelSize: Typography.label
                            }
                        }
                        ColumnLayout {
                            spacing: Theme.s2
                            NeonButton {
                                Layout.fillWidth: true
                                tv: true
                                primary: true
                                enabled: root.next !== null && root.next.playable
                                text: "Chamar para cantar"
                                onClicked: app.startNext()
                            }
                            // a pessoa saiu da sala: quem vem depois passa na frente
                            NeonButton {
                                objectName: "passTurn"
                                Layout.fillWidth: true
                                visible: root.rest.length > 0
                                tv: true
                                accent: Theme.neonViolet
                                text: "Passar a vez"
                                onClicked: app.passTurn(root.next.id)
                            }
                        }
                    }
                    Text {
                        anchors.centerIn: parent
                        visible: root.next === null
                        text: "Fila vazia: escaneie o código ao lado"
                        color: Theme.textSecondary
                        font.family: Typography.text
                        font.pixelSize: Typography.label
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    visible: root.rest.length > 0
                    Text {
                        text: "na fila (" + root.rest.length + ")"
                        color: Theme.textSecondary
                        font.family: Typography.text
                        font.pixelSize: Typography.label
                        font.weight: Font.Bold
                    }
                    Text {
                        Layout.fillWidth: true
                        horizontalAlignment: Text.AlignRight
                        elide: Text.ElideRight          // e so uma dica: quem encolhe e ela, nao o QR
                        text: "arraste para reordenar · deslize para remover"
                        color: Theme.textMuted
                        font.family: Typography.text
                        font.pixelSize: Typography.label
                    }
                }

                // lista: posicao absoluta por indice, para o arrasto ser simples.
                // Rola: com a fila cheia, quem passava do fim da tela sumia (22/12/2026)
                Flickable {
                    id: list
                    objectName: "queueList"
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    Layout.minimumHeight: root.rowH
                    clip: true
                    contentHeight: root.rest.length * root.rowH
                    boundsBehavior: Flickable.StopAtBounds
                    ScrollBar.vertical: NeonScrollBar { area: list }

                    Repeater {
                        model: root.rest
                        delegate: Rectangle {
                            id: row
                            required property var modelData
                            required property int index
                            property real dx: 0
                            property real dy: 0
                            property bool dragging: false
                            width: list.width - (list.contentHeight > list.height ? Theme.s4 : 0)
                            height: root.rowH - Theme.s2
                            x: dx
                            y: index * root.rowH + dy
                            z: dragging ? 2 : 1
                            radius: Theme.radiusMd
                            color: dragging ? Theme.bgElevated : Theme.bgSurface
                            border.color: dragging ? Theme.neonViolet : "transparent"
                            opacity: 1 - Math.min(0.8, Math.abs(dx) / width)
                            Behavior on y { enabled: !row.dragging; NumberAnimation { duration: Theme.quick; easing.type: Theme.easing } }
                            Behavior on dx { enabled: !row.dragging; NumberAnimation { duration: Theme.quick; easing.type: Theme.easing } }

                            RowLayout {
                                anchors { fill: parent; leftMargin: Theme.s4; rightMargin: Theme.s4 }
                                spacing: Theme.s4
                                Text { text: (row.index + 2) + "."; color: Theme.textMuted; font.family: Typography.mono; font.pixelSize: Typography.label; Layout.preferredWidth: 50 }
                                Avatar { width: 40; ringWidth: 2; name: row.modelData.singer; photo: row.modelData.photo; tint: row.modelData.color }
                                Text { textFormat: Text.PlainText; text: row.modelData.singer + (row.modelData.partner ? " & " + row.modelData.partner : ""); color: Theme.textPrimary; font.family: Typography.text; font.pixelSize: Typography.label; font.weight: Font.Bold; Layout.preferredWidth: 220; elide: Text.ElideRight }
                                Text { textFormat: Text.PlainText; text: row.modelData.title; color: Theme.textSecondary; font.family: Typography.text; font.pixelSize: Typography.label; Layout.fillWidth: true; elide: Text.ElideRight }
                                Text {
                                    text: row.modelData.playable ? (row.modelData.hasLyrics ? "pronta" : "sem letra") : "processando"
                                    color: row.modelData.playable && row.modelData.hasLyrics ? Theme.neonCyan : Theme.neonAmber
                                    font.family: Typography.text
                                    font.pixelSize: Typography.label
                                }
                            }

                            MouseArea {
                                anchors.fill: parent
                                preventStealing: true        // o arrasto e da linha; a lista rola pela roda do mouse
                                cursorShape: row.dragging ? Qt.ClosedHandCursor : Qt.OpenHandCursor
                                property point start
                                property string mode: ""
                                onPressed: (m) => { start = Qt.point(m.x, m.y); mode = "" }
                                onPositionChanged: (m) => {
                                    var ddx = m.x - start.x, ddy = m.y - start.y
                                    if (mode === "" && Math.max(Math.abs(ddx), Math.abs(ddy)) > 8)
                                        mode = Math.abs(ddx) > Math.abs(ddy) ? "swipe" : "move"
                                    row.dragging = mode !== ""
                                    if (mode === "swipe") row.dx += ddx
                                    if (mode === "move") row.dy += ddy
                                }
                                onReleased: {
                                    if (mode === "swipe" && Math.abs(row.dx) > row.width * 0.35) {
                                        app.removeItem(row.modelData.id)
                                    } else if (mode === "move") {
                                        // +1: o "proximo" ocupa o indice 0 da fila inteira
                                        var to = Math.max(0, Math.round((row.index * root.rowH + row.dy) / root.rowH)) + 1
                                        if (to !== row.index + 1) app.moveItem(row.modelData.id, to)
                                    }
                                    row.dragging = false
                                    row.dx = 0; row.dy = 0
                                    mode = ""
                                }
                            }
                        }
                    }
                }

                // ja cantaram nesta festa
                RowLayout {
                    Layout.fillWidth: true
                    visible: root.hist.length > 0
                    Text {
                        text: "já cantaram (" + root.hist.length + ")"
                        color: Theme.textSecondary
                        font.family: Typography.text
                        font.pixelSize: Typography.label
                        font.weight: Font.Bold
                    }
                    Item { Layout.fillWidth: true }
                    NeonButton {
                        accent: Theme.textMuted
                        text: "Limpar histórico"
                        onClicked: app.clearQueueHistory()
                    }
                }
                Flow {
                    Layout.fillWidth: true
                    Layout.maximumHeight: 96
                    clip: true
                    visible: root.hist.length > 0
                    spacing: Theme.s2
                    Repeater {
                        model: root.hist
                        Rectangle {
                            required property var modelData
                            height: 40
                            width: hl.implicitWidth + Theme.s4 * 2
                            radius: 20
                            color: Theme.bgSurface
                            Text {
                                id: hl
                                anchors.centerIn: parent
                                textFormat: Text.PlainText
                                text: parent.modelData.singer + (parent.modelData.partner ? " & " + parent.modelData.partner : "") + "  ·  " + parent.modelData.title
                                color: Theme.textMuted
                                font.family: Typography.text
                                font.pixelSize: Typography.caption
                            }
                        }
                    }
                }
            }

            // ================= QR
            Rectangle {
                id: qrBox
                objectName: "queueQr"
                Layout.preferredWidth: 460
                Layout.minimumWidth: 420             // o cartao branco do QR tem 380
                Layout.fillHeight: true
                radius: Theme.radiusLg
                color: Theme.bgSurface
                border.color: Theme.bgElevated

                ColumnLayout {
                    anchors { fill: parent; margins: Theme.s5 }
                    spacing: Theme.s4

                    // margem branca generosa: o Image ja vem com 4 modulos
                    Rectangle {
                        Layout.alignment: Qt.AlignHCenter
                        Layout.topMargin: Theme.s3
                        width: 380; height: 380
                        radius: Theme.radiusMd
                        color: "white"
                        visible: root.net.running
                        Image {
                            anchors { fill: parent; margins: Theme.s3 }
                            source: root.net.running ? "image://qr/" + encodeURIComponent(root.net.url) : ""
                            smooth: false
                            fillMode: Image.PreserveAspectFit
                        }
                    }
                    Text {
                        Layout.alignment: Qt.AlignHCenter
                        visible: !root.net.running
                        Layout.maximumWidth: 400
                        wrapMode: Text.WordWrap
                        horizontalAlignment: Text.AlignHCenter
                        textFormat: Text.PlainText
                        text: "Página dos convidados fora do ar" + (root.net.error ? ": " + root.net.error : "")
                        color: Theme.neonRed
                        font.family: Typography.text
                        font.pixelSize: Typography.label
                    }
                    Text {
                        Layout.alignment: Qt.AlignHCenter
                        text: root.net.short
                        color: Theme.textPrimary
                        font.family: Typography.mono
                        font.pixelSize: 30
                        font.weight: Font.Bold
                    }
                    Text {
                        Layout.alignment: Qt.AlignHCenter
                        text: "código: " + app.sessionCode
                        color: Theme.neonCyan
                        font.family: Typography.mono
                        font.pixelSize: 30
                        font.weight: Font.Bold
                        font.letterSpacing: 3
                    }
                    Text {
                        Layout.alignment: Qt.AlignHCenter
                        text: "Escaneie para entrar na fila"
                        color: Theme.textSecondary
                        font.family: Typography.text
                        font.pixelSize: Typography.label
                    }
                    Item { Layout.fillHeight: true }
                    Text {
                        Layout.alignment: Qt.AlignHCenter
                        visible: app.party.since !== ""
                        text: "festa aberta em " + app.party.since
                        color: app.party.old ? Theme.neonAmber : Theme.textMuted
                        font.family: Typography.text
                        font.pixelSize: Typography.body
                    }
                    NeonButton {
                        Layout.alignment: Qt.AlignHCenter
                        accent: Theme.textMuted
                        text: "Começar festa nova"
                        onClicked: newParty.open()
                    }
                }
            }
        }
    }

    // atinge todo mundo: nunca num clique so
    ConfirmDialog {
        id: newParty
        objectName: "newPartyDialog"
        title: "Começar festa nova?"
        text: "O QR code muda, e cada celular precisa escanear de novo. A fila atual some e o ranking \"Esta festa\" recomeça do zero. As notas antigas continuam em \"Sempre\"."
        confirmText: "Começar festa nova"
        onAccepted: app.newSession()
    }
}
