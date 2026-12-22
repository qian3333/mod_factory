const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");

async function main() {
  const [alice,bob] = JSON.parse(readFileSync(0,"utf8"));
  const browser = await chromium.launch({headless:true,executablePath:process.env.MF_BROWSER_PATH || undefined});
  try {
    const page = await browser.newPage({viewport:{width:1360,height:920}});
    const errors = [];
    page.setDefaultTimeout(14000);
    page.on("pageerror", e => { errors.push(e.message); console.error(e); });
    const $ = selector => page.locator(selector);
    const shot = async name => {
      if (process.env.MF_SCREEN_DIR) await page.screenshot({path:path.join(process.env.MF_SCREEN_DIR,name+".png")});
    };
    const login = async (code, name) => {
      await $("#access").fill(code);
      await $("#login button").click();
      await $(".example.fish").waitFor();
      assert.equal(await $("#account-name").textContent(),name);
      assert.equal(await $("#settings-button").isVisible(),false);
      assert.equal(await $("#open-directory").isVisible(),false);
      assert.ok(!(await $("#upload-input").getAttribute("accept")).includes(".dll"));
    };
    await page.goto(process.argv[2]);
    await $("#access").waitFor();
    await shot("hosted-login");
    await login(alice,"alice");
    await $(".example.fish").click();
    await $("#upload-input").setInputFiles("examples/playtests/assets/four-legged-fish.png");
    await $(".chip img").waitFor();
    await $(".send").click();
    await $("[data-action=confirm]").waitFor();
    assert.equal(await $("[data-action=limits]").count(),0);
    await $("[data-action=confirm]").click();
    await $("#revision-text").waitFor({timeout:26000});
    const fish = page.url();
    await $("#revision-text").fill("我想调整鱼的价格");
    await $("#revision-form button").click();
    await $(".revision-turn").getByText(/出货价/).waitFor();
    await $("#revision-text").fill("只把买价改成 200 金");
    await $("#revision-form button").click();
    await $("[data-action=apply]").click();
    await page.locator(".version-tag.current",{hasText:"V2"}).waitFor({timeout:25000});
    assert.match(await $(".facts").last().textContent(),/200/);
    await $("#account-button").click();
    await $("#account-usage").getByText(/模型调用/).waitFor();
    assert.match(await $("#account-usage").textContent(),/3 \/ 120/);
    await shot("hosted-account");
    await $("#logout").click();
    await $("#access").waitFor();
    await login(bob,"bob");
    assert.equal(await $("#recent a").count(),0);
    await $("[data-nav=library]").click();
    await $("#library-list .empty").waitFor();
    assert.equal(await $("#library-list .material").count(),0);
    await page.goto(fish);
    await $("#page-error").getByText(/找不到/).waitFor();
    await $("[data-nav=home]").click();
    await $("#offline-demo").click();
    await $("#detail a[download]").waitFor({timeout:25000});
    assert.doesNotMatch(await $("#detail").textContent(),/四条腿鱼/);
    await page.setViewportSize({width:375,height:812});
    await $("#rail").waitFor({state:"hidden"});
    await $("#menu").click();
    await $("#account-button").click();
    await $("#account").waitFor();
    assert.match(await $("#account-info").textContent(),/bob/);
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await $("#logout").click();
    await $("#access").waitFor();
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await shot("hosted-login-mobile");
    assert.deepEqual(errors,[]);
    console.log("Hosted browser flow passed");
  } finally {
    await browser.close();
  }
}
main().catch(e => { console.error(e); process.exitCode=1; });
