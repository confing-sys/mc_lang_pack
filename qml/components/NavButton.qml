import QtQuick
import QtQuick.Controls
import "Theme.js" as Theme

Button {
    id: control
    property bool active: false
    property string iconText: ""
    property string badge: ""

    implicitHeight: 44
    implicitWidth: 190
    hoverEnabled: true
    padding: 0

    contentItem: Item {
        Row {
            anchors.verticalCenter: parent.verticalCenter
            anchors.left: parent.left
            anchors.leftMargin: 12
            spacing: 11
            Text {
                text: control.iconText
                color: control.active ? Theme.accent : Theme.muted
                font.pixelSize: 15
                anchors.verticalCenter: parent.verticalCenter
            }
            Text {
                text: control.text
                color: control.active ? Theme.text : (control.hovered ? Theme.text : Theme.muted)
                font.pixelSize: 14
                font.weight: control.active ? Font.DemiBold : Font.Normal
                anchors.verticalCenter: parent.verticalCenter
            }
        }
        Rectangle {
            visible: control.badge.length > 0
            anchors.right: parent.right
            anchors.rightMargin: 10
            anchors.verticalCenter: parent.verticalCenter
            width: badgeText.implicitWidth + 12
            height: 20
            radius: 10
            color: control.active ? "#33ff7a45" : Theme.panel2
            Text {
                id: badgeText
                anchors.centerIn: parent
                text: control.badge
                color: control.active ? Theme.accent : Theme.muted
                font.pixelSize: 10
                font.bold: true
            }
        }
    }

    background: Rectangle {
        radius: 9
        color: control.active ? "#20ff7a45" : (control.hovered ? "#10ffffff" : "transparent")
        Rectangle {
            visible: control.active
            width: 3
            height: 22
            radius: 2
            color: Theme.accent
            anchors.left: parent.left
            anchors.leftMargin: 0
            anchors.verticalCenter: parent.verticalCenter
        }
    }
}
