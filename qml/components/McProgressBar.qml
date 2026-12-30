import QtQuick
import "Theme.js" as Theme

Item {
    id: root
    property real value: 0
    property bool indeterminate: false
    implicitHeight: 8

    Rectangle {
        anchors.fill: parent
        radius: 4
        color: Theme.panel2
        border.width: 1
        border.color: Theme.border
        clip: true

        Rectangle {
            visible: !root.indeterminate
            width: Math.max(0, Math.min(1, root.value)) * parent.width
            height: parent.height
            radius: 4
            color: Theme.accent
        }

        Rectangle {
            id: runner
            visible: root.indeterminate
            width: parent.width * 0.32
            height: parent.height
            radius: 4
            color: Theme.accent

            NumberAnimation on x {
                from: -runner.width
                to: root.width
                duration: 950
                loops: Animation.Infinite
                running: root.indeterminate
            }
        }
    }
}
