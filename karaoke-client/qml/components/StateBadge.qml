import QtQuick
import "../theme"

// Selo de estado (secao 7.4). state: ready | working | error | idle
Rectangle {
    id: root
    property string state: "idle"
    property string text: ({ ready: "pronta", working: "processando", error: "falhou", idle: "na fila" })[state] || state
    readonly property color tone: ({ ready: Theme.stateReady, working: Theme.stateWorking,
                                     error: Theme.stateError, idle: Theme.stateIdle })[state] || Theme.stateIdle

    implicitWidth: label.implicitWidth + Theme.s5
    implicitHeight: 26
    radius: Theme.radiusPill
    // fundo escuro por baixo do tom: le sobre capa clara tambem
    color: Qt.tint(Theme.withAlpha(Theme.bgDeep, 0.85), Theme.withAlpha(tone, 0.18))
    border.color: tone
    border.width: 1

    Text {
        id: label
        anchors.centerIn: parent
        textFormat: Text.PlainText
        text: root.text
        color: root.tone
        font.family: Typography.text
        font.pixelSize: Typography.caption
        font.weight: Font.DemiBold
    }
}
