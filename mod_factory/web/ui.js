const $ = id => document.getElementById(id);
const labels = {awaiting_confirmation:"待确认方案", paused:"已暂停", service_error:"服务暂停", pending:"待处理", planning:"正在规划", running:"正在制作", built:"可下载", incomplete:"待完成",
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
const pill = status => '<span class="pill ' + (["failed","interrupted","publish_failed","storage_error","service_error"].includes(status) ? "bad" :
  ["incomplete","waiting_input","blocked","awaiting_confirmation","paused"].includes(status) ? "attention" : "") + '">' + escapeHtml(labels[status] || status) + '</span>';
const when = time => new Date(time * 1000).toLocaleString("zh-CN",{month:"short",day:"numeric",hour:"2-digit",minute:"2-digit"});
export const can = (p, action) => p.allowed_actions.includes(action);
export function button(action, name, value="", primary=false) {
  return '<button type="button" class="' + (primary ? "primary" : "secondary") + '" data-action="' +
    action + '" data-value="' + escapeHtml(value) + '">' + escapeHtml(name) + '</button>';
}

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
  const hosted = app.data?.capabilities.hosted;
  const options = {signal:AbortSignal.timeout(body ? 300000 : 20000),headers:{}};
  if (hosted) options.headers["X-Workspace"] = app.data.workspace;
  if (body !== undefined) {
    options.method = "POST";
    options.headers["Content-Type"] = "application/json";
    options.headers["X-Workbench"] = hosted ? "hosted" : "local";
    if (hosted && ["projects","demo"].includes(path)) {
      body = {...body,operation_id:crypto.randomUUID().replaceAll("-","")};
      delete body.limits;
      delete body.prices;
    }
    options.body = JSON.stringify(body);
    if (new Blob([options.body]).size > 64000000) throw new Error("本次提交超过 64 MB。请分批上传。");
  }
  const response = await fetch("/api/" + path, options);
  const value = await response.json();
  if (response.status === 401 || value.reload) location.reload();
  if (!response.ok) throw Object.assign(new Error(value.error || "请求失败，请重试。"), {status:response.status});
  if (value.wait_for_job) {
    for (;;) {
      await new Promise(resolve => setTimeout(resolve,750));
      const job = await api("jobs/" + value.wait_for_job);
      if (job.status === "succeeded") return job.result;
      if (!["queued","running"].includes(job.status))
        throw Object.assign(new Error(job.error || "任务已取消。"),{status:400});
    }
  }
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
function specLabel(s) {
  return (s.width && s.height ? s.width + " × " + s.height + " " : "") + s.file.split(".").pop().toUpperCase();
}
function assetLabel(slot, module, owners=[]) {
  const actions = {npc:"村民行走动作图",animal:"农场动物动作图",pet:"宠物动作图"};
  const label = slot === "sprite" ? actions[module] || slotNames.sprite :
    slot === "portrait" && module === "portrait" ? "对话表情图" : slotNames[slot] || slot;
  return (owners.length ? owners.join("、") + " · " : "") + label;
}
function decide(title, note, label, body="") {
  const dialog = $("decision");
  $("decision-title").textContent = title;
  $("decision-note").textContent = note;
  $("decision-body").innerHTML = body;
  $("accept").textContent = label;
  dialog.returnValue = "";
  dialog.showModal();
  return new Promise(resolve => dialog.addEventListener("close", () => resolve(dialog.returnValue === "accept"), {once:true}));
}
function budgetFields(prefix, values, prices={}) {
  const names = {calls:"模型调用次数", tokens:"Token 数", images:"补图张数"};
  return Object.entries(names).map(([key,name]) => '<label class="field">' + name + '<input id="' + prefix + key +
    '" type="number" required min="' + (key === "images" ? 0 : 1) + '" max="' + app.data.maximum[key] +
    '" value="' + escapeHtml(values[key]) + '"></label>').join("") +
    '<p>估算费用时，请填写每百万 Token 的单价。无需估算时两项都留空。</p>' +
    ["prompt_tokens","completion_tokens"].map((key,i) => '<label class="field">' + (i ? "输出" : "输入") +
      '单价（元）<input id="' + prefix + key + '" type="number" min="0" max="1000000" step="any" placeholder="可选" value="' +
      escapeHtml(prices[key] ?? "") + '"></label>').join("");
}
function readPrices(prefix) {
  const fields = ["prompt_tokens","completion_tokens"];
  if (fields.every(k => !$(prefix+k).value)) return {};
  if (fields.some(k => !$(prefix+k).value)) throw new Error("请填写两项单价，或同时留空。");
  return Object.fromEntries(fields.map(k => [k,Number($(prefix+k).value)]));
}
function readLimits(prefix) {
  return Object.fromEntries(Object.keys(app.data.limits).map(key => [key, Number($(prefix + key).value)]));
}
function renderLists() {
  const all = app.data.projects, current = all.filter(p => !p.archived);
  const rows = current.slice(0,7);
  $("recent").innerHTML = rows.map(r => {
    const duplicate = rows.some(other => other.id !== r.id && other.title === r.title);
    const label = duplicate ? r.mod_id.slice(-6) + " · " + r.title : r.title;
    return '<a href="#p/' + r.id + '" ' + (app.current === r.id ? 'aria-current="page"' : "") +
      ' title="' + escapeHtml(r.title + " · " + r.mod_id + " · " + when(r.updated)) + '">' +
      icon("chat") + '<span>' + escapeHtml(label) + '</span></a>';
  }).join("") || '<p class="empty-recent">还没有项目</p>';
  const query = $("project-query").value.trim().toLowerCase(), filter = $("project-filter").value;
  const matches = all.filter(p => {
    if (!!p.archived !== (filter === "archived")) return false;
    if (filter === "favorite" && !p.favorite) return false;
    if (filter === "built" && p.status !== "built") return false;
    if (filter === "attention" && ["running","built","planning"].includes(p.display_status)) return false;
    return [p.title,p.mod_id].join(" ").toLowerCase().includes(query);
  });
  $("project-list").innerHTML = matches.map(r => '<a class="project-row" href="#p/' + r.id + '"><span><strong>' +
    (r.favorite ? "★ " : "") + escapeHtml(r.title) + '</strong><small>' + escapeHtml(r.mod_id) + ' · ' +
    when(r.updated) + '</small></span>' + pill(r.display_status || r.status) + '</a>').join("") ||
    '<div class="empty">这里还没有项目。<a class="text-link" href="#home">去创作</a></div>';
  paint($("recent"));
}

export { $, app, icon, pill, escapeHtml, when, sources, paint, brand, api, errorAt, notice, menu, renderLists,
         specLabel, assetLabel, decide, budgetFields, readLimits, readPrices };
