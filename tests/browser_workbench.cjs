const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const path = require("node:path");

async function budgetStates(parent) {
  const page = await parent.context().newPage();
  const $ = selector => page.locator(selector);
  const errors = [];
  page.on("pageerror", e => errors.push(e.message));
  page.setDefaultTimeout(9000);
  let prepare;
  await page.route(/\/api\/projects\/[^/]+$/, async route => {
    const response = await route.fetch();
    const p = await response.json();
    prepare(p);
    await route.fulfill({response, json:p});
  });
  async function show(setup) {
    prepare = setup;
    if (page.url() === "about:blank") await page.goto(parent.url());
    else await page.reload();
    await $(".usage").waitFor();
    return $(".next-step").textContent();
  }
  function failed(p) {
    Object.assign(p, {tasks:[], compile_only:false, status:"failed", planner:{status:"failed",message:"intent 校验失败"},
      allowed_actions:["limits","resume","replan"]});
  }
  function stopped(p) {
    failed(p);
    p.service = {kind:"budget",message:"模型调用已达项目上限。"};
    p.allowed_actions = ["limits","service"];
  }
  function missing(p) {
    p.files = [];
    p.missing = [{alias:"icon",slot:"icon",module:"fish",can_draw:true,candidates:[],
      spec:{file:"fish.png",width:16,height:16}}];
    p.generate_missing = true;
  }
  try {
    assert.match(await show(p => {
      failed(p);
      p.planner.message = "project-repair (fish) 阶段检查失败。";
      const call = {task:"planner",attempt:1,status:"received",model:"offline",origin:"local",elapsed_ms:10};
      p.diagnostics = [
        {...call,stage:"project-outline"},
        {...call,stage:"project-task",task_id:"fish",status:"validation_failed"},
        {...call,stage:"project-repair",task_id:"fish"},
        {...call,stage:"project-plan",task_id:"<invalid>",finish_reason:"<img src=x>"}
      ];
    }),/局部修复未通过 · fish/);
    const log = $("details").filter({hasText:"查看模型调用记录"});
    const calls = await log.textContent();
    assert.match(calls,/任务分配 · planner/);
    assert.match(calls,/任务规划 · fish · 第 1 次 · 校验未通过/);
    assert.match(calls,/局部修复 · fish · 第 1 次 · 已响应/);
    assert.match(calls,/规划 · planner · 第 1 次 · 已响应 · <img src=x>/);
    assert.equal(await log.locator("img").count(),0);
    assert.match(await show(p => { stopped(p); p.usage.limits.calls = p.usage.calls; }),/模型调用次数上限.*用量设置/);
    assert.equal(await $("[data-action=service]").count(),0);
    assert.equal(await $("[data-action=limits]").count(),1);
    assert.match(await show(p => { failed(p); p.usage.limits.tokens = p.usage.tokens - 1; }),/Token 数上限.*用量设置/);
    assert.equal(await $("[data-action=resume], [data-action=replan]").count(),0);
    await show(p => {
      stopped(p);
      p.can_fast_retry = true;
      p.service = {kind:"temporary",message:"连接中断"};
      p.usage.limits.calls = p.usage.calls;
    });
    assert.equal(await $("[data-action=service], [data-action=fast-retry]").count(),0);
    assert.doesNotMatch(await show(stopped),/已达.*上限/);
    assert.equal(await $("[data-action=service]").count(),1);
    await show(p => { failed(p); p.usage.limits.images = 0; });
    assert.equal(await $("[data-action=resume]").count(),1);
    await show(p => {
      failed(p);
      p.planner = {status:"waiting_input",message:"需要什么样的鱼？"};
      p.allowed_actions = ["limits","answer"];
      p.usage.limits.calls = p.usage.calls;
    });
    assert.equal(await $("#reply").isEnabled(),true);
    assert.equal(await $("#answer-form button").isDisabled(),true);
    await show(p => { p.usage.limits.calls = p.usage.calls; p.activity = "正在规划"; p.allowed_actions = ["pause"]; });
    assert.equal(await $("[data-action=pause]").count(),1);
    assert.match(await show(missing),/补画 1 张图片，可能产生费用/);
    assert.match(await show(p => { missing(p); p.usage.limits.images = 0; }),/可以直接上传图片/);
    assert.equal(await $("[data-action=confirm]").count(),1);
    assert.equal(await $("[data-action=upload]").count(),1);
    const pendingArt = p => {
      p.usage.limits.calls = p.usage.calls;
      p.service = {kind:"budget",message:"模型调用已达项目上限。"};
      p.allowed_actions = ["limits","assets","service"];
    };
    assert.match(await show(p => { pendingArt(p); missing(p); }),/自动补图已暂停/);
    assert.equal(await $("[data-action=service]").count(),0);
    assert.equal(await $("[data-action=upload]").count(),1);
    assert.match(await show(pendingArt),/可以继续.*本地编译/);
    assert.equal(await $("[data-action=service]").count(),1);
    assert.doesNotMatch(await show(p => { p.compile_only = false; }),/无需调用模型/);
    assert.deepEqual(errors,[]);
  } finally {
    await page.close();
  }
}

async function main() {
  const browser = await chromium.launch({headless:true,executablePath:process.env.MF_BROWSER_PATH || undefined});
  try {
    const context = await browser.newContext({viewport:{width:1440,height:980}});
    const page = await context.newPage();
    const errors = [];
    page.on("pageerror", e => { errors.push(e.message); console.error(e); });
    page.setDefaultTimeout(9000);
    const $ = selector => page.locator(selector);
    const shot = async name => {
      if (process.env.MF_SCREEN_DIR) await page.screenshot({path:path.join(process.env.MF_SCREEN_DIR,name+".png"),fullPage:true});
    };
    const fits = async () => assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await page.goto(process.argv[2]);
    await $(".example.fish").waitFor();
    await shot("home"); await fits();
    await $("#setup-model").click();
    await $("#model-url").fill("http://localhost:1/v1");
    await $("#model-name").fill("offline");
    await $("#test-model").click();
    await $("#probe-result").getByText(/连接通过/).waitFor();
    assert.equal(await $("#model-state").textContent(),"尚未配置");
    await $("#settings summary").click();
    await $("#default-prompt_tokens").fill("10");
    await $("#default-completion_tokens").fill("30");
    await $("#save-model").click();
    await $("#settings").waitFor({state:"hidden"});
    await $("#request").fill("你好");
    await $(".send").click();
    await $("#intake-chat .assistant").waitFor();
    await page.reload();
    await $("#intake-chat .assistant").waitFor();
    await $("#new-project").click();
    await page.reload();
    await $(".example.fish").waitFor();
    assert.equal(await $("#draft-list button").count(),0);
    await $("#request").fill("一份未发送的需求");
    await $("#upload-input").setInputFiles("examples/playtests/assets/four-legged-fish.png");
    await $(".chip img").waitFor();
    await page.reload();
    await $(".chip img").waitFor();
    assert.equal(await $("#request").inputValue(),"一份未发送的需求");
    await $("#new-project").click();
    assert.equal(await $(".chip").count(),0);
    assert.equal(await $("#request").inputValue(),"");
    await page.reload();
    await $("#draft-list button").first().waitFor();
    assert.equal(await $("#compose-error").isVisible(),false);
    await $("#draft-list button").first().click();
    await $(".chip img").waitFor();
    await $(".example.fish").click();
    assert.equal(await $(".chip").count(),0);
    await $("#pick-library").click();
    await $("#choices .material").click();
    await $(".chip img").waitFor();
    assert.equal(await $("#auto").isChecked(),false);
    await $(".send").click();
    await $("[data-action=confirm]").waitFor();
    assert.equal(await $("#detail a[download]").count(),0);
    assert.match(await $(".usage").textContent(),/120/);
    assert.match(await $(".usage").textContent(),/0\.0016/);
    assert.match(await $(".facts").last().textContent(),/100/);
    assert.equal(await $(".project-heading h1").textContent(),"四条腿鱼");
    assert.match(await $(".next-step").textContent(),/本地编译并打包.*无需调用模型/);
    await budgetStates(page);
    const other = await page.context().newPage();
    await other.goto(page.url());
    await other.locator("[data-action=confirm]").waitFor();
    await $("[data-action=favorite]").click();
    await page.getByRole("button",{name:"取消收藏"}).waitFor();
    await other.locator("[data-action=confirm]").click();
    await other.locator("#page-error").getByText(/项目已有变化/).waitFor();
    await other.locator("[data-action=confirm]").waitFor();
    await other.close();
    await $("[data-action=limits]").click();
    await $("#budget-calls").fill("20");
    await $("#accept").click();
    await $(".usage").getByText(/1 \/ 20/).waitFor();
    await $("[data-action=replan]").click();
    await $("#revision").fill("你好");
    await $("#accept").click();
    await $(".next-step").getByText(/原方案已保留/).waitFor();
    await $("[data-action=replan]").click();
    await $("#revision").fill(readFileSync("examples/playtests/requests/07-fish-shop.txt","utf8").trim());
    await $("#accept").click();
    await $(".next-step .form-error").waitFor({state:"hidden"});
    await $("[data-action=confirm]").waitFor();
    await $("[data-action=limits]").click();
    await $("#budget-calls").fill("1");
    await $("#budget-tokens").fill("120");
    await $("#accept").click();
    await $(".usage").getByText(/模型调用 1 \/ 1$/).waitFor();
    assert.match(await $(".next-step").textContent(),/本地编译并打包/);
    await shot("preview");
    await $("[data-action=confirm]").click();
    await $("#detail a[download]").waitFor({timeout:25000});
    await $(".next-step").getByText("如何安装和试玩").click();
    await $(".next-step").getByText(/解压后包含 manifest.json/).waitFor();
    await shot("built");
    const download = page.waitForEvent("download");
    await $("#detail a[download]").click();
    const original = readFileSync(await (await download).path());
    assert.equal(original.subarray(0,2).toString(),"PK");
    await $("[data-action=limits]").click();
    await $("#budget-calls").fill("20");
    await $("#budget-tokens").fill("10000");
    await $("#accept").click();
    await $(".usage").getByText(/1 \/ 20/).waitFor();
    await $("[data-action=favorite]").click();
    await page.getByRole("button",{name:"收藏",exact:true}).waitFor();
    await $("[data-action=archive]").click();
    await page.getByRole("button",{name:"恢复项目"}).waitFor();
    await page.getByRole("button",{name:"恢复项目"}).click();
    await $("#revision-text").fill("想改一下鱼的价格");
    await $("#revision-form button").click();
    await $(".revision-turn").getByText(/出货价/).waitFor();
    assert.equal(await $("[data-action=apply]").count(),0);
    await $("#revision-text").fill("只把四条腿鱼的买价改成 200 金。");
    await page.reload();
    await $("#revision-text").waitFor();
    assert.match(await $("#revision-text").inputValue(),/200/);
    await $("#revision-form button").click();
    await $("[data-action=apply]").waitFor();
    assert.deepEqual(await $(".change-pair pre").allTextContents(),["100 金","200 金"]);
    assert.match(await $(".facts").last().textContent(),/100/);
    await $("#revision-text").fill("等等");
    assert.equal(await $("[data-action=apply]").isDisabled(),true);
    await $("#revision-text").fill("");
    await fits(); await shot("revision");
    await $("[data-action=apply]").click();
    await page.locator(".version-tag.current",{hasText:"V2"}).waitFor({timeout:25000});
    assert.match(await $(".facts").last().textContent(),/200/);
    await $(".play-checks summary").click();
    assert.match(await $(".play-checks p").textContent(),/扣款 200 金/);
    await $("[data-action=compare]").click();
    await $("#comparison").waitFor();
    assert.deepEqual(await $("#comparison .change-pair pre").allTextContents(),["100 金","200 金"]);
    await shot("comparison");
    await $("#comparison .primary").click();
    const old = page.waitForEvent("download");
    await $(".versions a[download]").click();
    assert.deepEqual(readFileSync(await (await old).path()),original);
    await page.setViewportSize({width:375,height:812});
    await $("#rail").waitFor({state:"hidden"});
    await fits(); await shot("versions-mobile");
    await $("[data-action=compare]").click();
    await $("#comparison").waitFor();
    assert.equal(await $("#comparison").evaluate(el => el.scrollWidth <= el.clientWidth),true);
    await $("#comparison .primary").click();
    await $("[data-action=restore]").click();
    await $("#decision .secondary").click();
    assert.equal(await $(".version-tag.current").textContent(),"V2");
    await $("[data-action=restore]").click();
    await $("#accept").click();
    await page.locator(".version-tag.current",{hasText:"V3"}).waitFor();
    assert.equal(await $(".version-tag").count(),3);
    assert.match(await $(".facts").last().textContent(),/100/);
    await page.setViewportSize({width:1440,height:980});
    await $("[data-nav=library]").click();
    await $("#library-list .material").waitFor();
    await $("#theme").click();
    await page.setViewportSize({width:375,height:812});
    await $("#rail").waitFor({state:"hidden"}); await fits(); await shot("library");
    await $("#menu").click();
    await $("[data-nav=home]").click();
    await $("#home").waitFor(); await $("#rail").waitFor({state:"hidden"}); await fits(); await shot("mobile");
    await $("#request").fill("你好");
    await $(".send").click();
    await $(".assistant").waitFor();
    assert.equal(await $(".assistant").count(),1);
    assert.deepEqual(errors,[]);
    console.log("Browser workbench flow passed");
  } finally {
    await browser.close();
  }
}
main().catch(e => { console.error(e); process.exitCode=1; });
