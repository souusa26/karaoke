import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import QtQuick.Effects
import "../theme"
import "../components"

// Configuracoes (FRONTEND.md 7.6), tela de perto. Abas Microfone, Audio,
// Rede, Sobre. O que e de dispositivo (gate, latencia) fica salvo por
// microfone e por par microfone/fone, nunca global (5.5).
Item {
    id: root
    signal goToMicTest()
    property int tab: 0
    readonly property var tabs: ["Microfone", "Áudio", "Músicas", "Rede", "Sobre"]
    // capa usada na previa do papel de parede: a primeira que existir
    readonly property string sampleBanner: {
        var s = app.songs
        for (var i = 0; i < s.length; i++) if (s[i].banner) return s[i].banner
        return ""
    }

    function fmtDb(v) { return (20 * Math.log(Math.max(v, 1e-6)) / Math.LN10).toFixed(0) + " dB" }
    function signed(v, d) { return (v >= 0 ? "+" : "") + v.toFixed(d) }

    component Label: Text {
        color: Theme.textSecondary
        font.family: Typography.text
        font.pixelSize: Typography.caption
    }
    component Value: Text {
        color: Theme.textPrimary
        font.family: Typography.mono
        font.pixelSize: Typography.monoSize
        font.features: Typography.tabular
    }

    ColumnLayout {
        anchors { fill: parent; margins: Theme.s6 }
        spacing: Theme.s5

        RowLayout {
            spacing: Theme.s3
            Text {
                text: "Configurações"
                color: Theme.textPrimary
                font.family: Typography.display
                font.pixelSize: Typography.h1
                font.weight: Font.Black
                Layout.rightMargin: Theme.s5
            }
            Repeater {
                model: root.tabs
                delegate: Rectangle {
                    id: tb
                    required property string modelData
                    required property int index
                    readonly property bool on: root.tab === index
                    implicitWidth: tt.implicitWidth + Theme.s6
                    implicitHeight: 40
                    radius: Theme.radiusPill
                    color: on ? Theme.neonMagenta : (tm.containsMouse ? Theme.bgElevated : "transparent")
                    border.color: on ? Theme.neonMagenta : Theme.withAlpha(Theme.textMuted, 0.6)
                    Text { id: tt; anchors.centerIn: parent; text: tb.modelData; color: tb.on ? Theme.textOnNeon : Theme.textPrimary; font.family: Typography.text; font.pixelSize: Typography.body; font.weight: Font.DemiBold }
                    MouseArea { id: tm; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: root.tab = tb.index }
                }
            }
        }

        StackLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            currentIndex: root.tab

            // ================= Microfone
            RowLayout {
                spacing: Theme.s5
                Panel {
                    title: "Dispositivos"
                    subtitle: "Os mesmos da tela de teste de microfone. Trocar aqui troca lá."
                    Layout.preferredWidth: 520
                    Layout.alignment: Qt.AlignTop
                    Label { text: "API de áudio" }
                    NeonCombo {
                        Layout.fillWidth: true
                        enabled: !audio.demo
                        model: audio.hostApis
                        currentIndex: audio.hostApis.indexOf(audio.hostApi)
                        onActivated: (i) => audio.setHostApi(audio.hostApis[i])
                    }
                    Label { text: "Entrada (microfone)" }
                    NeonCombo {
                        Layout.fillWidth: true
                        enabled: !audio.demo
                        model: audio.inputDevices.map(d => d.name + "   ·   " + d.latencyMs.toFixed(0) + " ms")
                        currentIndex: audio.inputIndex
                        onActivated: (i) => audio.setInput(i)
                    }
                    Label { text: "Microfone 2 (para cantar em dupla)" }
                    NeonCombo {
                        Layout.fillWidth: true
                        enabled: !audio.demo
                        model: ["nenhum"].concat(audio.inputDevices.map(d => d.name))
                        currentIndex: audio.input2Index + 1
                        onActivated: (i) => audio.setInput2(i - 1)
                    }
                    Label { text: "Saída (fone)" }
                    NeonCombo {
                        Layout.fillWidth: true
                        enabled: !audio.demo
                        model: audio.outputDevices.map(d => d.name + "   ·   " + d.latencyMs.toFixed(0) + " ms")
                        currentIndex: audio.outputIndex
                        onActivated: (i) => audio.setOutput(i)
                    }
                    NeonButton {
                        Layout.topMargin: Theme.s3
                        accent: Theme.neonCyan
                        text: "Abrir teste de microfone"
                        onClicked: root.goToMicTest()
                    }
                }
                Panel {
                    title: "Salvo para este microfone"
                    subtitle: "Aferição de ruído, teste de nota sustentada e calibração ficam na tela de teste, que mostra o resultado ao vivo."
                    Layout.preferredWidth: 520
                    Layout.alignment: Qt.AlignTop
                    RowLayout {
                        Layout.fillWidth: true
                        Label { text: "Limiar de silêncio (gate)"; Layout.fillWidth: true }
                        Value { text: root.fmtDb(audio.rmsGate) }
                    }
                    NeonSlider {
                        Layout.fillWidth: true
                        from: -70; to: -20; stepSize: 1
                        value: 20 * Math.log(audio.rmsGate) / Math.LN10
                        onMoved: audio.setGate(Math.pow(10, value / 20))
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Label { text: "Ajuste fino de latência (este par de fone e microfone)"; Layout.fillWidth: true }
                        Value { text: root.signed(audio.latencyOffsetMs, 0) + " ms" }
                    }
                    NeonSlider {
                        Layout.fillWidth: true
                        accent: Theme.neonCyan
                        from: -150; to: 150; stepSize: 5
                        value: audio.latencyOffsetMs
                        onMoved: audio.setLatencyOffset(value)
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Label { text: "Latência total compensada"; Layout.fillWidth: true }
                        Value { text: audio.totalLatencyMs.toFixed(0) + " ms" }
                    }
                }
                Item { Layout.fillWidth: true }
            }

            // ================= Audio
            RowLayout {
                spacing: Theme.s5
                Panel {
                    title: "Mistura"
                    subtitle: "Vale a partir da próxima música: a mistura é feita antes de tocar."
                    Layout.preferredWidth: 520
                    Layout.alignment: Qt.AlignTop
                    RowLayout {
                        Layout.fillWidth: true
                        Label { text: "Instrumental"; Layout.fillWidth: true }
                        Value { text: Math.round(instr.value * 100) + "%" }
                    }
                    NeonSlider {
                        id: instr
                        Layout.fillWidth: true
                        from: 0; to: 1; stepSize: 0.05
                        value: app.instrumentalVolume
                        onMoved: app.setMix(value, guide.value)
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Label { text: "Guia vocal (a voz original, baixinho)"; Layout.fillWidth: true }
                        Value { text: Math.round(guide.value * 100) + "%" }
                    }
                    NeonSlider {
                        id: guide
                        Layout.fillWidth: true
                        accent: Theme.neonViolet
                        from: 0; to: 1; stepSize: 0.05
                        value: app.guideVolume
                        onMoved: app.setMix(instr.value, value)
                    }
                    Text {
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        visible: guide.value > 0
                        text: "Com guia vocal, a voz original sai no fone. Se o microfone captar o fone, a nota pode subir sem a pessoa cantar: a checagem de vazamento continua valendo."
                        color: Theme.neonAmber
                        font.family: Typography.text
                        font.pixelSize: Typography.caption
                    }
                }
                Panel {
                    title: "Ainda não disponível"
                    Layout.preferredWidth: 520
                    Layout.alignment: Qt.AlignTop
                    Text {
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        text: "• Monitoramento da própria voz no fone: o app não devolve o microfone para o fone. Use o monitoramento do próprio headset (o Astro A50 tem).\n"
                            + "• Transposição e andamento: exigem reprocessar o instrumental, trabalho do servidor."
                        color: Theme.textSecondary
                        font.family: Typography.text
                        font.pixelSize: Typography.body
                        lineHeight: 1.3
                    }
                }
                Item { Layout.fillWidth: true }
            }

            // ================= Musicas: capas, papel de parede, fontes
            RowLayout {
                spacing: Theme.s5
                Panel {
                    title: "Papel de parede durante a música"
                    subtitle: "A capa da música, desfocada, atrás da pista e da letra."
                    Layout.preferredWidth: 520
                    Layout.alignment: Qt.AlignTop
                    RowLayout {
                        Layout.fillWidth: true
                        Label { text: "Mostrar a capa como papel de parede"; Layout.fillWidth: true }
                        NeonButton {
                            text: app.wallpaperEnabled ? "Ligado" : "Desligado"
                            primary: app.wallpaperEnabled
                            accent: Theme.neonMagenta
                            onClicked: app.setWallpaper(!app.wallpaperEnabled, opac.value)
                        }
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Label { text: "Opacidade"; Layout.fillWidth: true }
                        Value { text: Math.round(opac.value * 100) + "%" }
                    }
                    NeonSlider {
                        id: opac
                        Layout.fillWidth: true
                        enabled: app.wallpaperEnabled
                        accent: Theme.neonMagenta
                        from: 0.05; to: 1; stepSize: 0.05
                        value: app.wallpaperOpacity
                        onMoved: app.setWallpaper(true, value)
                    }
                    // previa: o mesmo desfoque e a mesma opacidade da tela da musica
                    Rectangle {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 220
                        radius: Theme.radiusMd
                        color: Theme.bgDeep
                        clip: true
                        Image {
                            id: prevImg
                            anchors.fill: parent
                            source: root.sampleBanner
                            fillMode: Image.PreserveAspectCrop
                            sourceSize.width: 640
                            visible: false
                        }
                        MultiEffect {
                            anchors.fill: parent
                            source: prevImg
                            visible: app.wallpaperEnabled && prevImg.status === Image.Ready
                            opacity: opac.value
                            blurEnabled: true; blur: 1.0; blurMax: 64; saturation: -0.2
                        }
                        Text {
                            anchors.centerIn: parent
                            text: root.sampleBanner ? "assim fica a letra" : "nenhuma música com capa ainda"
                            color: Theme.textPrimary
                            font.family: Typography.display
                            font.pixelSize: 30
                            font.weight: Font.Black
                        }
                    }
                }
                ColumnLayout {
                    Layout.alignment: Qt.AlignTop
                    spacing: Theme.s5
                    Panel {
                        title: "Capas"
                        subtitle: "Buscadas sozinhas quando a música entra na biblioteca: primeiro no MusicBrainz (Cover Art Archive), depois no Deezer. Só sai o artista e o título."
                        Layout.preferredWidth: 520
                        Text {
                            Layout.fillWidth: true
                            wrapMode: Text.WordWrap
                            text: app.bannerStatus || "Nenhuma busca de capa nesta abertura."
                            color: Theme.textSecondary
                            font.family: Typography.text
                            font.pixelSize: Typography.body
                        }
                        NeonButton { text: "Buscar capas que faltam"; accent: Theme.neonCyan; onClicked: app.refreshCovers() }
                    }
                    Panel {
                        id: pinPanel
                        title: "PIN para remover músicas"
                        subtitle: "Pedido ao remover uma música da biblioteca."
                        Layout.preferredWidth: 520
                        property string msg: ""
                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme.s3
                            TextField {
                                id: pinOld
                                Layout.fillWidth: true; implicitHeight: 40
                                placeholderText: "PIN atual"; echoMode: TextInput.Password
                                validator: RegularExpressionValidator { regularExpression: /[0-9]{0,8}/ }
                                color: Theme.textPrimary; placeholderTextColor: Theme.textMuted
                                font.family: Typography.mono; font.pixelSize: Typography.monoSize
                                background: Rectangle { radius: Theme.radiusMd; color: Theme.bgElevated; border.color: Theme.withAlpha(Theme.textMuted, 0.6) }
                            }
                            TextField {
                                id: pinNew
                                Layout.fillWidth: true; implicitHeight: 40
                                placeholderText: "PIN novo"; echoMode: TextInput.Password
                                validator: RegularExpressionValidator { regularExpression: /[0-9]{0,8}/ }
                                color: Theme.textPrimary; placeholderTextColor: Theme.textMuted
                                font.family: Typography.mono; font.pixelSize: Typography.monoSize
                                background: Rectangle { radius: Theme.radiusMd; color: Theme.bgElevated; border.color: Theme.withAlpha(Theme.textMuted, 0.6) }
                            }
                            NeonButton {
                                text: "Trocar"
                                accent: Theme.neonViolet
                                enabled: pinOld.text.length >= 4 && pinNew.text.length >= 4
                                onClicked: {
                                    var m = app.changePin(pinOld.text, pinNew.text)
                                    pinPanel.msg = m === "" ? "PIN trocado" : m
                                    pinOld.text = ""; pinNew.text = ""
                                }
                            }
                        }
                        Text {
                            visible: pinPanel.msg !== ""
                            text: pinPanel.msg
                            color: pinPanel.msg === "PIN trocado" ? Theme.neonCyan : Theme.neonRed
                            font.family: Typography.text; font.pixelSize: Typography.caption
                        }
                    }
                    Panel {
                        title: "Fontes para baixar música"
                        subtitle: "Só música com licença livre. Internet Archive funciona sem cadastro. Jamendo precisa de um client_id gratuito, criado por você em devportal.jamendo.com."
                        Layout.preferredWidth: 520
                        Label { text: "client_id do Jamendo" }
                        TextField {
                            id: jamField
                            Layout.fillWidth: true
                            implicitHeight: 40
                            text: app.jamendoId
                            placeholderText: "cole aqui o client_id"
                            color: Theme.textPrimary
                            placeholderTextColor: Theme.textMuted
                            font.family: Typography.mono
                            font.pixelSize: Typography.monoSize
                            onEditingFinished: app.setJamendoId(text)
                            background: Rectangle {
                                radius: Theme.radiusMd
                                color: Theme.bgElevated
                                border.width: jamField.activeFocus ? 2 : 1
                                border.color: jamField.activeFocus ? Theme.neonMagenta : Theme.withAlpha(Theme.textMuted, 0.6)
                            }
                        }
                        Text {
                            Layout.fillWidth: true
                            wrapMode: Text.WordWrap
                            text: app.remoteNote
                            color: Theme.textMuted
                            font.family: Typography.text
                            font.pixelSize: Typography.caption
                        }
                    }
                }
                Item { Layout.fillWidth: true }
            }

            // ================= Rede
            RowLayout {
                spacing: Theme.s5
                Panel {
                    title: "Página dos convidados"
                    subtitle: "Servida por este app, na rede local. Celulares precisam estar no mesmo Wi-Fi."
                    Layout.preferredWidth: 520
                    Layout.alignment: Qt.AlignTop
                    RowLayout {
                        Layout.fillWidth: true
                        Rectangle { width: 10; height: 10; radius: 5; color: app.network.running ? Theme.neonCyan : Theme.neonRed }
                        Text {
                            text: app.network.running ? "no ar" : ("fora do ar" + (app.network.error ? ": " + app.network.error : ""))
                            color: Theme.textPrimary
                            font.family: Typography.text
                            font.pixelSize: Typography.body
                            Layout.fillWidth: true
                            wrapMode: Text.WordWrap
                        }
                    }
                    RowLayout { Layout.fillWidth: true; Label { text: "Endereço"; Layout.fillWidth: true } Value { text: app.network.url } }
                    RowLayout { Layout.fillWidth: true; Label { text: "Rede local"; Layout.fillWidth: true } Value { text: app.network.lan || "não encontrada" } }
                    RowLayout { Layout.fillWidth: true; Label { text: "Tailscale"; Layout.fillWidth: true } Value { text: app.network.tailscale || "não encontrado nesta máquina" } }
                    RowLayout { Layout.fillWidth: true; Label { text: "Código da festa"; Layout.fillWidth: true } Value { text: app.sessionCode } }
                    Text {
                        Layout.fillWidth: true
                        wrapMode: Text.WordWrap
                        text: "Se o celular não abrir a página, o Firewall do Windows pode estar bloqueando a porta " + app.network.port + " para o Python."
                        color: Theme.textMuted
                        font.family: Typography.text
                        font.pixelSize: Typography.caption
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        Layout.topMargin: Theme.s3
                        Label { text: "Fotos dos convidados nesta máquina: " + app.photoCount; Layout.fillWidth: true }
                        NeonButton { text: "Apagar fotos"; accent: Theme.neonRed; enabled: app.photoCount > 0; onClicked: app.clearPhotos() }
                    }
                }
                Panel {
                    title: "Servidor"
                    subtitle: "Vazio = modo local (biblioteca nesta máquina). Com o endereço do desktop pelo Tailscale, a biblioteca, a fila e o ranking vêm de lá. Vale ao abrir o app de novo."
                    Layout.preferredWidth: 520
                    Layout.alignment: Qt.AlignTop
                    Label { text: "Endereço do servidor (desktop)" }
                    TextField {
                        id: serverField
                        Layout.fillWidth: true
                        implicitHeight: 40
                        text: app.serverAddress
                        placeholderText: "ex.: 100.x.y.z:8765 (Tailscale)"
                        color: Theme.textPrimary
                        placeholderTextColor: Theme.textMuted
                        font.family: Typography.mono
                        font.pixelSize: Typography.monoSize
                        onEditingFinished: app.setServerAddress(text)
                        background: Rectangle {
                            radius: Theme.radiusMd
                            color: Theme.bgElevated
                            border.width: serverField.activeFocus ? 2 : 1
                            border.color: serverField.activeFocus ? Theme.neonMagenta : Theme.withAlpha(Theme.textMuted, 0.6)
                        }
                    }
                    RowLayout { Layout.fillWidth: true; Label { text: "Modo"; Layout.fillWidth: true } Value { text: app.serverStatus.mode === "local" ? "local" : (app.serverStatus.online ? "servidor, conectado" : "servidor, sem conexão") } }
                }
                Item { Layout.fillWidth: true }
            }

            // ================= Sobre
            RowLayout {
                Panel {
                    title: "Sobre"
                    Layout.preferredWidth: 720
                    Layout.alignment: Qt.AlignTop
                    RowLayout { Layout.fillWidth: true; Label { text: "Modo"; Layout.fillWidth: true } Value { text: app.about.mode } }
                    RowLayout { Layout.fillWidth: true; Label { text: "Python"; Layout.fillWidth: true } Value { text: app.about.python } }
                    RowLayout { Layout.fillWidth: true; Label { text: "PySide6"; Layout.fillWidth: true } Value { text: app.about.pyside } }
                    RowLayout { Layout.fillWidth: true; Label { text: "Taxa de amostragem"; Layout.fillWidth: true } Value { text: audio.samplerate + " Hz" } }
                    RowLayout { Layout.fillWidth: true; Label { text: "Pasta do cliente"; Layout.fillWidth: true } Value { text: app.about.client } }
                    RowLayout { Layout.fillWidth: true; Label { text: "Banco local"; Layout.fillWidth: true } Value { text: app.about.db } }
                    RowLayout { Layout.fillWidth: true; Label { text: "Atalhos"; Layout.fillWidth: true } Value { text: "Ctrl+1..7 telas · F11 tela cheia · [ ] letra" } }
                }
                Item { Layout.fillWidth: true }
            }
        }
    }
}
