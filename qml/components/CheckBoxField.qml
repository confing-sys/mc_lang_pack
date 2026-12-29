import QtQuick
import QtQuick.Controls
import "Theme.js" as Theme

CheckBox {
    id: control

    implicitHeight: 28
    padding: 0
    spacing: 8
    hoverEnabled: true

    indicator: Rectangle {
        x: control.leftPadding
        y: (control.height - height) / 2
        implicitWidth: 18
        implicitHeight: 18
        radius: 5
        color: control.checked ? (control.enabled ? Theme.accent : "#3c2c26") : Theme.panel2
        border.width: 1
        border.color: control.checked
            ? Theme.accent
            : (control.enabled && control.hovered ? Theme.borderLight : Theme.border)

        Text {
            anchors.centerIn: parent
            visible: control.checked
            text: "✓"
            color: "#ffffff"
            font.pixelSize: 12
            font.bold: true
        }
    }

    contentItem: Text {
        leftPadding: control.indicator.width + control.spacing
        text: control.text
        font: control.font
        color: control.enabled ? Theme.text : Theme.dim
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }

    background: Item { }
}
