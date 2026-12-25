import QtQuick
import QtQuick.Effects
import "../theme"

// Botao base. "primary" preenche com neon; o resto e contorno.
// O brilho aparece so quando o botao esta ativo (hover, foco, pressionado ou
// "active"), seguindo a regra de que brilho marca o que acontece agora.
Item {
    id: root
    property string text: ""
    property color accent: Theme.neonMagenta
    property bool primary: false
    property bool active: false
    property bool tv: false
    signal clicked()

    implicitWidth: Math.max(label.implicitWidth + (tv ? Theme.s7 : Theme.s6), tv ? 160 : 96)
    implicitHeight: tv ? 64 : 40
    opacity: enabled ? 1 : 0.4
    activeFocusOnTab: true

    readonly property bool lit: enabled && (mouse.containsMouse || activeFocus || mouse.pressed || active)

    RectangularShadow {
        anchors.fill: face
        radius: face.radius
        blur: Theme.glowSm.blur
        color: Theme.withAlpha(root.accent, Theme.glowSm.alpha)
        opacity: root.lit ? 1 : 0
        Behavior on opacity { NumberAnimation { duration: Theme.quick; easing.type: Theme.easing } }
    }

    Rectangle {
        id: face
        anchors.fill: parent
        radius: Theme.radiusPill
        color: root.primary ? root.accent : (root.lit ? Theme.bgElevated : "transparent")
        border.width: root.primary ? 0 : 2
        border.color: root.lit ? root.accent : Theme.withAlpha(root.accent, 0.55)
        scale: mouse.pressed ? 0.96 : 1
        Behavior on scale { NumberAnimation { duration: Theme.instant; easing.type: Theme.easing } }
        Behavior on color { ColorAnimation { duration: Theme.quick } }
    }

    // Anel de selecao: aparece quando o botao recebe o foco pelo teclado ou
    // pelas setas do controle remoto no celular
    Rectangle {
        anchors.fill: face
        anchors.margins: -6
        radius: face.radius
        color: "transparent"
        border.color: Theme.textPrimary
        border.width: 3
        visible: root.activeFocus
    }

    Text {
        id: label
        anchors.centerIn: parent
        textFormat: Text.PlainText
        text: root.text
        color: root.primary ? Theme.textOnNeon : Theme.textPrimary
        font.family: Typography.text
        font.pixelSize: root.tv ? Typography.label : Typography.body
        font.weight: Font.DemiBold
    }

    MouseArea {
        id: mouse
        anchors.fill: parent
        hoverEnabled: true
        cursorShape: Qt.PointingHandCursor
        onClicked: root.clicked()
    }
    Keys.onReturnPressed: root.clicked()
    Keys.onSpacePressed: root.clicked()
}
