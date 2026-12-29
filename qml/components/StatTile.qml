import QtQuick
import QtQuick.Layouts
import "Theme.js" as Theme

Rectangle {
    id: tile
    property string label: ""
    property string value: "0"
    property color valueColor: Theme.text
    property string hint: ""

    implicitHeight: 86
    radius: 11
    color: Theme.panel2
    border.width: 1
    border.color: Theme.border

    ColumnLayout {
        anchors.fill: parent
        anchors.leftMargin: 14
        anchors.rightMargin: 14
        anchors.topMargin: 11
        anchors.bottomMargin: 10
        spacing: 1
        Text {
            text: tile.label
            color: Theme.muted
            font.pixelSize: 11
        }
        Text {
            text: tile.value
            color: tile.valueColor
            font.pixelSize: 24
            font.bold: true
        }
        Text {
            visible: tile.hint.length > 0
            text: tile.hint
            color: Theme.dim
            font.pixelSize: 10
            elide: Text.ElideRight
            Layout.fillWidth: true
        }
    }
}
