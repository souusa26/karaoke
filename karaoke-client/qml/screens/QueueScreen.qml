import QtQuick
import QtQuick.Layouts
import "../theme"
import "../components"

// Fila da sessao (FRONTEND.md 7.5). Tela de TV, fica entre as musicas.
// Esquerda: proximo e fila. Direita: QR grande, endereco e codigo.
// Arrastar na vertical reordena; deslizar para o lado remove. O notebook e a
// autoridade: a pagina dos convidados so pede.
Item {
    id: root
    readonly property var q: app.queue
    readonly property var next: q.length > 0 ? q[0] : null
    readonly property var rest: q.slice(1)
    readonly property var net: app.network
    readonly property int rowH: 76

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
                    Layout.preferredHeight: 170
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
                                text: root.next ? root.next.singer + (root.next.partner ? " & " + root.next.partner : "") : ""
                                color: Theme.textPrimary
                                font.family: Typography.display
                                font.pixelSize: Typography.title
                                font.weight: Font.Black
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                            Text {
                                text: root.next ? root.next.title + (root.next.artist ? "  ·  " + root.next.artist : "") : ""
                                color: Theme.textSecondary
                                font.family: Typography.text
                                font.pixelSize: Typography.label
                                elide: Text.ElideRight
                                Layout.fillWidth: true
                            }
                            Text {
                                visible: root.next !== null && !root.next.playable
                                text: "ainda processando"
                                color: Theme.neonAmber
                                font.family: Typography.text
                                font.pixelSize: Typography.label
                            }
                        }
                        NeonButton {
                            tv: true
                            primary: true
                            enabled: root.next !== null && root.next.playable
                            text: "Chamar para cantar"
                            onClicked: app.startNext()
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
                        text: "na fila"
                        color: Theme.textSecondary
                        font.family: Typography.text
                        font.pixelSize: Typography.label
                        font.weight: Font.Bold
                    }
                    Item { Layout.fillWidth: true }
                    Text {
                        text: "arraste para reordenar · deslize para remover"
                        color: Theme.textMuted
                        font.family: Typography.text
                        font.pixelSize: Typography.label
                    }
                }

                // lista: posicao absoluta por indice, para o arrasto ser simples
                Item {
                    id: list
                    Layout.fillWidth: true
                    Layout.fillHeight: true
                    clip: true

                    Repeater {
                        model: root.rest
                        delegate: Rectangle {
                            id: row
                            required property var modelData
                            required property int index
                            property real dx: 0
                            property real dy: 0
                            property bool dragging: false
                            width: list.width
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
                                Text { text: row.modelData.singer + (row.modelData.partner ? " & " + row.modelData.partner : ""); color: Theme.textPrimary; font.family: Typography.text; font.pixelSize: Typography.label; font.weight: Font.Bold; Layout.preferredWidth: 220; elide: Text.ElideRight }
                                Text { text: row.modelData.title; color: Theme.textSecondary; font.family: Typography.text; font.pixelSize: Typography.label; Layout.fillWidth: true; elide: Text.ElideRight }
                                Text {
                                    text: row.modelData.playable ? (row.modelData.hasLyrics ? "pronta" : "sem letra") : "processando"
                                    color: row.modelData.playable ? Theme.neonCyan : Theme.neonAmber
                                    font.family: Typography.text
                                    font.pixelSize: Typography.label
                                }
                            }

                            MouseArea {
                                anchors.fill: parent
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
            }

            // ================= QR
            Rectangle {
                Layout.preferredWidth: 460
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
                    NeonButton {
                        Layout.alignment: Qt.AlignHCenter
                        accent: Theme.textMuted
                        text: "Começar festa nova"
                        onClicked: app.newSession()
                    }
                }
            }
        }
    }
}
