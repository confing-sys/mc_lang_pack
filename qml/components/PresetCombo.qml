import QtQuick
import QtQuick.Controls
import "Theme.js" as Theme

ComboBox {
    id: control
    property var codes: []
    property var labels: []
    property string value: ""
    property string placeholder: "Пресеты…"
    signal picked(string code)

    model: labels
    currentIndex: codes.indexOf(value)
    displayText: currentIndex >= 0 && currentIndex < labels.length ? labels[currentIndex] : placeholder
    implicitHeight: 38
    implicitWidth: 190
    font.pixelSize: 13
    leftPadding: 12
    rightPadding: 28
    hoverEnabled: true

    onActivated: function(index) {
        if (index >= 0 && index < codes.length) {
            control.picked(codes[index])
        }
    }

    contentItem: Text {
        text: control.displayText
        color: control.currentIndex >= 0 ? Theme.text : Theme.muted
        font: control.font
        verticalAlignment: Text.AlignVCenter
        elide: Text.ElideRight
    }

    indicator: Text {
        x: control.width - 24
        y: (control.height - height) / 2
        text: "▾"
        color: Theme.muted
        font.pixelSize: 12
    }

    background: Rectangle {
        radius: 8
        color: control.hovered || control.popup.visible ? Theme.panel3 : Theme.panel2
        border.width: 1
        border.color: control.popup.visible || control.activeFocus ? Theme.accent : Theme.border
    }

    delegate: ItemDelegate {
        width: control.popup.width
        height: 34
        highlighted: control.highlightedIndex === index
        contentItem: Text {
            // `model` is a plain JS array of strings, so the delegate role is
            // `modelData` (there is no `label` role in the delegate context).
            text: modelData
            color: highlighted ? Theme.text : Theme.muted
            font.pixelSize: 13
            verticalAlignment: Text.AlignVCenter
            elide: Text.ElideRight
        }
        background: Rectangle {
            radius: 6
            color: highlighted ? Theme.panel3 : "transparent"
        }
    }

    popup: Popup {
        y: control.height + 4
        width: control.width
        implicitHeight: Math.min(contentItem.implicitHeight + 10, 300)
        padding: 5
        contentItem: ListView {
            clip: true
            implicitHeight: contentHeight
            model: control.popup.visible ? control.delegateModel : null
            currentIndex: control.highlightedIndex
            ScrollIndicator.vertical: ScrollIndicator { }
        }
        background: Rectangle {
            color: Theme.panel
            border.color: Theme.border
            border.width: 1
            radius: 10
        }
    }
}
