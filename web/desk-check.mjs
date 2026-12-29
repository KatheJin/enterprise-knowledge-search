// This is a generated, self-contained file. Deny every other request.
import { chromium } from "playwright-core"
import assert from "node:assert/strict"
const url=new URL("../artifacts/Delivery-026/Start-here.html",import.meta.url).href
let stage="offline launch", browser
try{
  browser=await chromium.launch({channel:"chrome",headless:true,chromiumSandbox:true})
  const page=await browser.newPage()
  page.setDefaultTimeout(3500)
  const problems=[]
  page.on("pageerror",()=>problems.push(1))
  await page.route("**/*",route=>{
    if(route.request().url()===url)return route.continue()
    problems.push(1)
    return route.abort()
  })
  await page.goto(url)
  const press=name=>page.getByRole("button",{name,exact:true}).click()
  for(const width of [360,768,1440]){
    await page.setViewportSize({width,height:860})
    for(let i=0;i<8;i++){
      stage="offline case "+(i+1)
      await page.locator("nav button").nth(i).click()
      if(i===0)await press("第 2 页")
      if(i===1||i===3){
        for(const link of await page.getByRole("button",{name:/核对引用/}).all()){
          await link.click()
          assert.ok(await page.locator("#source mark").isVisible())
        }
      }
      if(i===4)for(const name of ["恢复 v1","取消","恢复 v1","确认恢复"])await press(name)
      if(i===5)for(let n=0;n<6;n++)await page.locator(".go").click()
      if(i===6){
        const menu=page.getByLabel("回放界面语言")
        for(const [i,label] of ["打开引用","引用を開く","Open citation"].entries()){
          await menu.selectOption({index:i})
          await press(label)
          assert.match(await page.locator("#case article").innerText(),/27 credits/)
        }
        await press("撤销授权并再次读取")
        assert.equal(await page.locator("#case article").innerText(),"访问已拒绝，未返回任何正文。")
        assert.ok(await page.getByRole("button",{name:"Open citation"}).isDisabled())
      }
      if(i===7)await press("验证缺项记录")
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    }
    stage="quality filters"
    for(const s of ["original","additional","harbor"]){
      await page.selectOption("#suite",s)
      for(const m of ["tfidf","synthetic_dense"]){
        await page.selectOption("#method",m)
        for(const k of ["search","extract","first","verbatim","abstain"]){
          await page.selectOption("#mode",k)
          assert.equal(await page.locator("tr").count(),k==="search"?4:13)
        }
      }
    }
    await page.selectOption("#lang","ja")
    await page.selectOption("#intent","owners")
    assert.ok((await page.locator("#summary").textContent()).startsWith("1 "))
    await page.selectOption("#lang","")
    await page.selectOption("#intent","")
  }
  assert.equal(problems.length,0)
  console.log("Offline file verified, 8 cases and 30 groups at each of three widths, no outbound requests",browser.version())
}catch(e){ console.error("Desk stopped",stage,e.name);process.exitCode=1 }
finally{await browser?.close()}
