"use strict";

const $ = id => document.getElementById(id);
const labels = {pending:"待处理", planning:"正在规划", running:"正在制作", built:"可下载", incomplete:"待完成",
  succeeded:"已完成", failed:"执行失败", interrupted:"已中断", waiting_input:"等待补充", blocked:"等待依赖",
  publish_failed:"打包失败", storage_error:"存储异常"};
const sources = {uploaded:"用户上传", generated:"模型生成", sample:"示例素材"};
const slotNames = {icon:"图标", portrait:"对话头像", sprite:"动作帧图", map:"地图", tiles:"图块", exterior:"建筑外观",
  track:"音频", runtime:"运行时文件", shop:"商店预览图"};
const symbols = {
  plus:"M12 5v14M5 12h14", up:"M12 19V5m-7 7 7-7 7 7", right:"M4 12h16m-6-6 6 6-6 6",
  more:"M4 12h1m6 0h1m6 0h1", chevron:"m9 5 7 7-7 7", x:"m6 6 12 12M18 6 6 18",
  desk:"M3 4h18v14H3zM8 21h8m-4-3v3M3 14h18", history:"M3 10a9 9 0 1 1 1 7M3 5v5h5m4-3v5l4 2",
  grid:"M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  sliders:"M4 6h7m4 0h5M4 12h2m4 0h10M4 18h10m4 0h2M11 4v4m-5 2v4m8 2v4",
  folder:"M3 7V5h7l2 2h9v12H3z", book:"M12 6C9 4 6 4 3 5v13c4-1 6-1 9 1 3-2 5-2 9-1V5c-3-1-6-1-9 1zm0 0v13",
  clip:"m8 13 7-7c4-4 8 1 4 5l-8 8c-5 5-11-1-6-6l8-8m-6 11c1 1 2 1 3 0l7-7",
  image:"M3 4h18v16H3zM3 16l5-5 4 4 3-3 6 6M15 8h1", menu:"M3 6h18M3 12h18M3 18h18",
  search:"M16 10a6 6 0 1 1-12 0 6 6 0 1 1 12 0zm-2 5 6 6", chat:"M3 4h18v13H9l-5 4v-4H3z",
  file:"M5 3h9l5 5v13H5zm9 0v6h5", download:"M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5",
  leaf:"M3 18C4 7 11 4 21 4c-1 11-7 16-15 13m0 2L16 9"
};
const app = {data:null, files:[], sample:null, current:null, timer:null, epoch:0, detail:null, sending:false,
  draftId:crypto.randomUUID().replaceAll("-",""), revision:0, turns:[], submitted:false};
const escapeHtml = value => String(value ?? "").replace(/[&<>"']/g, ch => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"})[ch]);
const icon = name => '<i data-icon="' + name + '" aria-hidden="true"></i>';
const pill = status => '<span class="pill ' + (["failed","interrupted","publish_failed","storage_error"].includes(status) ? "bad" :
  ["incomplete","waiting_input","blocked"].includes(status) ? "attention" : "") + '">' + escapeHtml(labels[status] || status) + '</span>';
const when = time => new Date(time * 1000).toLocaleString("zh-CN",{month:"short",day:"numeric",hour:"2-digit",minute:"2-digit"});

function paint(target = document) {
  for (const element of target.querySelectorAll("i[data-icon]:empty")) {
    const path = symbols[element.dataset.icon];
    if (!path) continue;
    element.setAttribute("aria-hidden", "true");
    const canvas = document.createElement("canvas");
    canvas.width = canvas.height = 48;
    const ctx = canvas.getContext("2d");
    ctx.scale(2,2); ctx.lineWidth = 1.7; ctx.lineCap = "round"; ctx.lineJoin = "round";
    ctx.strokeStyle = getComputedStyle(element).color;
    ctx.stroke(new Path2D(path));
    element.append(canvas);
  }
}
function brand() {
  const ctx = document.querySelector("[data-sprout]").getContext("2d");
  const rows = ["................","................",".........ddddd..","..dddd..dlllhd..","..dmhhd.dlmmd...","...dmhmdlmmd....","....dmmddmd.....",".....dddd.......",".......dd.......",".......dd.......",".....bbddbb.....","....bssbbsbb....","...bbssssssbb...","...bbbbbbbbbb...","................","................"];
  const colors = {d:"#345b35", l:"#71964b", m:"#53793f", h:"#a2ba64", b:"#765637", s:"#ae8053"};
  rows.forEach((row,y) => [...row].forEach((ch,x) => { if (colors[ch]) { ctx.fillStyle = colors[ch]; ctx.fillRect(x,y,1,1); } }));
}
async function api(path, body) {
  const options = body === undefined ? {} : {method:"POST",headers:{"Content-Type":"application/json","X-Workbench":"local"},body:JSON.stringify(body)};
  const response = await fetch("/api/" + path, options);
  const value = await response.json();
  if (!response.ok) throw Object.assign(new Error(value.error || "请求失败，请重试。"), {status:response.status});
  return value;
}
function errorAt(id, message = "") {
  const node = $(id); node.textContent = message; node.hidden = !message;
}
let noticeTimer;
function notice(message) {
  $("notice").textContent = message; $("notice").hidden = false;
  clearTimeout(noticeTimer); noticeTimer = setTimeout(() => { $("notice").hidden = true; }, 3200);
}
function menu(open) {
  document.body.classList.toggle("menu-open", open); $("shade").hidden = !open;
  $("menu").setAttribute("aria-expanded", String(open));
}
function renderSettings() {
  const s = app.data.settings;
  $("clear-key").checked = false;
  $("active-endpoint").textContent = s.active_url ? "实际连接 " + s.active_url + " · " + s.active_model : "";
  $("model-state").textContent = s.ready ? "已配置模型" : "尚未配置";
  $("model-url").value = s.url; $("model-name").value = s.model; $("model-key").value = "";
  $("model-key").placeholder = s.has_key ? "已保存" : "本地免鉴权服务可留空";
  $("key-hint").textContent = "密钥按服务地址保存。留空沿用此地址已有的密钥。";
  $("env-hint").textContent = s.overrides.length ? "当前进程优先使用环境变量 " + s.overrides.map(k => "MOD_FACTORY_" + k).join("、") + "。" : "";
}
function openSettings() {
  if (!app.data) return;
  $("probe-result").textContent = "";
  renderSettings(); errorAt("settings-error"); menu(false); $("settings").showModal();
}
function renderLists() {
  const rows = app.data.projects;
  $("recent").innerHTML = rows.slice(0,7).map(r => '<a href="#p/' + r.id + '" ' + (app.current === r.id ? 'aria-current="page"' : "") +
    ' title="' + escapeHtml(r.title) + '">' + icon("chat") + '<span>' + escapeHtml(r.title) + '</span></a>').join("") || '<p class="empty-recent">还没有项目</p>';
  $("project-list").innerHTML = rows.map(r => '<a class="project-row" href="#p/' + r.id + '"><span><strong>' + escapeHtml(r.title) +
    '</strong><small>' + escapeHtml(r.mod_id) + ' · ' + when(r.updated) + '</small></span>' + pill(r.status) + '</a>').join("") ||
    '<div class="empty">还没有项目。<a class="text-link" href="#home">开始制作模组</a></div>';
  paint($("recent"));
}
function specLabel(s) {
  return (s.width && s.height ? s.width + " × " + s.height + " " : "") + s.file.split(".").pop().toUpperCase();
}
function assetLabel(slot, module, owners=[]) {
  const actions = {npc:"村民行走动作图",animal:"农场动物动作图",pet:"宠物动作图"};
  const label = slot === "sprite" ? actions[module] || slotNames.sprite :
    slot === "portrait" && module === "portrait" ? "对话表情图" : slotNames[slot] || slot;
  return (owners.length ? owners.join("、") + " · " : "") + label;
}
function renderModules() {
  const query = $("module-query").value.trim().toLowerCase();
  const matches = app.data.modules.filter(m => [m.id,m.title,m.scope,...m.monsters].join(" ").toLowerCase().includes(query));
  $("module-count").textContent = "共有 " + app.data.modules.length + " 个玩法模块。展开模块可查看作用和所需素材。";
  $("module-list").innerHTML = matches.map(m => '<details class="module-card"><summary>' + escapeHtml(m.title) + '<small>' +
    escapeHtml(m.id) + '</small></summary><p>' + escapeHtml(m.scope) + '</p>' +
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
function renderAttachments() {
  $("attachments").innerHTML = app.files.map((f,index) => '<div class="chip">' + icon("file") + '<span title="' + escapeHtml(f.name) + '">' +
    (f.sample ? "示例 · " : "") + escapeHtml(f.name) + '</span><input data-alias="' + index + '" maxlength="32" aria-label="素材别名 ' +
    escapeHtml(f.name) + '" title="素材别名" value="' + escapeHtml(f.alias) + '"><button type="button" class="icon-button" data-remove="' +
    index + '" aria-label="移除 ' + escapeHtml(f.name) + '">' + icon("x") + '</button></div>').join("");
  paint($("attachments"));
}
function policy() {
  $("policy-text").textContent = $("auto").checked ? "缺少定尺寸 PNG 时，才调用模型补画。" : "已关闭 AI 补图，缺图时会等你上传。";
}
async function fileAlias(file) {
  const ext = file.name.split(".").pop().toLowerCase();
  const simple = {tmx:"map", ogg:"track", dll:"runtime"};
  if (simple[ext]) return simple[ext];
  const header = new DataView(await file.slice(0,24).arrayBuffer());
  if (header.byteLength === 24 && header.getUint32(0) === 0x89504e47) {
    const size = header.getUint32(16) + "x" + header.getUint32(20);
    const known = {"16x16":"icon", "64x128":"sprite", "64x64":"portrait", "128x192":"portrait",
      "64x96":"sprite", "128x256":"sprite", "48x64":"exterior", "32x16":"shop"};
    if (known[size]) return known[size];
  }
  return file.name.toLowerCase().replace(/\.[^.]+$/,"").replace(/[^a-z0-9_]+/g,"_").replace(/^[^a-z]+/,"").slice(0,28) || "asset";
}
function encoded(file) {
  if (file.size > 24000000) throw new Error("单个素材最多 24 MB。");
  return new Promise((resolve,reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.split(",")[1]);
    reader.onerror = () => reject(new Error("无法读取文件，请重新选择。"));
    reader.readAsDataURL(file);
  });
}
async function submission(f) {
  if (f.stored) return {alias:f.alias, stored:f.stored};
  return f.sample ? {alias:f.alias, sample:f.sample} : {alias:f.alias, name:f.name, data:await encoded(f.file)};
}
function draft() {
  try {
    sessionStorage.setItem("mod-workbench-draft", JSON.stringify({text:$("request").value, auto:$("auto").checked,
      id:app.draftId, revision:app.revision, submitted:app.submitted}));
  } catch {}
}
function renderConversation() {
  const chat = $("intake-chat");
  chat.replaceChildren();
  for (const turn of app.turns) {
    for (const [speaker, text] of [["player",turn.text],["assistant",turn.reply]]) {
      const message = document.createElement("p");
      message.className = speaker; message.textContent = text;
      message.setAttribute("aria-label",speaker === "player" ? "你的消息" : "工作台回复");
      chat.append(message);
    }
  }
  chat.hidden = !app.turns.length; chat.scrollTop = chat.scrollHeight;
  $("request").placeholder = app.turns.length ? "继续描述你的玩法……" : $("request").defaultPlaceholder;
}
function applyReview(review) {
  app.revision = review.revision; app.turns = review.turns;
  app.files = Object.entries(review.files).map(([alias,s]) => ({alias,name:s.name,stored:alias,
    sample:s.kind === "sample" ? s.name : undefined}));
  $("auto").checked = review.generate_missing;
  policy(); renderAttachments(); renderConversation();
}
async function loadDraft() {
  $("request").defaultPlaceholder = $("request").placeholder;
  let saved;
  try {
    saved = JSON.parse(sessionStorage.getItem("mod-workbench-draft") || "{}");
  } catch {}
  saved = saved || {};
  $("request").value = saved.text || ""; $("auto").checked = saved.auto !== false;
  policy();
  if (!saved.submitted || !/^[0-9a-f]{32}$/.test(saved.id)) return;
  app.draftId = saved.id; app.submitted = true; app.revision = saved.revision || 0;
  try {
    const review = await api("intake/" + app.draftId);
    if (review.id) {
      resetComposer(); if (!location.hash || location.hash === "#home") location.hash = "p/" + review.id;
      return;
    }
    if (review.pending_text && !$("request").value) $("request").value = review.pending_text;
    else if (review.status === "ready") $("request").value = review.turns.at(-1).text;
    else if (review.revision > app.revision && review.turns.at(-1)?.text === $("request").value.trim()) $("request").value = "";
    applyReview(review);
    if (review.error) errorAt("compose-error", review.error);
    if (typeof saved.auto === "boolean") { $("auto").checked = saved.auto; policy(); }
    draft();
  } catch (err) {
    if (err.status !== 404) throw err;
    app.revision = 0; app.submitted = false; draft();
  }
}
function resetComposer() {
  app.draftId = crypto.randomUUID().replaceAll("-",""); app.revision = 0; app.turns = []; app.submitted = false;
  $("request").value = ""; app.files = []; app.sample = null; $("use-sample").hidden = true;
  $("auto").checked = true; policy(); draft(); errorAt("compose-error"); renderAttachments(); renderConversation();
}
function renderDrafts() {
  const rows = app.data.drafts.filter(r => r.id !== app.draftId || !app.submitted);
  $("draft-section").hidden = !rows.length;
  $("draft-list").innerHTML = rows.map(r => '<button class="project-row" data-draft="' + r.id +
    '"><span>' + escapeHtml(r.title) + '</span><small>' + when(r.updated) + '</small></button>').join("");
}
async function refreshDrafts(epoch) {
  const rows = await api("drafts");
  if (epoch !== app.epoch) return;
  app.data.drafts = rows;
  renderDrafts();
}
async function resumeDraft(key) {
  if (app.sending) return;
  const review = await api("intake/" + key);
  if (review.id) { location.hash = "p/" + review.id; return; }
  resetComposer(); app.draftId = key; app.submitted = true; applyReview(review);
  $("request").value = review.pending_text || (review.status === "ready" ? review.turns.at(-1).text : "");
  draft(); renderDrafts(); $("request").focus();
}
function newProject() {
  if (app.sending || !app.data) return;
  if (app.submitted) resetComposer();
  menu(false);
  if ($("home").hidden) {
    window.addEventListener("hashchange",() => $("request").focus(),{once:true});
    location.hash = "home";
  } else {
    $("request").focus();
    refreshDrafts(app.epoch).catch(err => errorAt("page-error", err.message));
  }
}
function selectExample(key) {
  if (app.sending) return;
  const example = app.data.examples.find(e => e.id === key);
  if (!example) return;
  app.files = app.files.filter(f => !f.sample);
  app.sample = example; $("request").value = example.request; $("use-sample").hidden = false;
  draft(); errorAt("compose-error"); renderAttachments(); $("request").focus();
}
function useSample() {
  if (!app.sample) return;
  for (const [alias,name] of Object.entries(app.sample.files)) {
    if (!app.files.some(f => f.alias === alias)) app.files.push({alias,name,sample:name});
  }
  renderAttachments(); notice("已添加示例中缺少的素材");
}
async function addDraftFiles(files) {
  if (app.files.length + files.length > 48) throw new Error("一次最多上传 48 个素材。");
  for (const file of files) {
    if (file.size > 24000000) throw new Error("单个素材最多 24 MB。");
    let base = await fileAlias(file), alias = base, suffix = 2;
    const placeholder = app.files.find(f => f.sample && (f.alias === base || f.name === file.name));
    if (placeholder) { alias = placeholder.alias; app.files.splice(app.files.indexOf(placeholder),1); }
    while (app.files.some(f => f.alias === alias)) alias = base.slice(0,28) + "_" + suffix++;
    app.files.push({alias,name:file.name,file});
  }
  renderAttachments();
}
async function submit(event) {
  event.preventDefault();
  if (app.sending || !app.data) return;
  errorAt("compose-error");
  if (!$("request").value.trim()) { errorAt("compose-error","请先填写想做的玩法。"); $("request").focus(); return; }
  app.sending = true;
  app.submitted = true; draft();
  const controls = $("compose").querySelectorAll("button, input, textarea");
  controls.forEach(control => { control.disabled = true; });
  $("intake-hint").textContent = "正在判断需求…";
  try {
    const files = await Promise.all(app.files.map(submission));
    const result = await api("projects", {draft_id:app.draftId, revision:app.revision,
      request:$("request").value,files,generate_missing:$("auto").checked});
    if (result.id) {
      resetComposer();
      if (!$("home").hidden) location.hash = "p/" + result.id;
      else { app.data.projects = await api("projects"); renderLists(); notice("项目已创建，可在项目记录中查看。"); }
    } else {
      if (!result.error) $("request").value = "";
      applyReview(result); draft();
      if (result.error) {
        errorAt("compose-error",result.error);
        if (!app.data.settings.ready) openSettings();
      }
    }
  } catch (err) { errorAt("compose-error",err.message); }
  finally {
    app.sending = false; controls.forEach(control => { control.disabled = false; });
    $("intake-hint").textContent = "先聊清玩法，需求明确后自动开始制作。";
    if (!$("home").hidden && !$("settings").open && !location.hash.startsWith("#p/")) $("request").focus();
  }
}
function actionButton(action, label, disabled, data="") {
  return '<button class="secondary" data-action="' + action + '" ' + data + (disabled ? ' disabled' : '') + '>' + label + '</button>';
}
function assetArea(p) {
  const busy = Boolean(p.activity);
  const explanation = p.generate_missing ? "缺少定尺寸 PNG 时，模型才会补画。" : "已关闭 AI 补图，缺图时会等你上传。";
  let html = '<section class="panel"><h2>项目素材</h2><div class="policy"><span><strong>优先使用你上传的素材。</strong>' +
    explanation + '</span><label class="toggle"><input id="project-auto" type="checkbox" ' + (p.generate_missing ? 'checked ' : '') +
    (busy ? 'disabled ' : '') + '><span class="switch"></span>允许 AI 补图</label></div>';
  for (const f of p.files) {
    const alias = escapeHtml(f.alias);
    html += '<div class="asset-row">' + (f.picture ? '<img src="/api/projects/' + p.id + '/image/' + encodeURIComponent(f.alias) +
      '" alt="">' : '<span class="asset-icon">' + icon("file") + '</span>') + '<div class="asset-info"><strong>' +
      escapeHtml(f.name) + '</strong><p>' + (f.slot ? escapeHtml(assetLabel(f.slot,f.module,f.owners)) + ' · ' : '') +
      escapeHtml(sources[f.kind] || f.kind) + ' · ' + alias + '</p></div>' +
      actionButton("upload","替换",busy,'data-slot="' + alias + '"') + '</div>';
  }
  for (const m of p.missing) {
    const alias = escapeHtml(m.alias);
    const options = m.candidates.map(k => '<option value="' + escapeHtml(k) + '">' + escapeHtml(k) + '</option>').join("");
    html += '<div class="asset-row"><span class="asset-icon">' + icon(m.can_draw ? "image" : "file") +
      '</span><div class="asset-info"><strong>缺少 ' + escapeHtml(assetLabel(m.slot,m.module,m.owners)) + '</strong><p>' +
      escapeHtml(specLabel(m.spec)) + ' · ' + alias + ' · ' + (options ? "可使用已有素材" : m.can_draw ? "可由模型补画" : "需上传文件") +
      '</p>' + (p.art_errors[m.alias] ? '<p class="form-error">' + escapeHtml(p.art_errors[m.alias]) + '</p>' : '') +
      '</div><div class="asset-actions">' + (options ? '<select aria-label="已有素材" id="bind-' + alias + '">' + options + '</select>' +
      actionButton("bind","使用已有素材",busy,'data-slot="' + alias + '"') : '') +
      actionButton("upload","上传素材",busy,'data-slot="' + alias + '"') + '</div></div>';
  }
  if (!p.files.length && !p.missing.length) html += '<p class="hint">' + (p.tasks.length ? "当前方案无需上传素材。" : "项目分工确定后，这里会列出所需素材。") + '</p>';
  if (!busy && p.missing.some(m => m.can_draw && !m.candidates.length)) html += '<div class="detail-action">' +
    actionButton("generate","调用模型补画缺图",false) + '</div>';
  return html + '</section>';
}
function renderDetail(p) {
  const busy = Boolean(p.activity);
  const question = p.planner.status === "waiting_input" && !p.tasks.length;
  let html = '<div class="project-heading"><div><h1>项目详情</h1><small>' + escapeHtml(p.mod_id) + '</small></div>' +
    pill(p.status) + actionButton("directory","打开项目文件夹",false) + '</div><section class="panel"><h2>玩法需求</h2><p class="project-request">' + escapeHtml(p.request) + '</p>';
  for (const a of p.answers) html += '<hr><p>' + escapeHtml(a.question) + '</p><p><strong>你的回答　</strong>' + escapeHtml(a.answer) + '</p>';
  html += '</section><section class="panel"><div class="row-between"><h2>制作进度</h2>' + (p.release && p.status === "built" ?
    '<a class="primary" href="/api/projects/' + p.id + '/download" download>' + icon("download") + '下载 ZIP</a>' : '') + '</div>';
  if (busy) html += '<p role="status">' + escapeHtml(p.activity) + '</p>';
  if (p.release) html += '<p class="hint">静态检查：' + (p.release.checks?.static === "passed" ? "通过" : "待确认") +
    ' · 游戏试玩：' + ({passed:"通过",failed:"未通过"}[p.release.checks?.game] || "待试玩") + '</p>';
  if (p.error || p.service) html += '<p class="form-error">' + escapeHtml(p.error || p.service.message) + '</p>';
  if (p.planner.message && !question && !p.service) html += '<p>' + escapeHtml(p.planner.message) + '</p>';
  if (question) html += '<form id="answer-form"><label class="field">' + escapeHtml(p.planner.message) +
    '<textarea id="reply" maxlength="6000" required rows="2"></textarea></label><button class="primary detail-action"' + (busy ? ' disabled' : '') + '>回答并继续</button></form>';
  for (const t of p.tasks) html += '<div class="task-row"><div class="row-between"><strong>' + escapeHtml(t.title) + ' · ' + escapeHtml(t.id) +
    '</strong>' + pill(t.status) + '</div><p>' + escapeHtml(t.goals.join(" ")) + '</p>' + (t.message ? '<p>' + escapeHtml(t.message) + '</p>' : '') +
    (["failed","interrupted"].includes(t.status) ? actionButton("retry","重试任务",busy,'data-task="' + escapeHtml(t.id) + '"') : '') + '</div>';
  if (p.uncovered.length) html += '<p class="form-error">方案尚未覆盖　' + escapeHtml(p.uncovered.map(x => typeof x === "string" ? x : JSON.stringify(x)).join("、")) + '</p>';
  if (!busy && !p.release && !question) html += '<div class="detail-action">' + actionButton("resume",p.service ? "重试模型服务" :
    ["failed","interrupted"].includes(p.planner.status) ? "重新规划" : "继续制作",false) + '</div>';
  html += '</section>' + assetArea(p);
  if (p.settings_report) html += '<details class="panel"><summary>查看设定来源</summary><pre class="report">' + escapeHtml(p.settings_report) + '</pre></details>';
  $("detail").innerHTML = html; paint($("detail"));
}
async function refreshDetail(id, epoch) {
  const p = await api("projects/" + id);
  if (epoch !== app.epoch || app.current !== id) return;
  app.detail = p; renderDetail(p);
  const index = app.data.projects.findIndex(r => r.id === id);
  if (index !== -1) app.data.projects.splice(index,1);
  app.data.projects.push(p); app.data.projects.sort((a,b) => b.updated - a.updated); renderLists();
  clearTimeout(app.timer);
  if (p.activity) app.timer = setTimeout(() => refreshDetail(id,epoch).catch(e => errorAt("page-error",e.message)),1000);
}
async function route() {
  if (!app.data) return;
  clearTimeout(app.timer); menu(false); errorAt("page-error");
  const epoch = ++app.epoch, hash = location.hash.slice(1), match = /^p\/([a-f0-9]{24})$/.exec(hash);
  const page = match ? "project" : ["projects","modules"].includes(hash) ? hash : "home";
  app.current = match ? match[1] : null; app.detail = null;
  for (const view of document.querySelectorAll(".view")) view.hidden = view.id !== page;
  for (const link of document.querySelectorAll("[data-nav]")) {
    if (link.dataset.nav === (page === "project" ? "projects" : page)) link.setAttribute("aria-current","page");
    else link.removeAttribute("aria-current");
  }
  const title = {home:"创作工作台",projects:"项目记录",project:"项目详情",modules:"模块目录"}[page];
  $("crumb").textContent = title; document.title = title + " · 星露工坊"; window.scrollTo(0,0);
  if (page === "project") {
    $("detail").textContent = "正在读取项目…";
    await refreshDetail(app.current,epoch);
  } else if (page === "projects") {
    const rows = await api("projects"); if (epoch !== app.epoch) return;
    app.data.projects = rows; $("project-directory").textContent = app.data.directory; renderLists();
  } else {
    renderLists();
    if (page === "home") await refreshDrafts(epoch);
  }
}
async function perform(action,payload={}) {
  const id = app.current, epoch = app.epoch;
  if (!id || !app.detail || app.detail.activity) return;
  errorAt("page-error"); const previous = app.detail;
  app.detail = {...previous,activity:"正在提交"}; renderDetail(app.detail);
  try {
    await api("projects/" + id + "/" + action,payload);
    await refreshDetail(id,epoch);
  } catch (err) {
    if (epoch === app.epoch) { app.detail = previous; renderDetail(previous); errorAt("page-error",err.message); }
  }
}
function uploadSlot(alias) {
  const input = document.createElement("input"), id = app.current;
  input.type = "file";
  const need = app.detail.missing.find(m => m.alias === alias);
  input.accept = need ? "." + need.spec.file.split(".").pop() : ".png,.tmx,.ogg,.dll";
  input.onchange = async () => {
    try {
      if (!input.files.length) return;
      const file = input.files[0], data = await encoded(file);
      if (id === app.current) await perform("assets",{files:[{alias,name:file.name,data}]});
    } catch (err) { errorAt("page-error",err.message); }
  };
  input.click();
}
function listen() {
  window.addEventListener("hashchange",() => route().catch(err => errorAt("page-error",err.message)));
  $("menu").onclick = () => menu(true); $("shade").onclick = () => menu(false);
  $("new-project").onclick = newProject; $("settings-button").onclick = openSettings;
  $("guide-button").onclick = () => $("guide").showModal();
  $("open-directory").onclick = () => api("directory",{}).catch(e => errorAt("page-error",e.message));
  $("offline-demo").onclick = async e => {
    const button = e.currentTarget; button.disabled = true;
    try {
      const result = await api("demo",{}); location.hash = "p/" + result.id;
    } catch (err) { errorAt("page-error",err.message); }
    finally { button.disabled = false; }
  };
  $("draft-list").onclick = e => {
    const b = e.target.closest("[data-draft]");
    if (b) resumeDraft(b.dataset.draft).catch(err => errorAt("compose-error",err.message));
  };
  document.querySelectorAll(".close").forEach(b => { b.onclick = () => b.closest("dialog").close(); });
  $("module-query").oninput = renderModules; $("upload").onclick = () => $("upload-input").click();
  $("use-sample").onclick = useSample;
  $("upload-input").onchange = async e => {
    try { errorAt("compose-error"); await addDraftFiles(Array.from(e.target.files)); }
    catch (err) { errorAt("compose-error",err.message); }
    finally { e.target.value = ""; renderAttachments(); }
  };
  $("attachments").oninput = e => { if (e.target.dataset.alias !== undefined) app.files[Number(e.target.dataset.alias)].alias = e.target.value; };
  $("attachments").onclick = e => {
    const b = e.target.closest("[data-remove]"); if (b) { app.files.splice(Number(b.dataset.remove),1); renderAttachments(); }
  };
  $("examples").onclick = e => { const b = e.target.closest("[data-example]"); if (b) selectExample(b.dataset.example); };
  $("auto").onchange = () => { policy(); draft(); }; $("request").oninput = draft;
  $("compose").onsubmit = submit;
  $("request").onkeydown = e => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); $("compose").requestSubmit(); }
  };
  window.addEventListener("keydown",e => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k" && !document.querySelector("dialog[open]")) {
      e.preventDefault(); newProject();
    }
    if (e.key === "Escape") menu(false);
  });
  $("settings-form").onsubmit = async e => {
    e.preventDefault(); errorAt("settings-error"); $("probe-result").textContent = "";
    const test = e.submitter === $("test-model");
    const buttons = e.target.querySelectorAll('button[type="submit"]');
    buttons.forEach(b => b.disabled = true);
    try {
      app.data.settings = await api("settings",{url:$("model-url").value,model:$("model-name").value,
        apikey:$("model-key").value,clear_key:$("clear-key").checked});
      renderSettings();
      if (test) {
        $("probe-result").textContent = "正在测试已保存的配置…";
        const result = await api("probe",{});
        $("probe-result").textContent = "连接通过 · " + result.model + " · " + result.url;
      } else { $("settings").close(); notice("模型配置已保存"); }
    } catch (err) { $("probe-result").textContent = ""; errorAt("settings-error",err.message); }
    finally { buttons.forEach(b => b.disabled = false); }
  };
  $("detail").onchange = e => { if (e.target.id === "project-auto") perform("preference",{generate_missing:e.target.checked}); };
  $("detail").onsubmit = e => {
    if (e.target.id === "answer-form") { e.preventDefault(); perform("answer",{text:$("reply").value}); }
  };
  $("detail").onclick = e => {
    const b = e.target.closest("[data-action]"); if (!b || b.disabled) return;
    const action = b.dataset.action, alias = b.dataset.slot, p = app.detail;
    if (action === "directory") api("projects/" + p.id + "/directory",{}).catch(err => errorAt("page-error",err.message));
    if (action === "upload") uploadSlot(alias);
    if (action === "bind") perform("assets",{files:[{alias,existing:$("bind-" + alias).value}]});
    if (action === "generate") perform("generate");
    if (action === "retry") perform("resume",{retry:[b.dataset.task]});
    if (action === "resume") perform("resume",{retry:p.service ? ["@service"] :
      ["failed","interrupted"].includes(p.planner.status) ? ["@plan"] : []});
  };
}
async function start() {
  brand(); paint(); listen();
  try {
    const [data] = await Promise.all([api("bootstrap"), loadDraft()]);
    app.data = data; renderSettings(); renderExamples(); renderModules(); await route();
  } catch (err) { errorAt("page-error",err.message); }
}
start();
