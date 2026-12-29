import QtQuick
import QtQuick.Layouts
import "Theme.js" as Theme

Rectangle {
    id: card
    property string title: ""
    property string subtitle: ""
    property string iconText: ""
    default property alias content: body.data

    color: Theme.panel
    radius: 14
    border.width: 1
    border.color: Theme.border
    implicitHeight: layout.implicitHeight + 36

    ColumnLayout {
        id: layout
        anchors.left: parent.left
        anchors.right: parent.right
        anchors.top: parent.top
        anchors.margins: 18
        spacing: 12

        RowLayout {
            visible: card.title.length > 0 || card.subtitle.length > 0
            Layout.fillWidth: true
            spacing: 9
            Text {
                visible: card.iconText.length > 0
                text: card.iconText
                color: Theme.accent
                font.pixelSize: 17
                Layout.alignment: Qt.AlignVCenter
            }
            Text {
                text: card.title
                color: Theme.text
                font.pixelSize: 16
                font.bold: true
                Layout.alignment: Qt.AlignVCenter
            }
            Text {
                text: card.subtitle
                color: Theme.muted
                font.pixelSize: 12
                Layout.alignment: Qt.AlignBottom
                Layout.bottomMargin: 2
                Layout.fillWidth: true
                elide: Text.ElideRight
            }
        }

        ColumnLayout {
            id: body
            Layout.fillWidth: true
            spacing: 10
        }
    }
}
