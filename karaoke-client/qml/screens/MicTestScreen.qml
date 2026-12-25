import QtQuick
import QtQuick.Layouts
import QtQuick.Controls.Basic
import QtQuick.Effects
import "../theme"
import "../components"

// Tela de teste de microfone (FRONTEND.md 7.1). Tela de perto.
// Esquerda: seletores e ajustes. Direita: medidores ao vivo.
Item {
    id: root

    function fmtDb(lin) { return (20 * Math.log(Math.max(lin, 1e-9)) / Math.LN10).toFixed(1) + " dB" }
    function signed(v, d) { return (v >= 0 ? "+" : "−") + Math.abs(v).toFixed(d) }

    ColumnLayout {
        anchors { fill: parent; margins: Theme.s6 }
        spacing: Theme.s5

        // ---- cabecalho
        RowLayout {
            Layout.fillWidth: true
            spacing: Theme.s4
            ColumnLayout {
                spacing: 2
                Text {
                    text: "Teste de microfone"
                    color: Theme.textPrimary
                    font.family: Typography.display
                    font.pixelSize: Typography.h1
                    font.weight: Font.Black
                }
                Text {
                    text: audio.demo ? "Modo demonstração: voz sintética, sem microfone"
                                     : "Cante ou fale e veja a nota que o detector enxerga"
                    color: audio.demo ? Theme.neonAmber : Theme.textSecondary
                    font.family: Typography.text
                    font.pixelSize: Typography.body
                }
            }
            Item { Layout.fillWidth: true }
            // Aviso fixo, nao e rodape discreto
            Rectangle {
                Layout.preferredHeight: 56
                Layout.preferredWidth: warn.implicitWidth + Theme.s6
                radius: Theme.radiusMd
                color: Theme.withAlpha(Theme.neonAmber, 0.12)
                border.color: Theme.neonAmber
                border.width: 2
                Row {
                    id: warn
                    anchors.centerIn: parent
                    spacing: Theme.s3
                    Icon { anchors.verticalCenter: parent.verticalCenter; name: "headphones"; color: Theme.neonAmber; size: 22 }
                    Text {
                        text: "USE FONE DE OUVIDO"
                        color: Theme.neonAmber
                        font.family: Typography.text
                        font.pixelSize: 20
                        font.weight: Font.Black
                        font.letterSpacing: 1
                    }
                }
            }
        }

        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: Theme.s5

            // ================= ESQUERDA: controles =================
            ScrollView {
                Layout.preferredWidth: 440
                Layout.fillHeight: true
                contentWidth: availableWidth
                clip: true

                ColumnLayout {
                    width: parent.width
                    spacing: Theme.s4

                    Panel {
                        title: "Dispositivos"
                        Layout.fillWidth: true

                        Text { text: "API de áudio"; color: Theme.textSecondary; font.family: Typography.text; font.pixelSize: Typography.caption }
                        NeonCombo {
                            Layout.fillWidth: true
                            enabled: !audio.demo
                            model: audio.hostApis
                            currentIndex: audio.hostApis.indexOf(audio.hostApi)
                            onActivated: (i) => audio.setHostApi(audio.hostApis[i])
                        }

                        Text { text: "Entrada (microfone)"; color: Theme.textSecondary; font.family: Typography.text; font.pixelSize: Typography.caption }
                        NeonCombo {
                            Layout.fillWidth: true
                            enabled: !audio.demo
                            model: audio.inputDevices.map(d => d.name + "   ·   " + d.latencyMs.toFixed(0) + " ms")
                            currentIndex: audio.inputIndex
                            onActivated: (i) => audio.setInput(i)
                        }

                        Text { text: "Saída (fone)"; color: Theme.textSecondary; font.family: Typography.text; font.pixelSize: Typography.caption }
                        NeonCombo {
                            Layout.fillWidth: true
                            enabled: !audio.demo
                            model: audio.outputDevices.map(d => d.name + "   ·   " + d.latencyMs.toFixed(0) + " ms")
                            currentIndex: audio.outputIndex
                            onActivated: (i) => audio.setOutput(i)
                        }

                        RowLayout {
                            Layout.topMargin: Theme.s2
                            spacing: Theme.s3
                            NeonButton {
                                text: audio.running ? "Parar" : "Ouvir microfone"
                                primary: !audio.running
                                accent: audio.running ? Theme.neonRed : Theme.neonMagenta
                                onClicked: audio.running ? audio.stop() : audio.start()
                            }
                            Text {
                                visible: audio.running
                                text: audio.samplerate + " Hz"
                                color: Theme.textMuted
                                font.family: Typography.mono
                                font.pixelSize: Typography.monoSize
                            }
                        }
                        Text {
                            visible: audio.error !== ""
                            text: audio.error
                            color: Theme.neonRed
                            font.family: Typography.text
                            font.pixelSize: Typography.caption
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }
                    }

                    Panel {
                        title: "Ruído de fundo"
                        subtitle: "Fique em silêncio por 3 segundos. O app mede o piso de ruído e sugere o limite abaixo do qual tudo é tratado como silêncio."
                        Layout.fillWidth: true

                        RowLayout {
                            spacing: Theme.s3
                            NeonButton {
                                text: audio.measuring === "noise" ? "Silêncio… " + Math.ceil(audio.measureLeft) : "Aferir ruído"
                                enabled: audio.running && audio.measuring === ""
                                active: audio.measuring === "noise"
                                accent: Theme.neonViolet
                                onClicked: audio.measureNoise()
                            }
                            NeonButton {
                                visible: audio.noiseResult.suggestedGate !== undefined
                                text: "Aplicar sugestão"
                                accent: Theme.neonCyan
                                onClicked: audio.applySuggestedGate()
                            }
                        }
                        Text {
                            visible: audio.noiseResult.floor !== undefined
                            text: "piso " + fmtDb(audio.noiseResult.floor || 0)
                                  + "   ·   sugerido " + fmtDb(audio.noiseResult.suggestedGate || 0)
                            color: Theme.textSecondary
                            font.family: Typography.mono
                            font.pixelSize: Typography.monoSize
                            font.features: Typography.tabular
                        }
                        RowLayout {
                            Layout.fillWidth: true
                            Text { text: "limite"; color: Theme.textSecondary; font.family: Typography.text; font.pixelSize: Typography.caption }
                            NeonSlider {
                                id: gateSlider
                                Layout.fillWidth: true
                                accent: Theme.neonViolet
                                from: -70; to: -20; stepSize: 0.5
                                value: 20 * Math.log(audio.rmsGate) / Math.LN10
                                onMoved: audio.setGate(Math.pow(10, value / 20))
                            }
                            Text {
                                text: fmtDb(audio.rmsGate)
                                color: Theme.textPrimary
                                font.family: Typography.mono
                                font.pixelSize: Typography.monoSize
                                font.features: Typography.tabular
                                Layout.preferredWidth: 64
                            }
                        }
                        Text {
                            text: "Padrão: " + fmtDb(audio.defaultGate) + ". Salvo por microfone."
                            color: Theme.textMuted
                            font.family: Typography.text
                            font.pixelSize: Typography.caption
                        }
                    }

                    Panel {
                        title: "Latência"
                        subtitle: "Atraso entre o som sair no fone e sua voz chegar ao detector. O driver informa uma parte; o ajuste fino corrige o resto. Salvo por par de dispositivos."
                        Layout.fillWidth: true

                        GridLayout {
                            columns: 2
                            columnSpacing: Theme.s4
                            rowSpacing: Theme.s1
                            Text { text: "entrada (driver)"; color: Theme.textSecondary; font.family: Typography.text; font.pixelSize: Typography.caption }
                            Text { text: audio.inputLatencyMs.toFixed(1) + " ms"; color: Theme.textPrimary; font.family: Typography.mono; font.pixelSize: Typography.monoSize; font.features: Typography.tabular }
                            Text { text: "saída (driver)"; color: Theme.textSecondary; font.family: Typography.text; font.pixelSize: Typography.caption }
                            Text { text: audio.outputLatencyMs.toFixed(1) + " ms"; color: Theme.textPrimary; font.family: Typography.mono; font.pixelSize: Typography.monoSize; font.features: Typography.tabular }
                            Text { text: "ajuste fino"; color: Theme.textSecondary; font.family: Typography.text; font.pixelSize: Typography.caption }
                            Text { text: signed(audio.latencyOffsetMs, 0) + " ms"; color: Theme.textPrimary; font.family: Typography.mono; font.pixelSize: Typography.monoSize; font.features: Typography.tabular }
                        }
                        NeonSlider {
                            Layout.fillWidth: true
                            from: -100; to: 100; stepSize: 1
                            value: audio.latencyOffsetMs
                            onMoved: audio.setLatencyOffset(value)
                        }
                        RowLayout {
                            Text { text: "total compensado"; color: Theme.textSecondary; font.family: Typography.text; font.pixelSize: Typography.body }
                            Item { Layout.fillWidth: true }
                            Text {
                                text: audio.totalLatencyMs.toFixed(0) + " ms"
                                color: audio.totalLatencyMs > 50 ? Theme.neonAmber : Theme.neonCyan
                                font.family: Typography.mono
                                font.pixelSize: 20
                                font.weight: Font.Bold
                                font.features: Typography.tabular
                            }
                        }
                        Text {
                            visible: audio.totalLatencyMs > 50
                            text: "Acima de 50 ms. Experimente a API WASAPI ou outro dispositivo."
                            color: Theme.neonAmber
                            font.family: Typography.text
                            font.pixelSize: Typography.caption
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }
                    }

                    Panel {
                        title: "Nota sustentada"
                        subtitle: "Segure uma nota confortável por 4 segundos. Mede o quanto a altura oscila, com a mesma conta da pontuação."
                        Layout.fillWidth: true

                        NeonButton {
                            text: audio.measuring === "sustain" ? "Segure… " + Math.ceil(audio.measureLeft) : "Testar estabilidade"
                            enabled: audio.running && audio.measuring === ""
                            active: audio.measuring === "sustain"
                            accent: Theme.neonCyan
                            onClicked: audio.measureSustain()
                        }
                        Text {
                            visible: audio.sustainResult.ok === false
                            text: "Pouca voz detectada (" + (audio.sustainResult.voicedS || 0).toFixed(1) + " s). Cante mais perto do microfone e tente de novo."
                            color: Theme.neonAmber
                            font.family: Typography.text
                            font.pixelSize: Typography.caption
                            wrapMode: Text.WordWrap
                            Layout.fillWidth: true
                        }
                        RowLayout {
                            visible: audio.sustainResult.ok === true
                            spacing: Theme.s4
                            Text {
                                text: Math.round(audio.sustainResult.score || 0)
                                color: Theme.textPrimary
                                font.family: Typography.display
                                font.pixelSize: 44
                                font.weight: Font.Black
                                font.features: Typography.tabular
                            }
                            ColumnLayout {
                                spacing: 0
                                Text { text: "estabilidade de 0 a 100"; color: Theme.textSecondary; font.family: Typography.text; font.pixelSize: Typography.caption }
                                Text {
                                    text: (audio.sustainResult.noteName || "") + "  ·  oscilação " + (audio.sustainResult.spreadCents || 0).toFixed(0) + " cents"
                                    color: Theme.textPrimary
                                    font.family: Typography.mono
                                    font.pixelSize: Typography.monoSize
                                    font.features: Typography.tabular
                                }
                            }
                        }
                    }
                }
            }

            // ================= DIREITA: ao vivo =================
            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                color: Theme.bgSurface
                radius: Theme.radiusLg
                border.color: Theme.bgElevated

                ColumnLayout {
                    anchors { fill: parent; margins: Theme.s5 }
                    spacing: Theme.s4

                    // Nota ao vivo: A3 · 220.4 Hz · +3 cents
                    RowLayout {
                        id: live
                        Layout.fillWidth: true
                        spacing: Theme.s5
                        readonly property color tone: audio.voiced ? Theme.pitchColor(audio.cents) : Theme.textMuted

                        Item {
                            Layout.preferredWidth: 170
                            Layout.preferredHeight: 110
                            RectangularShadow {
                                anchors.fill: noteBox; radius: noteBox.radius
                                blur: Theme.glowMd.blur
                                color: Theme.withAlpha(live.tone, Theme.glowMd.alpha)
                                visible: audio.voiced
                            }
                            Rectangle {
                                id: noteBox
                                anchors.fill: parent
                                radius: Theme.radiusLg
                                color: Theme.bgDeep
                                border.width: 2
                                border.color: live.tone
                                Text {
                                    anchors.centerIn: parent
                                    text: audio.voiced ? audio.noteName : "—"
                                    color: live.tone
                                    font.family: Typography.display
                                    font.pixelSize: 64
                                    font.weight: Font.Black
                                }
                            }
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: Theme.s1
                            Text {
                                Layout.fillWidth: true
                                elide: Text.ElideRight
                                text: audio.voiced
                                      ? audio.noteName + " · " + audio.f0.toFixed(1) + " Hz · " + signed(audio.cents, 0) + " cents"
                                      : (audio.running ? "aguardando voz" : "microfone parado")
                                color: Theme.textPrimary
                                font.family: Typography.mono
                                font.pixelSize: 22
                                font.features: Typography.tabular
                            }
                            // Medidor de cents: a posicao informa, a cor reforca
                            Item {
                                Layout.fillWidth: true          // em janela estreita encolhe, em vez de sair da tela
                                Layout.maximumWidth: 320
                                Layout.preferredHeight: 26
                                Rectangle { anchors.verticalCenter: parent.verticalCenter; width: parent.width; height: 4; radius: 2; color: Theme.bgDeep }
                                Rectangle { // faixa afinada (±25)
                                    anchors.verticalCenter: parent.verticalCenter
                                    x: parent.width * (0.5 - Theme.centsInTune / 100); width: parent.width * Theme.centsInTune / 50
                                    height: 8; radius: 4; color: Theme.withAlpha(Theme.neonCyan, 0.25)
                                }
                                Rectangle { x: parent.width / 2 - 1; width: 2; height: parent.height; color: Theme.textMuted }
                                Rectangle {
                                    visible: audio.voiced
                                    x: parent.width * (0.5 + audio.cents / 100) - width / 2
                                    anchors.verticalCenter: parent.verticalCenter
                                    width: 10; height: 22; radius: 5
                                    color: Theme.pitchColor(audio.cents)
                                }
                            }
                            Text {
                                text: audio.voiced ? Theme.pitchLabel(audio.cents) + " em relação à nota mais próxima" : " "
                                color: Theme.textSecondary
                                font.family: Typography.text
                                font.pixelSize: Typography.caption
                            }
                        }
                    }

                    // Medidor + mini pista dos ultimos 3 s
                    RowLayout {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        spacing: Theme.s4

                        LevelMeter {
                            Layout.fillHeight: true
                            level: audio.level
                            gateLevel: audio.gateLevel
                            clipping: audio.clipping
                        }
                        ColumnLayout {
                            Layout.fillWidth: true
                            Layout.fillHeight: true
                            spacing: Theme.s2
                            PitchLane {
                                objectName: "micLane"
                                Layout.fillWidth: true
                                Layout.fillHeight: true
                                history: audio.history
                                currentMidi: audio.voiced ? audio.midi : 0
                                currentCents: audio.cents
                            }
                            RowLayout {
                                Layout.fillWidth: true
                                Text { text: "−3 s"; color: Theme.textMuted; font.family: Typography.mono; font.pixelSize: 11 }
                                Text {
                                    Layout.fillWidth: true
                                    horizontalAlignment: Text.AlignHCenter
                                    elide: Text.ElideRight
                                    text: "nível " + audio.levelDb.toFixed(0) + " dBFS   ·   confiança " + (audio.confidence * 100).toFixed(0) + "%"
                                          + (audio.overflows > 0 ? "   ·   " + audio.overflows + " estouros de buffer" : "")
                                    color: audio.overflows > 0 ? Theme.neonAmber : Theme.textMuted
                                    font.family: Typography.mono
                                    font.pixelSize: 11
                                    font.features: Typography.tabular
                                }
                                Text { text: "agora"; color: Theme.textMuted; font.family: Typography.mono; font.pixelSize: 11 }
                            }
                        }
                    }
                }
            }
        }
    }
}
