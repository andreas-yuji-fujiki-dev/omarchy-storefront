// Run with: node test/model.test.js
const assert = require("assert")
const M = require("../Model.js")

const items = [
  { source: "pacman", id: "firefox", name: "firefox", description: "Fast browser", installed: false },
  { source: "pacman", id: "bash", name: "bash", description: "Shell", installed: true, protected: true },
  { source: "aur", id: "spotify", name: "spotify", description: "Music", installed: true },
  { source: "flatpak", id: "org.mozilla.firefox", name: "Firefox", description: "", installed: false }
]

// filtering
assert.strictEqual(M.filterItems(items, "", "").length, 4)
assert.deepStrictEqual(M.filterItems(items, "pacman", "").map(i => i.id), ["firefox", "bash"])
assert.deepStrictEqual(M.filterItems(items, "", "FIREFOX").map(i => i.id), ["firefox", "org.mozilla.firefox"])
assert.deepStrictEqual(M.filterItems(items, "aur", "music").map(i => i.id), ["spotify"], "matches description")
assert.strictEqual(M.filterItems(items, "snap", "").length, 0)
assert.deepStrictEqual(M.countBySource(items), { pacman: 2, aur: 1, flatpak: 1 })

// row actions
assert.strictEqual(M.rowAction(items[0], "discover").kind, "install")
assert.strictEqual(M.rowAction(items[2], "discover").kind, "remove")
assert.strictEqual(M.rowAction(items[2], "installed").kind, "remove")
assert.deepStrictEqual(M.rowAction(items[1], "installed"), { kind: "none", label: "System package" })
assert.strictEqual(M.rowAction(items[0], "updates").kind, "none")

// destructive actions need a second click, the rest do not
for (const a of ["remove", "source-remove", "source-disable"]) assert(M.isDestructive(a), a)
for (const a of ["install", "update", "source-install", "source-enable"]) assert(!M.isDestructive(a), a)

// labels
assert.strictEqual(M.taskTitle("install", "Arch", "firefox"), "Installing firefox")
assert.strictEqual(M.taskTitle("update", "Flatpak", ""), "Updating Flatpak")
assert.strictEqual(M.taskTitle("source-enable", "Snap", ""), "Enabling Snap")
assert.strictEqual(M.actionLabel("source-install"), "Install support")

// which sources get queried
const states = [
  { id: "pacman", present: true, enabled: true },
  { id: "aur", present: true, enabled: true },
  { id: "flatpak", present: true, enabled: false },
  { id: "snap", present: false, enabled: false }
]
assert.deepStrictEqual(M.usableSources(states, [], "search"), ["pacman", "aur"], "disabled and missing are skipped")
assert.deepStrictEqual(M.usableSources(states, ["aur"], "search"), ["pacman"], "user-hidden is skipped")
assert.deepStrictEqual(M.usableSources(states, [], "installed"), ["pacman", "aur", "flatpak"], "installed ignores 'enabled'")
states[3] = { id: "snap", present: true, enabled: false }
assert(!M.usableSources(states, [], "installed").includes("snap"), "snap needs snapd running")

// backend output
assert.deepStrictEqual(M.parseResult('{"items":[{"id":"a"}],"errors":{"snap":"down"}}'),
  { ok: true, items: [{ id: "a" }], errors: { snap: "down" } })
assert.strictEqual(M.parseResult("").ok, false)
assert.strictEqual(M.parseResult("{not json").ok, false)
assert.deepStrictEqual(M.parseResult('{"items":"x"}').items, [])

assert.deepStrictEqual(M.lastLines(["a", "b", "c"], 2), ["b", "c"])
assert.deepStrictEqual(M.lastLines(["a"], 5), ["a"])
assert.strictEqual(M.describeErrors({ aur: "timeout" }, { aur: "AUR" }), "AUR: timeout")

console.log("model ok")
