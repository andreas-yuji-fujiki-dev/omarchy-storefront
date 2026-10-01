import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Ui
import "Model.js" as Model

// Bar button for the app store, and the owner of its state: which sources
// exist, the list on screen, and the one task that may run at a time. The
// panel is only the view over it.
//
// All package work happens in backend.py; this file never builds a command
// from user text, it only passes names as separate arguments.
BarWidget {
  id: root
  moduleName: "io.github.andreas.storefront"

  readonly property string backendPath: Qt.resolvedUrl("backend.py").toString().replace(/^file:\/\//, "")
  readonly property var sourceLabels: ({ pacman: "Arch", aur: "AUR", flatpak: "Flatpak", snap: "Snap" })

  // ---- Sources and the user's own "don't search here" switches.
  property var sources: []
  readonly property var hiddenSources: {
    var value = setting("hiddenSources", [])
    return Array.isArray(value) ? value : []
  }

  // ---- The list on screen. kind is what was last asked for.
  property string listKind: ""
  property var items: []
  property var errors: ({})
  property bool loading: false
  property var wantedRequest: null

  // ---- The single running task.
  property bool taskRunning: false
  property string taskTitle: ""
  property var taskLines: []
  property string taskResult: ""      // "", "ok" or "failed"

  signal taskFinished(bool ok)

  function isHidden(id) { return hiddenSources.indexOf(id) !== -1 }

  function setSourceHidden(id, hidden) {
    var next = []
    for (var i = 0; i < hiddenSources.length; i++) if (hiddenSources[i] !== id) next.push(hiddenSources[i])
    if (hidden) next.push(id)
    persistSettings({ hiddenSources: next })
  }

  function persistSettings(values) {
    var entry = { id: root.moduleName }
    for (var existing in root.settings) if (existing !== "id") entry[existing] = root.settings[existing]
    for (var key in values) entry[key] = values[key]

    root.settings = entry
    if (root.bar && root.bar.shell && typeof root.bar.shell.updateEntryInline === "function")
      root.bar.shell.updateEntryInline(root.moduleName, entry)
  }

  // ---- Reading: sources, search, installed, updates.
  function loadSources() {
    if (!sourcesProcess.running) sourcesProcess.running = true
  }

  // kind: "search" | "installed" | "updates". Starting a new request replaces
  // the one in flight, so a slow search never overwrites a newer answer.
  function request(kind, query) {
    var ids = Model.usableSources(sources, hiddenSources, kind === "search" ? "search" : "list")
    if (ids.length === 0) {
      items = []
      errors = {}
      listKind = kind
      loading = false
      return
    }
    wantedRequest = { kind: kind, sources: ids, query: String(query || "") }
    loading = true
    if (listProcess.running) listProcess.running = false
    else startWanted()
  }

  function startWanted() {
    var wanted = wantedRequest
    if (!wanted) return
    wantedRequest = null
    var command = [backendPath, wanted.kind, wanted.sources.join(",")]
    if (wanted.kind === "search") command.push(wanted.query)
    listProcess.activeKind = wanted.kind
    listProcess.command = command
    listProcess.running = true
  }

  function applyList(kind, text) {
    if (wantedRequest) return
    var result = Model.parseResult(text)
    if (!result.ok) return
    listKind = kind
    items = result.items
    errors = result.errors
  }

  // ---- Doing: install, remove, update and source management.
  function runAction(action, source, ident, remote) {
    if (taskRunning) return
    var command = [backendPath, "run", action, source]
    if (ident) command.push(ident)
    if (remote) command.push("--remote", remote)
    taskTitle = Model.taskTitle(action, sourceLabels[source] || source, ident)
    taskLines = []
    taskResult = ""
    taskRunning = true
    taskProcess.command = command
    taskProcess.running = true
  }

  function appendLog(line) {
    var text = String(line).replace(/\x1b\[[0-9;?]*[A-Za-z]/g, "")
    if (text.trim() === "") return
    var next = taskLines.concat([text])
    taskLines = next.length > 300 ? next.slice(next.length - 300) : next
  }

  function dismissTask() {
    if (!taskRunning) {
      taskResult = ""
      taskTitle = ""
      taskLines = []
    }
  }

  // ---- Popup host. Shape contract for shell.summon/hide/toggle routing:
  //      Bar.findPanelWidget requires open/close/opened on the widget root.
  readonly property bool opened: panelLoader.item ? panelLoader.item.opened === true : false

  function open() {
    if (panelLoader.item) panelLoader.item.open()
  }

  function close() {
    if (panelLoader.item) panelLoader.item.close()
  }

  function togglePanel() {
    if (opened) close()
    else open()
  }

  readonly property bool popoutSwitchClosing: panelLoader.item ? panelLoader.item.popoutSwitchClosing === true : false

  function closeForPopoutSwitch() {
    if (panelLoader.item) panelLoader.item.closeForPopoutSwitch()
  }

  function injectPanel() {
    var target = panelLoader.item
    if (!target) return
    if ("bar" in target) target.bar = root.bar
    if ("settings" in target) target.settings = root.settings
    if ("anchorItem" in target) target.anchorItem = button
    if ("hostWidget" in target) target.hostWidget = root
  }

  implicitWidth: button.implicitWidth
  implicitHeight: button.implicitHeight

  onBarChanged: injectPanel()
  onSettingsChanged: injectPanel()

  Process {
    id: sourcesProcess
    command: [root.backendPath, "sources"]
    stdout: StdioCollector {
      onStreamFinished: {
        var result = Model.parseResult(text)
        if (result.ok) root.sources = result.items
      }
    }
  }

  Process {
    id: listProcess
    property string activeKind: ""
    stdout: StdioCollector {
      onStreamFinished: root.applyList(listProcess.activeKind, text)
    }
    onExited: {
      if (root.wantedRequest) root.startWanted()
      else root.loading = false
    }
  }

  Process {
    id: taskProcess
    stdout: SplitParser { onRead: function(line) { root.appendLog(line) } }
    stderr: SplitParser { onRead: function(line) { root.appendLog(line) } }
    onExited: function(exitCode) {
      root.taskRunning = false
      root.taskResult = exitCode === 0 ? "ok" : "failed"
      root.loadSources()
      root.taskFinished(exitCode === 0)
    }
  }

  Loader {
    id: panelLoader
    active: true
    source: Qt.resolvedUrl("Panel.qml")
    visible: false
    onLoaded: {
      root.injectPanel()
      Qt.callLater(root.injectPanel)
    }
  }

  IpcHandler {
    target: "io.github.andreas.storefront"

    function open(): void { root.open() }
    function close(): void { root.close() }
    function show(): void { root.open() }
    function hide(): void { root.close() }
    function toggle(): void { root.togglePanel() }
    function search(query: string): void {
      root.open()
      if (panelLoader.item && panelLoader.item.searchFor) panelLoader.item.searchFor(query)
    }
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: "󰏖"
    hasVisualContent: true
    active: root.opened
    useActiveColor: false
    tooltipText: root.taskRunning ? root.taskTitle + "…" : "Storefront"
    horizontalMargin: 8.75
    verticalPadding: 8.75

    onPressed: function(b) {
      if (b === Qt.LeftButton) root.togglePanel()
    }
  }
}
