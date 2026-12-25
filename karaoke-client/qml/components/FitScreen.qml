import QtQuick

// Encolhe a tela inteira quando a janela e menor que o tamanho para o qual ela
// foi desenhada (a area util de 1440x900). So para as telas de TV: a letra
// delas tem 24 px ou mais e continua legivel menor.
// Um notebook Full HD com escala de 150% tem 1280x720 uteis, e uma TV 4K com
// 300% tambem. Medido em 22/12/2026 nesse tamanho: o fim de musica perdia o
// nome de quem cantou e os botoes, o QR da fila passava da borda e os nomes do
// ranking viravam "E...". Do tamanho padrao para cima nada muda (fit = 1).
Item {
    id: root
    property real baseWidth: 1220
    property real baseHeight: 900
    readonly property real fit: width > 0 && height > 0 ? Math.min(1, width / baseWidth, height / baseHeight) : 1
    default property alias content: holder.data

    Item {
        id: holder
        width: root.width / root.fit
        height: root.height / root.fit
        scale: root.fit
        transformOrigin: Item.TopLeft
    }
}
