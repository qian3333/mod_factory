import { $, app, api, escapeHtml as esc, icon, when, notice, button, can } from "./ui.js";

export const draftKey = p => "revision:" + app.data.workspace + ":" + p.id + ":" + p.versions[0].number;

function names(p, ids) {
  return ids.map(id => {
    const task = p.tasks.find(t => t.id === id);
    return task ? task.name + " · " + task.title : id;
  }).join("、");
}

function turns(items) {
  return items.map(t => '<div class="revision-turn"><p class="keep-lines">' + esc(t.text) + '</p>' +
    (t.reply ? '<p class="keep-lines">' + esc(t.reply) + '</p>' : "") + '</div>').join("");
}
function value(row, side) {
  const data = row[side];
  if (side === "before" ? row.added : row.removed) return "未设置";
  if (data === null) return "无";
  if (row.module === "asset") return esc(data.slice(0,12)) + "…";
  if (typeof data === "object") return esc(JSON.stringify(data,null,2));
  return esc(data) + (["price","shop_price","sell_price"].includes(row.field) ? " 金" : "");
}
const mapLabels = {gate:"入口地图",gate_x:"入口横坐标",gate_y:"入口纵坐标",
  arrive_x:"到达点横坐标",arrive_y:"到达点纵坐标",exit_x:"出口横坐标",exit_y:"出口纵坐标",
  return_x:"返回点横坐标",return_y:"返回点纵坐标"};
function differences(rows, left, right) {
  if (!rows.length) return "<p>方案字段和素材相同。</p>";
  return '<div class="differences">' + rows.map(row =>
    '<div class="change"><strong>' + esc(row.name) + ' · ' + esc(mapLabels[row.field] || row.label) + '</strong>' +
    '<small>' + esc(row.task) + ' / ' + esc(row.field) + '</small>' +
    '<div class="change-pair"><div><small>' + esc(left) + '</small><pre>' + value(row,"before") +
    '</pre></div><div><small>' + esc(right) + '</small><pre>' + value(row,"after") +
    '</pre></div></div></div>').join("") + '</div>';
}

export function editor(p) {
  if (!can(p,"revise") && !can(p,"discard")) return "";
  const edit = p.edit, n = p.versions[0].number;
  let html = '<section class="panel revisions"><div class="row-between"><h2>继续修改</h2><small>基于 V' + n + '</small></div>';
  if (p.revision_turns.length)
    html += '<details class="past-turns"><summary>最近的修订对话</summary>' + turns(p.revision_turns) + '</details>';
  if (edit) html += turns(edit.turns);
  else html += '<p class="hint">可以调整已有内容的设置。要替换图片，请到下方「项目素材」操作。</p>';
  if (can(p,"apply")) {
    html += differences(edit.diff,"当前 V" + n,"待确认") +
      '<p class="impact"><strong>重新制作</strong>　' + esc(names(p,edit.affected)) + '</p>' +
      (edit.reuse.length ? '<p class="impact"><strong>沿用</strong>　' + esc(names(p,edit.reuse)) + '</p>' : "") +
      '<p class="hint">检查通过后生成 V' + (n + 1) + '，保留旧版。' +
      (edit.author.length ? '其中 ' + edit.author.length + ' 个任务需要调用模型。' : '制作时无需再次调用模型。') + '</p>' +
      '<div class="asset-actions">' + button("apply",edit.checkpoint ? "继续生成新版" : "确认并生成新版","",true) + button("discard","放弃修订") + '</div>';
  } else if (can(p,"discard")) html += button("discard","放弃修订");
  if (can(p,"revise")) html += '<form id="revision-form"><label class="field">' +
    (edit ? "继续补充或更正" : "你想修改什么？") +
    '<textarea id="revision-text" maxlength="6000" required rows="2" placeholder="例如，只把四条腿鱼的买价改成 200 金，保留出货价。"></textarea></label>' +
    '<div class="row-between"><span class="hint">发送会调用模型。确认前不会修改成品。</span>' +
    '<button class="' + (edit?.diff ? "secondary" : "primary") + '">发送</button></div></form>';
  return html + '</section>';
}

const game = checks => ({passed:"试玩通过",failed:"试玩未通过"}[checks.game] || "待试玩");
export function history(p) {
  const rows = p.versions;
  if (!rows.length) return "";
  let html = '<section class="panel versions"><div class="row-between"><h2>版本记录</h2>';
  if (rows.length > 1) {
    const options = selected => rows.map(({number:n}) => '<option value="' + n + '"' +
      (selected === n ? " selected" : "") + '>V' + n + '</option>').join("");
    html += '<div class="asset-actions"><select aria-label="原版本" id="compare-before">' + options(rows[1].number) +
      '</select>' + icon("right") + '<select aria-label="目标版本" id="compare-after">' + options(rows[0].number) +
      '</select>' + button("compare","比较版本") + '</div>';
  }
  html += '</div>';
  for (const v of rows) {
    const n = v.number;
    html += '<div class="version-row"><span class="version-tag' + (v.current ? " current" : "") + '">V' + n + '</span>' +
      '<div class="version-note"><strong>' + esc(v.note) + '</strong><small>' +
      [v.current ? "当前版本" : "", v.created ? when(v.created) : "", game(v.checks)].filter(Boolean).join(" · ") +
      '</small></div><div class="asset-actions">';
    if (!v.current || p.archived || p.activity) html += '<a class="secondary" href="/api/projects/' +
      p.id + '/versions/' + n + '/download" download>下载 V' + n + '</a>';
    if (!v.current && can(p,"restore")) html += button("restore","恢复",n);
    html += '</div></div>';
  }
  return html + '</section>';
}

export async function compare(p) {
  const before = $("compare-before").value, after = $("compare-after").value;
  if (before === after) { notice("请选择两个不同的版本。"); return; }
  const result = await api("projects/" + p.id + "/compare/" + before + "/" + after);
  if (app.current !== p.id || $("comparison").open) return;
  const from = "V" + before, to = "V" + after;
  $("comparison-title").textContent = from + " → " + to;
  $("comparison-body").innerHTML = '<p>共 ' + result.changes.length + ' 处变化 · ZIP ' +
    (result.same_archive ? "相同" : "不同") + '</p>' + differences(result.changes,from,to) +
    (result.affected.length ? '<p>影响任务　' + esc(names(p,result.affected)) + '</p>' : "") +
    '<p>' + from + ' ' + game(result.checks[0]) + '　·　' + to + ' ' + game(result.checks[1]) + '</p>';
  $("comparison").showModal();
}
