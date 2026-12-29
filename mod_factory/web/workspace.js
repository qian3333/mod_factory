import { $, app, icon, escapeHtml as esc, when, paint, api, errorAt, notice, menu } from "./ui.js";

const prefix = () => "mf:" + app.data.workspace + ":";
const draftStorage = () => app.data.capabilities.hosted ? sessionStorage : localStorage;
const entry = key => prefix() + "draft:" + key;
const uid = () => crypto.randomUUID().replaceAll("-", "");
const valid = key => /^[a-f0-9]{32}$/.test(key);
let switching = 0;
let uploading = false;

function draft() {
  try {
    const text = $("request").value;
    const value = {id:app.draftId, text, files:app.files, sample:app.sample?.id, auto:$("auto").checked,
      review:$("review").checked, revision:app.revision, submitted:app.submitted, updated:Date.now()/1000};
    const useful = app.turns.some(t => ["clarify","ready"].includes(t.decision));
    if (text || app.files.length || (app.submitted && useful)) {
      draftStorage().setItem(entry(app.draftId),JSON.stringify(value));
      sessionStorage.setItem(prefix()+"current",app.draftId);
    } else {
      draftStorage().removeItem(entry(app.draftId));
      if (app.submitted) sessionStorage.setItem(prefix()+"current",app.draftId);
      else sessionStorage.removeItem(prefix()+"current");
    }
    return true;
  } catch {
    errorAt("compose-error","浏览器无法保存草稿。请先复制需求并检查存储权限。");
    return false;
  }
}

function localRows() {
  const rows = [];
  try {
    const storage = draftStorage();
    for (let i = 0; i < storage.length; i++) {
      const key = storage.key(i);
      if (!key.startsWith(entry(""))) continue;
      const saved = JSON.parse(storage.getItem(key));
      if (valid(saved.id)) rows.push({...saved,title:saved.text.trim().slice(0,60) || saved.files[0]?.name || "继续对话"});
    }
  } catch { errorAt("compose-error","无法读取部分本机草稿。"); }
  return rows;
}
function renderDrafts() {
  const rows = new Map(localRows().map(r => [r.id,r]));
  for (const r of app.data.drafts) rows.set(r.id,r);
  rows.delete(app.draftId);
  $("draft-section").hidden = !rows.size;
  $("draft-list").innerHTML = [...rows.values()].sort((a,b) => b.updated - a.updated).map(r =>
    '<button class="project-row" data-draft="' + r.id + '"><span>' + esc(r.title) + '</span><small>' +
    when(r.updated) + '</small></button>').join("");
}
async function refreshDrafts(epoch) {
  const rows = await api("drafts/active");
  if (epoch !== app.epoch) return;
  app.data.drafts = rows;
  renderDrafts();
}

function preview(f) {
  const src = f.library && f.width ? "/api/library/" + f.library :
    f.sample && f.sample.endsWith(".png") ? "/media/" + f.sample : "";
  return src ? '<img alt="" src="' + esc(src) + '">' : icon("file");
}
function renderAttachments() {
  $("attachments").innerHTML = app.files.map((f,i) => '<div class="chip">' + preview(f) + '<span title="' +
    esc(f.name) + '">' + (f.sample ? "示例 · " : "") + esc(f.name) + (f.width ? " · " + esc(f.width) + "×" + esc(f.height) : "") +
    '</span><input data-alias="' + i + '" maxlength="32" aria-label="素材别名 ' + esc(f.name) +
    '" title="素材别名" value="' + esc(f.alias) + '"><button type="button" class="icon-button" data-remove="' +
    i + '" aria-label="移除 ' + esc(f.name) + '">' + icon("x") + '</button></div>').join("");
  paint($("attachments"));
}
function policy() {
  $("policy-text").textContent = $("auto").checked ? "仅补画缺少的定尺寸 PNG，可能产生费用。" : "缺图时等你补充。";
  $("intake-hint").textContent = $("review").checked ? "需求判断和规划会使用模型。确认方案后开始制作。" :
    "最多两项任务且目标完整时自动制作，其他方案仍需确认。";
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
function resetComposer() {
  switching++;
  Object.assign(app,{draftId:uid(),revision:0,turns:[],submitted:false,files:[],sample:null});
  $("request").value = ""; $("use-sample").hidden = true;
  $("auto").checked = false; $("review").checked = true;
  policy(); errorAt("compose-error"); renderAttachments(); renderConversation();
}
function applyReview(review) {
  const prev = app.files;
  app.revision = review.revision; app.turns = review.turns;
  app.files = Object.entries(review.files).map(([alias,s]) => {
    const local = prev.find(f => f.library === s.sha256);
    return {...local,alias,name:s.name,stored:alias,sample:s.kind === "sample" ? s.name : undefined};
  });
  $("auto").checked = review.generate_missing;
  $("review").checked = review.review_plan !== false;
  policy(); renderAttachments(); renderConversation();
}

async function resumeDraft(key) {
  if (app.sending || uploading || !valid(key)) return;
  const token = ++switching;
  const before = $("request").value;
  let saved, review;
  try { saved = JSON.parse(draftStorage().getItem(entry(key))); } catch {}
  if (!saved || saved.submitted || app.data.drafts.some(d => d.id === key)) {
    try { review = await api("intake/" + key); }
    catch (err) { if (err.status !== 404 || !saved) throw err; }
  }
  if (token !== switching || app.sending || before !== $("request").value) return;
  if (review?.id) {
    draftStorage().removeItem(entry(key));
    if (!location.hash || location.hash === "#home") location.hash = "p/" + review.id;
    return;
  }
  resetComposer(); app.draftId = key; app.submitted = !!review;
  if (review) applyReview(review);
  const useLocal = saved && (!review || review.revision === saved.revision);
  if (useLocal) {
    app.files = saved.files || [];
    app.sample = app.data.examples.find(e => e.id === saved.sample);
    $("use-sample").hidden = !app.sample;
    $("auto").checked = saved.auto; $("review").checked = saved.review !== false;
  }
  if (!useLocal && saved?.text && review && saved.text.trim() !== review.turns.at(-1)?.text) {
    // 另一页已推进对话。仍保留未发送的输入和可以跨草稿复用的附件。
    const copy = uid();
    draftStorage().setItem(entry(copy), JSON.stringify({...saved,id:copy,submitted:false,revision:0,
      files:saved.files.filter(f => f.library || f.sample).map(({stored,...f}) => f)}));
    notice("已把另一份未发送的内容另存为草稿。");
  }
  $("request").value = useLocal ? saved.text : review?.pending_text || (review?.status === "ready" ? review.turns.at(-1).text : "");
  if (review?.error) errorAt("compose-error",review.error);
  policy(); renderAttachments(); draft(); renderDrafts();
  if (!$("home").hidden) $("request").focus();
}
async function loadDraft() {
  $("request").defaultPlaceholder = $("request").placeholder;
  policy();
  let key;
  try { key = sessionStorage.getItem(prefix()+"current"); } catch {}
  if (valid(key)) await resumeDraft(key);
}
function newProject() {
  if (app.sending || uploading || !app.data || !draft()) return false;
  resetComposer(); draft(); renderDrafts(); menu(false);
  if ($("home").hidden) location.hash = "home";
  else $("request").focus();
  refreshDrafts(app.epoch).catch(e => errorAt("page-error",e.message));
  return true;
}
function selectExample(key) {
  const example = app.data.examples.find(e => e.id === key);
  if (!example || !newProject()) return;
  app.sample = example; $("request").value = example.request; $("use-sample").hidden = false;
  draft(); $("request").focus();
}
function useSample() {
  if (!app.sample) return;
  for (const [alias,name] of Object.entries(app.sample.files)) {
    if (app.files.length < 48 && !app.files.some(f => f.alias === alias || f.name === name))
      app.files.push({alias,name,sample:name});
  }
  renderAttachments(); draft(); notice("已添加示例中缺少的素材");
}
function asFile(item) {
  return {name:item.name,alias:item.alias,library:item.id,width:item.width,height:item.height};
}
function addReferences(items) {
  const files = [...app.files];
  for (const item of items) {
    if (files.some(f => f.library === item.id)) { notice("已跳过相同的素材"); continue; }
    const f = asFile(item);
    const slot = files.findIndex(g => g.sample && (g.alias === f.alias || g.name === f.name));
    if (slot !== -1) { f.alias = files[slot].alias; files.splice(slot,1); }
    let suffix = 2;
    while (files.some(g => g.alias === f.alias)) f.alias = item.alias.slice(0,28) + "_" + suffix++;
    files.push(f);
  }
  if (files.length > 48) throw new Error("一个草稿最多添加 48 个素材。");
  app.files = files; renderAttachments(); draft();
}
async function uploadFile(file) {
  if (!file.size || file.size > 24000000) throw new Error("请选择非空文件。单个素材最多 24 MB。");
  const ext = "." + file.name.split(".").pop().toLowerCase();
  if (!app.data.capabilities.formats.includes(ext)) throw new Error("请上传 " + app.data.capabilities.formats.join("、") + " 文件。");
  return api("library",{alias:await fileAlias(file),name:file.name,data:await encoded(file)});
}
function renderGallery(target, items, select) {
  target.innerHTML = items.map((item,i) => '<button class="material" data-index="' + i + '"><span>' + preview(asFile(item)) +
    '</span><strong>' + esc(item.name) + '</strong><small>' + esc(item.alias) + ' · ' +
    (item.width ? item.width + ' × ' + item.height : Math.ceil(item.size / 1000) + ' KB') +
    '</small><span class="text-link">' + (target.id === "choices" ? "选择" : "添加到草稿") + '</span></button>').join("") ||
    '<div class="empty">没有符合条件的素材。请先上传文件。</div>';
  target.onclick = e => {
    const b = e.target.closest("[data-index]");
    if (b) select(items[Number(b.dataset.index)]);
  };
  paint(target);
}
function renderLibrary() {
  const query = $("library-query").value.trim().toLowerCase().replaceAll("×","x");
  renderGallery($("library-list"),(app.library || []).filter(m => [m.name,m.alias,m.width+"x"+m.height].join(" ").toLowerCase().includes(query)), item => {
    if (app.sending || uploading) return;
    try { addReferences([item]); location.hash="home"; } catch (err) { errorAt("page-error",err.message); }
  });
}
async function loadLibrary() { app.library = await api("library"); renderLibrary(); }
async function pick(spec) {
  const epoch = app.epoch;
  const items = await api("library");
  if (epoch !== app.epoch || $("picker").open) return;
  const matches = items.filter(m => !spec || (m.name.toLowerCase().endsWith("." + spec.file.split(".").pop()) &&
    (!spec.width || m.width === spec.width) && (!spec.height || m.height === spec.height)));
  $("picker-tip").textContent = spec ? "仅显示符合当前格式和尺寸的素材。" : "选择要添加到这份草稿的素材。";
  return new Promise(resolve => {
    let choice;
    renderGallery($("choices"),matches,item => { choice = item; $("picker").close(); });
    $("picker").addEventListener("close",() => resolve(choice),{once:true});
    $("picker").showModal();
  });
}

function lockComposer(locked) {
  for (const el of $("compose").querySelectorAll("button,input,textarea")) el.disabled = locked;
  $("new-project").disabled = locked;
  $("library-upload").disabled = locked;
}
async function addDraftFiles(input, onlyLibrary) {
  if (uploading || app.sending) return;
  const files = Array.from(input.files), key = app.draftId;
  const errorId = onlyLibrary ? "page-error" : "compose-error";
  uploading = true; switching++; lockComposer(true);
  try {
    errorAt(errorId);
    if (files.length + (onlyLibrary ? 0 : app.files.length) > 48) throw new Error("一次最多选择 48 个素材。");
    if (files.some(f => f.size > 24000000)) throw new Error("单个素材最多 24 MB。");
    const added = [];
    for (const file of files) {
      $("intake-hint").textContent = "正在检查并保存素材 " + (added.length+1) + " / " + files.length;
      added.push(await uploadFile(file));
    }
    if (key === app.draftId && !onlyLibrary) addReferences(added);
  } catch (err) { errorAt(errorId,err.message); }
  finally {
    uploading = false; input.value = ""; lockComposer(false); policy();
    if (onlyLibrary || !$("library").hidden) loadLibrary().catch(e => errorAt("page-error",e.message));
  }
}
function submission(f) {
  if (f.stored) return {alias:f.alias,stored:f.stored};
  if (f.sample) return {alias:f.alias,sample:f.sample};
  return {alias:f.alias,library:f.library};
}
async function submit(event, openSettings) {
  event.preventDefault();
  if (app.sending || uploading || !app.data) return;
  errorAt("compose-error");
  if (!$("request").value.trim()) { errorAt("compose-error","请先填写想做的玩法。"); $("request").focus(); return; }
  const names = app.files.map(f => f.alias);
  if (new Set(names).size !== names.length || names.some(n => !/^[a-z][a-z0-9_]{0,31}$/.test(n))) {
    errorAt("compose-error","素材别名不能重复。请用小写字母开头，最多 32 个小写字母、数字或下划线。"); return;
  }
  switching++; app.sending = true; app.submitted = true; draft(); lockComposer(true);
  $("intake-hint").textContent = "正在判断需求…";
  try {
    const result = await api("projects",{draft_id:app.draftId,revision:app.revision,request:$("request").value,
      files:app.files.map(submission),generate_missing:$("auto").checked,review_plan:$("review").checked,limits:app.limits,prices:app.prices});
    if (result.id) {
      try { draftStorage().removeItem(entry(app.draftId)); } catch {}
      resetComposer(); draft();
      if (!$("home").hidden) location.hash = "p/" + result.id;
      else notice("项目已创建，可在我的项目中查看。");
    } else {
      if (!result.error) $("request").value = "";
      applyReview(result); draft();
      if (result.error) {
        errorAt("compose-error",result.error);
        if (!app.data.settings.ready) openSettings();
      }
    }
  } catch (err) {
    errorAt("compose-error",err.status === 409 && !app.data.capabilities.hosted ? "这份草稿已在其他页面更新。请复制未发送的内容，再刷新页面。" :
      err.status ? err.message : "暂时无法确认提交结果。刷新后会恢复已提交的对话。");
  } finally {
    app.sending = false; lockComposer(false); policy();
    if (!$("home").hidden && !$("settings").open && !location.hash.startsWith("#p/")) $("request").focus();
  }
}
function listenComposer(openSettings) {
  $("new-project").onclick = newProject;
  $("draft-list").onclick = e => {
    const b = e.target.closest("[data-draft]");
    if (b && draft()) resumeDraft(b.dataset.draft).catch(err => errorAt("compose-error",err.message));
  };
  $("upload").onclick = () => $("upload-input").click();
  $("pick-library").onclick = async () => {
    const key = app.draftId;
    try {
      const item = await pick();
      if (item && key === app.draftId && !app.sending && !uploading) addReferences([item]);
    } catch (err) { errorAt("compose-error",err.message); }
  };
  $("library-upload").onclick = () => {
    const input = $("upload-input").cloneNode();
    input.onchange = () => addDraftFiles(input,true);
    input.click();
  };
  $("library-query").oninput = renderLibrary;
  $("use-sample").onclick = useSample;
  $("upload-input").onchange = e => addDraftFiles(e.target,false);
  $("attachments").oninput = e => {
    if (e.target.dataset.alias !== undefined) { app.files[Number(e.target.dataset.alias)].alias = e.target.value; draft(); }
  };
  $("attachments").onclick = e => {
    const b = e.target.closest("[data-remove]");
    if (b) { app.files.splice(Number(b.dataset.remove),1); renderAttachments(); draft(); }
  };
  $("examples").onclick = e => { const b = e.target.closest("[data-example]"); if (b) selectExample(b.dataset.example); };
  $("auto").onchange = $("review").onchange = () => { policy(); draft(); };
  $("request").oninput = () => { switching++; draft(); };
  $("compose").onsubmit = e => submit(e,openSettings);
  $("request").onkeydown = e => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing && e.keyCode !== 229) { e.preventDefault(); $("compose").requestSubmit(); }
  };
  window.addEventListener("keydown",e => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k" && !document.querySelector("dialog[open]")) {
      e.preventDefault(); newProject();
    }
    if (e.key === "Escape") menu(false);
  });
}
export { loadDraft, refreshDrafts, loadLibrary, pick, uploadFile, listenComposer };
