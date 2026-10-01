import QtQuick
import Quickshell
import qs.Commons
import qs.Ui
import "Model.js" as Model

// The store window: search and install on Discover, remove on Installed,
// update per source on Updates, and manage the sources themselves.
//
// BarWidget.qml owns the data and runs the tasks; this panel only draws them
// and asks for things. Anything that takes something away asks twice.
Panel {
  id: root
  moduleName: "io.github.andreas.storefront"
  ipcTarget: "io.github.andreas.storefront"
  manageIpc: false

  property var anchorItem: null
  property var hostWidget: null
  readonly property var barIdentity: hostWidget || root

  property string tab: "discover"
  property string sourceFilter: ""
  property string query: ""
  property string confirmKey: ""
  property bool logExpanded: false

  readonly property var sources: hostWidget ? hostWidget.sources : []
  readonly property var items: hostWidget ? hostWidget.items : []
  readonly property bool busy: hostWidget ? hostWidget.taskRunning : false
  readonly property string wantedKind: ({ discover: "search", installed: "installed", updates: "updates" })[tab] || ""
  readonly property bool listCurrent: hostWidget !== null && wantedKind !== "" && hostWidget.listKind === wantedKind
  readonly property bool awaitingQuery: tab === "discover" && query.trim() === ""
  readonly property var visibleItems: (!listCurrent || awaitingQuery) ? []
    : Model.filterItems(items, sourceFilter, tab === "discover" ? "" : query)
  readonly property var updateCounts: listCurrent && tab === "updates" ? Model.countBySource(items) : ({})
  readonly property int updateTotal: {
    var total = 0
    for (var id in updateCounts) total += updateCounts[id]
    return total
  }

  readonly property color contentForeground: bar ? bar.foreground : Color.foreground
  readonly property string contentFontFamily: bar ? bar.fontFamily : Style.font.family
  readonly property color dim: Qt.darker(contentForeground, 1.5)

  function labelFor(id) { return hostWidget && hostWidget.sourceLabels[id] ? hostWidget.sourceLabels[id] : id }

  function open() {
    tab = "discover"
    sourceFilter = ""
    confirmKey = ""
    searchField.text = ""
    if (hostWidget) hostWidget.loadSources()
    root.controller.show()
    Qt.callLater(refreshTab)
  }

  function close() { root.controller.hide() }
  function toggle() { if (root.opened) root.close(); else root.open() }

  function searchFor(text) {
    setTab("discover")
    searchField.text = String(text || "")
  }

  function setTab(name) {
    tab = name
    sourceFilter = ""
    confirmKey = ""
    searchField.text = ""
    refreshTab()
  }

  function refreshTab() {
    if (!hostWidget || !root.opened) return
    if (tab === "discover") {
      if (query.trim() !== "") hostWidget.request("search", query.trim())
    } else if (tab !== "sources") {
      hostWidget.request(wantedKind, "")
    }
  }

  // Removing things asks for a second click; installing does not.
  function activate(entry, kind) {
    var key = entry.source + ":" + entry.id + ":" + kind
    if (Model.isDestructive(kind) && confirmKey !== key) {
      confirmKey = key
      confirmTimer.restart()
      return
    }
    confirmKey = ""
    hostWidget.runAction(kind, entry.source, entry.id, entry.remote || "")
  }

  function activateSource(sourceId, action) {
    var key = "source:" + sourceId + ":" + action
    if (Model.isDestructive(action) && confirmKey !== key) {
      confirmKey = key
      confirmTimer.restart()
      return
    }
    confirmKey = ""
    hostWidget.runAction(action, sourceId, "", "")
  }

  onSourcesChanged: Qt.callLater(refreshTab)

  Connections {
    target: root.hostWidget
    function onTaskFinished(ok) { if (ok) root.refreshTab() }
  }

  Timer {
    id: searchTimer
    interval: 350
    onTriggered: if (root.tab === "discover") root.refreshTab()
  }

  Timer {
    id: confirmTimer
    interval: 4000
    onTriggered: root.confirmKey = ""
  }

  KeyboardPanel {
    id: panel
    anchorItem: root.anchorItem
    owner: root.barIdentity
    bar: root.bar
    open: root.opened
    focusTarget: searchField
    centerOnBar: true
    contentWidth: panel.fittedContentWidth(Style.space(900))
    contentHeight: panel.fittedContentHeight(Style.space(620))

    Item {
      anchors.fill: parent

      Column {
        id: topColumn
        anchors.top: parent.top
        anchors.left: parent.left
        anchors.right: parent.right
        spacing: Style.space(8)

        // ---- Title and what the store is busy with.
        Item {
          width: parent.width
          height: Style.space(30)

          Text {
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            textFormat: Text.PlainText
            text: "󰏖  Storefront"
            color: root.contentForeground
            font.family: root.contentFontFamily
            font.pixelSize: Style.font.body + 4
            font.bold: true
          }

          Text {
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            visible: root.hostWidget !== null && root.hostWidget.loading
            textFormat: Text.PlainText
            text: root.tab === "discover" ? "Searching…" : "Loading…"
            color: root.dim
            font.family: root.contentFontFamily
            font.pixelSize: Style.font.caption
          }
        }

        TextField {
          id: searchField
          visible: root.tab !== "sources"
          width: parent.width
          placeholderText: root.tab === "discover" ? "Search Arch, AUR, Flatpak and Snap"
            : (root.tab === "installed" ? "Filter installed apps" : "Filter updates")
          foreground: root.contentForeground
          font.family: root.contentFontFamily

          onTextChanged: {
            root.query = text
            if (root.tab === "discover") searchTimer.restart()
          }

          Keys.onPressed: function(event) {
            if (event.key === Qt.Key_Escape) {
              root.close()
              event.accepted = true
            } else if ((event.key === Qt.Key_Return || event.key === Qt.Key_Enter) && root.tab === "discover") {
              searchTimer.stop()
              root.refreshTab()
              event.accepted = true
            }
          }
        }

        // ---- Tabs.
        Row {
          spacing: Style.space(6)

          Repeater {
            model: [
              { id: "discover", label: "Discover" },
              { id: "installed", label: "Installed" },
              { id: "updates", label: "Updates" },
              { id: "sources", label: "Sources" }
            ]

            Button {
              required property var modelData
              text: modelData.id === "updates" && root.tab === "updates" && root.listCurrent
                ? "Updates (" + root.updateTotal + ")" : modelData.label
              selected: root.tab === modelData.id
              foreground: root.contentForeground
              fontFamily: root.contentFontFamily
              onClicked: root.setTab(modelData.id)
            }
          }
        }

        // ---- Which source to look at.
        Row {
          visible: root.tab !== "sources"
          spacing: Style.space(6)

          Repeater {
            model: [{ id: "", label: "All" }].concat(root.sources.filter(function(s) { return s.present }).map(function(s) {
              return { id: s.id, label: s.label }
            }))

            Button {
              required property var modelData
              text: modelData.label
              selected: root.sourceFilter === modelData.id
              bordered: true
              foreground: root.contentForeground
              fontFamily: root.contentFontFamily
              fontSize: Style.font.bodySmall
              verticalPadding: Style.space(3)
              onClicked: root.sourceFilter = modelData.id
            }
          }
        }

        // ---- Updates are applied per source: a system update on Arch has to be whole.
        Row {
          visible: root.tab === "updates" && root.listCurrent
          spacing: Style.space(8)

          Text {
            anchors.verticalCenter: parent.verticalCenter
            visible: root.updateTotal === 0
            textFormat: Text.PlainText
            text: root.hostWidget && root.hostWidget.loading ? "Checking for updates…" : "Everything is up to date."
            color: root.dim
            font.family: root.contentFontFamily
            font.pixelSize: Style.font.body
          }

          Repeater {
            model: root.sources.filter(function(s) { return (root.updateCounts[s.id] || 0) > 0 })

            Button {
              required property var modelData
              text: "Update " + modelData.label + " (" + root.updateCounts[modelData.id] + ")"
              bordered: true
              enabled: !root.busy
              opacity: enabled ? 1 : 0.4
              foreground: root.contentForeground
              fontFamily: root.contentFontFamily
              onClicked: root.hostWidget.runAction("update", modelData.id, "", "")
            }
          }
        }
      }

      // ---- Footer: source errors, or the hint.
      Text {
        id: footer
        anchors.bottom: parent.bottom
        anchors.left: parent.left
        anchors.right: parent.right
        height: Style.space(18)
        verticalAlignment: Text.AlignVCenter
        textFormat: Text.PlainText
        elide: Text.ElideRight
        readonly property string errorText: root.hostWidget && root.listCurrent
          ? Model.describeErrors(root.hostWidget.errors, root.hostWidget.sourceLabels) : ""
        text: errorText !== "" ? errorText : "Installs from the AUR and source changes open a terminal window"
        color: errorText !== "" ? Color.urgent : root.dim
        font.family: root.contentFontFamily
        font.pixelSize: Style.font.caption
      }

      // ---- The running or last task, with its output one click away.
      Rectangle {
        id: taskStrip
        visible: root.hostWidget !== null && root.hostWidget.taskTitle !== ""
        anchors.bottom: footer.top
        anchors.bottomMargin: Style.space(6)
        anchors.left: parent.left
        anchors.right: parent.right
        height: visible ? taskColumn.implicitHeight + Style.space(16) : 0
        radius: Style.cornerRadius
        color: Style.hoverFillFor(root.contentForeground, Color.accent)

        readonly property bool failed: root.hostWidget !== null && root.hostWidget.taskResult === "failed"
        readonly property var lines: root.hostWidget ? root.hostWidget.taskLines : []

        MouseArea {
          anchors.fill: parent
          cursorShape: Qt.PointingHandCursor
          onClicked: root.logExpanded = !root.logExpanded
        }

        Column {
          id: taskColumn
          anchors.left: parent.left
          anchors.right: dismiss.left
          anchors.verticalCenter: parent.verticalCenter
          anchors.leftMargin: Style.space(12)
          spacing: Style.space(4)

          Text {
            width: parent.width
            textFormat: Text.PlainText
            elide: Text.ElideRight
            text: (root.busy ? "󰑐  " : (taskStrip.failed ? "󰅙  " : "󰄬  ")) + root.hostWidget.taskTitle
              + (root.busy ? "…" : (taskStrip.failed ? " failed" : " done"))
            color: taskStrip.failed ? Color.urgent : root.contentForeground
            font.family: root.contentFontFamily
            font.pixelSize: Style.font.body
            font.bold: true
          }

          Text {
            width: parent.width
            visible: !root.logExpanded && taskStrip.lines.length > 0
            textFormat: Text.PlainText
            elide: Text.ElideRight
            text: taskStrip.lines.length > 0 ? taskStrip.lines[taskStrip.lines.length - 1] : ""
            color: root.dim
            font.family: root.contentFontFamily
            font.pixelSize: Style.font.caption
          }

          Text {
            width: parent.width
            visible: root.logExpanded
            textFormat: Text.PlainText
            wrapMode: Text.WrapAnywhere
            text: Model.lastLines(taskStrip.lines, 10).join("\n")
            color: root.dim
            font.family: root.contentFontFamily
            font.pixelSize: Style.font.caption
          }
        }

        Text {
          id: dismiss
          visible: !root.busy
          anchors.right: parent.right
          anchors.top: parent.top
          anchors.rightMargin: Style.space(12)
          anchors.topMargin: Style.space(8)
          text: "󰅖"
          color: dismissMouse.containsMouse ? root.contentForeground : root.dim
          font.family: root.contentFontFamily
          font.pixelSize: Style.font.body

          MouseArea {
            id: dismissMouse
            anchors.fill: parent
            anchors.margins: -Style.space(6)
            hoverEnabled: true
            cursorShape: Qt.PointingHandCursor
            onClicked: root.hostWidget.dismissTask()
          }
        }
      }

      // ---- Results.
      Item {
        id: body
        anchors.top: topColumn.bottom
        anchors.topMargin: Style.space(10)
        anchors.bottom: taskStrip.visible ? taskStrip.top : footer.top
        anchors.bottomMargin: Style.space(8)
        anchors.left: parent.left
        anchors.right: parent.right

        ListView {
          id: list
          visible: root.tab !== "sources"
          anchors.fill: parent
          clip: true
          boundsBehavior: Flickable.StopAtBounds
          spacing: Style.space(2)
          model: root.visibleItems

          delegate: Rectangle {
            required property var modelData
            required property int index
            readonly property var act: Model.rowAction(modelData, root.tab)
            readonly property string confirmId: modelData.source + ":" + modelData.id + ":" + act.kind
            readonly property bool confirming: root.confirmKey === confirmId

            width: list.width
            height: Style.space(54)
            radius: Style.cornerRadius
            color: rowHover.hovered ? Style.hoverFillFor(root.contentForeground, Color.accent) : "transparent"

            HoverHandler { id: rowHover }

            Rectangle {
              id: badge
              anchors.left: parent.left
              anchors.leftMargin: Style.space(8)
              anchors.verticalCenter: parent.verticalCenter
              width: Style.space(62)
              height: Style.space(20)
              radius: Style.cornerRadius
              color: "transparent"
              border.width: 1
              border.color: Qt.rgba(root.contentForeground.r, root.contentForeground.g, root.contentForeground.b, 0.35)

              Text {
                anchors.centerIn: parent
                textFormat: Text.PlainText
                text: root.labelFor(modelData.source)
                color: root.dim
                font.family: root.contentFontFamily
                font.pixelSize: Style.font.caption
              }
            }

            Column {
              anchors.left: badge.right
              anchors.leftMargin: Style.space(12)
              anchors.right: actionArea.left
              anchors.rightMargin: Style.space(12)
              anchors.verticalCenter: parent.verticalCenter
              spacing: Style.space(2)

              Row {
                spacing: Style.space(8)

                Text {
                  textFormat: Text.PlainText
                  text: modelData.name
                  color: root.contentForeground
                  font.family: root.contentFontFamily
                  font.pixelSize: Style.font.body
                  font.bold: true
                }

                Text {
                  textFormat: Text.PlainText
                  text: modelData.version
                  color: root.dim
                  font.family: root.contentFontFamily
                  font.pixelSize: Style.font.caption
                  anchors.baseline: parent.children[0].baseline
                }

                Text {
                  visible: modelData.installed && root.tab === "discover"
                  textFormat: Text.PlainText
                  text: "󰄬 installed"
                  color: Style.selectedStateColor(root.contentForeground, Color.accent)
                  font.family: root.contentFontFamily
                  font.pixelSize: Style.font.caption
                  anchors.baseline: parent.children[0].baseline
                }
              }

              Text {
                width: parent.width
                textFormat: Text.PlainText
                elide: Text.ElideRight
                text: modelData.description || modelData.id
                color: root.dim
                font.family: root.contentFontFamily
                font.pixelSize: Style.font.caption
              }
            }

            Item {
              id: actionArea
              anchors.right: parent.right
              anchors.rightMargin: Style.space(8)
              anchors.verticalCenter: parent.verticalCenter
              width: Style.space(130)
              height: Style.space(32)

              Text {
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                visible: act.kind === "none"
                textFormat: Text.PlainText
                text: act.label
                color: root.dim
                font.family: root.contentFontFamily
                font.pixelSize: Style.font.caption
              }

              Button {
                visible: act.kind !== "none"
                anchors.right: parent.right
                anchors.verticalCenter: parent.verticalCenter
                text: confirming ? "Confirm?" : act.label
                bordered: true
                enabled: !root.busy
                opacity: enabled ? 1 : 0.4
                foreground: act.kind === "remove" ? Color.urgent : root.contentForeground
                fontFamily: root.contentFontFamily
                onClicked: root.activate(modelData, act.kind)
              }
            }
          }

          Text {
            anchors.centerIn: parent
            width: parent.width - Style.space(60)
            horizontalAlignment: Text.AlignHCenter
            wrapMode: Text.WordWrap
            textFormat: Text.PlainText
            visible: root.visibleItems.length === 0
            text: {
              if (!root.hostWidget || root.sources.length === 0) return "Loading sources…"
              if (root.awaitingQuery) return "Type to search Arch, AUR, Flatpak and Snap"
              if (!root.listCurrent || root.hostWidget.loading) return root.tab === "discover" ? "Searching…" : "Loading…"
              return root.tab === "installed" ? "Nothing installed from here" : (root.tab === "updates" ? "" : "No matches")
            }
            color: root.dim
            font.family: root.contentFontFamily
            font.pixelSize: Style.font.body
          }
        }

        // ---- Sources: what exists, what can be switched on or off.
        Column {
          visible: root.tab === "sources"
          anchors.fill: parent
          spacing: Style.space(6)

          Repeater {
            model: root.sources

            Rectangle {
              required property var modelData
              readonly property bool hidden: root.hostWidget.hiddenSources.indexOf(modelData.id) !== -1

              width: parent.width
              height: Style.space(64)
              radius: Style.cornerRadius
              color: Style.normalFillFor(root.contentForeground, Color.accent)

              Column {
                anchors.left: parent.left
                anchors.leftMargin: Style.space(14)
                anchors.right: sourceButtons.left
                anchors.rightMargin: Style.space(12)
                anchors.verticalCenter: parent.verticalCenter
                spacing: Style.space(3)

                Text {
                  textFormat: Text.PlainText
                  text: modelData.label
                  color: root.contentForeground
                  font.family: root.contentFontFamily
                  font.pixelSize: Style.font.body
                  font.bold: true
                }

                Text {
                  width: parent.width
                  textFormat: Text.PlainText
                  elide: Text.ElideRight
                  text: modelData.note
                  color: root.dim
                  font.family: root.contentFontFamily
                  font.pixelSize: Style.font.caption
                }
              }

              Row {
                id: sourceButtons
                anchors.right: parent.right
                anchors.rightMargin: Style.space(12)
                anchors.verticalCenter: parent.verticalCenter
                spacing: Style.space(8)

                Button {
                  visible: modelData.present
                  text: hidden ? "Search here: off" : "Search here: on"
                  bordered: true
                  foreground: root.contentForeground
                  fontFamily: root.contentFontFamily
                  onClicked: root.hostWidget.setSourceHidden(modelData.id, !hidden)
                }

                Repeater {
                  model: modelData.actions

                  Button {
                    required property string modelData
                    readonly property string sourceId: parent.parent.modelData.id
                    readonly property bool confirming: root.confirmKey === "source:" + sourceId + ":" + modelData
                    text: confirming ? "Confirm?" : Model.actionLabel(modelData)
                    bordered: true
                    enabled: !root.busy
                    opacity: enabled ? 1 : 0.4
                    foreground: Model.isDestructive(modelData) ? Color.urgent : root.contentForeground
                    fontFamily: root.contentFontFamily
                    onClicked: root.activateSource(sourceId, modelData)
                  }
                }
              }
            }
          }
        }
      }
    }
  }
}
