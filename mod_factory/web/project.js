import { $, app, icon, pill, escapeHtml, sources, paint, api, errorAt, notice, renderLists, button, can,
  specLabel, assetLabel, decide, budgetFields, readLimits, readPrices } from "./ui.js";
import { pick, uploadFile } from "./workspace.js";
import { compare, draftKey, editor, history as versionHistory } from "./versions.js";

const esc = escapeHtml;
const drawable = p => p.missing.filter(m => m.can_draw && !m.candidates.length);
const target = (p,alias) => p.missing.find(m => m.alias === alias) || p.files.find(f => f.alias === alias);
const label = f => f.slot ? assetLabel(f.slot,f.module,f.owners) : f.name;
const limitNames = {calls:"模型调用次数", tokens:"已报告的 Token 数", images:"补图张数"};
const taskStages = {"project-outline":"任务分配","project-task":"任务规划","project-repair":"局部修复"};
const taskId = value => typeof value === "string" && /^[a-z][a-z0-9_]{0,31}$/.test(value) ? value : "";
function exhausted(p, includeImages=false) {
  if (app.data.capabilities.hosted || !can(p,"limits")) return [];
  return Object.keys(limitNames).filter(k => (includeImages || k !== "images") && p.usage[k] >= p.usage.limits[k]);
}
function limitAdvice(p, fields) {
  const names = fields.map(k => limitNames[k]).join("、");
  const atMaximum = fields.some(k => p.usage[k] >= app.data.maximum[k]);
  return "项目已达到" + names + "上限。" + (atMaximum ?
    "已用量达到工作台允许的最高值，无法再提高上限。" : "请在下方「用量设置」中提高上限。");
}
function productionCost(p, count) {
  const compile = app.data.capabilities.hosted ? "工作台会编译并打包" : "工作台将在本地编译并打包";
  const text = p.compile_only ? (p.missing.length ? "素材齐全后，" : "") + compile + "，这一步无需调用模型。" :
    "制作内容时可能调用模型并产生费用。";
  const art = !count ? "" : p.generate_missing ?
    "将尝试用模型补画 " + count + " 张图片，可能产生费用。优先使用你上传的图片。" :
    "请先上传图片。如果选择模型补画，可能产生费用。";
  return '<p>' + art + text + '</p>';
}
function stages(p) {
  const done = p.tasks.filter(t => t.status === "succeeded").length;
  const stage = p.release ? 4 : !p.tasks.length || p.status === "awaiting_confirmation" ? 1 :
    done === p.tasks.length ? 3 : 2;
  return '<div class="stages">' + ["需求确认","方案规划","内容制作","检查打包"].map((s,i) =>
    '<div class="' + (i < stage ? "done" : i === stage ? "here" : "") + '"><span>' +
    (i < stage ? "✓" : i+1) + '</span>' + s + '</div>').join("") + '</div>';
}
function nextStep(p) {
  const question = can(p,"answer"), count = drawable(p).length;
  const planFailed = !p.tasks.length && ["failed","interrupted"].includes(p.planner.status);
  const budget = p.service?.kind === "budget";
  const limits = exhausted(p);
  const blocked = limits.length > 0 && !p.tasks.length && p.planner.status !== "succeeded" &&
    (question || can(p,"resume") || can(p,"service"));
  const artLimits = count ? exhausted(p,true) : [];
  const artBlocked = budget && artLimits.length > 0 && p.generate_missing && can(p,"assets") && can(p,"service");
  const localBuild = p.compile_only && !p.missing.length;
  const budgetCleared = budget && !app.data.capabilities.hosted && (localBuild || (!limits.length && !artLimits.length));
  const wait = Math.max(0,Math.ceil((p.service?.retry_at || 0) - Date.now()/1000));
  let html = '<section class="panel next-step">';
  if (p.archived) html += '<h2>项目已归档</h2><p>恢复项目后可继续操作。</p>';
  else if (p.activity) html += '<div class="row-between"><h2 role="status">' + esc(p.activity) + '</h2>' +
    (can(p,"pause") ? button("pause","暂停制作") : "") + '</div><p>可以离开此页面。暂停会阻止后续请求，已发出的请求仍可能计费。</p>';
  else if (p.release) html += '<div class="row-between"><h2>模组已打包 · V' + p.versions[0].number + '</h2><a class="primary" href="/api/projects/' +
    p.id + '/download" download>' + icon("download") + '下载 ZIP</a></div>';
  else if (blocked && !question) html += '<h2>继续规划需要调用模型</h2>';
  else if (artBlocked) html += '<h2>自动补图已暂停</h2>';
  else if (budgetCleared) html += '<h2>可以继续上次暂停的步骤</h2>' +
    (p.tasks.length ? "" : '<p>继续规划将调用模型，可能产生费用。</p>');
  else if (p.service) html += '<h2>' + (budget ? "已达到用量上限" : "制作已暂停") + '</h2><p>' +
    (budget ? (can(p,"limits") ? "请先调整用量设置，再继续制作。" : "请检查账户额度或联系管理员。") :
     wait ? "服务暂时不可用，请等待约 " + wait + " 秒后再试。" :
     p.tasks.length ? "已保存项目进度。" : "已保存项目进度。继续时可能产生模型费用。") + '</p>';
  else if (planFailed) {
    const stage = {...taskStages, intent:"需求拆解", "wiki-review":"资料复核", "project-prices":"价格复核",
      "gameplay-conditions":"玩法条件检查","project-plan":"制作方案检查"}[p.planner.message?.split(" ")[0]];
    const task = taskId(p.planner.message?.match(/^project-(?:task|repair) \(([^)]+)\)/)?.[1]);
    html += '<h2>' + (typeof stage === "string" ? stage + '未通过' : '还没生成可制作的方案') +
      (task ? " · " + esc(task) : "") +
      '</h2><p>已保留需求和素材。可以修改需求，或从未完成的步骤继续。重新请求模型会消耗额度。</p>';
  }
  else if (question) html += '<form id="answer-form"><label class="field">' + esc(p.planner.message) +
    '<textarea id="reply" maxlength="6000" required placeholder="补充玩法细节"></textarea></label>' +
    '<button class="primary detail-action"' + (blocked ? " disabled" : "") + '>回答并继续</button></form>';
  else if (p.uncovered.length) html += '<h2>还有玩法没有纳入方案</h2><p>' +
    esc(p.uncovered.map(x => typeof x === "string" ? x : JSON.stringify(x)).join("、")) + '</p>';
  else if (Object.keys(p.binding_errors).length) html += '<h2>请先替换用途不符的素材</h2><p>在项目素材中查看文件要求。替换后即可核对方案。</p>';
  else if (can(p,"confirm")) html += '<h2>请确认制作方案</h2><p>共 ' + p.tasks.length + ' 项任务，已提供 ' +
    p.files.length + ' 份素材。' + (p.missing.length ? '还需 ' + p.missing.length + ' 份素材。' : "无需再补充素材。") + '</p>';
  else if (p.status === "paused") html += '<h2>已暂停制作</h2><p>已完成的任务会保留。</p>';
  else if (p.missing.length) html += '<h2>还需 ' + p.missing.length + ' 份素材</h2><p>请先上传或从素材库选择。' +
    (count ? '其中 ' + count + ' 张图片可由模型补画。' : "") + '</p>';
  else html += '<h2>请检查制作进度</h2>';
  if (blocked) html += '<p class="form-error">' + limitAdvice(p,limits) + '</p>';
  if (p.tasks.length && (can(p,"confirm") || can(p,"resume") || can(p,"service")))
    html += productionCost(p,artLimits.length ? 0 : count);
  if (artLimits.length && !p.archived)
    html += '<p class="form-error">暂时无法补画。可以直接上传图片。' + limitAdvice(p,artLimits) + '</p>';
  if (p.release) html += '<p class="hint">静态检查：' + (p.release.checks?.static === "passed" ? "通过" : "待确认") +
    ' · ZIP 玩法检查：' + (p.release.archive_audit?.status === "passed" ? "通过" : "未记录") +
    ' · 游戏试玩：' + ({passed:"通过",failed:"未通过"}[p.release.checks?.game] || "待试玩") + '</p>';
  if (p.release) html += '<details><summary>如何安装和试玩</summary><ol>' +
    '<li>安装 SMAPI 和 Content Patcher。解压 ZIP，查看每个 manifest.json 中列出的其他依赖。</li>' +
    '<li>把解压后包含 manifest.json 的各个模组文件夹放进游戏目录的 Mods 文件夹。更新时先移走旧版。</li>' +
    '<li>通过 SMAPI 启动游戏，检查加载日志，使用测试存档核对玩法。</li></ol></details>';
  if (p.play_checks.length) html += '<details class="play-checks"><summary>本版建议复测（' + p.play_checks.length +
    ' 项）</summary>' + p.play_checks.map(t => '<p>' + esc(t) + '</p>').join("") + '</details>';
  if (p.settings_status === "partial" || p.gameplay_conditions?.status === "partial")
    html += '<p class="form-error">部分玩法仍待确认。请核对设定来源和玩法条件。</p>';
  if (p.settings_status === "unavailable") html += '<p class="form-error">设定来源记录缺失或校验失败。</p>';
  if (p.error || (p.service && !(budget && (blocked || artBlocked || budgetCleared))))
    html += '<p class="form-error">' + escapeHtml(p.error || p.service.message) + '</p>';
  if (p.planner.message && !question && !p.service)
    html += planFailed ? '<details><summary>查看规划失败原因</summary><p>' + esc(p.planner.message) + '</p></details>' :
      '<p>' + esc(p.planner.message) + '</p>';
  if (!p.activity) {
    html += '<div class="asset-actions">';
    if (can(p,"confirm")) html += button("confirm","确认并开始制作","",true);
    if (!blocked && !artBlocked && can(p,"service") && !wait) {
      html += button("service",budget ? (p.tasks.length ? "继续制作" : "继续规划") : "恢复模型服务");
      if (p.can_fast_retry && !app.data.capabilities.hosted) html += button("fast-retry","仅下次调用关闭思考并重试");
    }
    if (!blocked && can(p,"resume")) html += button("resume",p.tasks.length ? "继续制作" : "继续规划");
    if (!blocked && can(p,"replan")) html += button("replan","修改需求并重新规划");
    if (p.previous_release && !p.versions.some(v => !v.current)) html += '<a class="secondary" href="/api/projects/' + p.id + '/previous" download>下载上次成品</a>';
    html += '</div>';
  }
  return html + '</section>';
}
function assetArea(p) {
  const edit = can(p,"assets");
  let html = '<section class="panel"><div class="row-between"><h2>项目素材</h2><label class="toggle">' +
    '<input id="project-auto" type="checkbox" ' + (p.generate_missing ? "checked " : "") +
    (can(p,"preference") ? "" : "disabled") + '><span class="switch"></span>自动补图</label></div>' +
    '<p class="hint">优先使用上传素材。' + (p.generate_missing ? "下一次制作时自动补画缺少的定尺寸 PNG。" : "缺图时暂停，等你选择。") + '</p>';
  for (const m of p.missing) {
    const options = m.candidates.map(k => '<option value="' + esc(k) + '">' + esc(k) + '</option>').join("");
    html += '<div class="asset-row"><span class="asset-icon">' + icon(m.can_draw ? "image" : "file") +
      '</span><div class="asset-info"><strong>缺少 ' + esc(label(m)) + '</strong><p>' +
      esc(specLabel(m.spec)) + ' · ' + (options ? "可使用已有素材" : m.can_draw ? "可由模型补画" : "需上传文件") +
      '</p>' + (p.art_errors[m.alias] ? '<p class="form-error">' + esc(p.art_errors[m.alias]) + '</p>' : "") + '</div>';
    if (app.data.capabilities.hosted && m.spec.file.toLowerCase().endsWith(".dll"))
      html += '<span class="hint">此模块需要 DLL，请使用本地工作台。</span>';
    else if (edit) html += '<div class="asset-actions">' + (options ? '<select aria-label="已有素材" id="bind-' +
      esc(m.alias) + '">' + options + '</select>' + button("bind","使用已有素材",m.alias) : "") +
      button("choose","素材库",m.alias) + button("upload","上传素材",m.alias,true) + '</div>';
    html += '</div>';
  }
  for (const f of p.files) {
    html += '<div class="asset-row">' + (f.picture ? '<img src="/api/projects/' + p.id + '/image/' + encodeURIComponent(f.alias) +
      '" alt="">' : '<span class="asset-icon">' + icon("file") + '</span>') +
      '<div class="asset-info"><strong>' + esc(label(f)) + '</strong><p>' + esc(sources[f.kind] || f.kind) + ' · ' +
      esc(f.name) + '</p>' + (p.binding_errors[f.alias] ? '<div class="form-error">需要 ' + esc(specLabel(f.spec)) +
        '。' + esc(p.binding_errors[f.alias]) + '</div>' : "") + '</div>' +
      (edit ? button("choose","素材库",f.alias) + button("upload","替换",f.alias) : "") + '</div>';
  }
  if (!p.files.length && !p.missing.length) html += '<p>' + (p.tasks.length ? "无需额外素材。" : "规划完成后将在这里显示所需素材。") + '</p>';
  if (can(p,"generate") && !exhausted(p,true).length)
    html += button("generate","选择 AI 补画的图片（" + drawable(p).length + "）");
  return html + '</section>';
}
function renderDetail(p) {
  const key = d => d.dataset.task || d.querySelector("summary").textContent.replace(/（\d+ 次）$/,"");
  const opened = new Set([...$("detail").querySelectorAll("details[open]")].map(key));
  const reply = $("reply")?.value;
  const done = p.tasks.filter(t => t.status === "succeeded").length;
  let html = '<div class="project-heading"><div><h1>' + esc(p.title) + '</h1><small>' + esc(p.mod_id) +
    '</small></div><div class="asset-actions">' + pill(p.display_status) +
    (can(p,"organize") ? button("favorite",p.favorite ? "取消收藏" : "收藏") + button("archive",p.archived ? "恢复项目" : "归档") : "") +
    (app.data.capabilities.directory ? button("directory","打开文件夹") : "") + '</div></div>';
  html += stages(p) + nextStep(p);
  const u = p.usage, l = u.limits;
  const estimate = u.prices?.prompt_tokens !== undefined && u.priced_calls ?
    ((u.prices.prompt_tokens*u.prompt_tokens + u.prices.completion_tokens*u.completion_tokens) / 1000000).toFixed(4) : "";
  html += '<div class="usage"><span>模型调用 ' + u.calls + ' / ' + l.calls + '</span><span>已报告 Token ' +
    u.tokens.toLocaleString() + ' / ' + l.tokens.toLocaleString() + '</span><span>补图 ' + u.images + ' / ' + l.images + '</span>' +
    (u.unknown ? '<span>' + u.unknown + ' 次用量未知</span>' : "") +
    (estimate ? '<span>估算 ¥' + estimate + '（' + u.priced_calls + ' / ' + u.calls + ' 次有明细）</span>' : "") +
    (can(p,"limits") ? button("limits","用量设置") : "") + '</div>';
  html += editor(p) + versionHistory(p);
  let tasks = '<section class="panel"><div class="row-between"><h2>制作内容</h2><span class="hint">已完成 ' + done + ' / ' + p.tasks.length + '</span></div>';
  for (const t of p.tasks) tasks += '<div class="task-row"><div class="row-between"><strong>' + esc(t.name) +
    ' · ' + esc(t.title) + '</strong>' + pill(t.status) + '</div><p>' + esc(t.spec.description || t.goals.join(" ")) + '</p>' +
    '<div class="facts">' + t.highlights.map(f => '<span>' + esc(f) + '</span>').join("") + '</div>' +
    '<details data-task="' + esc(t.id) + '"><summary>对照原话与方案字段</summary><p>' + esc(t.goals.join(" ")) +
    '</p><pre class="report">' + esc(JSON.stringify(t.spec,null,2)) + '</pre></details>' +
    (t.message ? '<p>' + esc(t.message) + '</p>' : "") + (can(p,"retry") && ["failed","interrupted"].includes(t.status) ?
      button("retry","重试此任务",t.id) : "") + '</div>';
  tasks += '</section>';
  const materialFirst = Object.keys(p.binding_errors).length || (p.missing.length && p.status !== "awaiting_confirmation");
  html += (materialFirst ? assetArea(p) : "") + (p.tasks.length ? tasks : "") + (!materialFirst ? assetArea(p) : "");
  html += '<details class="panel"><summary>最初的玩法需求</summary><p class="project-request">' + esc(p.request) + '</p>';
  for (const a of p.answers) html += '<hr><p>' + esc(a.question) + '</p><p>你的回答　' + esc(a.answer) + '</p>';
  html += '</details>';
  if (p.gameplay_conditions?.unverified?.length) html += '<details class="panel"><summary>待确认的玩法条件</summary><pre class="report">' +
    escapeHtml(p.gameplay_conditions.unverified.map(n => [n.quote,n.reason].filter(Boolean).join("　")).join("\n")) + '</pre></details>';
  if (p.relations?.length) html += '<details class="panel"><summary>查看对象引用</summary><pre class="report">' +
    escapeHtml(p.relations.map(r => r.task + "." + r.field + " ← " + r.source + "　" + r.id).join("\n")) + '</pre></details>';
  if (p.settings_report) html += '<details class="panel"><summary>查看设定来源</summary><pre class="report">' + escapeHtml(p.settings_report) + '</pre></details>';
  if (p.diagnostics?.length) {
    const stages = {...taskStages,intake:"需求判断",revision:"修订预览",intent:"拆解需求","project-plan":"规划","wiki-review":"资料复核",
      "project-prices":"价格复核",author:"编写内容",icon:"补图","project-art":"补图","gameplay-conditions":"玩法条件",conditions:"玩法条件"};
    const statuses = {received:"已响应",validation_failed:"校验未通过",configuration:"配置错误",
      temporary:"连接异常",response:"响应异常"};
    const lines = p.diagnostics.map(row => [
      [stages[row.stage] || row.stage, taskId(row.task_id) || row.task, row.attempt && "第 " + row.attempt + " 次",
        row.network_attempt > 1 && "网络重试", (row.fast_retry || row.thinking_disabled) && "已关闭思考",
        row.incomplete ? "回复中断" : statuses[row.status] || row.status,
        row.http_status, row.finish_reason, row.elapsed_ms + " ms"].filter(Boolean).join(" · "),
      row.model + "　" + row.origin,
      "输入 / 输出 Token　" + (row.prompt_tokens ?? "未知") + " / " + (row.completion_tokens ?? "未知"),
      "请求编号　" + row.request_id
    ].join("\n"));
    html += '<details class="panel"><summary>查看模型调用记录（' + lines.length + ' 次）</summary><pre class="report">' +
      escapeHtml(lines.join("\n\n")) + '</pre></details>';
  }
  $("detail").innerHTML = html; paint($("detail"));
  for (const d of $("detail").querySelectorAll("details")) d.open = opened.has(key(d));
  if ($("revision-text")) {
    try { $("revision-text").value = sessionStorage.getItem(draftKey(p)) || ""; } catch {}
    syncRevision();
  }
  if ($("reply")) {
    $("reply").value = reply || "";
    try { $("reply").value ||= sessionStorage.getItem("reply:" + p.id + ":" + p.version) || ""; } catch {}
  }
}

let serial = 0;
const sending = new Set();
const present = (id,epoch) => id === app.current && epoch === app.epoch;

async function refreshDetail(id, epoch, failures=0) {
  if (!present(id,epoch)) return;
  const token = ++serial;
  clearTimeout(app.timer);
  try {
    const p = await api("projects/" + id);
    if (token !== serial || !present(id,epoch)) return;
    if (failures) errorAt("page-error");
    app.detail = p;
    renderDetail(p);
    const rows = app.data.projects.filter(r => r.id !== id);
    app.data.projects = [p,...rows].sort((a,b) => b.updated - a.updated);
    renderLists();
    if (p.activity) app.timer = setTimeout(() => refreshDetail(id,epoch),1500);
    else if (p.service?.retry_at * 1000 > Date.now())
      app.timer = setTimeout(() => refreshDetail(id,epoch), Math.min(15000, p.service.retry_at*1000 - Date.now()+100));
  } catch (err) {
    if (token !== serial || !present(id,epoch)) return;
    if (err.status === 404) { errorAt("page-error",err.message); return; }
    errorAt("page-error",failures < 3 ? "正在重新读取项目进度，暂时无法确认操作结果。" :
      "暂时无法连接工作台。请检查服务是否运行。页面会自动重读进度，不会重新提交需求。");
    $("detail").querySelectorAll("input,button,select,textarea").forEach(n => n.disabled = true);
    app.timer = setTimeout(() => refreshDetail(id,epoch,failures+1),Math.min(15000,1500*2**failures));
  }
}

async function perform(p, action, payload={}) {
  const epoch = app.epoch;
  if (!present(p.id,epoch) || sending.has(p.id) || p.version !== app.detail?.version) return;
  sending.add(p.id); clearTimeout(app.timer); serial++;
  errorAt("page-error");
  $("detail").querySelectorAll("input,button,select,textarea").forEach(n => n.disabled = true);
  const request = {...payload,expected_version:p.version,operation_id:crypto.randomUUID().replaceAll("-","")};
  let error;
  try {
    const path = "projects/" + p.id + "/" + action;
    await api(path,request);
    if (action === "answer") {
      try { sessionStorage.removeItem("reply:" + p.id + ":" + p.version); } catch {}
    }
    if (["revise","apply","discard","restore"].includes(action)) {
      try { sessionStorage.removeItem(draftKey(p)); } catch {}
    }
  } catch (err) {
    error = err.status ? err.message : "连接中断。请先核对项目的最新状态，避免重复提交。";
  } finally {
    sending.delete(p.id);
    await refreshDetail(p.id, epoch);
    if (error && present(p.id,epoch)) errorAt("page-error",error);
  }
}

function affected(p, alias) {
  const ids = new Set(p.tasks.filter(t => Object.values(t.assets).includes(alias)).map(t => t.id));
  for (let count = -1; count !== ids.size;) {
    count = ids.size;
    for (const t of p.tasks) if (t.depends_on.some(k => ids.has(k))) ids.add(t.id);
  }
  return p.tasks.filter(t => ids.has(t.id)).map(t => t.name + " · " + t.title);
}
async function changeAsset(p, alias, item) {
  if (!item || p.id !== app.current) return;
  const replace = p.files.some(f => f.alias === alias);
  if (replace) {
    const tasks = affected(p,alias);
    const note = "将使用「" + item.name + "」。" + (tasks.length ? "会重新检查或制作 " + tasks.join("、") + "。" : "") +
      (p.generate_missing && drawable(p).some(slot => slot.alias !== alias) ? "自动补画其他缺图可能产生费用。" : "") +
      (p.release ? "原成品将保留在「版本记录」中。" : "");
    if (!await decide("替换" + label(target(p,alias)) + "？",note,"确认替换")) return;
  }
  await perform(p,"assets",{files:[{alias,library:item.id}],replace});
}
function uploadSlot(p,alias) {
  const input = document.createElement("input"), spec = target(p,alias).spec;
  input.type = "file";
  input.accept = spec ? "." + spec.file.split(".").pop() : app.data.capabilities.formats.join(",");
  input.onchange = async () => {
    if (!input.files.length || p.id !== app.current) return;
    try { await changeAsset(p,alias,await uploadFile(input.files[0])); }
    catch (err) { errorAt("page-error",err.message); }
  };
  input.click();
}

async function act(p,action,value) {
  switch (action) {
    case "compare": return compare(p);
    case "apply": return perform(p,action);
    case "discard":
      if (await decide("放弃本轮修订？","将清除本轮对话和预览。已打包的版本不受影响。","放弃修订"))
        return perform(p,action);
      return;
    case "restore": {
      const note = "工作台会保留所有已打包版本，将 V" + value + " 恢复为新版本。无需调用模型。" +
        ((!p.release || p.edit || $("revision-text")?.value) ? "未发布的修改将丢失。" : "");
      if (await decide("恢复 V" + value + "？",note,"确认恢复"))
        return perform(p,action,{number:Number(value)});
      return;
    }
    case "directory": return api("projects/" + p.id + "/directory",{});
    case "favorite": return perform(p,"organize",{favorite:!p.favorite});
    case "archive": return perform(p,"organize",{archived:!p.archived});
    case "upload": return uploadSlot(p,value);
    case "choose": return changeAsset(p,value,await pick(target(p,value).spec));
    case "bind": return perform(p,"assets",{files:[{alias:value,existing:$("bind-"+value).value}]});
    case "generate": {
      const items = drawable(p);
      const choices = items.map((m,i) => '<label class="check"><input type="checkbox" value="' + esc(m.alias) + '" ' +
        (i === 0 ? "checked" : "") + '>' + esc(label(m)) + ' · ' + esc(specLabel(m.spec)) + '</label>').join("");
      if (!await decide("选择要补画的图片","本次只补画勾选的图片。模型调用可能产生费用。","开始补画",choices)) return;
      const aliases = [...$("decision-body").querySelectorAll("input:checked")].map(n => n.value);
      if (aliases.length) await perform(p,action,{aliases});
      else notice("没有选择图片，本次未调用模型。");
      return;
    }
    case "limits": {
      if (await decide("调整项目用量","上限包含已使用的次数。只统计服务报告的 Token，单次响应可能超过剩余额度。修改单价会重新估算全部已有明细。","保存设置",budgetFields("budget-",p.usage.limits,p.usage.prices)))
        await perform(p,action,{limits:readLimits("budget-"),prices:readPrices("budget-")});
      return;
    }
    case "replan": {
      if (await decide("修改完整需求","工作台会保留素材和历史记录。重新规划会调用模型，可能产生费用。","重新规划",
        '<label class="field">玩法需求<textarea id="revision" required maxlength="6000" rows="7">' + esc(p.revision_draft || p.full_request) + '</textarea></label>'))
        await perform(p,action,{request:$("revision").value});
      return;
    }
    case "retry": return perform(p,action,{task:value});
    case "fast-retry": return perform(p,"service",{fast_retry:true});
    case "confirm": case "pause": case "service": case "resume": return perform(p,action);
  }
}
function syncRevision() {
  const form = $("revision-form");
  const typing = Boolean($("revision-text").value.trim());
  form.querySelector("button").disabled = !typing;
  const apply = $("detail").querySelector('[data-action="apply"]');
  if (apply) {
    apply.disabled = typing;
    form.querySelector(".hint").textContent = typing ? "请先发送补充内容，或清空输入再确认上方预览。" :
      "发送会调用模型。确认前不会修改成品。";
  }
}
function listenDetail() {
  $("detail").oninput = e => {
    if (e.target.id === "revision-text") {
      try { sessionStorage.setItem(draftKey(app.detail),e.target.value); } catch {}
      syncRevision();
    }
    if (e.target.id === "reply") {
      try { sessionStorage.setItem("reply:"+app.current+":"+app.detail.version,e.target.value); } catch {}
    }
  };
  $("detail").onchange = e => {
    if (e.target.id === "project-auto") perform(app.detail,"preference",{generate_missing:e.target.checked});
  };
  $("detail").onsubmit = e => {
    if (e.target.id === "revision-form") {
      e.preventDefault();
      const text = $("revision-text").value.trim();
      if (text) perform(app.detail,"revise",{text});
    }
    if (e.target.id === "answer-form") { e.preventDefault(); perform(app.detail,"answer",{text:$("reply").value}); }
  };
  $("detail").onclick = e => {
    const b = e.target.closest("[data-action]");
    if (b && !b.disabled) act(app.detail,b.dataset.action,b.dataset.value).catch(err => errorAt("page-error",err.message));
  };
}
export { refreshDetail, listenDetail };
