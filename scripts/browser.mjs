import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdir, readFile } from "node:fs/promises";
import path from "node:path";
import readline from "node:readline";
import { chromium } from "playwright";

const fixture=spawn("uv",["run","--locked","--no-sync","python","-m","scripts.browser_fixture"],{stdio:["ignore","pipe","inherit"]});
const out=process.env.LEADWEAVE_BROWSER_OUTPUT ?? "artifacts/browser";
let browser;
try {
  const [line]=await Promise.race([
    once(readline.createInterface({input:fixture.stdout}),"line"),
    once(fixture,"exit").then(()=>{throw new Error("Workspace fixture exited.");}),
    new Promise((_,reject)=>setTimeout(()=>reject(new Error("Workspace startup timed out.")),15000).unref()),
  ]);
  const {url}=JSON.parse(line);
  await mkdir(out,{recursive:true});
  const axe=await readFile(new URL("../node_modules/axe-core/axe.min.js",import.meta.url),"utf8");
  browser=await chromium.launch(process.env.LEADWEAVE_CHROME ? {executablePath:process.env.LEADWEAVE_CHROME} : {});
  const context=await browser.newContext({baseURL:url,viewport:{width:1440,height:1050}});
  const page=await context.newPage();
  await page.goto("/");
  await page.keyboard.press("Tab");
  assert.equal(await page.evaluate(()=>document.activeElement.textContent.trim()),"Skip to content");
  await page.getByRole("link",{name:"Outage",exact:true}).click();
  await page.getByRole("heading",{name:"Inventory projection"}).waitFor();
  const record=await page.request.get(new URL(page.url()).pathname+"/record.json");
  assert.equal((await record.json()).result.totals.shortage,19);
  assert.match(record.headers()["content-security-policy"],/frame-ancestors 'none'/u);
  await page.getByText("Inspect capacity and lane inputs").click();
  await page.getByRole("table",{name:""}).last().getByText("mill-outage",{exact:true}).first().waitFor();
  await page.getByLabel("Compare with").selectOption({label:"Alternate sourcing"});
  await page.getByRole("button",{name:"Compare"}).click();
  await page.getByRole("heading",{name:"Scenario comparison"}).waitFor();
  await page.getByRole("row",{name:/Unserved units/u}).getByRole("cell",{name:"-19",exact:true}).waitFor();
  const comparison=page.url();
  await page.screenshot({path:path.join(out,"comparison-desktop.png"),fullPage:true});
  await page.goto("/");
  await page.getByRole("link",{name:"North Quay Components",exact:true}).first().click();
  await page.getByLabel("Scenario name").fill("Budget bind");
  await page.getByLabel("Minimum fill (%)").fill("100");
  await page.getByLabel("Purchase budget (cents, optional)").fill("0");
  await page.getByRole("button",{name:"Solve scenario"}).click();
  await page.getByText("Infeasible",{exact:true}).waitFor();

  const audit=await browser.newContext({baseURL:url,bypassCSP:true,viewport:{width:390,height:844}});
  const mobile=await audit.newPage();
  async function check(label){
    await mobile.addScriptTag({content:axe});
    const audit=await mobile.evaluate(async()=>window.axe.run({
      runOnly:{type:"tag",values:["wcag2a","wcag2aa","wcag21a","wcag21aa"]},
    }));
    assert.deepEqual(audit.violations.map(x=>x.id),[],label);
  }
  await mobile.goto(comparison);
  await check("Comparison");
  await mobile.screenshot({path:path.join(out,"comparison-mobile.png"),fullPage:true});
  await mobile.goto("/");
  await check("Workspace");
  await mobile.getByRole("link",{name:"North Quay Components",exact:true}).first().click();
  await check("Scenario creation");
  assert.equal(await mobile.evaluate(()=>document.documentElement.scrollWidth),390);
  console.log("Chromium planning workflow passed. Three axe checks passed.");
} finally {
  if(browser) await browser.close();
  fixture.kill("SIGTERM");
  if(fixture.exitCode===null && fixture.signalCode===null) await once(fixture,"exit");
}
