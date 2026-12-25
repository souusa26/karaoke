pragma Singleton
import QtQuick

// Todos os tokens da secao 4 do FRONTEND.md. Nenhuma tela usa cor, tamanho
// ou duracao literal: tudo vem daqui.
QtObject {
    // ---- fundo
    readonly property color bgDeep:     "#0A0612"
    readonly property color bgSurface:  "#140C24"
    readonly property color bgElevated: "#1E1335"
    readonly property color bgOverlay:  "#CC0A0612"   // #0A0612CC em ARGB do Qt

    // ---- neon
    readonly property color neonMagenta: "#FF2D95"
    readonly property color neonCyan:    "#00E5FF"
    readonly property color neonViolet:  "#7B2FFF"
    readonly property color neonAmber:   "#FFB800"
    readonly property color neonRed:     "#FF3B30"

    // ---- texto
    readonly property color textPrimary:   "#FFFFFF"
    readonly property color textSecondary: "#B9A8D0"
    // o apagado tambem e lido de longe (proxima linha da letra): 6,6:1 no fundo e
    // 4,7:1 sobre a capa. Era #6B5B86, com 3,3 e 2,4 (22/12/2026)
    readonly property color textMuted:     "#9C8CBA"
    readonly property color textOnNeon:    "#0A0612"

    // ---- estado
    readonly property color stateReady:   "#00E5FF"
    readonly property color stateWorking: "#FFB800"
    readonly property color stateError:   "#FF3B30"
    readonly property color stateIdle:    "#9C8CBA"

    // ---- afinacao (4.3). Limiares ligados a ScoringConfig.pitch_sigma_cents
    readonly property real centsInTune: 25
    readonly property real centsClose:  60
    function pitchColor(cents) {
        var a = Math.abs(cents)
        if (a <= centsInTune) return neonCyan
        if (a <= centsClose)  return neonAmber
        return neonRed
    }
    function pitchLabel(cents) {
        var a = Math.abs(cents)
        if (a <= centsInTune) return "afinado"
        if (a <= centsClose)  return "quase"
        return "desafinado"
    }

    // ---- espacamento (4.5)
    readonly property int s1: 4
    readonly property int s2: 8
    readonly property int s3: 12
    readonly property int s4: 16
    readonly property int s5: 24
    readonly property int s6: 32
    readonly property int s7: 48
    readonly property int s8: 64
    readonly property int s9: 96

    // ---- raio
    readonly property int radiusSm: 8
    readonly property int radiusMd: 14
    readonly property int radiusLg: 22
    readonly property int radiusPill: 999

    // ---- brilho: raio de desfoque e opacidade (0 0 Npx <cor>AA)
    readonly property var glowSm: ({ blur: 12, alpha: 0x66 / 255 })
    readonly property var glowMd: ({ blur: 24, alpha: 0x88 / 255 })
    readonly property var glowLg: ({ blur: 48, alpha: 0xAA / 255 })
    function withAlpha(c, a) { return Qt.rgba(c.r, c.g, c.b, a) }

    // ---- movimento (4.6)
    readonly property int instant:  90
    readonly property int quick:    160
    readonly property int smooth:   280
    readonly property int dramatic: 600
    readonly property int easing:   Easing.OutCubic
    readonly property int easingReveal: Easing.OutBack
}
