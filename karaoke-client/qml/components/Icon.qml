import QtQuick

// Icone vetorial (SVG desenhado aqui, grade 24x24, traco 2). O projeto nao usa
// emoji nem simbolo de fonte como icone: cada sistema desenha emoji de um jeito.
Item {
    id: root
    property string name: "music"
    property color color: "white"
    property real size: 20
    property real stroke: 2
    implicitWidth: size
    implicitHeight: size

    readonly property var paths: ({
        "mic": ["M12 2a3 3 0 0 0-3 3v7a3 3 0 0 0 6 0V5a3 3 0 0 0-3-3z M19 10v2a7 7 0 0 1-14 0v-2 M12 19v3 M8 22h8", false],
        "play": ["M7 4l13 8-13 8z", true],
        "star": ["M12 2.5l2.9 6.1 6.6.8-4.9 4.6 1.3 6.6L12 17.3l-5.9 3.3 1.3-6.6-4.9-4.6 6.6-.8z", true],
        "music": ["M9 18V5l12-2v13 M3 18a3 3 0 1 0 6 0a3 3 0 1 0 -6 0z M15 16a3 3 0 1 0 6 0a3 3 0 1 0 -6 0z", false],
        "list": ["M4 6h16 M4 12h16 M4 18h16", false],
        "settings": ["M9 12a3 3 0 1 0 6 0a3 3 0 1 0 -6 0z M5 12a7 7 0 1 0 14 0a7 7 0 1 0 -14 0z M19.00 12.00L21.50 12.00 M16.95 16.95L18.72 18.72 M12.00 19.00L12.00 21.50 M7.05 16.95L5.28 18.72 M5.00 12.00L2.50 12.00 M7.05 7.05L5.28 5.28 M12.00 5.00L12.00 2.50 M16.95 7.05L18.72 5.28", false],
        "trophy": ["M8 3h8v7a4 4 0 0 1-8 0z M8 5H4v1a4 4 0 0 0 4 4 M16 5h4v1a4 4 0 0 1-4 4 M12 14v4 M8 21h8 M9.5 18h5", false],
        "volume": ["M4 9h4l5-4v14l-5-4H4z M16.5 8.5a5 5 0 0 1 0 7 M19 6a8.5 8.5 0 0 1 0 12", false],
        "speaker": ["M7 2.5h10a2 2 0 0 1 2 2v15a2 2 0 0 1-2 2H7a2 2 0 0 1-2-2v-15a2 2 0 0 1 2-2z M8.5 14.5a3.5 3.5 0 1 0 7 0a3.5 3.5 0 1 0 -7 0z M12 6.8v.01", false],
        "volume-off": ["M4 9h4l5-4v14l-5-4H4z M17 9l5 6 M22 9l-5 6", false],
        "grid": ["M4 4h7v7H4z M13 4h7v7h-7z M4 13h7v7H4z M13 13h7v7h-7z", false],
        "chevron-down": ["M6 9l6 6 6-6", false],
        "headphones": ["M3 18v-6a9 9 0 0 1 18 0v6 M3 14h3v7H4a1 1 0 0 1-1-1z M21 14h-3v7h2a1 1 0 0 0 1-1z", false],
        "alert": ["M12 3L2 21h20z M12 10v5 M12 18v.01", false],
        "arrow-up": ["M12 5l7 10H5z", true],
        "arrow-down": ["M12 19L5 9h14z", true],
        "download": ["M12 3v12 M7 10l5 5 5-5 M4 21h16", false]
    })

    function svg() {
        var p = paths[name]
        if (!p) return ""
        var c = root.color
        var rgb = "rgb(" + Math.round(c.r * 255) + "," + Math.round(c.g * 255) + "," + Math.round(c.b * 255) + ")"
        var paint = p[1] ? 'fill="' + rgb + '" stroke="none"'
                         : 'fill="none" stroke="' + rgb + '" stroke-width="' + root.stroke
                           + '" stroke-linecap="round" stroke-linejoin="round"'
        return '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path ' + paint
               + ' opacity="' + c.a + '" d="' + p[0] + '"/></svg>'
    }

    Image {
        anchors.fill: parent
        source: root.name ? "data:image/svg+xml;base64," + Qt.btoa(root.svg()) : ""
        sourceSize.width: Math.ceil(root.width * 2)
        sourceSize.height: Math.ceil(root.height * 2)
        smooth: true
        fillMode: Image.PreserveAspectFit
    }
}
