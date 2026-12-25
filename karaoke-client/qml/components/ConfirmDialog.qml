import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import "../theme"

// Pergunta com duas saidas, para acao que atinge a festa inteira. O botao de
// confirmar diz o que faz ("Começar festa nova"), nunca so "OK". Esc e clique
// fora = nao fazer. Funciona com o mouse, o teclado e as setas do celular.
Popup {
    id: root
    property string title: ""
    property string text: ""
    property string confirmText: ""
    property string cancelText: "Cancelar"
    property color accent: Theme.neonMagenta
    signal accepted()

    anchors.centerIn: Overlay.overlay
    width: Math.min(620, parent ? parent.width - Theme.s7 : 620)
    modal: true
    focus: true
    padding: Theme.s6
    onOpened: no.forceActiveFocus()
    background: Rectangle { radius: Theme.radiusLg; color: Theme.bgSurface; border.color: root.accent; border.width: 1 }
    Overlay.modal: Rectangle { color: Theme.withAlpha(Theme.bgDeep, 0.75) }
    contentItem: ColumnLayout {
        spacing: Theme.s4
        Text {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
            text: root.title
            color: Theme.textPrimary
            font.family: Typography.text
            font.pixelSize: 24
            font.weight: Font.Bold
        }
        Text {
            Layout.fillWidth: true
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
            text: root.text
            color: Theme.textSecondary
            font.family: Typography.text
            font.pixelSize: 18
        }
        RowLayout {
            Layout.fillWidth: true
            Layout.topMargin: Theme.s3
            spacing: Theme.s4
            Item { Layout.fillWidth: true }
            NeonButton { id: no; accent: Theme.textMuted; text: root.cancelText; onClicked: root.close() }
            NeonButton { primary: true; accent: root.accent; text: root.confirmText; onClicked: { root.close(); root.accepted() } }
        }
    }
}
