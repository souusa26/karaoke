import QtQuick
import QtQuick.Effects
import "../theme"

// Medidor de nivel vertical, escala de -60 a 0 dB.
// level e gateLevel vem em 0..1. Vira neon-red ao clipar e mantem o aviso
// por um instante (o hold e feito na ponte, nao aqui).
Item {
    id: root
    property real level: 0
    property real gateLevel: 0
    property bool clipping: false
    readonly property color fillColor: clipping ? Theme.neonRed
                                     : level > 0.8 ? Theme.neonAmber   // acima de -12 dB
                                     : Theme.neonCyan

    implicitWidth: 72
    implicitHeight: 280

    Rectangle {
        id: track
        anchors { top: clipBox.bottom; topMargin: Theme.s2; bottom: parent.bottom; horizontalCenter: parent.horizontalCenter }
        width: 28
        radius: Theme.radiusSm
        color: Theme.bgDeep
        border.color: Theme.bgElevated
        border.width: 1
        clip: true

        RectangularShadow {
            anchors.fill: fill
            blur: Theme.glowSm.blur
            color: Theme.withAlpha(root.fillColor, Theme.glowSm.alpha)
            visible: root.level > 0.05
        }
        Rectangle {
            id: fill
            anchors { left: parent.left; right: parent.right; bottom: parent.bottom; margins: 3 }
            height: Math.max(0, (parent.height - 6) * root.level)
            radius: Theme.radiusSm - 3
            color: root.fillColor
        }

        // Marcas a cada 12 dB
        Repeater {
            model: [0, -12, -24, -36, -48]
            Rectangle {
                required property var modelData
                width: track.width; height: 1
                y: track.height * (-modelData / 60)
                color: Theme.withAlpha(Theme.textMuted, 0.5)
            }
        }

        // Gate: abaixo dele o detector considera silencio
        Rectangle {
            width: track.width; height: 2
            y: track.height * (1 - root.gateLevel) - 1
            color: Theme.neonViolet
        }
    }

    Column {
        anchors { left: track.right; leftMargin: 6; top: track.top }
        Repeater {
            model: [0, -12, -24, -36, -48]
            Text {
                required property var modelData
                required property int index
                height: track.height / 5
                text: modelData
                color: Theme.textMuted
                font.family: Typography.mono
                font.pixelSize: 11
                font.features: Typography.tabular
            }
        }
    }

    Rectangle {
        id: clipBox
        anchors { top: parent.top; horizontalCenter: track.horizontalCenter }
        width: 44; height: 20
        radius: Theme.radiusSm
        color: root.clipping ? Theme.neonRed : "transparent"
        border.color: root.clipping ? Theme.neonRed : Theme.textMuted
        Text {
            anchors.centerIn: parent
            text: "CLIP"
            color: root.clipping ? Theme.textOnNeon : Theme.textMuted
            font.family: Typography.text
            font.pixelSize: 11
            font.weight: Font.Bold
        }
    }
}
