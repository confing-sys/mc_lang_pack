import QtQuick
import QtQuick.Controls
import "Theme.js" as Theme

TextField {
    id: control

    implicitHeight: 38
    implicitWidth: 160
    leftPadding: 12
    rightPadding: 12
    topPadding: 0
    bottomPadding: 0
    verticalAlignment: TextInput.AlignVCenter
    font.pixelSize: 13
    color: Theme.text
    placeholderTextColor: Theme.dim
    selectionColor: "#66ff7a45"
    selectedTextColor: Theme.text
    selectByMouse: true
    hoverEnabled: true
    clip: true

    background: Rectangle {
        radius: 8
        color: control.enabled ? Theme.panel2 : "#141925"
        border.width: 1
        border.color: control.activeFocus
            ? Theme.accent
            : (control.hovered ? Theme.borderLight : Theme.border)
        Behavior on border.color { ColorAnimation { duration: 110 } }
    }
}
