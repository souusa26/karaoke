pragma Singleton
import QtQuick

// Tipografia da secao 4.4. As familias sao decididas em main.py: Inter e
// Archivo Black se estiverem instaladas ou em qml/fonts, Segoe UI senao.
QtObject {
    readonly property string display: typeFamilies.display
    readonly property string text:    typeFamilies.text
    readonly property string mono:    typeFamilies.mono

    // tabular-nums: numero que atualiza em tempo real nao pode "pular"
    readonly property var tabular: ({ "tnum": 1 })

    // ---- TV (nada abaixo de 24px)
    readonly property int hero: 72
    readonly property int title: 48
    readonly property int lyricActive: 56
    readonly property int lyricNext: 40
    readonly property int label: 24

    // ---- perto
    readonly property int h1: 32
    readonly property int h2: 24
    readonly property int body: 16
    readonly property int caption: 13
    readonly property int monoSize: 14
}
