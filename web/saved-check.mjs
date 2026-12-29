// Render the actual saved panel with an injected first state and stale parent counts.
import { transformSync } from "esbuild"
import assert from "node:assert/strict"
import { readFileSync } from "node:fs"
import { createRequire } from "node:module"
import { renderToStaticMarkup } from "react-dom/server"
import { createElement } from "react"
const load = createRequire(import.meta.url)
const lang = {}
Function(
  "require",
  "module",
  transformSync(readFileSync(new URL("./src/locale.tsx", import.meta.url), "utf8"), {
    loader: "tsx",
    format: "cjs",
    jsx: "automatic",
  }).code,
)(load, lang)
for (const [key, forms] of Object.entries(lang.exports.messages)) {
  assert.equal(forms.length, 2)
  for (const form of forms) {
    assert.ok(form.trim())
    assert.deepEqual(form.match(/\{\w+\}/g), key.match(/\{\w+\}/g))
  }
}
console.log("Message keys checked:", Object.keys(lang.exports.messages).length)
const js = transformSync(readFileSync(new URL("./src/SavedPanel.tsx", import.meta.url), "utf8"), {
  loader: "tsx",
  format: "cjs",
  jsx: "automatic",
}).code
function render(parent, current, coverage) {
  const state = {
    enabled: true,
    current_count: current,
    coverage,
    epoch: 1,
    published: coverage,
    state: "idle",
  }
  const module = {}
  let first = true
  Function(
    "require",
    "module",
    js,
  )(
    (id) =>
      id === "react"
        ? {
            ...load(id),
            useState: (initial) => {
              if (first) {
                first = false
                return [state]
              }
              return [initial]
            },
          }
        : id === "./api"
          ? {}
          : id === "./locale"
            ? lang.exports
            : load(id),
    module,
  )
  return renderToStaticMarkup(
    createElement(module.exports.SavedPanel, { count: parent, session: {} }),
  )
}
const checks = [
  [1, 2, 2],
  [0, 1, 0],
  [0, 1, 1],
  [2, 1, 1],
  [1, 0, 0],
  [1, 1, 0],
]
const errors = []
for (const [parent, current, coverage] of checks) {
  const html = render(parent, current, coverage)
  if (!html.includes(coverage + " of " + current + " files covered"))
    errors.push("coverage " + parent + "->" + current)
  if (/<button[^>]*disabled[^>]*>Create saved index/.test(html) !== (current === 0))
    errors.push("create " + parent + "->" + current)
}
assert.deepEqual(errors, [])
console.log("Saved panel coverage and create controls checked for six transitions")
