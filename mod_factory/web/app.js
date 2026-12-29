import { $, app, icon, escapeHtml, paint, brand, api, errorAt, notice, menu, renderLists, specLabel,
  assetLabel, budgetFields, readLimits, readPrices } from "./ui.js";
import { listenComposer, loadDraft, refreshDrafts, loadLibrary } from "./workspace.js";
import { listenDetail, refreshDetail } from "./project.js";

function renderSettings() {
  const s = app.data.settings;
  $("setup").hidden = s.ready;
  if (app.data.capabilities.hosted) {
    $("setup-model").hidden = true;
    $("setup-note").textContent = "管理员尚未配置模型。你可以先运行离线示例。";
    $("account-button").hidden = false;
    $("account-name").textContent = app.data.account;
    $("library-note").textContent = "素材保存在你的托管工作区。可在自己的多个项目中使用同一份文件。";
    $("upload-guide").textContent = "托管工作台接收 PNG、TMX 和 OGG 文件。素材和已发送的需求会保存在服务器。未发送的草稿只保存在当前标签页。请勿上传密钥或私密资料。";
    return;
  }
  $("setup-model").onclick = openSettings;
  $("defaults").innerHTML = budgetFields("default-",app.limits,app.prices);
  $("clear-key").checked = false;
  $("active-endpoint").textContent = s.active_url ? "实际连接 " + s.active_url + " · " + s.active_model : "";
  $("model-state").textContent = s.ready ? "已配置模型" : "尚未配置";
  $("model-url").value = s.url; $("model-name").value = s.model; $("model-key").value = "";
  $("model-key").placeholder = s.has_key ? "已保存" : "本地免鉴权服务可留空";
  $("key-hint").textContent = "密钥按服务地址保存。留空沿用此地址已有的密钥。";
  const keySource = {environment:"环境变量", saved:"本机保存", none:"未使用"}[s.key_source] || "未使用";
  $("env-hint").textContent = "当前密钥来源为" + keySource + "。" +
    (s.overrides.length ? "当前进程优先使用环境变量 " + s.overrides.map(k => "MOD_FACTORY_" + k).join("、") + "。" : "") +
    (s.unbound_key ? "已忽略未绑定地址的环境密钥。请同时设置 MOD_FACTORY_BASE_URL。" : "");
}
function openSettings() {
  if (!app.data?.capabilities.local_model) return;
  $("probe-result").textContent = "";
  renderSettings(); errorAt("settings-error"); menu(false); $("settings").showModal();
}
function renderQuota({used,limits}) {
  const rows = [["操作",used.jobs,limits.jobs],["模型调用",used.calls,limits.calls],
    ["已报告 Token",used.tokens,limits.tokens],["补图",used.images,limits.images],
    ["存储空间 (MiB)",Number((used.storage_bytes/1048576).toFixed(2)),limits.storage_mib]];
  $("account-usage").innerHTML = rows.map(([label,n,max]) =>
    '<div class="row-between"><span>' + label + '</span><strong>' + n.toLocaleString() + ' / ' +
    max.toLocaleString() + '</strong></div>').join("");
}
function listenAccount() {
  const channel = typeof BroadcastChannel === "function" ? new BroadcastChannel("mf-signout") : null;
  const leave = () => {
    try {
      for (let i=sessionStorage.length-1; i>=0; i--) {
        const key = sessionStorage.key(i);
        if (key.startsWith("mf:") || key.startsWith("revision:") || key.startsWith("reply:")) sessionStorage.removeItem(key);
      }
    } catch {}
    history.replaceState(null,"","/");
    location.reload();
  };
  if (channel) channel.onmessage = leave;
  window.addEventListener("pageshow",event => { if (event.persisted) location.reload(); });
  $("account-button").onclick = async () => {
    menu(false);
    $("account-info").textContent = app.data.account + " · " + (app.data.settings.ready ? "托管模型已配置" : "托管模型尚未配置");
    errorAt("account-error");
    $("account-usage").textContent = "正在读取账户用量…";
    $("account").showModal();
    try { renderQuota(await api("usage")); }
    catch (err) { $("account-usage").textContent = ""; errorAt("account-error",err.message); }
  };
  $("logout").onclick = async () => {
    try { await api("logout",{}); channel?.postMessage("logout"); leave(); }
    catch (err) { errorAt("account-error",err.message); }
  };
}
const searchTerms = {
  npc:"村民 角色 送礼 礼物 喜好 日程 双胞胎 夫妻 好友 亲属",
  item:"道具 礼物 鱼店 商店 商铺 杂货店", shop:"买卖 价格 商店 鱼店 威利 杂货店 皮埃尔 库存",
  fish:"鱼类 鱼种 鱼竿 海钓", dialogue:"对话 聊天", mail:"寄信 邮件", event:"过场 动画 选择 分支"
};
function renderModules() {
  const query = $("module-query").value.trim().toLowerCase();
  const matches = app.data.modules.filter(m => [m.id,m.title,m.scope,searchTerms[m.id],...m.monsters].join(" ").toLowerCase().includes(query));
  const localOnly = app.data.modules.filter(m => m.available === false).length;
  $("module-count").textContent = (localOnly ?
    "托管版可用 " + (app.data.modules.length - localOnly) + " 个模块，另有 " + localOnly + " 个模块需要在本地提供 DLL。" :
    "共有 " + app.data.modules.length + " 个玩法模块。") + "展开模块可查看作用和所需素材。";
  $("module-list").innerHTML = matches.map(m => '<details class="module-card"><summary>' + escapeHtml(m.title) + '<small>' +
    escapeHtml(m.id) + (m.available === false ? " · 仅限本地" : "") + '</small></summary><p>' + escapeHtml(m.scope) + '</p>' +
    (m.monsters.length ? '<p>可选怪物 · ' + escapeHtml(m.monsters.join("、")) + '</p>' : '') +
    (Object.keys(m.dependencies).length ? '<p class="hint">所需框架 · ' +
      escapeHtml(Object.entries(m.dependencies).map(([name,version]) => name + " ≥ " + version).join("、")) + '</p>' : '') + '<p class="hint">' +
    (Object.entries(m.assets).map(([slot,s]) => escapeHtml(assetLabel(slot,m.id)) + " · " + escapeHtml(specLabel(s))).join("<br>") || "无需上传素材") +
    '</p></details>').join("") || '<p class="empty">没有找到匹配的模块。</p>';
}
function renderExamples() {
  $("examples").innerHTML = app.data.examples.map(e => '<button type="button" class="example ' + e.id + '" data-example="' + e.id +
    '"><span class="example-art"><img src="/media/' + e.image + '" alt=""></span><span class="example-info"><strong>' +
    escapeHtml(e.title) + '</strong><small>' + escapeHtml(e.tags) + '</small>' + icon("right") + '</span></button>').join("");
  paint($("examples"));
}

async function route() {
  if (!app.data) return;
  clearTimeout(app.timer); menu(false); errorAt("page-error");
  const epoch = ++app.epoch, hash = location.hash.slice(1), match = /^p\/([a-f0-9]{24})$/.exec(hash);
  const page = match ? "project" : ["projects","modules","library"].includes(hash) ? hash : "home";
  app.current = match ? match[1] : null; app.detail = null;
  for (const view of document.querySelectorAll(".view")) view.hidden = view.id !== page;
  for (const link of document.querySelectorAll("[data-nav]")) {
    if (link.dataset.nav === (page === "project" ? "projects" : page)) link.setAttribute("aria-current","page");
    else link.removeAttribute("aria-current");
  }
  const title = {home:"创作工作台",projects:"我的项目",project:"项目详情",modules:"玩法目录",library:"素材库"}[page];
  $("crumb").textContent = title; document.title = title + " · 星露工坊"; window.scrollTo(0,0);
  if (page === "project") {
    $("detail").textContent = "正在读取项目…";
    await refreshDetail(app.current,epoch);
  } else if (page === "library") {
    await loadLibrary();
  } else if (page === "projects") {
    const rows = await api("projects"); if (epoch !== app.epoch) return;
    app.data.projects = rows; $("project-directory").textContent = app.data.directory || "当前账户的项目"; renderLists();
  } else {
    renderLists();
    if (page === "home") await refreshDrafts(epoch);
  }
}

function theme(dark) {
  document.documentElement.dataset.theme = dark ? "dark" : "light";
  $("theme").textContent = dark ? "浅色模式" : "深色模式";
  document.querySelectorAll("i[data-icon] canvas").forEach(canvas => canvas.remove());
  paint();
}
function listen() {
  listenComposer(openSettings);
  listenDetail();
  $("theme").onclick = () => {
    const dark = document.documentElement.dataset.theme !== "dark";
    theme(dark);
    try { localStorage.setItem("mf-theme",dark ? "dark" : "light"); } catch { notice("浏览器无法保存主题。"); }
  };
  $("settings-button").onclick = openSettings;
  $("module-query").oninput = renderModules;
  $("project-query").oninput = $("project-filter").onchange = renderLists;
  window.addEventListener("hashchange",() => route().catch(err => errorAt("page-error",err.message)));
  $("menu").onclick = () => menu(true); $("shade").onclick = () => menu(false);
  $("guide-button").onclick = () => $("guide").showModal();
  $("open-directory").onclick = () => api("directory",{}).catch(e => errorAt("page-error",e.message));
  $("offline-demo").onclick = async e => {
    const button = e.currentTarget; button.disabled = true;
    try {
      const result = await api("demo",{}); location.hash = "p/" + result.id;
    } catch (err) { errorAt("page-error",err.message); }
    finally { button.disabled = false; }
  };
  document.querySelectorAll(".close").forEach(b => { b.onclick = () => b.closest("dialog").close(); });
  $("settings").onclose = () => { $("model-key").value = ""; };
  $("settings-form").oninput = () => { $("probe-result").textContent = ""; };
  $("settings-form").onsubmit = async e => {
    e.preventDefault();
    errorAt("settings-error"); $("probe-result").textContent = "";
    const test = e.submitter === $("test-model");
    const payload = {url:$("model-url").value,model:$("model-name").value,apikey:$("model-key").value,
                     clear_key:$("clear-key").checked};
    const fields = e.target.querySelectorAll("button,input");
    fields.forEach(b => b.disabled = true);
    try {
      if (test) {
        $("probe-result").textContent = "正在测试，尚未保存…";
        const result = await api("probe",payload);
        $("probe-result").textContent = "连接通过，尚未保存 · " + result.model + " · " + result.url;
      } else {
        const prices = readPrices("default-");
        app.data.settings = await api("settings",payload);
        app.limits = readLimits("default-");
        app.prices = prices;
        let message = "模型配置已保存";
        try {
          localStorage.setItem("mf-prices:"+app.data.workspace,JSON.stringify(prices));
          localStorage.setItem("mf-limits:"+app.data.workspace,JSON.stringify(app.limits));
        } catch { message = "已保存模型配置。浏览器无法保存用量偏好。"; }
        renderSettings(); $("settings").close(); notice(message);
      }
    } catch (err) { $("probe-result").textContent = ""; errorAt("settings-error",err.message); }
    finally { fields.forEach(b => b.disabled = false); }
  };
}
async function start() {
  brand();
  $("compose").onsubmit = e => e.preventDefault();
  try {
    let dark = false;
    try { dark = localStorage.getItem("mf-theme") === "dark"; } catch {}
    theme(dark);
    app.data = await api("bootstrap");
    if (app.data.capabilities.hosted) listenAccount();
    app.limits = app.data.limits;
    app.prices = {};
    try { app.prices = JSON.parse(localStorage.getItem("mf-prices:"+app.data.workspace)) || {}; } catch {}
    try { app.limits = JSON.parse(localStorage.getItem("mf-limits:"+app.data.workspace)) || app.data.limits; } catch {}
    $("open-directory").hidden = !app.data.capabilities.directory;
    $("settings-button").hidden = !app.data.capabilities.local_model;
    $("upload-input").accept = app.data.capabilities.formats.join(",");
    renderSettings(); renderExamples(); renderModules();
    try { await loadDraft(); } catch (err) { errorAt("compose-error","恢复上次草稿失败。" + err.message); }
    listen(); await route();
  } catch (err) { errorAt("page-error",err.message); }
}
start();
