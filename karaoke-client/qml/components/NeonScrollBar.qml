import QtQuick
import QtQuick.Controls.Basic
import "../theme"

// Barra de rolagem visivel no fundo escuro. A padrao do Qt quase some nele, e
// sem ela ninguem descobre que ha mais coisa embaixo. Aparece so quando sobra
// conteudo; area e a lista, grade ou aba que ela rola.
ScrollBar {
    id: bar
    property Item area: parent
    policy: area && area.contentHeight > area.height + 1 ? ScrollBar.AlwaysOn : ScrollBar.AlwaysOff
    implicitWidth: 10
    contentItem: Rectangle {
        radius: width / 2
        color: bar.pressed ? Theme.neonMagenta : bar.hovered ? Theme.textSecondary : Theme.textMuted
    }
    background: Rectangle { radius: width / 2; color: Theme.withAlpha(Theme.bgElevated, 0.6) }
}
