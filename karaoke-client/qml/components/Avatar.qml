import QtQuick
import QtQuick.Effects
import "../theme"

// Foto redonda da pessoa (tirada na pagina dos convidados) ou, sem foto,
// a inicial do nome sobre a cor dela.
Rectangle {
    id: av
    property string name: ""
    property string photo: ""
    property color tint: Theme.neonMagenta
    property color ring: tint
    property int ringWidth: 3
    width: 64; height: width
    radius: width / 2
    color: Theme.withAlpha(tint, 0.22)
    border.color: ring
    border.width: ringWidth

    Text {
        anchors.centerIn: parent
        visible: pic.status !== Image.Ready
        textFormat: Text.PlainText
        text: av.name.charAt(0).toUpperCase()
        color: Theme.textPrimary
        font.family: Typography.display
        font.pixelSize: av.width * 0.45
        font.weight: Font.Black
    }
    Image {
        id: pic
        anchors.fill: parent
        anchors.margins: av.ringWidth
        source: av.photo
        visible: false
        fillMode: Image.PreserveAspectCrop
        sourceSize: Qt.size(256, 256)
        asynchronous: true
        cache: false
    }
    Rectangle {
        id: mask
        anchors.fill: pic
        radius: width / 2
        visible: false
        layer.enabled: true
    }
    MultiEffect {
        anchors.fill: pic
        visible: pic.status === Image.Ready
        source: pic
        maskEnabled: true
        maskSource: mask
        maskThresholdMin: 0.5
        maskSpreadAtMin: 1.0
    }
}
