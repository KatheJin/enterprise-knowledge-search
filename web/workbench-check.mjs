// Generated samples only. In live mode the test fixture owns a fresh loopback socket.
import { chromium } from "playwright-core"
import { randomBytes, randomUUID } from "node:crypto"
import { readFile, writeFile } from "node:fs/promises"
import assert from "node:assert/strict"
import { join } from "node:path"
import { fileURLToPath } from "node:url"

let browser,
  stage = "Chrome launch"
const live = process.argv.includes("--live")
const secret = () => randomBytes(32).toString("hex")
const input = live
  ? JSON.parse(
      await new Promise((resolve) => {
        let raw = ""
        process.stdin.setEncoding("utf8")
        process.stdin.on("data", (s) => (raw += s))
        process.stdin.on("end", () => resolve(raw))
      }),
    )
  : { password: secret(), operator: secret(), port: 40883 }
const origin = "http://127.0.0.1:" + Number(input.port)
const names = [
  "Field guide.pdf",
  "Trees.xlsx",
  "Plots.csv",
  "Observations.docx",
  "Schedule.md",
  "Checklist.html",
  "Notes.txt",
]
const label = "Orchard Lab"
const files = names.map((name) => ({
  name,
  mimeType: "application/octet-stream",
  buffer: live ? Buffer.from(input.files[name], "base64") : Buffer.from("sample"),
}))
const failed = { ...files[0], name: "Damaged.pdf", buffer: Buffer.from("invalid") }
const sample = (name, text) => ({ ...failed, name, buffer: Buffer.from(text) })
const control = {
  fail: false,
  lost: false,
  delay: false,
  upload: 0,
  commands: [],
  searchDelay: false,
  deny: false,
}
const summary = {
  id: randomUUID(),
  name: label,
  kind: "knowledge_base",
  documents: 0,
  covered: 0,
  epoch: 0,
  state: "unbuilt",
  bm_state: "unbuilt",
  bm_epoch: 0,
  can_build_bm25: false,
  fresh: false,
  searchable: false,
}
let created = false
const entries = new Map()
let guard = secret()
async function simulate(route, url) {
  const req = route.request()
  const path = url.pathname
  if (!path.startsWith("/api/")) {
    const asset = {
      "/": "index.html",
      "/assets/main.js": "dist/main.js",
      "/assets/main.css": "dist/main.css",
    }[path]
    if (!asset) return route.fulfill({ status: 404 })
    return route.fulfill({ path: fileURLToPath(new URL(asset, import.meta.url)) })
  }
  const send = (json) => route.fulfill({ json })
  const error = (status) => route.fulfill({ status, json: {} })
  const data = req.postDataJSON() ?? {}
  if (path.endsWith("/session"))
    return send({ token: secret(), expires_in: 1800, challenge: secret() })
  if (control.expire) return error(401)
  if (control.down) return error(503)
  if (path.endsWith("/corpora")) return send(created ? [summary] : [])
  if (path.endsWith("/workspace")) {
    if (data.action === "saved") {
      if (control.lostIndex) {
        control.lostIndex=false
        control.pendingBuild=randomUUID()
        return route.abort()
      }
      return send({status:"failed"})
    }
    if (data.action === "unlock") return control.reject ? error(403) : send({ status: "unlocked" })
    if (data.action === "create") {
      created = true
      return send({ corpus: summary.id, status: "created" })
    }
    if (data.action === "upload") {
      if (data.guard !== guard) return error(409)
      control.upload++
      if (control.delay) await new Promise((resolve) => setTimeout(resolve, 600))
      if (data.name === "Damaged.pdf") return send({ status: "failed", error: "invalid_pdf" })
      const old = entries.get(data.name)
      if (old?.data === data.data) return send({ status: "unchanged", revision: old.revision })
      const revision = (old?.revision ?? 0) + 1
      entries.set(data.name, {
        document_id: old?.document_id ?? randomUUID(),
        version_id: randomUUID(),
        guard,
        name: data.name,
        data: data.data,
        revision,
        at_root: true,
        fts: false,
      })
      if (control.lost) {
        control.lost = false
        return route.abort()
      }
      return send({ status: "saved", revision })
    }
    if (data.action === "remove") {
      if (data.guard !== guard) return error(409)
      for (const [k, v] of entries) if (v.version_id === data.expected) entries.delete(k)
      guard = secret()
      for (const v of entries.values()) v.guard = guard
      return send({ status: "removed" })
    }
    if (data.action === "publish_bm25" &&
        (control.fail || data.fts_epoch !== summary.epoch || data.bm_epoch !== summary.bm_epoch))
      return send({ status: "failed" })
    const fts = data.action === "publish"
    if (fts && control.changed)
      return send({ status: "published", documents: entries.size, epoch: summary.epoch + 1 })
    if (fts) for (const v of entries.values()) v.fts = true
    else for (const v of entries.values()) v.bm25 = true
    return send({
      status: "published",
      documents: entries.size,
      epoch: fts ? ++summary.epoch : ++summary.bm_epoch,
    })
  }
  const rows = [...entries.values()]
  summary.documents = rows.length
  summary.covered = rows.filter((v) => v.fts).length
  summary.searchable = !!summary.covered
  summary.fresh = summary.can_build_bm25 = !!rows.length && rows.every((v) => v.fts)
  summary.state = !summary.epoch ? "unbuilt" : summary.fresh ? "ready" : "stale"
  summary.bm_state = !summary.bm_epoch ? "unbuilt" : rows.every((v) => v.bm25) ? "ready" : "stale"
  if (path.endsWith("/index-status")) return send(summary)
  if (path.endsWith("/saved")) {
    if (control.lateIndex) await new Promise(resolve=>setTimeout(resolve,450))
    return send({enabled:true,state:control.pendingBuild?"queued":"idle",epoch:0,serial:1,
      current_count:rows.length,published:0,coverage:0,stamp:guard,candidate:control.pendingBuild??null,total:rows.length,
      chunks:0,processed:0,reused:0})
  }
  if (path.endsWith("/review")) return send({ guard, items: data.names.map((n) => entries.get(n) ?? null) })
  if (path.endsWith("/files")) {
    const items = rows.filter((v) => v.name.includes(data.name))
    const offset = Number(data.cursor ?? 0)
    return send({
      items: items.slice(offset, offset + 8),
      cursor: items.length > offset + 8 ? String(offset + 8) : null,
    })
  }
  if (path.endsWith("/profiles")) return send(["fts-en-or-v1", "bm25-en-v1"])
  if (path.endsWith("/passages")) return send({ semantic: true, generate: true })
  const first = entries.get(names[0])
  const body = "😀 spring planting\n\nirrigation <script>bad()</script>"
  const at = Array.from(body.split("irrigation")[0]).length
  const hit = {
    ...first,
    title: "Field guide",
    source_locator: names[0],
    excerpt: body,
    score: 1,
    literal: { page: 2, start: at, end: at + 10, offset: at },
  }
  if(path.endsWith("/compare")){
    control.compareCount=(control.compareCount??0)+1
    if(control.deny)return error(403)
    if(control.deferCompare)await new Promise(resolve=>setTimeout(resolve,550))
    const row={...hit,name:names[0],rank:1}
    const sameName={...row,document_id:randomUUID(),version_id:randomUUID(),rank:2}
    return send({comparable:!control.staleIndex,windows:[data.left,data.right].map((method,i)=>({
      method,elapsed_ms:1,status:i&&control.staleIndex?"stale":"ready",
      hits:data.query==="empty"||i&&control.staleIndex?[]:i?
        [control.mixedVersions?{...row,version_id:randomUUID()}:row]:[row,sameName],
    }))})
  }
  if (["/api/v1/vector/search", "/api/v1/extract", "/api/v1/ask"].includes(path)) {
    if (control.slowAnswer) await new Promise((resolve) => setTimeout(resolve, 700))
    if (control.reason) return route.fulfill({status:503,json:{detail:control.reason}})
    if (control.deny) return error(403)
    const status = path.endsWith("/ask")
      ? "answered"
      : path.endsWith("/extract")
        ? "extracted"
        : "search"
    const passage = {
      document_id: first.document_id,
      version_id: first.version_id,
      name: names[0],
      page: 2,
      start: at,
      end: at + 10,
      quote: "irrigation",
      score: 0.8,
    }
    const claim = {
      source: 1,
      quote: passage.quote,
      answer: status === "answered" ? "Refer to the guide." : passage.quote,
      start: at,
      end: at + 10,
    }
    const dual = data.query === "map irrigation"
    const other = { ...passage, page:1, start:2, end:17, quote:"spring planting" }
    const second = { source:2, quote:other.quote, answer:other.quote, start:2, end:17 }
    return send({
      status,
      checked_embedding:data.profile==="local-dense-v1",
      checked_generator:status==="answered",
      profile: data.profile,
      hybrid: data.hybrid,
      passages: 2,
      hits: dual ? [passage, other] : [passage],
      claims: status === "search" ? [] : dual ? [claim, second] : [claim],
    })
  }
  if (path.endsWith("/search")) {
    if (control.searchDelay) await new Promise((resolve) => setTimeout(resolve, 450))
    return send({
      hits: data.query === "nothing" ? [] : [hit],
      profile: data.profile,
      cursor: null,
    })
  }
  if (path.endsWith("/check")) return control.deny ? error(403) : send({ current: true })
  if (path.endsWith("/original"))
    return route.fulfill({
      body: files[0].buffer,
      headers: { "Content-Disposition": "attachment; filename=original.download" },
    })
  return send({
    ...hit,
    version_id:control.superseded?randomUUID():hit.version_id,
    body,
    file: {
      format: "pdf",
      positions: [
        { unit: "page", number: 1, start: 0, end: at - 2 },
        { unit: "page", number: 2, start: at, end: Array.from(body).length },
      ],
    },
  })
}

try {
  browser = await chromium.launch({ channel: "chrome", headless: true, chromiumSandbox: true })
  if (live) {
    stage="open six generated local replays"
    const replay=await browser.newPage()
    const outbound=[]
    await replay.route("**/*",route=>{
      if(route.request().url()===input.replay)return route.continue()
      outbound.push(1)
      return route.abort()
    })
    await replay.goto(input.replay)
    for(const width of [1260,360]){
      await replay.setViewportSize({width,height:820})
      for(let i=0;i<6;i++){
        await replay.locator("nav button").nth(i).click()
        assert.equal(await replay.locator("#claims button").count(),[2,1,0,2,0,1][i])
        for(const button of await replay.locator(".item").all()){
          await button.click()
          assert.ok(await replay.locator("dialog mark").isVisible())
          await replay.locator("#back").click()
        }
        assert.ok(await replay.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
      }
    }
    assert.equal(outbound.length,0)
    await replay.close()
  }
  const context = await browser.newContext({ viewport: { width: 1360, height: 920 } })
  const page = await context.newPage()
  page.setDefaultTimeout(10000)
  const problems = []
  page.on("pageerror", () => problems.push("script"))
  await page.route("**/*", async (route) => {
    const req = route.request(),
      url = new URL(req.url())
    if (url.origin !== origin || req.postData()?.includes(input.operator)) {
      problems.push("boundary")
      return route.abort()
    }
    if (url.pathname.endsWith("/workspace")) control.commands.push(req.postDataJSON().action)
    if (live) return route.continue()
    return simulate(route, url)
  })
  const button = (name) => page.getByRole("button", { name, exact: true })
  const click = async (name) => button(name).click()
  const see = async (locator) => locator.waitFor({ state: "visible" })
  const shown = (text) => see(page.getByText(text, { exact: true }).first())
  const picker = page.locator("input[type=file]:enabled")
  const choose = async (batch) => {
    await picker.waitFor({ state: "attached" })
    await picker.setInputFiles(batch)
  }
  const upload = async (batch) => {
    await choose(batch)
    await click("Import " + batch.length + (batch.length === 1 ? " file" : " files"))
  }
  const layout = async () => {
    assert.ok(
      await page.evaluate(
        () =>
          document.documentElement.scrollWidth <= innerWidth &&
          [...document.querySelectorAll("dialog[open]")].every(
            (d) => d.scrollWidth <= d.clientWidth + 1,
          ),
      ),
    )
  }
  const shot = async (name) => {
    await layout()
    if (!live && process.env.EKS_SYNTHETIC_SCREENSHOTS) {
      assert.equal(await page.locator("input[type=password]").count(), 0)
      await page.screenshot({ path: join(process.env.EKS_SYNTHETIC_SCREENSHOTS, name + ".png") })
    }
  }
  const login = async () => {
    await page.goto(origin)
    const locale=page.locator(".welcome .language-menu")
    await locale.selectOption("zh-CN")
    await see(button("登录"))
    await locale.selectOption("ja")
    await see(button("ログイン"))
    await locale.selectOption("en")
    await page.getByLabel("Local access key").fill(input.password)
    await click("Sign in")
    await see(button("Manage files"))
  }
  const unlock = async () => {
    await click("Manage files")
    await page.getByLabel("Operator key").fill(input.operator)
    await click("Unlock tools")
    await see(page.getByLabel("Destination"))
  }
  stage = "create private library"
  await login()
  if (!live) {
    stage = "invalid signature"
    control.reject = true
    await click("Manage files")
    await page.getByLabel("Operator key").fill(secret())
    await click("Unlock tools")
    await shown("Check your operator key.")
    control.reject = false
    await page.keyboard.press("Escape")
    await page.waitForFunction(
      () => document.activeElement?.getAttribute("aria-label") === "Manage files",
    )
  }
  await unlock()
  await page.getByLabel("Knowledge base name").fill(label)
  const priorCalls=control.commands.length
  for(const [code,field] of [["zh-CN","知识库名称"],["ja","ナレッジベース名"],["en","Knowledge base name"]]){
    await page.locator("dialog .language-menu").selectOption(code)
    assert.equal(await page.getByLabel(field).inputValue(),label)
  }
  assert.equal(control.commands.length,priorCalls)
  await click("Create knowledge base")
  await shown("Empty library. Import a file before publishing.")
  if (live) {
    stage = "two windows empty to one to two"
    const observer = await context.newPage()
    observer.setDefaultTimeout(10000)
    observer.on("pageerror",()=>problems.push("script"))
    await observer.route("**/*", route => {
      const req = route.request()
      return new URL(req.url()).origin === origin && !req.postData()?.includes(input.operator)
        ? route.continue() : route.abort()
    })
    const inspect = async () => {
      const press = name => observer.getByRole("button",{name,exact:true}).click()
      await observer.goto(origin)
      await observer.getByLabel("Local access key").fill(input.password)
      await press("Sign in")
      await press("Manage files")
      await observer.getByLabel("Operator key").fill(input.operator)
      await press("Unlock tools")
      await see(observer.getByRole("button",{name:"Refresh index"}))
    }
    const refresh = async (count,covered) => {
      const [response] = await Promise.all([
        observer.waitForResponse(r=>r.url().endsWith("/saved")),
        observer.getByRole("button",{name:"Refresh index"}).click()
      ])
      assert.equal((await response.json()).current_count,count)
      await see(observer.getByText(new RegExp(covered+" of "+count+" files covered")))
      assert.equal(await observer.getByRole("button",{name:"Create saved index"}).isDisabled(),count===0)
    }
    await inspect()
    await refresh(0,0)
    await upload([files[0]])
    await see(page.locator(".inventory .file-entry").first())
    await refresh(1,0)
    await inspect()
    await see(observer.getByText(/0 of 1 files covered/))
    await upload([files[1]])
    await see(page.locator(".inventory .file-entry").nth(1))
    await click("Create saved index")
    await click("Resume build")
    await click("Publish saved index")
    await click("Confirm publish")
    await see(page.getByText(/Epoch 1 .*2 of 2 files covered/))
    await refresh(2,2)
    await observer.close()
  }
  stage = "mixed batch"
  await upload([...files, failed])
  await shown("7 accepted · 1 failed")
  if (!live) assert.equal(control.upload, 8)
  stage = "single retry"
  const [retry] = await Promise.all([
    page.waitForResponse(
      (response) =>
        response.url() === origin + "/api/v1/workspace" &&
        response.request().postDataJSON()?.action === "upload",
    ),
    click("Retry Damaged.pdf"),
  ])
  assert.equal((await retry.json()).status, "failed")
  await picker.waitFor({ state: "attached" })
  await see(page.locator(".inventory .file-entry").nth(6))
  assert.equal(control.commands.filter((x) => x === "upload").length, live ? 11 : 9)
  stage = "both publications"
  await click("Publish FTS then BM25")
  await shown("Both methods are available. Return to search to compare results.")
  assert.deepEqual(control.commands.slice(-2), ["publish", "publish_bm25"])
  await shot("indexes")
  if (live) {
    stage = "two operators review same saved slot"
    const other=await context.newPage()
    other.on("pageerror",()=>problems.push("script"))
    other.setDefaultTimeout(10000)
    await other.route("**/*", route=>{
      const req=route.request()
      if(new URL(req.url()).origin!==origin || req.postData()?.includes(input.operator)) return route.abort()
      return route.continue()
    })
    await other.goto(origin)
    await other.getByLabel("Local access key").fill(input.password)
    const otherClick=name=>other.getByRole("button",{name,exact:true}).click()
    await otherClick("Sign in")
    await otherClick("Manage files")
    await other.getByLabel("Operator key").fill(input.operator)
    await otherClick("Unlock tools")
    stage = "saved index first creation"
    await see(other.getByRole("button",{name:"Create saved index"}))
    await see(other.getByRole("region",{name:"Task center"}))
    await click("Create saved index")
    await see(button("Pause build"))
    stage = "reject stale second operator"
    await otherClick("Create saved index")
    await see(other.getByText(/Request rejected/))
    await otherClick("Refresh index")
    stage = "pause second operator"
    await otherClick("Pause build")
    await see(other.getByText(/Paused by operator/))
    await other.close()
    stage = "recover and publish saved index"
    await click("Refresh index")
    await see(page.getByText(/Paused by operator/))
    await click("Resume build")
    stage = "confirm saved publication"
    await click("Publish saved index")
    await click("Keep current state")
    await click("Publish saved index")
    await click("Confirm publish")
    await see(page.getByText(/Epoch 2 .*7 of 7 files covered/))
  } else {
    stage="interrupted saved response"
    control.lostIndex=true
    await click("Create saved index")
    await see(page.getByText(/Outcome unknown. Refresh index/))
    await click("Refresh index")
    await see(button("Pause build"))
    control.pendingBuild=null
  }
  if (!live) {
    stage = "refuse chain on unexpected epoch"
    const count = control.commands.length
    control.changed = true
    await click("Publish FTS then BM25")
    await see(page.getByText(/Skipped · verify/))
    control.changed = false
    assert.deepEqual(control.commands.slice(count), ["publish"])
  }
  await click("Search knowledge base")
  const search = async (q) => {
    const field = page.getByLabel("Search this corpus")
    await field.fill(q)
    await field.press("Enter")
  }
  for (const profile of ["fts-en-or-v1", "bm25-en-v1"]) {
    stage = "method and PDF evidence " + profile
    const method = page.getByLabel("Method", { exact: true })
    if (profile.startsWith("bm")) await method.selectOption(profile)
    assert.equal(await method.inputValue(), profile)
    await search("irrigation")
    const hit = page.locator(".hit").first()
    await see(hit)
    assert.match(await hit.innerText(), /Page 2/)
    await hit.click()
    await see(page.locator("article mark"))
    assert.equal(await page.getByLabel("PDF page", { exact: true }).inputValue(), "1")
    assert.equal(await page.locator("article mark").innerText(), "irrigation")
    assert.equal(await page.locator("article script").count(), 0)
    await shot("reader")
    await click("Previous PDF page")
    await see(page.locator("article").filter({ hasText: "spring planting" }))
    await page.getByLabel("Find literal text").fill("irrigation")
    await click("Find next")
    await see(page.locator("article mark"))
    const ready = page.waitForEvent("download")
    await click("Download original")
    const downloaded = await ready
    assert.equal(downloaded.suggestedFilename(), "original.download")
    assert.ok((await readFile(await downloaded.path())).equals(files[0].buffer))
    await click("Back to results")
    await see(hit)
  }
  stage = "compare ranked windows and verify the source"
  await click("Compare")
  const comparison=page.getByLabel("Comparison question")
  await comparison.fill("irrigation")
  await comparison.press("Control+Enter")
  await shown("Shared · 1")
  await page.locator(".rank-item").first().click()
  await see(page.locator("article mark"))
  await click("Back to results")
  await page.getByLabel("Left method").selectOption("bm25")
  await page.getByLabel("Right method").selectOption("hybrid")
  await click("Compare results")
  await shown("Shared · 1")
  await page.setViewportSize({width:360,height:850})
  await click("TF-IDF + BM25")
  await see(page.locator(".rank-columns section").last().locator(".rank-item").first())
  await layout()
  await page.setViewportSize({width:1360,height:920})
  if(!live){
    stage="compare empty, stale, cancelled and denied"
    await click("Left only · 1")
    assert.equal(await page.locator(".rank-item").count(),1)
    await comparison.fill("empty")
    await click("Compare results")
    await shown("Shared · 0")
    await comparison.fill("sample")
    control.mixedVersions=true
    await click("Compare results")
    await see(page.getByText(/Run a fresh comparison/))
    assert.equal(await page.locator(".rank-item").count(),0)
    control.mixedVersions=false
    control.staleIndex=true
    await click("Compare results")
    await see(page.getByText(/metrics are hidden/))
    assert.equal(await page.locator(".rank-filters").count(),0)
    control.staleIndex=false
    control.deferCompare=true
    const before=control.compareCount
    const sent=page.waitForRequest(r=>r.url().endsWith("/compare"))
    await click("Compare results")
    await sent
    assert.ok(await button("Compare results").isDisabled())
    await page.locator(".comparison form").evaluate(form=>form.requestSubmit())
    await click("Cancel comparison")
    control.deferCompare=false
    await page.waitForTimeout(620)
    assert.equal(control.compareCount,before+1)
    assert.equal(await page.locator(".rank-item").count(),0)
    control.deny=true
    await click("Compare results")
    await see(page.getByRole("alert"))
    control.deny=false
  }
  stage = "vector, hybrid and verified quote"
  await click("Vector & answers")
  const question = page.getByLabel("Question or search terms")
  await question.fill("irrigation")
  stage="localized passage search"
  for(const [code,field,width] of [["zh-CN","问题或检索词",360],["ja","質問または検索語",768],["en","Question or search terms",1360]]){
    await page.setViewportSize({width,height:820})
    await page.locator("aside .language-menu").selectOption(code)
    assert.equal(await page.getByLabel(field).inputValue(),"irrigation")
    await layout()
  }
  if(live){
    stage="exact saved passage and page"
    await click("Search saved index")
    await see(page.getByText(/hashed terms only .*epoch 2/))
    await page.locator(".passage-results .hit").filter({hasText:"Field guide.pdf"}).click()
    await see(page.locator("article mark").filter({hasText:/irrigation/i}))
    assert.equal(await page.getByLabel("PDF page",{exact:true}).inputValue(),"1")
    await click("Back to results")
  }
  stage="passage search and hybrid extraction"
  await click("Find passages")
  await see(page.locator(".passage-results .hit").first())
  await page.getByLabel("Include BM25").check()
  await click("Extract quotes")
  await shown("Quotes from your files")
  await see(page.getByText(/Page 2 · Fusion/).first())
  await page.setViewportSize({ width: 360, height: 850 })
  await layout()
  const originalQuotes=await page.locator(".claim p").allTextContents()
  await page.locator("aside .language-menu").selectOption("ja")
  await see(button("引用を開く 1"))
  assert.deepEqual(await page.locator(".claim p").allTextContents(),originalQuotes)
  await page.locator("aside .language-menu").selectOption("en")
  await click("Open citation 1")
  await see(page.locator("article mark"))
  assert.match(await page.locator("article mark").innerText(), /irrigation/i)
  assert.equal(await page.getByLabel("PDF page", { exact: true }).inputValue(), "1")
  await click("Back to results")
  stage = "two distinct PDF pages in one answer"
  await question.fill("map irrigation")
  await click("Extract quotes")
  await see(button("Open citation 2"))
  const pages = []
  for (const index of [1,2]) {
    await click("Open citation " + index)
    await see(page.locator("article mark"))
    const pageIndex = await page.getByLabel("PDF page", { exact:true }).inputValue()
    pages.push(pageIndex)
    assert.match(await page.locator("article mark").innerText(),pageIndex === "0" ? /planting/ : /irrigation/)
    await click("Back to results")
  }
  assert.deepEqual(pages.sort(), ["0","1"])
  await click("Open citation 1")
  await click("Next citation")
  await see(button("Previous citation").and(page.locator(":enabled")))
  await click("Previous citation")
  await see(button("Next citation").and(page.locator(":enabled")))
  await click("Back to results")
  await question.fill("irrigation")
  await page.setViewportSize({ width: 1360, height: 920 })
  if (live) {
    assert.ok(await button("Ask AI").isDisabled())
    await question.fill("absentunicorn")
    await click("Extract quotes")
    await see(page.getByText(/Not enough supporting evidence/))
  } else {
    stage = "select the simulated dense model"
    const vectors = page.getByRole("combobox", { name: "Vectors", exact: true })
    await vectors.selectOption("local-dense-v1")
    assert.equal(await vectors.inputValue(), "local-dense-v1")
    stage = "submit the simulated question"
    await click("Ask AI")
    stage = "render simulated answer and citation"
    await see(page.getByRole("heading", { name: "Generated answer", exact: true }))
    await shown("Refer to the guide.")
    await shown("Generator · checked for this result")
    await shot("answer")
    stage = "open simulated citation"
    await click("Open citation 1")
    await see(page.locator("article mark"))
    await click("Back to results")
    stage="version changed before opening simulated citation"
    control.superseded=true
    await click("Open citation 1")
    await see(page.getByRole("alert").filter({hasText:/changed/}))
    assert.equal(await page.locator(".claim,.passage-results .hit").count(),0)
    control.superseded=false
    stage = "cancel and discard delayed generation"
    control.slowAnswer = true
    await click("Ask AI")
    await click("Cancel request")
    control.slowAnswer = false
    await page.waitForTimeout(750)
    assert.equal(await page.locator(".claim").count(), 0)
    for (const [reason, text] of [
      ["model_missing", /model is missing/],
      ["model_offline", /service offline/],
      ["model_timeout", /timed out/],
      ["model_capability", /capability mismatch/],
      ["model_memory", /Not enough memory/],
      ["citation_invalid", /citation could not/],
    ]) {
      stage = "model feedback " + reason
      control.reason = reason
      await click("Ask AI")
      await see(page.getByRole("alert").filter({hasText:text}))
    }
    control.reason = ""
    stage = "recover only on explicit selection"
    assert.equal(await vectors.inputValue(), "local-dense-v1")
    await click("Select local TF-IDF without sending another request")
    assert.equal(await vectors.inputValue(), "tfidf-passages-v1")
    assert.equal(await page.getByLabel("Include BM25").isChecked(), false)
    assert.equal(await question.inputValue(), "irrigation")
    assert.equal(await page.locator(".claim,.passage-results .hit").count(),0)
    await click("Extract quotes")
    await shown("Quotes from your files")
    stage = "remove simulated revoked answers"
    control.deny = true
    await click("Ask AI")
    await see(page.getByRole("alert"))
    assert.equal(await page.locator(".claim,.passage-results .hit").count(), 0)
    control.deny = false
  }
  await click("Keyword search")
  stage = "replay and update"
  await unlock()
  await upload([files[6]])
  await shown("Unchanged · v1")
  await upload([sample("Notes.txt", "A new version with a different word")])
  await shown("Updated · v2")
  if(live) {
    stage="history permission and cancelled restoration"
    await click("History Notes.txt")
    await shown("History unavailable. Check separate access and the current version.")
    await click("Close history")
    await writeFile(input.history,"grant")
    await click("History Notes.txt")
    await click("Compare versions")
    await see(page.locator(".version-pair mark").first())
    await click("Restore source")
    await click("Keep file version")
    await click("Close history")
    assert.equal(control.commands.includes("restore"),false)
  }
  await shown("Publish FTS to capture all current versions before building BM25.")
  assert.ok(await button("Publish BM25").isDisabled())
  await click("Publish FTS")
  await shown("FTS is ready. Publish BM25 to enable the second search method.")
  stage = "BM25 isolation"
  if (!live) {
    control.fail = true
    await click("Publish BM25")
    await shown("Last action · Build rejected")
    await shown("FTS is ready. Publish BM25 to enable the second search method.")
    control.fail = false
  }
  await click("Publish BM25")
  await shown("Both methods are available. Return to search to compare results.")
  if(live){
    stage="saved stale version and cancellation"
    await see(page.getByText(/Index stale\. Search includes/))
    await click("Create saved index")
    await click("Cancel build")
    await click("Confirm cancel")
    await click("Create saved index")
    await click("Build one batch")
    stage="incremental saved batch"
    await see(page.getByText(/7 of 7 complete/))
    await click("Publish saved index")
    await click("Confirm publish")
    await see(page.getByText(/Epoch 3 .*7 of 7 files covered/))
    stage="saved rollback with one stale member"
    await click("Roll back index")
    await click("Confirm rollback")
    await see(page.getByText(/Epoch 4 .*6 of 7 files covered/))
  }
  stage = "inventory and focus"
  const long = "x".repeat(145) + ".txt"
  await upload([sample(long, "obsoletefruit"), sample("Other.txt", "新芽記録 🌱 采摘指南。\n新芽記録 🌱 采摘指南。")])
  await shown("2 accepted · 0 failed")
  await click("Next files")
  await click("Previous files")
  await page.getByLabel("Filter by filename").fill("xxx")
  await click("Refresh files")
  await see(button("Remove " + long))
  for (const width of [1024, 390, 340]) {
    await page.setViewportSize({ width, height: 810 })
    await layout()
  }
  await shot("narrow")
  await click("Remove " + long)
  await click("Keep file")
  await click("Remove " + long)
  await click("Confirm removal")
  await shown("Link removed. Originals and history were retained.")
  await shown("No matching files.")
  await picker.waitFor({ state: "attached" })
  await page.keyboard.press("Escape")
  await see(page.getByRole("heading", { name: label, exact: true }))
  if (live) {
    stage = "removed and superseded text, repeated Unicode evidence"
    await click("Vector & answers")
    for (const q of ["obsoletefruit", "日本語"]) {
      await question.fill(q)
      await click("Find passages")
      await see(page.getByText(/No matching passage/))
    }
    await question.fill("新芽記録 采摘指南")
    await click("Extract quotes")
    await click("Open citation 1")
    await see(page.locator("article mark").filter({hasText:/新芽記録 🌱 采摘指南/}))
    await click("Back to results")
    await layout()
  }
  stage = "reopen and reconcile"
  await login()
  await unlock()
  await see(page.locator(".inventory .file-entry").nth(7))
  assert.equal(await page.locator(".inventory .file-entry").count(), 8)
  if(live) await see(page.getByText(/Epoch 4 .*6 of 8 files covered/))
  stage = "clear queued files when changing destination"
  await choose([sample("Pending.txt", "pending")])
  await see(button("Import 1 file"))
  const destination = page.getByLabel("Destination")
  const previous = await destination.inputValue()
  if(!live) control.lateIndex=true
  await destination.selectOption("")
  await destination.selectOption(previous)
  await see(page.locator(".inventory .file-entry").nth(7))
  if(!live){
    await destination.selectOption("")
    control.lateIndex=false
    await page.waitForTimeout(510)
    assert.equal(await button("Refresh index").count(),0)
    await destination.selectOption(previous)
    await see(page.locator(".inventory .file-entry").nth(7))
  }
  assert.equal(await button("Import 1 file").count(), 0)
  if (!live) {
    stage = "lost response"
    control.lost = true
    let prior = control.upload
    await upload([sample("Lost.txt", "response"), sample("Unsent.txt", "pending")])
    await shown("Unknown · check files")
    assert.equal(control.upload, prior + 1)
    stage = "cancel batch"
    control.delay = true
    prior = control.upload
    await upload([sample("One.txt", "file"), sample("Two.txt", "file")])
    await click("Cancel queue")
    await see(page.getByText(/Stopped the queue/))
    assert.ok(control.upload <= prior + 1)
    await click("Close tools")
    stage = "late search"
    control.searchDelay = true
    await search("irrigation")
    await click("Manage files")
    await see(page.getByLabel("Operator key"))
    await page.waitForTimeout(550)
    assert.equal(await page.locator(".hit").count(), 0)
    await click("Close tools")
    control.searchDelay = false
    stage = "no result and revocation"
    await search("nothing")
    await shown("No matches")
    await search("irrigation")
    await page.locator(".hit").first().click()
    control.deny = true
    const denied=page.waitForResponse(r=>r.url().endsWith("/check"))
    await click("Previous PDF page")
    assert.equal((await denied).status(),403)
    await see(page.getByRole("alert"))
    assert.equal(await page.locator("article,.hit").count(), 0)
    control.deny = false
    stage = "unavailable and reconnect"
    control.down = true
    await page.getByTitle("Refresh library").click()
    await shown("The local service is unavailable. Try again.")
    control.down = false
    await page.getByTitle("Refresh library").click()
    await see(page.getByRole("heading", { name: label, exact: true }))
    stage = "expired session"
    control.expire = true
    await page.getByTitle("Refresh library").click()
    await see(page.getByLabel("Local access key"))
    control.expire = false
    await login()
    stage="baseline for comparison expiry"
    await click("Compare")
    await page.getByLabel("Comparison question").fill("sample")
    await click("Compare results")
    await shown("Shared · 1")
    stage="expired session cannot revive comparison"
    const expired=page.waitForResponse(r=>r.url().endsWith("/compare"))
    control.expire=true
    await click("Compare results")
    assert.equal((await expired).status(),401)
    await see(page.getByLabel("Local access key"))
    control.expire=false
    await login()
    assert.equal(await page.locator(".rank-item").count(),0)
  } else {
    stage = "revoke after extraction before opening a citation"
    await click("Close tools")
    await click("Vector & answers")
    await question.fill("irrigation")
    await click("Extract quotes")
    await see(button("Open citation 1"))
    await writeFile(input.barrier, "", { flag:"wx" })
    await click("Open citation 1")
    await see(page.getByRole("alert"))
    assert.equal(await page.locator(".claim,article,.hit").count(), 0)
    stage="saved search after revocation"
    const savedDenied=page.waitForResponse(r=>r.url().endsWith("/saved/search"))
    await click("Search saved index")
    assert.equal((await savedDenied).status(),403)
    await see(page.getByRole("alert"))
    assert.equal(await page.locator(".claim,article,.hit").count(), 0)
  }
  stage = "logout"
  await click("Sign out")
  await see(page.getByLabel("Local access key"))
  assert.ok(await page.evaluate(() => !localStorage.length && !sessionStorage.length))
  assert.equal(problems.length, 0)
  console.log(live ? "Live browser passed" : "Simulated browser passed", browser.version())
} catch (e) {
  console.error("Browser check stopped at", stage, e.name)
  process.exitCode = stage === "Chrome launch" ? 77 : 1
} finally {
  await browser?.close()
}
