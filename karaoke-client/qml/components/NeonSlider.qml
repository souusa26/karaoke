import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Effects
import "../theme"

Slider {
    id: root
    property color accent: Theme.neonMagenta
    implicitHeight: 32

    background: Rectangle {
        x: root.leftPadding
        y: root.topPadding + root.availableHeight / 2 - height / 2
        width: root.availableWidth; height: 6
        radius: 3
        color: Theme.bgDeep
        Rectangle {
            width: root.visualPosition * parent.width
            height: parent.height
            radius: 3
            color: root.accent
        }
    }
    handle: Item {
        x: root.leftPadding + root.visualPosition * (root.availableWidth - width)
        y: root.topPadding + root.availableHeight / 2 - height / 2
        width: 20; height: 20
        RectangularShadow {
            anchors.fill: knob; radius: knob.radius
            blur: Theme.glowSm.blur
            color: Theme.withAlpha(root.accent, Theme.glowSm.alpha)
            visible: root.pressed || root.hovered
        }
        Rectangle { id: knob; anchors.fill: parent; radius: 10; color: Theme.textPrimary; border.color: root.accent; border.width: 3 }
    }
}
