// Real local Chrome. Never log DOM text, credentials, URLs or failure traces.
import assert from "node:assert/strict"
import { mkdir } from "node:fs/promises"
import { chromium } from "playwright-core"

let browser
let stage = "startup"
try {
  const input = await Array.fromAsync(process.stdin)
  const { password, port, both } = JSON.parse(Buffer.concat(input))
  const origin = "http://127.0.0.1:" + Number(port)
  browser = await chromium.launch({
    channel: "chrome",
    headless: true,
    chromiumSandbox: true,
  })
  const page = await browser.newPage({
    viewport: { width: 1440, height: 900 },
  })
  page.setDefaultTimeout(8000)
  const issues = []
  page.on("pageerror", () => issues.push("error"))
  await page.route("**/*", (route) => {
    if (new URL(route.request().url()).origin !== origin) {
      issues.push("external request")
      return route.abort()
    }
    return route.continue()
  })
  const visible = async (loc) => loc.waitFor({ state: "visible" })
  const button = (name) => page.getByRole("button", { name })
  const layout = async () =>
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  const shots = "../artifacts/ui"
  await mkdir(shots, { recursive: true })
  stage = "sign in"
  await page.goto(origin)
  const key = page.getByLabel("Local access key")
  await visible(key)
  assert.equal(await key.inputValue(), "")
  await page.screenshot({ path: shots + "/signin.png" })
  await key.fill("invalid")
  await button("Sign in").click()
  await visible(page.getByRole("alert"))
  await key.fill(password)
  await button("Sign in").click()
  const corpora = ["Enterprise Confluence Sample", "BEIR SciFact"]
  const box = page.getByRole("searchbox")
  const method = page.getByLabel("Method", { exact: true })
  for (const [index, name] of corpora.entries()) {
    stage = "select " + index
    await button(new RegExp(name)).click()
    await visible(page.getByRole("heading", { name, exact: true }))
    await visible(page.getByText("100%", { exact: true }))
    await layout()
    if (index === 1 && (await page.locator("nav button").count()) === 2) {
      // Never capture results or an open document.
      assert.equal(await page.locator(".hit, dialog, input[type=password]").count(), 0)
      assert.equal(await box.inputValue(), "")
      await page.screenshot({ path: shots + "/library.png" })
    }
    stage = "default method " + index
    assert.equal(await method.inputValue(), "fts-en-or-v1")
    stage = "search controls " + index
    await page.getByLabel("Per page").selectOption("5")
    await box.fill(index ? "protein" : "project")
    await box.press("Enter")
    stage = "first results " + index
    const hits = page.locator(".hit")
    await visible(hits.nth(4))
    assert.ok(await hits.first().locator(".score").isVisible())
    await layout()
    stage = "detail " + index
    await hits.first().click()
    await visible(page.locator("dialog article"))
    assert.ok((await page.locator("dialog article").innerText()).length > 0)
    await button("Close document").click()
    stage = "pagination " + index
    await button("Next").click()
    await visible(page.getByText(/^Page 2 ·/))
    stage = "previous " + index
    await button("Previous").click()
    await visible(page.getByText(/^Page 1 ·/))
    if (both) {
      stage = "BM25 switch " + index
      await method.selectOption("bm25-en-v1")
      assert.equal(await hits.count(), 0)
      assert.equal(await box.inputValue(), index ? "protein" : "project")
      const response = page.waitForResponse((r) => r.url() === origin + "/api/v1/search")
      await box.press("Enter")
      const ranked = await (await response).json()
      assert.equal(ranked.profile, "bm25-en-v1")
      await visible(hits.nth(4))
      assert.equal(
        await hits.first().locator(".score").innerText(),
        "Score " + ranked.hits[0].score.toPrecision(4),
      )
      await visible(page.getByRole("heading", { name: "BM25 results" }))
      await hits.first().click()
      await visible(page.locator("dialog article"))
      await button("Close document").click()
      await button("Next").click()
      await visible(page.getByText(/^Page 2 ·/))
      await method.selectOption("fts-en-or-v1")
      assert.equal(await hits.count(), 0)
      await box.press("Enter")
      await visible(page.getByText(/^Page 1 ·/))
      await visible(page.getByRole("heading", { name: "Full-text results" }))
      console.log(name, "BM25 score, document, paging and reset to FTS passed")
    }
    stage = "empty " + index
    await box.fill("qqqsyntheticabsent")
    await box.press("Enter")
    await visible(page.getByText("No matches"))
    console.log(name, "real search, details, pagination and empty results passed")
  }
  stage = "mobile"
  await page.setViewportSize({ width: 390, height: 844 })
  await button("Refresh").click()
  await visible(page.getByText("100%", { exact: true }))
  await layout()
  if ((await page.locator("nav button").count()) === 2) {
    assert.equal(await box.inputValue(), "")
    await page.screenshot({ path: shots + "/mobile.png" })
  }
  await button("Protein").click()
  await visible(page.locator(".hit").first())
  await layout()
  if (both) {
    await method.selectOption("bm25-en-v1")
    await box.press("Enter")
    await visible(page.getByRole("heading", { name: "BM25 results" }))
    await layout()
  }
  stage = "sign out"
  await button("Sign out").click()
  await visible(key)
  assert.ok(await page.evaluate(() => !localStorage.length && !sessionStorage.length))
  assert.equal(issues.length, 0)
  console.log("Chrome", browser.version(), "mobile, origin, sign-in and logout passed")
} catch {
  console.error("Browser qualification stopped during", stage)
  process.exitCode = 1
} finally {
  await browser?.close()
}
