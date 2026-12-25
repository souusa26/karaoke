import QtQuick
import QtQuick.Layouts
import "../theme"

// Cartao com titulo. Conteudo vai em "data" (filhos diretos).
Rectangle {
    id: root
    property string title: ""
    property string subtitle: ""
    default property alias content: body.data

    color: Theme.bgSurface
    radius: Theme.radiusLg
    border.color: Theme.bgElevated
    border.width: 1
    implicitHeight: col.implicitHeight + Theme.s5 * 2

    ColumnLayout {
        id: col
        anchors { fill: parent; margins: Theme.s5 }
        spacing: Theme.s3
        Text {
            visible: root.title !== ""
            textFormat: Text.PlainText
            text: root.title
            color: Theme.textPrimary
            font.family: Typography.text
            font.pixelSize: 18
            font.weight: Font.Bold
        }
        Text {
            visible: root.subtitle !== ""
            textFormat: Text.PlainText
            text: root.subtitle
            color: Theme.textSecondary
            font.family: Typography.text
            font.pixelSize: Typography.caption
            wrapMode: Text.WordWrap
            Layout.fillWidth: true
        }
        ColumnLayout {
            id: body
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: Theme.s3
        }
    }
}
