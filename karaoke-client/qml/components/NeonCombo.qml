import QtQuick
import QtQuick.Controls.Basic
import "../theme"

// ComboBox no tema. model: lista de strings ou de objetos com textRole.
ComboBox {
    id: root
    implicitHeight: 40
    font.family: Typography.text
    font.pixelSize: Typography.body

    background: Rectangle {
        radius: Theme.radiusMd
        color: Theme.bgElevated
        border.width: root.activeFocus || root.hovered ? 2 : 1
        border.color: root.activeFocus || root.hovered ? Theme.neonMagenta : Theme.withAlpha(Theme.textMuted, 0.6)
    }
    contentItem: Text {
        leftPadding: Theme.s3
        rightPadding: root.indicator.width + Theme.s2
        text: root.displayText
        color: Theme.textPrimary
        font: root.font
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }
    indicator: Icon {
        x: root.width - width - Theme.s3
        anchors.verticalCenter: parent.verticalCenter
        name: "chevron-down"
        color: Theme.textSecondary
        size: 16
    }
    delegate: ItemDelegate {
        id: d
        required property int index
        required property var modelData
        width: root.width
        highlighted: root.highlightedIndex === index
        contentItem: Text {
            textFormat: Text.PlainText
            text: root.textRole ? d.modelData[root.textRole] : d.modelData
            color: d.highlighted ? Theme.textOnNeon : Theme.textPrimary
            font: root.font
            elide: Text.ElideRight
            verticalAlignment: Text.AlignVCenter
        }
        background: Rectangle { color: d.highlighted ? Theme.neonCyan : "transparent"; radius: Theme.radiusSm }
    }
    popup: Popup {
        y: root.height + 4
        width: root.width
        implicitHeight: Math.min(contentItem.implicitHeight + 8, 320)
        padding: 4
        contentItem: ListView {
            clip: true
            implicitHeight: contentHeight
            model: root.popup.visible ? root.delegateModel : null
            currentIndex: root.highlightedIndex
        }
        background: Rectangle { color: Theme.bgElevated; radius: Theme.radiusMd; border.color: Theme.neonViolet }
    }
}
