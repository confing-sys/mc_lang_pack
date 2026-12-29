import QtQuick
import QtQuick.Controls
import "Theme.js" as Theme

Button {
    id: control
    property string kind: "secondary"   // primary | secondary | danger | ghost | success
    property bool compact: false
    property string iconText: ""

    implicitHeight: compact ? 30 : 40
    implicitWidth: Math.max(compact ? 64 : 112, label.implicitWidth + (compact ? 20 : 36) + (iconText.length > 0 ? 20 : 0))
    padding: 0
    hoverEnabled: true
    font.pixelSize: compact ? 12 : 14
    font.weight: Font.Medium

    contentItem: Item {
        implicitWidth: row.implicitWidth
        implicitHeight: row.implicitHeight
        Row {
            id: row
            anchors.centerIn: parent
            spacing: 7
            Text {
                visible: control.iconText.length > 0
                text: control.iconText
                color: label.color
                font.pixelSize: control.compact ? 12 : 14
                anchors.verticalCenter: parent.verticalCenter
            }
            Text {
                id: label
                text: control.text
                font: control.font
                color: {
                    if (!control.enabled) return Theme.dim
                    if (control.kind === "primary" || control.kind === "danger") return "#ffffff"
                    if (control.kind === "success") return "#082016"
                    if (control.kind === "ghost") return control.hovered ? Theme.text : Theme.muted
                    return Theme.text
                }
                horizontalAlignment: Text.AlignHCenter
                verticalAlignment: Text.AlignVCenter
                elide: Text.ElideRight
            }
        }
    }

    background: Rectangle {
        radius: control.compact ? 7 : 9
        color: {
            if (control.kind === "primary") {
                if (!control.enabled) return "#3c2c26"
                if (control.pressed) return Theme.accentPressed
                return control.hovered ? Theme.accentHover : Theme.accent
            }
            if (control.kind === "danger") {
                if (!control.enabled) return "#3b2428"
                if (control.pressed) return "#c53030"
                return control.hovered ? "#ef5350" : "#e5484d"
            }
            if (control.kind === "success") {
                if (!control.enabled) return "#1d382d"
                if (control.pressed) return "#2fae6c"
                return control.hovered ? "#5be295" : Theme.success
            }
            if (control.kind === "ghost") {
                return control.hovered ? "#14ffffff" : "transparent"
            }
            if (!control.enabled) return Theme.panel
            if (control.pressed) return "#2b334b"
            return control.hovered ? Theme.panel3 : Theme.panel2
        }
        border.width: (control.kind === "secondary" || control.kind === "ghost") ? 1 : 0
        border.color: control.kind === "ghost" ? "transparent"
            : (control.enabled && control.hovered ? Theme.borderLight : Theme.border)
        Behavior on color { ColorAnimation { duration: 100 } }
    }
}
