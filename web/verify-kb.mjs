// Run exclusively against generated fixtures. Emit no DOM text or credentials.
import assert from "node:assert/strict"
import { mkdir, writeFile, readFile } from "node:fs/promises"
import { chromium } from "playwright-core"

let browser
let stage = "startup"
try {
  const input = JSON.parse(Buffer.concat(await Array.fromAsync(process.stdin)))
  const { mode, password, operator, files } = input
  const shots = "../artifacts/ui/"
  const label = "Orchard Atlas"
  const origin = "http://127.0.0.1:" + Number(input.port)
  await mkdir(shots, { recursive: true })
  browser = await chromium.launch({
    channel: "chrome",
    headless: true,
    chromiumSandbox: true,
  })
  const page = await browser.newPage({
    viewport: { width: 1440, height: 960 },
  })
  page.setDefaultTimeout(12000)
  const issues = []
  page.on("pageerror", () => issues.push("page"))
  await page.route("**/*", (route) => {
    const req = route.request()
    if (new URL(req.url()).origin !== origin || req.postData()?.includes(operator)) {
      issues.push("boundary")
      return route.abort()
    }
    return route.continue()
  })
  const button = (name) => page.getByRole("button", { name, exact: true })
  const visible = (loc) => loc.waitFor({ state: "visible" })
  const layout = async () =>
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
  const shot = async (name) => {
    await layout()
    assert.equal(await page.locator("input[type=password]").count(), 0)
    assert.ok(
      (await page.locator("nav button").allTextContents()).every((t) =>
        ["Enterprise Confluence Sample", "BEIR SciFact", "Orchard Lab", label].some(
          (n) => t.startsWith(n) && /^[0-9,]+ documents$/.test(t.slice(n.length)),
        ),
      ),
    )
    await page.screenshot({ path: shots + name + ".png" })
  }
  stage = "sign in"
  await page.goto(origin)
  await page.getByLabel("Local access key").fill(password)
  const list = page.waitForResponse((r) => r.url() === origin + "/api/v1/corpora")
  await button("Sign in").click()
  const all = await (await list).json()
  const existing = all.filter((c) => c.name === label)
  if (mode === "create") assert.equal(existing.length, 0)
  else {
    assert.equal(existing.length, 1)
    assert.equal(existing[0].kind, "knowledge_base")
    assert.equal(existing[0].id, input.corpus)
    await page.getByRole("button", { name: /Orchard Atlas/ }).click()
    await visible(page.getByRole("heading", { name: label, exact: true }))
  }
  stage = "unlock"
  await button("Manage files").click()
  await page.getByLabel("Operator key").fill(password)
  await button("Unlock tools").click()
  await visible(page.getByRole("alert"))
  await page.getByLabel("Operator key").fill(operator)
  await button("Unlock tools").click()
  const target = page.getByLabel("Destination")
  await visible(target)
  assert.equal(
    await target.locator("option").count(),
    all.filter((c) => c.kind === "knowledge_base").length + 1,
  )
  if (mode === "create") {
    stage = "create"
    await page.getByLabel("Knowledge base name").fill(label)
    await button("Create knowledge base").click()
    await visible(page.getByText(/Knowledge base created/))
    const id = await target.inputValue()
    assert.match(id, /^[0-9a-f-]{36}$/)
    await writeFile(shots + "synthetic-corpus", id, { flag: "wx" })
  } else assert.equal(await target.inputValue(), input.corpus)
  if (mode !== "inspect") {
    stage = "file picker"
    const samples = Object.entries(files).map(([name, f]) => ({
      name,
      mimeType: "application/octet-stream",
      buffer: Buffer.from(f.data, "base64"),
    }))
    samples.push({
      name: "Damaged.pdf",
      mimeType: "application/pdf",
      buffer: Buffer.from("bad"),
    })
    await page.locator("input[type=file]").setInputFiles(samples)
    stage = "mixed import"
    await button("Import 8 files").click()
    await page.getByText("7 accepted · 1 failed").waitFor({ timeout: 670000 })
    await visible(page.locator("li").first().getByText("Damaged.pdf"))
    await shot("import")
    if (mode === "replay") {
      assert.equal(await page.getByText("Unchanged · v1", { exact: true }).count(), 7)
      await button("Back to library").click()
      console.log("Seven unchanged, one rejection. No new publication.")
    } else {
      stage = "publish"
      await button("Publish FTS").click()
      await page.getByText("Published · 7 indexed").waitFor({ timeout: 670000 })
      await button("Search knowledge base").click()
      console.log("Created or resumed synthetic workspace, seven accepted, one rejected, published")
    }
  } else await button("Close tools").click()
  stage = "search"
  await visible(page.getByRole("heading", { name: label, exact: true }))
  await visible(page.getByText("100%", { exact: true }))
  const box = page.getByRole("searchbox")
  if (input.bm25) {
    await page.getByLabel("Method", { exact: true }).selectOption("bm25-en-v1")
  }
  await box.fill("orchard")
  await box.press("Enter")
  const hits = page.locator(".hit")
  await visible(hits.nth(6))
  assert.equal(await hits.count(), 7)
  if (input.bm25) await visible(page.getByRole("heading", { name: "BM25 results" }))
  for (const hit of await hits.all()) {
    const file = files[(await hit.locator("small").innerText()).split(" · ")[0]]
    assert.ok(file)
    assert.equal(await hit.locator("strong").innerText(), file.title || "Untitled document")
    assert.equal(await hit.locator(".hitText > span").textContent(), file.body)
  }
  await shot(input.bm25 ? "orchard-bm25" : "orchard")
  stage = "PDF page"
  await hits.filter({ hasText: "Field guide.pdf" }).click()
  const article = page.locator("dialog article")
  await visible(article)
  assert.match(await article.innerText(), /spring planting/)
  await button("Next PDF page").click()
  assert.match(await article.innerText(), /irrigation/)
  assert.doesNotMatch(await article.innerText(), /spring planting/)
  await shot(input.bm25 ? "page-bm25" : "page")
  stage = "attachment"
  const pending = page.waitForEvent("download")
  await button("Download original").click()
  const download = await pending
  assert.equal(download.suggestedFilename(), "original.download")
  assert.equal(
    (await readFile(await download.path())).toString("base64"),
    files["Field guide.pdf"].data,
  )
  await button("Close document").click()
  stage = "mobile and Unicode"
  await page.setViewportSize({ width: 390, height: 844 })
  await hits.filter({ hasText: "Observations.docx" }).click()
  assert.equal(await article.textContent(), files["Observations.docx"].body)
  await layout()
  await button("Close document").click()
  await button("Manage files").click()
  await visible(page.getByLabel("Operator key"))
  await layout()
  await button("Close tools").click()
  await button("Sign out").click()
  await visible(page.getByLabel("Local access key"))
  assert.ok(await page.evaluate(() => !localStorage.length && !sessionStorage.length))
  assert.equal(issues.length, 0)
  console.log(
    "Chrome",
    browser.version(),
    "real search, seven matches, PDF positions and bytes, Unicode, origin, relock and logout passed",
  )
} catch {
  console.error("Knowledge browser check stopped at", stage)
  process.exitCode = 1
} finally {
  await browser?.close()
}
