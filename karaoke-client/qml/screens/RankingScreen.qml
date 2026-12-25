import QtQuick
import QtQuick.Layouts
import QtQuick.Effects
import QtQuick.Controls.Basic
import "../theme"
import "../components"

// Ranking (FRONTEND.md 7.7). Abas geral e por musica, recorte festa/sempre.
// Podio para os tres primeiros, lista para o resto. Melhor nota, nao media.
// Cantada com o microfone ouvindo a caixa de som: vale, com um sinal ao lado
// da nota e a legenda no rodape.
// Tamanhos de TV, porque esta tela tambem vai para a TV.
Item {
    id: root
    objectName: "rankingScreen"
    property int tab: 0                 // 0 geral, 1 por musica
    property bool sessionOnly: true
    property int songId: -1
    property var rows: []
    // Notas de niveis diferentes nao se comparam (90 no muito facil x 58 no muito
    // dificil). Com mais de um nivel, abre no que esta em uso; "" = todos juntos
    property var levels: []
    property string level: perform.difficultyLevel
    // tela baixa (notebook de 1366x768, ou 1920x1080 com escala de 150%, que vira
    // 1280x720): o podio encolhe para continuar inteiro
    readonly property real fit: Math.max(0.5, Math.min(1, (height - 380) / 620))
    readonly property bool anySpeaker: rows.some(r => r.speaker)
    readonly property string levelShown: levels.length > 1 && levels.some(l => l.key === level) ? level : ""

    function reload() {
        if (tab === 1 && songId < 0 && app.rankedSongs.length > 0) songId = app.rankedSongs[0].id
        levels = app.rankingLevels(sessionOnly)
        rows = app.ranking(tab === 0 ? -1 : songId, sessionOnly, levelShown)
    }
    onTabChanged: reload()
    onSessionOnlyChanged: reload()
    onSongIdChanged: reload()
    onLevelChanged: reload()
    onVisibleChanged: if (visible) reload()
    Connections { target: app; function onRankingChanged() { if (root.visible) root.reload() } }

    component Chip: Rectangle {
        id: chip
        property string text
        property bool on: false
        signal clicked()
        implicitWidth: ct.implicitWidth + Theme.s6
        implicitHeight: 48
        radius: Theme.radiusPill
        color: on ? Theme.neonMagenta : (cm.containsMouse ? Theme.bgElevated : "transparent")
        border.color: on ? Theme.neonMagenta : Theme.withAlpha(Theme.textMuted, 0.6)
        border.width: 2
        Text {
            id: ct
            anchors.centerIn: parent
            text: chip.text
            color: chip.on ? Theme.textOnNeon : Theme.textPrimary
            font.family: Typography.text
            font.pixelSize: Typography.label
            font.weight: Font.DemiBold
        }
        MouseArea { id: cm; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: chip.clicked() }
    }

    ColumnLayout {
        anchors { fill: parent; margins: Theme.s6 }
        spacing: Theme.s5

        // ---- cabecalho e filtros
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.s3
            Text {
                text: "Ranking"
                color: Theme.textPrimary
                font.family: Typography.display
                font.pixelSize: Typography.title
                font.weight: Font.Black
                Layout.rightMargin: Theme.s5
            }
            Chip { text: "Geral"; on: root.tab === 0; onClicked: root.tab = 0 }
            Chip { text: "Por música"; on: root.tab === 1; onClicked: root.tab = 1 }
            Item { Layout.fillWidth: true }
            Chip { text: "Esta festa"; on: root.sessionOnly; onClicked: root.sessionOnly = true }
            Chip { text: "Sempre"; on: !root.sessionOnly; onClicked: root.sessionOnly = false }
            NeonButton {
                objectName: "resetRankingButton"
                Layout.leftMargin: Theme.s3
                accent: Theme.neonRed
                text: "Zerar ranking (PIN)"
                onClicked: resetDialog.ask()
            }
        }

        // niveis, so quando ha notas em mais de um
        RowLayout {
            objectName: "levelChips"
            Layout.fillWidth: true
            visible: root.levels.length > 1
            spacing: Theme.s2
            Text {
                text: "Nível"
                color: Theme.textSecondary
                font.family: Typography.text
                font.pixelSize: Typography.label
                Layout.rightMargin: Theme.s2
            }
            Repeater {
                model: root.levels
                delegate: Chip {
                    required property var modelData
                    text: modelData.label
                    on: root.levelShown === modelData.key
                    onClicked: root.level = modelData.key
                }
            }
            Chip { text: "Todos juntos"; on: root.levelShown === ""; onClicked: root.level = "" }
            Item { Layout.fillWidth: true }
        }

        // musicas, na aba por musica. Altura limitada: com 45 musicas os botoes
        // tomavam a tela inteira e escondiam o podio (22/12/2026)
        Flickable {
            id: songPick
            objectName: "songPick"
            Layout.fillWidth: true
            Layout.preferredHeight: Math.min(songFlow.implicitHeight, Math.max(104, root.height * 0.2))
            visible: root.tab === 1
            clip: true
            contentHeight: songFlow.implicitHeight
            boundsBehavior: Flickable.StopAtBounds
            ScrollBar.vertical: NeonScrollBar { area: songPick }
            Flow {
                id: songFlow
                width: songPick.width - Theme.s4
                spacing: Theme.s2
                Repeater {
                    model: app.rankedSongs
                    delegate: Chip {
                        required property var modelData
                        text: modelData.title
                        on: root.songId === modelData.id
                        onClicked: root.songId = modelData.id
                    }
                }
            }
        }

        // ---- vazio
        Item {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.rows.length === 0
            Text {
                anchors.centerIn: parent
                horizontalAlignment: Text.AlignHCenter
                text: root.sessionOnly ? "Ninguém pontuou nesta festa ainda" : "Ninguém pontuou ainda"
                color: Theme.textSecondary
                font.family: Typography.text
                font.pixelSize: Typography.label
            }
        }

        // ---- podio: 2o, 1o, 3o
        RowLayout {
            objectName: "podium"
            Layout.alignment: Qt.AlignHCenter
            visible: root.rows.length > 0
            spacing: Theme.s5
            Repeater {
                model: [1, 0, 2]
                delegate: ColumnLayout {
                    id: pod
                    required property int modelData
                    readonly property var row: root.rows[modelData]
                    readonly property color tone: [Theme.neonAmber, Theme.neonCyan, Theme.neonMagenta][modelData]
                    visible: row !== undefined
                    spacing: Theme.s2
                    Layout.alignment: Qt.AlignBottom
                    Layout.fillWidth: false          // com uma pessoa so, o degrau ia de ponta a ponta da tela
                    Layout.preferredWidth: 300

                    Avatar {
                        Layout.alignment: Qt.AlignHCenter
                        width: (pod.modelData === 0 ? 150 : 116) * root.fit
                        name: pod.row ? pod.row.name : ""
                        photo: pod.row ? pod.row.photo : ""
                        tint: pod.row ? pod.row.color : Theme.neonMagenta
                        ring: pod.tone
                        ringWidth: 4
                    }
                    Text {
                        Layout.alignment: Qt.AlignHCenter
                        Layout.maximumWidth: 300
                        elide: Text.ElideRight
                        textFormat: Text.PlainText
                        text: pod.row ? pod.row.name : ""
                        color: Theme.textPrimary
                        font.family: Typography.text
                        font.pixelSize: Typography.label
                        font.weight: Font.Bold
                    }
                    Text {
                        Layout.alignment: Qt.AlignHCenter
                        text: pod.row ? Math.round(pod.row.best) : ""
                        color: pod.tone
                        font.family: Typography.display
                        font.pixelSize: pod.modelData === 0 ? Typography.hero : Typography.title
                        font.weight: Font.Black
                        font.features: Typography.tabular
                        // pendurado ao lado: a nota continua no centro do degrau
                        Icon {
                            anchors { left: parent.right; leftMargin: Theme.s3; verticalCenter: parent.verticalCenter }
                            visible: pod.row !== undefined && pod.row.speaker
                            name: "speaker"; color: Theme.neonAmber; size: 28
                        }
                    }
                    // degrau do podio, com o numero (nao so cor)
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: [150, 110, 80][pod.modelData] * root.fit
                        radius: Theme.radiusMd
                        color: Theme.withAlpha(pod.tone, 0.18)
                        border.color: pod.tone
                        Text {
                            anchors.centerIn: parent
                            text: (pod.modelData + 1) + "º"
                            color: pod.tone
                            font.family: Typography.display
                            font.pixelSize: Typography.title
                            font.weight: Font.Black
                        }
                    }
                    Text {
                        Layout.alignment: Qt.AlignHCenter
                        Layout.maximumWidth: 300
                        elide: Text.ElideRight
                        visible: root.tab === 0 && pod.row !== undefined
                        textFormat: Text.PlainText
                        text: pod.row ? pod.row.song + (pod.row.level ? "  ·  " + pod.row.level : "") : ""
                        color: Theme.textMuted
                        font.family: Typography.text
                        font.pixelSize: Typography.label
                    }
                }
            }
        }

        // ---- do 4o em diante
        ListView {
            id: others
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: root.rows.length > 3
            ScrollBar.vertical: NeonScrollBar { area: others }
            clip: true
            spacing: Theme.s2
            model: root.rows.slice(3)
            delegate: Rectangle {
                id: li
                required property var modelData
                required property int index
                width: ListView.view.width
                height: 64
                radius: Theme.radiusMd
                color: Theme.bgSurface
                RowLayout {
                    anchors { fill: parent; leftMargin: Theme.s5; rightMargin: Theme.s5 }
                    spacing: Theme.s5
                    Text { text: (li.index + 4) + "º"; color: Theme.textMuted; font.family: Typography.mono; font.pixelSize: Typography.label; Layout.preferredWidth: 70 }
                    Avatar { width: 48; ringWidth: 2; name: li.modelData.name; photo: li.modelData.photo; tint: li.modelData.color }
                    Text { objectName: "rankName"; textFormat: Text.PlainText; text: li.modelData.name; color: Theme.textPrimary; font.family: Typography.text; font.pixelSize: Typography.label; font.weight: Font.DemiBold; Layout.fillWidth: true; elide: Text.ElideRight }
                    Text { textFormat: Text.PlainText; visible: root.tab === 0; text: li.modelData.song; color: Theme.textMuted; font.family: Typography.text; font.pixelSize: Typography.label; Layout.preferredWidth: 340; elide: Text.ElideRight }
                    Text { text: li.modelData.level || ""; color: Theme.textMuted; font.family: Typography.text; font.pixelSize: Typography.label; Layout.preferredWidth: 130; elide: Text.ElideRight }
                    Text { text: li.modelData.runs + (li.modelData.runs === 1 ? " vez" : " vezes"); color: Theme.textMuted; font.family: Typography.text; font.pixelSize: Typography.label; Layout.preferredWidth: 120 }
                    Item { Layout.preferredWidth: 26; Layout.preferredHeight: 26; Icon { visible: li.modelData.speaker; name: "speaker"; color: Theme.neonAmber; size: 26 } }
                    Text { text: Math.round(li.modelData.best); color: Theme.textPrimary; font.family: Typography.display; font.pixelSize: Typography.label; font.weight: Font.Black; font.features: Typography.tabular; Layout.preferredWidth: 60; horizontalAlignment: Text.AlignRight }
                }
            }
        }

        // ---- legenda do sinal, so quando ha alguem com ele
        RowLayout {
            objectName: "speakerLegend"
            Layout.alignment: Qt.AlignHCenter
            visible: root.anySpeaker
            spacing: Theme.s3
            Icon { name: "speaker"; color: Theme.neonAmber; size: 24 }
            Text {
                text: "cantada com o microfone ouvindo a caixa de som"
                color: Theme.textSecondary
                font.family: Typography.text
                font.pixelSize: Typography.label
            }
        }
    }

    // ================= zerar ranking (PIN, o mesmo de remover musica)
    Popup {
        id: resetDialog
        property string error: ""
        function ask() { error = ""; resetPin.text = ""; open(); resetPin.forceActiveFocus() }
        function confirm() {
            var msg = app.resetRanking(resetPin.text)
            if (msg === "") close()
            else { error = msg; resetPin.text = ""; resetPin.forceActiveFocus() }
        }
        anchors.centerIn: parent
        width: 560
        modal: true
        focus: true
        padding: Theme.s6
        background: Rectangle { radius: Theme.radiusLg; color: Theme.bgSurface; border.color: Theme.neonRed; border.width: 1 }
        Overlay.modal: Rectangle { color: Theme.withAlpha(Theme.bgDeep, 0.75) }
        contentItem: ColumnLayout {
            spacing: Theme.s4
            Text {
                Layout.fillWidth: true
                text: "Zerar o ranking?"
                color: Theme.textPrimary
                font.family: Typography.text
                font.pixelSize: 22
                font.weight: Font.Bold
            }
            Text {
                Layout.fillWidth: true
                wrapMode: Text.WordWrap
                text: "Todas as notas saem do ranking (Esta festa e Sempre) e do \"seu melhor\" de cada música. Nada é apagado: elas ficam guardadas no histórico com a data em que o ranking foi zerado."
                color: Theme.textSecondary
                font.family: Typography.text
                font.pixelSize: Typography.body
            }
            TextField {
                id: resetPin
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
                onAccepted: resetDialog.confirm()
                background: Rectangle {
                    radius: Theme.radiusMd
                    color: Theme.bgElevated
                    border.width: resetPin.activeFocus ? 2 : 1
                    border.color: resetPin.activeFocus ? Theme.neonRed : Theme.withAlpha(Theme.textMuted, 0.6)
                }
            }
            Text {
                Layout.fillWidth: true
                visible: resetDialog.error !== ""
                textFormat: Text.PlainText
                text: resetDialog.error
                color: Theme.neonRed
                font.family: Typography.text
                font.pixelSize: Typography.body
            }
            RowLayout {
                Layout.alignment: Qt.AlignRight
                spacing: Theme.s3
                NeonButton { text: "Cancelar"; accent: Theme.textMuted; onClicked: resetDialog.close() }
                NeonButton { text: "Zerar ranking"; accent: Theme.neonRed; enabled: resetPin.text.length >= 4; onClicked: resetDialog.confirm() }
            }
        }
    }
}
