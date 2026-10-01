// Pure helpers for Storefront: filtering, counting and deciding which action a
// row offers. Nothing here touches Qt, so it is tested under node
// (test/model.test.js).

var SOURCE_ORDER = ["pacman", "aur", "flatpak", "snap"]

var ACTION_LABELS = {
  "install": "Install",
  "remove": "Remove",
  "update": "Update",
  "source-install": "Install support",
  "source-remove": "Remove support",
  "source-enable": "Enable",
  "source-disable": "Disable"
}

var ACTION_VERBS = {
  "install": "Installing",
  "remove": "Removing",
  "update": "Updating",
  "source-install": "Installing support for",
  "source-remove": "Removing support for",
  "source-enable": "Enabling",
  "source-disable": "Disabling"
}

// Actions that take something away, so they ask for a second click first.
var DESTRUCTIVE = { "remove": true, "source-remove": true, "source-disable": true }

function parseResult(text) {
  try {
    var data = JSON.parse(text)
    return {
      ok: true,
      items: Array.isArray(data.items) ? data.items : [],
      errors: data.errors && typeof data.errors === "object" ? data.errors : {}
    }
  } catch (error) {
    return { ok: false, items: [], errors: {} }
  }
}

function matchesText(entry, text) {
  var q = String(text || "").trim().toLowerCase()
  if (q === "") return true
  return String(entry.name).toLowerCase().indexOf(q) !== -1 ||
    String(entry.id).toLowerCase().indexOf(q) !== -1 ||
    String(entry.description || "").toLowerCase().indexOf(q) !== -1
}

// sourceFilter "" means every source. text filters locally, which is what the
// Installed and Updates tabs use; Discover has already been searched upstream.
function filterItems(items, sourceFilter, text) {
  var out = []
  for (var i = 0; i < items.length; i++) {
    var entry = items[i]
    if (sourceFilter !== "" && entry.source !== sourceFilter) continue
    if (!matchesText(entry, text)) continue
    out.push(entry)
  }
  return out
}

function countBySource(items) {
  var counts = {}
  for (var i = 0; i < items.length; i++)
    counts[items[i].source] = (counts[items[i].source] || 0) + 1
  return counts
}

// What a row offers. kind "none" with a label is a status shown instead of a button.
function rowAction(entry, tab) {
  if (tab === "updates") return { kind: "none", label: "" }
  if (entry.installed) {
    if (entry.protected) return { kind: "none", label: "System package" }
    return { kind: "remove", label: ACTION_LABELS.remove }
  }
  return { kind: "install", label: ACTION_LABELS.install }
}

function isDestructive(action) {
  return DESTRUCTIVE[action] === true
}

function actionLabel(action) {
  return ACTION_LABELS[action] || action
}

// "Installing firefox", "Updating Flatpak", "Enabling Snap".
function taskTitle(action, sourceLabel, ident) {
  var verb = ACTION_VERBS[action] || action
  if (action.indexOf("source-") === 0) return verb + " " + sourceLabel
  return verb + " " + (ident || sourceLabel)
}

// Sources a search may use: present, switched on in the backend, and not turned
// off by the user. Installed/updates ignore "enabled" except for snap, which
// needs snapd running to answer at all.
function usableSources(states, hidden, kind) {
  var out = []
  for (var i = 0; i < states.length; i++) {
    var s = states[i]
    if (!s.present || hidden.indexOf(s.id) !== -1) continue
    if (kind === "search" ? !s.enabled : (s.id === "snap" && !s.enabled)) continue
    out.push(s.id)
  }
  return out
}

function lastLines(lines, count) {
  return lines.slice(Math.max(0, lines.length - count))
}

function describeErrors(errors, labels) {
  var parts = []
  for (var id in errors) parts.push((labels[id] || id) + ": " + errors[id])
  return parts.join("   ")
}

if (typeof module !== "undefined") {
  module.exports = {
    SOURCE_ORDER: SOURCE_ORDER,
    parseResult: parseResult,
    filterItems: filterItems,
    countBySource: countBySource,
    rowAction: rowAction,
    isDestructive: isDestructive,
    actionLabel: actionLabel,
    taskTitle: taskTitle,
    usableSources: usableSources,
    lastLines: lastLines,
    describeErrors: describeErrors
  }
}
