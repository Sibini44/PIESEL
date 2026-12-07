import QtQuick
import QtQuick.Layouts
import QtCharts

// Widok "Analityka" portfela. Kafelki KPI (wartosc / koszt / zysk) sa juz
// w zakladce Portfel nad tym widokiem, wiec tu zostaja tylko wykresy.
Rectangle {
    id: root
    color: themeBackground

    // Kolory motywu jako wlasciwosci roota: gdy Python zmieni motyw (context
    // properties), bindingi sie przeliczaja, a onXChanged przebudowuje wykresy
    // (kolory serii ustawiane w kodzie nie odswiezylyby sie same).
    property color cAccent: themeAccent
    property color cMuted: themeMuted
    property color cPanel: themePanel
    property var palette6: (typeof themePalette !== "undefined" && themePalette.length > 0)
                           ? themePalette
                           : [themeAccent, "#0891b2", "#d97706", "#16a34a", "#db2777", "#7c3aed"]
    property bool isEmpty: bridge.byClass.length === 0

    // Najechana klasa na wykresie kolowym - pokazywana w srodku "donuta"
    property string hoverName: ""
    property real hoverValue: 0

    onCAccentChanged: rebuildCharts()
    onCMutedChanged: rebuildCharts()
    onCPanelChanged: rebuildCharts()
    onPalette6Changed: rebuildCharts()

    function money(v) {
        return Number(v).toLocaleString(Qt.locale("pl_PL"), "f", 2) + " zł"
    }

    function pct(v) {
        return Number(v).toFixed(1).replace(".", ",") + "%"
    }

    // Etykieta wycinka -> dane klasy. Najechanie obsluguje cala seria (PieSeries.onHovered dostaje wycinek):
    // obiekt zwracany przez pieSeries.append() nie wystawia w JS sygnalu "hovered" (PySide6 6.1x), wiec
    // slice.hovered.connect(...) konczylo sie "Cannot call method 'connect' of undefined".
    property var sliceItems: ({})

    // --- Pusty stan ---
    ColumnLayout {
        anchors.centerIn: parent
        visible: root.isEmpty
        spacing: 6

        Text {
            text: "Portfel jest pusty"
            color: themeText
            font.pixelSize: 18
            font.bold: true
            Layout.alignment: Qt.AlignHCenter
        }
        Text {
            text: "Dodaj pierwsze aktywo przyciskiem „+ Nowe aktywo” powyżej."
            color: themeMuted
            font.pixelSize: 13
            Layout.alignment: Qt.AlignHCenter
        }
    }

    // --- Wykresy ---
    RowLayout {
        anchors.fill: parent
        anchors.margins: 16
        spacing: 16
        visible: !root.isEmpty

        ChartView {
            id: pieChart
            Layout.fillWidth: true
            Layout.fillHeight: true
            title: "Udział wartości wg klasy aktywów"
            titleColor: themeText
            antialiasing: true
            legend.visible: true
            legend.alignment: Qt.AlignBottom
            legend.labelColor: themeText
            backgroundColor: themePanel
            backgroundRoundness: 10

            PieSeries {
                id: pieSeries
                holeSize: 0.55
                size: 0.9
                onHovered: function (slice, state) {
                    var item = root.sliceItems[slice.label]
                    slice.exploded = state
                    root.hoverName = (state && item) ? item.name : ""
                    root.hoverValue = item ? item.value : 0
                }
            }

            // Srodek donuta: razem albo najechana klasa
            Column {
                x: pieChart.plotArea.x + pieChart.plotArea.width / 2 - width / 2
                y: pieChart.plotArea.y + pieChart.plotArea.height / 2 - height / 2
                spacing: 2

                Text {
                    text: root.hoverName !== "" ? root.hoverName : "Razem"
                    color: themeMuted
                    font.pixelSize: 12
                    anchors.horizontalCenter: parent.horizontalCenter
                }
                Text {
                    text: root.money(root.hoverName !== "" ? root.hoverValue : bridge.totalValue)
                    color: themeText
                    font.pixelSize: 16
                    font.bold: true
                    anchors.horizontalCenter: parent.horizontalCenter
                }
            }
        }

        ChartView {
            id: barChart
            Layout.fillWidth: true
            Layout.fillHeight: true
            title: "Koszt vs wartość wg klasy aktywów (zł)"
            titleColor: themeText
            antialiasing: true
            legend.visible: true
            legend.alignment: Qt.AlignBottom
            legend.labelColor: themeText
            backgroundColor: themePanel
            backgroundRoundness: 10

            BarSeries {
                id: barSeries
                barWidth: 0.7
                axisX: BarCategoryAxis {
                    id: axisX
                    labelsColor: themeMuted
                    gridVisible: false
                    color: themeBorder
                }
                axisY: ValueAxis {
                    id: axisY
                    min: 0
                    labelFormat: "%.0f"   // "zł" w formacie osi psuje sie (ł -> ?), jednostka jest w tytule wykresu
                    labelsColor: themeMuted
                    gridLineColor: themeBorder
                    color: themeBorder
                }
                onHovered: function (status, index, barset) {
                    if (status) {
                        barTip.text = axisX.categories[index] + " · " + barset.label + ": "
                                      + root.money(barset.at(index))
                    }
                    barTip.visible = status
                }
            }

            HoverHandler { id: barHover }

            // Dymek z dokladna kwota po najechaniu na slupek
            Rectangle {
                id: barTip
                property alias text: barTipText.text
                visible: false
                radius: 6
                color: themeBackground
                border.color: themeBorder
                width: barTipText.implicitWidth + 16
                height: barTipText.implicitHeight + 10
                x: Math.min(barHover.point.position.x + 12, barChart.width - width - 8)
                y: Math.max(barHover.point.position.y - height - 8, 8)

                Text {
                    id: barTipText
                    anchors.centerIn: parent
                    color: themeText
                    font.pixelSize: 12
                }
            }
        }
    }

    function rebuildCharts() {
        pieSeries.clear()
        barSeries.clear()
        axisX.categories = []
        root.hoverName = ""

        var categories = []
        var costs = []
        var values = []
        var maxVal = 0
        var items = {}

        for (var i = 0; i < bridge.byClass.length; i++) {
            var item = bridge.byClass[i]

            var label = item.name + " (" + pct(item.sharePct) + ")"
            var slice = pieSeries.append(label, item.value)
            slice.color = palette6[i % palette6.length]
            slice.borderColor = themePanel
            slice.borderWidth = 2
            slice.labelVisible = false
            items[label] = item

            categories.push(item.name)
            costs.push(item.cost)
            values.push(item.value)
            maxVal = Math.max(maxVal, item.value, item.cost)
        }

        root.sliceItems = items
        axisX.categories = categories
        if (costs.length > 0) {
            var costSet = barSeries.append("Koszt", costs)
            costSet.color = cMuted
            var valueSet = barSeries.append("Wartość", values)
            valueSet.color = cAccent
        }
        axisY.min = 0
        // okragla gora osi i rowne podzialki (np. 0 / 20 000 / 40 000 / ... zamiast 18688, 37375 ...)
        var top = maxVal > 0 ? maxVal * 1.1 : 10
        var step = Math.pow(10, Math.floor(Math.log(top / 4) / Math.LN10))
        var nice = [1, 2, 2.5, 5, 10].map(function (m) { return m * step }).find(function (v) { return v * 4 >= top })
        axisY.max = nice * 4
        axisY.tickCount = 5
    }

    Connections {
        target: bridge
        function onDataChanged() { rebuildCharts() }
    }

    Component.onCompleted: rebuildCharts()
}
