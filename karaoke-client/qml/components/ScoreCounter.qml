import QtQuick
import "../theme"

// Numero de pontuacao que sobe com interpolacao, nunca salta.
// tabular-nums para a largura nao tremer enquanto conta.
Text {
    id: root
    property real value: 0
    property int duration: 400
    property int easingType: Theme.easing
    property real shown: 0
    property int size: Typography.hero
    Behavior on shown { NumberAnimation { duration: root.duration; easing.type: root.easingType } }
    onValueChanged: shown = value
    Component.onCompleted: shown = value

    text: Math.round(shown)
    color: Theme.textPrimary
    font.family: Typography.display
    font.pixelSize: size
    font.weight: Font.Black
    font.letterSpacing: -0.02 * size   // via size, nao font.pixelSize: evita laco de binding
    font.features: Typography.tabular
}
