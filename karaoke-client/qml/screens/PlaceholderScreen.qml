import QtQuick
import QtQuick.Layouts
import "../theme"

// Tela vazia da Fase 1: marca o destino, o contexto de leitura e a fase em
// que ela sera construida.
Item {
    id: root
    property string title: ""
    property bool tv: false
    property string phase: ""
    property string description: ""

    ColumnLayout {
        anchors.centerIn: parent
        width: Math.min(parent.width - Theme.s8, 720)
        spacing: Theme.s4

        Text {
            text: root.tv ? "TELA DE TV · 2 a 4 metros" : "TELA DE PERTO · 50 cm"
            color: root.tv ? Theme.neonViolet : Theme.textMuted
            font.family: Typography.text
            font.pixelSize: root.tv ? Typography.label : Typography.caption
            font.weight: Font.Bold
            font.letterSpacing: 2
            Layout.alignment: Qt.AlignHCenter
        }
        Text {
            text: root.title
            color: Theme.textPrimary
            font.family: Typography.display
            font.pixelSize: root.tv ? Typography.title : Typography.h1
            font.weight: Font.Black
            Layout.alignment: Qt.AlignHCenter
        }
        Text {
            text: root.description
            color: Theme.textSecondary
            font.family: Typography.text
            font.pixelSize: root.tv ? Typography.label : Typography.body
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }
        Text {
            text: root.phase
            color: Theme.textMuted
            font.family: Typography.mono
            font.pixelSize: root.tv ? Typography.label : Typography.monoSize
            Layout.alignment: Qt.AlignHCenter
        }
    }
}
