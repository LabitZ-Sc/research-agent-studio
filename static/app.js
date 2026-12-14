import {
  $,
  esc,
  labels,
  statusNames,
  strategies,
  S,
  api,
  toast,
  modal,
  tag,
  date,
  title,
  button,
  markdown,
} from "./core.js";
import { bindLibrary } from "./library.js";
import { renderNews } from "./news.js";
import { bindWorkspace, selectionForm, prepareExperiment, requestValues } from "./workspace.js";
let navigation = 0;
async function load(epoch = navigation) {
  const [projects, settings] = await Promise.all([api("/projects"), api("/settings")]);
  if (epoch !== navigation) return false;
  const project = projects.some((p) => p.id === S.project) ? S.project : projects[0]?.id || "";
  const keys = project
    ? {
        overview: ["papers", "tasks"],
        tasks: ["papers", "tasks"],
        experiments: ["papers", "experiments"],
        papers: ["papers"],
        memories: ["memories"],
      }[S.page] || []
    : [];
  const rows = await Promise.all(keys.map((k) => api("/projects/" + project + "/" + k)));
  if (epoch !== navigation) return false;
  Object.assign(S, {
    projects,
    project,
    settings,
    papers: [],
    tasks: [],
    experiments: [],
    memories: [],
  });
  keys.forEach((key, i) => (S[key] = rows[i]));
  localStorage.setItem("research-project", project);
  $("#project-select").innerHTML =
    projects
      .map(
        (p) => `<option value="${p.id}" ${p.id === project ? "selected" : ""}>${esc(p.name)}</option>`,
      )
      .join("") || "<option>尚未创建研究项目</option>";
  $(".local-dot").textContent =
    (settings.offline ? "离线演示" : "本地研究环境") + " · v" + settings.version;
  for (const sel of ["#new-project", '[data-page="news"]', '[data-page="settings"]'])
    $(sel).hidden = settings.offline;
  return true;
}
async function nav(page) {
  S.page = page;
  S.task = null;
  $("#location").textContent = labels[page];
  document
    .querySelectorAll("nav button")
    .forEach((b) => b.classList.toggle("active", b.dataset.page === page));
  try {
    if (!(await load(++navigation))) return;
    render();
    window.scrollTo(0, 0);
  } catch (e) {
    $("#main").innerHTML =
      '<section class="card"><h2>工作空间加载失败</h2><p>' +
      esc(e.message) +
      '</p><button class="button" id="retry">重新加载</button></section>';
    $("#retry").onclick = () => nav(page);
  }
}
document.querySelectorAll("[data-page]").forEach((b) => (b.onclick = () => nav(b.dataset.page)));
$("#project-select").onchange = async (e) => {
  S.project = e.target.value;
  await nav(S.page);
};
$("#new-project").onclick = newProject;
function stats() {
  const project=S.projects.find(p=>p.id===S.project);
  return `<div class="stats">${[
    ["▤", S.papers.length, "研究文献"],
    ["⌘", project.tasks, "协作任务"],
    ["◇", project.approved, "已审核经验"],
    ["▥", project.experiments],
  ]
    .map(
      (x) =>
        `<div class="card stat"><span class="stat-icon">${x[0]}</span><div><strong>${x[1]}</strong><label>${x[2]}</label></div></div>`,
    )
    .join("")}</div>`;
}
function render() {
  if (S.page === "news") return renderNews();
  let html;
  if (S.page === "settings") html = settingsView();
  else if (!S.project)
    html =
      title("开启一段可追踪的研究", "从资料到结论，记录每一步分析与验证。") +
      `<div class="card empty"><b>创建你的第一个研究项目</b><p>可以先加载5篇合成演示材料，体验文献组织与任务工作流。</p><div class="toolbar">${button("加载演示项目", 'id="demo"')}${S.settings.offline ? "" : button("新建项目", 'id="empty-new"', "subtle")}</div></div>`;
  else if (S.task) html = taskView();
  else
    html = {
      overview: overview,
      papers: papersView,
      tasks: tasksView,
      memories: memoryView,
      experiments: experimentView,
    }[S.page]();
  $("#main").innerHTML =
    (S.settings.offline
      ? '<div class="demo-banner"><b>离线演示</b>内置合成文献 · 本地规则与模板 · 不调用模型</div>'
      : "") + html;
  bind();
  bindWorkspace({ nav, openTask, render });
  bindLibrary(render);
  if (S.settings.offline) {
    document
      .querySelectorAll(".upload,[data-delete-paper],#delete-project")
      .forEach((el) => el.remove());
    document.querySelectorAll("#main [data-new-task]").forEach((b) => (b.textContent = "运行离线示例"));
    if ($("#demo")) $("#demo").textContent = "加载 5 篇合成材料";
  }
}
function overview() {
  const project = S.projects.find((p) => p.id === S.project);
  return (
    title(
      esc(project.name),
      esc(project?.description || "组织文献、协调分析，让有效经验在下一次任务中继续发挥作用。"),
    ) +
    `<section class="card hero"><div><div class="eyebrow">MEMORY-ENHANCED RESEARCH</div><h2>文献分析与综述生成</h2><p>${S.settings.offline ? "点击运行离线示例，查看逐篇证据、实验条件矩阵与编号修复。完成后可在长期记忆中审核经验，再到执行评测创建对照组。" : "选择研究文献，分配分析任务，逐项复核报告与引用。审核通过的经验可在同项目中复用。"}</p>${button("＋ 创建研究任务", "data-new-task")}</div><div class="orbit"><span class="core">⌘</span><span class="orb a">任务规划</span><span class="orb b">证据分析</span><span class="orb c">长期记忆</span><span class="orb d">独立复核</span></div></section>` +
    stats() +
    `<div class="two-col"><section class="card"><div class="panel-head"><h2>最近的研究任务</h2>${button("全部任务 →", 'data-go="tasks"', "subtle small")}</div>${S.tasks.slice(0, 5).map(taskRow).join("") || '<div class="empty">还没有执行记录。点击上方按钮创建第一个任务。</div>'}</section><div class="right-stack"><section class="card"><h2>研究工作流</h2>${[
      ["01", "准备研究资料", "文献解析与片段来源保留"],
      ["02", "多角色协作", "计划 → 分析 → 综合 → 复核"],
      ["03", "审核可复用经验", "仅批准的记忆参与后续任务"],
      ["04", "对照与评价", "质量、调用量与耗时一起比较"],
    ]
      .map(
        (x) =>
          `<div class="flow-item"><span class="flow-num">${x[0]}</span><div><b>${x[1]}</b><p>${x[2]}</p></div></div>`,
      )
      .join(
        "",
      )}</section></div></div>${project?.demo ? '<div class="notice">当前项目使用合成演示资料。文献名称、方法和数值用于系统验证，不能作为真实科研结论。</div>' : ""}` +
    '<section class="card" id="workbench"><h2>项目待办与报告</h2><p class="muted">正在加载…</p></section>'
  );
}
function taskRow(t) {
  return `<div class="task-row" data-task="${t.id}"><h3>${esc(t.question)}</h3><div class="row-meta">${tag(t.status)}<span>${strategies[t.strategy]}</span><span>${date(t.created)}</span></div>${t.error ? `<p class="muted">${esc(t.error)}</p>` : ""}</div>`;
}
function papersView() {
  return (
    title(
      "文献资料库",
      "保留原文片段和 PDF 页码，任务开始时冻结证据快照。",
      button("删除项目", 'id="delete-project"', "danger"),
    ) +
    `<div class="card"><label class="upload"><strong>↑ 导入研究资料</strong><p>支持 PDF、DOCX、TXT、Markdown；单文件20MB。扫描件需先做OCR。</p><input id="upload" type="file" multiple accept=".pdf,.docx,.txt,.md"></label><div class="table-wrap"><table><thead><tr><th>文献</th><th>来源类型</th><th>片段数</th><th>操作</th></tr></thead><tbody>${S.papers.map((p) => `<tr><td class="paper-title"><b>${esc(p.title)}</b><p>${esc(p.filename)}</p></td><td>${p.synthetic ? '<span class="tag pending">合成演示</span>' : '<span class="tag">用户导入</span>'}</td><td>${p.chunks}</td><td><div class="toolbar">${button("原文", 'data-paper="' + p.id + '"', "subtle small")}${button("删除", 'data-delete-paper="' + p.id + '"', "danger small")}</div></td></tr>`).join("") || '<tr><td colspan="4" class="empty">暂无文献</td></tr>'}</tbody></table></div></div>`
  );
}
function tasksView() {
  return (
    title(
      "协作任务",
      "任务预算、证据快照和检查点共同约束执行过程。",
      button("＋ 创建任务", "data-new-task"),
    ) +
    `<div class="card">${S.tasks.map(taskRow).join("") || '<div class="empty">暂无任务，创建一个研究问题开始分析。</div>'}</div>`
  );
}
function taskView() {
  const t = S.task,
    cp = t.checkpoint;
  return (
    title(
      "研究任务",
      esc(t.question),
      `<div class="toolbar">${tag(t.status)}${["failed", "interrupted", "cancelled"].includes(t.status) ? button("从检查点恢复", 'id="resume-task"') + button("增加预算", 'id="budget-task"', "subtle") : ""}${["running", "queued"].includes(t.status) ? button("取消执行", 'id="cancel-task"', "danger") : ""}${t.report ? `<a class="button subtle" href="/api/tasks/${t.id}/export">导出报告</a>` : ""}${["running", "queued"].includes(t.status) ? "" : button("删除任务", 'id="delete-task"', "danger")}${button("返回列表", 'data-go="tasks"', "subtle")}</div>`,
    ) +
    `<div class="tabs">${[
      ["process", "执行过程"],
      ["report", "研究综述"],
      ["sources", "证据快照"],
      ["evidence", "证据表与矩阵"],
      ["repairs", "修复验证"],
      ["metrics", "指标与人工评审"],
    ]
      .map(([k, v]) => `<button data-tab="${k}" class="${S.tab === k ? "active" : ""}">${v}</button>`)
      .join(
        "",
      )}</div>${t.error ? `<div class="notice">${esc(t.error)}</div>` : ""}${S.tab === "process" ? processView(t) : S.tab === "report" ? `${t.report ? '<section class="card" id="report-workspace">正在加载报告版本…</section>' : '<div class="card empty">最终报告尚未生成，请在执行过程中查看中间产物。</div>'}${cp.final_review || cp.review ? `<div class="card" style="margin-top:20px"><h2>自动复核意见 · 不替代人工评审</h2><pre class="pre">${esc(JSON.stringify(cp.final_review || cp.review, null, 2))}</pre></div>` : ""}` : S.tab === "evidence" ? evidenceView(t) : S.tab === "repairs" ? repairsView(t) : S.tab === "sources" ? sourcesView(t) : metricsView(t)}`
  );
}
function processView(t) {
  const cp = t.checkpoint;
  return `<div class="dag"><div class="dag-node">证据 / 记忆快照</div><span class="dag-arrow">→</span>${t.strategy === "single" ? '<div class="dag-node">单智能体综合</div>' : `<div class="dag-node">规划者</div><span class="dag-arrow">→</span><div class="dag-branches">${(cp.plan?.subtasks || [{ focus: "分析分支 A" }, { focus: "分析分支 B" }]).map((s, i) => `<div class="dag-node">分析者 ${i + 1}</div>`).join("")}</div><span class="dag-arrow">→</span><div class="dag-node">综合 / 复核 / 修订</div>`}<span class="dag-arrow">→</span><div class="dag-node">报告与审核</div></div><div class="two-col"><div class="card"><h2>执行步骤</h2><p class="muted" style="margin-bottom:18px">独立分析分支按预算顺序执行；最多同时运行2个研究任务。</p><div class="step-list">${t.steps.map((step) => `<div class="step ${step.status}"><div class="step-top"><h3>${esc(step.label)}</h3>${tag(step.status)}</div><span class="muted">${date(step.started)} ${step.ended ? "· " + Math.round(step.ended - step.started) + " 秒" : ""}</span>${step.error ? `<div class="notice">${esc(step.error)}</div>` : ""}${step.output ? `<details><summary>查看步骤产物</summary><pre class="pre">${esc(pretty(step.output))}</pre></details>` : ""}</div>`).join("") || '<div class="empty">等待执行</div>'}</div></div><div class="right-stack"><div class="card"><h2>本次执行配置</h2><p class="muted">策略：${strategies[t.strategy]}</p><p class="muted">模型：${esc(t.config.model_config.model)}</p><p class="muted">调用上限：${t.config.max_calls}</p><p class="muted">token 停止阈值：${t.config.max_tokens}</p><p class="muted">证据：${cp.sources.length} 片段 / ${cp.coverage.included_papers} 篇文献</p><p class="muted">已冻结经验：${cp.memory_snapshot.length} 条</p>${cp.memory_snapshot.length ? `<details><summary class="muted">查看复用经验</summary><pre class="pre">${esc(JSON.stringify(cp.memory_snapshot, null, 2))}</pre></details>` : ""}</div><div class="card"><h2>运行日志</h2>${t.events
    .slice(-16)
    .map(
      (e) =>
        `<div class="event ${e.kind}"><time>${new Date(e.created * 1000).toLocaleTimeString()}</time><span>${esc(e.message)}</span></div>`,
    )
    .join("")}</div></div></div>`;
}
function pretty(s) {
  try {
    const d = JSON.parse(s);
    return typeof d === "string" ? d : JSON.stringify(d, null, 2);
  } catch {
    return s;
  }
}
function sourcesView(t) {
  return (
    `<div class="notice green">以下为任务创建时冻结的原文。之后删除或修改文献不会改变本次证据。当前采用词项匹配与跨文献均衡选取，旧版最多24个片段；V3逐篇选取初始片段，并对缺失字段补检索，最多每篇8个片段。不是向量检索。</div>` +
    t.checkpoint.sources
      .map(
        (s) =>
          `<details class="evidence card"><summary>[${s.ref}] ${esc(s.paper_title)} ${s.page ? "· 第" + s.page + "页" : ""} ${s.synthetic ? "· 合成资料" : ""}</summary><pre class="pre">${esc(s.content)}</pre></details>`,
      )
      .join("")
  );
}
function metricsView(t) {
  const m = t.metrics,
    c = m.citation_check,
    r = m.human_review;
  return `<div class="two-col"><div class="card"><h2>运行指标</h2><div class="metric-grid">${[
    [m.calls, "模型调用（含失败）"],
    [m.input_tokens, "输入 tokens"],
    [m.output_tokens, "输出 tokens"],
    [m.api_seconds.toFixed(1) + "s", "API 累计耗时"],
    [m.estimated_cost.toFixed(4), "估算费用（配置币种）"],
    [m.memory_count, "复用经验条数"],
  ]
    .map((x) => `<div class="metric"><b>${x[0]}</b><span>${x[1]}</span></div>`)
    .join(
      "",
    )}</div><div class="notice">费用按配置的每百万token单价估算，单价为0时不代表免费。失败或取消请求可能产生供应商侧费用，token停止阈值可被最后一次调用超过。</div><p class="muted">成功 ${m.call_status_counts?.success || 0} / 失败 ${m.call_status_counts?.failed || 0} / 空正文 ${m.call_status_counts?.empty || 0} / 截断 ${m.call_status_counts?.truncated || 0} / 取消 ${m.call_status_counts?.cancelled || 0}；未知用量 ${m.unknown_usage_calls || 0} 次。${m.usage_complete === false ? "当前 token 和费用仅为已记录部分。" : ""}</p>${callAudit(t)}<h2>引用编号检查</h2><p class="muted">引用次数：${c.total_citations ?? "—"}；有效编号率：${c.valid_number_rate == null ? "—" : (c.valid_number_rate * 100).toFixed(1) + "%"}；引用来源数：${c.unique_sources ?? "—"}</p><p class="muted">${esc(c.note || "等待报告生成")}</p></div><div class="card"><h2>人工评审</h2><form id="review-form"><label class="field"><span>事实正确性（1–5分）</span><input name="correctness" type="number" min="1" max="5" value="${r?.correctness || 3}" required></label><label class="field"><span>问题覆盖度（1–5分）</span><input name="coverage" type="number" min="1" max="5" value="${r?.coverage || 3}" required></label><label class="field"><span>评审依据</span><textarea name="note" placeholder="记录具体缺失、错误和支持证据">${esc(r?.note || "")}</textarea></label>${button("保存评审")}</form></div></div>`;
}
function memoryView() {
  return (
    title("长期记忆", "将可复用的研究流程保存为经验，人工审核后才参与后续任务。") +
    `<div class="notice green">记忆保存适用任务、步骤、验证要求与失效条件，不把旧报告当成当前任务的事实证据。评测任务不会自动写入记忆，避免不同方案互相污染。</div>` +
    S.memories
      .map(
        (m) =>
          `<div class="card memory-card"><div class="panel-head"><div><h2>${esc(m.title)}</h2><p class="muted">程序经验 · ${date(m.created)} · 使用 ${m.uses} 次</p></div>${tag(m.status)}</div><div class="memory-content">${esc(pretty(m.content))}</div><div class="toolbar">${button("查看来源任务", 'data-task="' + m.task_id + '"', "subtle small")}${button("编辑与审核", 'data-memory="' + m.id + '"', "small")}${button("归档", 'data-archive="' + m.id + '"', "subtle small")}${button("删除", 'data-delete-memory="' + m.id + '"', "danger small")}</div></div>`,
      )
      .join("") +
    (!S.memories.length
      ? '<div class="card empty"><b>经验来自完成的研究过程</b>完成多智能体任务后会产生待审核的程序经验。批准后，相似问题才会检索复用。</div>'
      : "")
  );
}
function experimentView() {
  return (
    title(
      "执行评测",
      "在相同问题与冻结资料上，对照单智能体、无记忆协作和记忆增强协作。",
      button("＋ 新建对照实验", 'id="new-experiment"'),
    ) +
    `<div class="notice">质量由人工评分辅助判断。引用编号有效率不是事实正确率。若尚无已审核记忆，“无记忆”和“记忆增强”方案的输入可能相同，不能据此宣称记忆有效。</div>` +
    S.experiments
      .map(
        (e) =>
          `<div class="card run-card"><div class="panel-head"><div><h2>${esc(e.name)}</h2><p class="muted">${date(e.created)} · ${e.questions.length} 个问题 · ${e.config.repetitions} 次重复 · ${esc(e.config.model)} · 缺失任务 ${e.missing_runs || 0}</p></div><a class="button subtle small" href="/api/experiments/${e.id}/export">导出实验 JSON</a></div><div class="table-wrap"><table><thead><tr><th>问题 / 策略</th><th>状态</th><th>调用 / 异常 / 未知用量</th><th>tokens（已记录）</th><th>API秒数</th><th>引用编号有效率</th><th>人工正确性 / 覆盖度</th></tr></thead><tbody>${e.runs.map((r) => `<tr data-task="${r.id}" style="cursor:pointer"><td><b>${strategies[r.strategy]}</b><p class="muted">第${r.repetition}次 · ${esc(r.question.slice(0, 55))}</p></td><td>${tag(r.status)}</td><td>${r.metrics.calls} / ${["failed", "empty", "truncated", "cancelled"].reduce((n, k) => n + (r.metrics.call_status_counts?.[k] || 0), 0)} / ${r.metrics.unknown_usage_calls || 0}</td><td>${r.metrics.input_tokens + r.metrics.output_tokens}</td><td>${r.metrics.api_seconds.toFixed(1)}</td><td>${r.metrics.citation_check.valid_number_rate == null ? "—" : (r.metrics.citation_check.valid_number_rate * 100).toFixed(0) + "%"}</td><td>${r.metrics.human_review ? `${r.metrics.human_review.correctness} / ${r.metrics.human_review.coverage}` : "待评审"}</td></tr>`).join("")}</tbody></table></div></div>`,
      )
      .join("") +
    (!S.experiments.length
      ? '<div class="card empty">尚无对照实验。建议先完成并审核若干训练任务，再使用不同问题开展评测。</div>'
      : "")
  );
}
function settingsView() {
  const s = S.settings;
  return (
    title("模型与预算", "使用 DeepSeek 或其他兼容 Chat Completions 的 API。") +
    `<form id="settings-form" class="card"><h2>模型连接</h2><div class="form-grid">${[
      ["base_url", "API Base URL", s.base_url, "text"],
      ["model", "模型名称", s.model, "text"],
      ["api_key", s.has_key ? "API Key（已保存，留空保留）" : "API Key（尚未配置）", "", "password"],
      ["timeout", "单次请求超时（秒）", s.timeout, "number"],
      ["proxy", "代理地址（可选，留空直连）", s.proxy || "", "text"],
    ]
      .map(
        ([k, n, v, type]) =>
          `<label class="field"><span>${n}</span><input type="${type}" name="${k}" value="${esc(v)}" ${k === "api_key" ? 'autocomplete="new-password"' : k === "proxy" ? "" : "required"}></label>`,
      )
      .join(
        "",
      )}</div><h2>费用估算</h2><p class="muted" style="margin-bottom:18px">请按供应商价格填写，每百万token计价，币种保持一致。此处不自动查询价格。</p><div class="form-grid"><label class="field"><span>输入价格 / 百万tokens</span><input type="number" name="input_price" min="0" step="0.001" value="${s.input_price}"></label><label class="field"><span>输出价格 / 百万tokens</span><input type="number" name="output_price" min="0" step="0.001" value="${s.output_price}"></label></div><div class="notice green">资料在本地保存；执行任务时，所选文献片段和已审核经验会发送到所配置的模型服务。Windows 密钥加密保存在 api-key.dpapi；绑定当前 Windows 用户，不回显网页。数据库备份不包含密钥。本版本仅供本机单用户使用，用户表保留管理员与研究者角色。</div><div class="toolbar">${button("保存配置")}${button("测试已保存连接", 'type="button" id="test-api"', "subtle")}${button("清除密钥", 'type="button" id="clear-key"', "danger")}</div><div id="connection-result"></div><h2>本地备份</h2><p class="muted">启动后及每小时自动备份 SQLite，保留最近20份。密钥需在原 Windows 用户下单独保管。</p><p class="muted">最近备份：${esc(s.backups?.[0] || "暂无")}</p>${button("立即备份", 'type="button" id="backup-now"', "subtle")}</form>`
  );
}
function bind() {
  document.querySelectorAll("[data-ref]").forEach((b) => {
    b.onclick = () => showEvidence(b.dataset.ref);
    b.onkeydown = (e) => {
      if (e.key === "Enter" || e.key === " ") {
        e.preventDefault();
        showEvidence(b.dataset.ref);
      }
    };
  });
  const on = (sel, event, fn) => {
    if ($(sel)) $(sel).addEventListener(event, fn);
  };
  on("#demo", "click", async () => {
    try {
      S.project = (await api("/demo", "POST", {})).id;
      await nav("overview");
    } catch (e) {
      toast(e.message);
    }
  });
  on("#empty-new", "click", newProject);
  document.querySelectorAll("[data-go]").forEach((b) => (b.onclick = () => nav(b.dataset.go)));
  document.querySelectorAll("[data-new-task]").forEach((b) => (b.onclick = newTask));
  document.querySelectorAll("[data-task]").forEach((b) => (b.onclick = () => openTask(b.dataset.task)));
  document.querySelectorAll("[data-tab]").forEach(
    (b) =>
      (b.onclick = () => {
        S.tab = b.dataset.tab;
        render();
      }),
  );
  on("#upload", "change", upload);
  document.querySelectorAll("[data-paper]").forEach(
    (b) =>
      (b.onclick = async () => {
        try {
          const p = await api("/papers/" + b.dataset.paper);
          modal(
            `<h2>${esc(p.title)}</h2>${p.synthetic ? '<div class="notice">合成演示材料</div>' : ""}${p.chunks.map((c) => `<h3>片段 ${c.ordinal + 1} ${c.page ? "· 第" + c.page + "页" : ""}</h3><pre class="pre">${esc(c.content)}</pre>`).join("")}`,
          );
        } catch (e) {
          toast(e.message);
        }
      }),
  );
  document
    .querySelectorAll("[data-delete-paper]")
    .forEach(
      (b) =>
        (b.onclick = () =>
          remove("/papers/" + b.dataset.deletePaper, "删除该文献？已有任务的证据快照会保留。")),
    );
  on("#delete-project", "click", () =>
    remove("/projects/" + S.project, "删除项目及其所有文献、任务、记忆和实验？"),
  );
  on("#resume-task", "click", () => taskAction("resume"));
  on("#cancel-task", "click", () => taskAction("cancel"));
  on("#delete-task", "click", () =>
    remove("/tasks/" + S.task.id, "删除该任务及其步骤、事件、调用记录和它产生的经验？"),
  );
  on("#review-form", "submit", async (e) => {
    e.preventDefault();
    const d = Object.fromEntries(new FormData(e.target));
    d.correctness = Number(d.correctness);
    d.coverage = Number(d.coverage);
    try {
      await api("/tasks/" + S.task.id + "/review", "PUT", d);
      toast("评审已保存");
      await openTask(S.task.id, false);
    } catch (err) {
      toast(err.message);
    }
  });
  document
    .querySelectorAll("[data-memory]")
    .forEach((b) => (b.onclick = () => editMemory(b.dataset.memory)));
  document.querySelectorAll("[data-archive]").forEach(
    (b) =>
      (b.onclick = async () => {
        try {
          await api("/memories/" + b.dataset.archive, "PUT", { status: "archived" });
          await nav("memories");
        } catch (e) {
          toast(e.message);
        }
      }),
  );
  document
    .querySelectorAll("[data-delete-memory]")
    .forEach(
      (b) =>
        (b.onclick = () =>
          remove("/memories/" + b.dataset.deleteMemory, "删除此记忆？已有任务的记忆快照保留。")),
    );
  on("#new-experiment", "click", newExperiment);
  on("#settings-form", "submit", async (e) => {
    e.preventDefault();
    const d = Object.fromEntries(new FormData(e.target));
    for (const k of ["timeout", "input_price", "output_price"]) d[k] = Number(d[k]);
    if (!d.api_key) delete d.api_key;
    try {
      await api("/settings", "PUT", d);
      toast("配置已保存");
      await nav("settings");
    } catch (err) {
      toast(err.message);
    }
  });
  on("#test-api", "click", async (e) => {
    e.target.disabled = true;
    $("#connection-result").innerHTML = '<div class="loading">正在测试真实模型连接…</div>';
    try {
      const r = await api("/settings/test", "POST", {});
      $("#connection-result").innerHTML =
        `<div class="notice green">连接成功 · ${r.seconds} 秒<br>${esc(r.reply)}</div>`;
    } catch (err) {
      $("#connection-result").innerHTML = `<div class="notice">${esc(err.message)}</div>`;
    } finally {
      e.target.disabled = false;
    }
  });
  on("#backup-now", "click", async () => {
    try {
      const r = await api("/backups", "POST", {});
      toast("备份完成：" + r.name);
      await nav("settings");
    } catch (e) {
      toast(e.message);
    }
  });
  on("#budget-task", "click", editBudget);
  on("#clear-key", "click", async () => {
    if (!confirm("清除本地保存的 API 密钥？")) return;
    try {
      await api("/settings", "PUT", { api_key: "" });
      await nav("settings");
    } catch (e) {
      toast(e.message);
    }
  });
}
async function remove(path, message) {
  if (!confirm(message)) return;
  try {
    await api(path, "DELETE");
    await nav(S.page);
  } catch (e) {
    toast(e.message);
  }
}
function newProject() {
  modal(
    `<h2>新建研究项目</h2><form id="project-form"><label class="field"><span>项目名称</span><input type="text" name="name" required maxlength="100"></label><label class="field"><span>研究范围</span><textarea name="description" maxlength="1000"></textarea></label>${button("创建项目")}</form><br>`,
  );
  $("#project-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      S.project = (await api("/projects", "POST", Object.fromEntries(new FormData(e.target)))).id;
      $("#dialog").close();
      await nav("papers");
    } catch (err) {
      toast(err.message);
    }
  };
}
function newTask() {
  modal(
    `<h2>创建研究任务</h2><form id="task-form"><label class="field"><span>研究问题与要求</span><textarea name="question" required minlength="5" maxlength="4000" style="min-height:140px">比较资料中的智能体记忆方法，分析各自适用条件、实验可比性和局限，生成带原文引用的综述。明确区分合成演示结果与真实研究证据。</textarea></label><label class="field"><span>执行策略</span><select name="strategy">${Object.entries(
      strategies,
    )
      .map(([k, v]) => `<option value="${k}" ${k === "memory" ? "selected" : ""}>${v}</option>`)
      .join(
        "",
      )}</select></label><div class="form-grid"><label class="field"><span>模型调用次数上限</span><input name="max_calls" type="number" min="1" max="240" value="40"></label><label class="field"><span>累计 token 停止阈值</span><input name="max_tokens" type="number" min="1000" max="2000000" value="200000"></label></div><div class="notice">创建任务将调用已配置的模型 API。每次调用结束后检查预算，最后一次调用可能超过token阈值。独立分析分支顺序执行，最多2个任务同时运行。</div>${!S.settings.has_key ? '<div class="notice">尚未配置 API。任务会保留证据快照并提示失败，配置后可恢复。</div>' : ""}${button("开始研究")}</form><br>`,
  );
  const form = $("#task-form");
  selectionForm(form);
  if (S.settings.offline) {
    form.querySelectorAll(".notice,.form-grid").forEach((el) => el.remove());
    form.querySelector("textarea").readOnly = true;
    form.querySelector("button").textContent = "开始演示";
    form
      .querySelector("button")
      .insertAdjacentHTML(
        "beforebegin",
        '<div class="notice green">固定示例问题。默认选择五篇合成文献，演示流程不调用外部模型。</div>',
      );
  }
  form.onsubmit = async (e) => {
    e.preventDefault();
    const d = requestValues(e.target);
    if (!S.settings.offline) {
      d.max_calls = Number(d.max_calls);
      d.max_tokens = Number(d.max_tokens);
    }
    e.target.querySelector("button").disabled = true;
    try {
      const r = await api(`/projects/${S.project}/tasks`, "POST", d);
      $("#dialog").close();
      await openTask(r.id);
    } catch (err) {
      toast(err.message);
      e.target.querySelector("button").disabled = false;
    }
  };
}
async function upload(e) {
  const files = [...e.target.files];
  e.target.disabled = true;
  let count = 0;
  for (const f of files) {
    try {
      if (f.size > 20 * 1024 * 1024) throw Error("文件超过20MB");
      const content = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result.split(",")[1]);
        reader.onerror = reject;
        reader.readAsDataURL(f);
      });
      await api(`/projects/${S.project}/papers`, "POST", { filename: f.name, content, encoded: true });
      count++;
    } catch (err) {
      toast(f.name + "：" + err.message);
    }
  }
  if (count) toast(`已导入${count}份文献`);
  await nav("papers");
}
async function openTask(id, reset = true) {
  try {
    const epoch = ++navigation;
    const t = await api("/tasks/" + id);
    if (epoch !== navigation) return false;
    S.task = t;
    S.page = "tasks";
    if (reset) S.tab = "process";
    $("#location").textContent = "协作任务 / 运行详情";
    document
      .querySelectorAll("nav button")
      .forEach((b) => b.classList.toggle("active", b.dataset.page === "tasks"));
    render();
    if (reset) window.scrollTo(0, 0);
    return true;
  } catch (e) {
    toast(e.message);
  }
}
async function taskAction(action) {
  try {
    await api(`/tasks/${S.task.id}/${action}`, "POST", {});
    await openTask(S.task.id, false);
  } catch (e) {
    toast(e.message);
  }
}
function editMemory(id) {
  const m = S.memories.find((m) => m.id === id);
  modal(
    `<h2>审核程序经验</h2><p class="muted">请核对来源任务和适用条件；批准不等同于对内容正确性的自动认证。</p><form id="memory-form"><label class="field"><span>经验内容</span><textarea name="content" style="min-height:300px" required>${esc(pretty(m.content))}</textarea></label><label class="field"><span>审核状态</span><select name="status">${["pending", "approved", "rejected", "archived"].map((k) => `<option value="${k}" ${m.status === k ? "selected" : ""}>${statusNames[k]}</option>`).join("")}</select></label>${button("保存审核")}</form><br>`,
  );
  $("#memory-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api("/memories/" + id, "PUT", Object.fromEntries(new FormData(e.target)));
      $("#dialog").close();
      await nav("memories");
    } catch (err) {
      toast(err.message);
    }
  };
}
function newExperiment() {
  modal(
    `<h2>创建对照实验</h2><form id="experiment-form"><label class="field"><span>实验名称</span><input type="text" name="name" value="记忆机制与协作策略对照" required maxlength="100"></label><label class="field"><span>测试问题（每行一个，最多5个）</span><textarea name="questions" required>哪些记忆方法的实验结果可以直接比较？请解释理由并引用原文。</textarea></label><div class="form-grid"><label class="field"><span>每组重复次数（1–3）</span><input type="number" name="repetitions" min="1" max="3" value="1"></label><label class="field"><span>每个任务调用上限</span><input type="number" name="max_calls" min="1" max="240" value="40"></label></div><div class="notice">每个问题每次重复会创建3个真实API任务。1个问题×1次重复=3个任务，调用上限为问题数 × 重复次数 × 3 × 每任务上限。开始时冻结全文与已审核记忆；多智能体可额外补检索，这是整体系统对照，不能单独归因为记忆收益。实验不产生新记忆。重复运行仍可能有模型随机性。</div>${button("确认并运行实验")}</form><br>`,
  );
  prepareExperiment();
  $("#experiment-form").onsubmit = async (e) => {
    e.preventDefault();
    const d = requestValues(e.target);
    d.questions = d.questions
      .split("\n")
      .map((s) => s.trim())
      .filter(Boolean);
    d.repetitions = Number(d.repetitions);
    d.max_calls = Number(d.max_calls);
    e.target.querySelector("button").disabled = true;
    try {
      const r = await api(`/projects/${S.project}/experiments`, "POST", d);
      $("#dialog").close();
      toast(`已创建${r.tasks}个对照任务`);
      await nav("experiments");
    } catch (err) {
      toast(err.message);
      e.target.querySelector("button").disabled = false;
    }
  };
}
let polling = false;
setInterval(async () => {
  if (polling || $("#dialog").open || document.hidden) return;
  polling = true;
  try {
    if (S.task && ["running", "queued"].includes(S.task.status) && S.tab !== "metrics") {
      const id = S.task.id;
      const task = await api("/tasks/" + id);
      if (S.task?.id === id) {
        S.task = task;
        render();
      }
    } else if (
      !S.task &&
      ["overview", "tasks", "experiments"].includes(S.page) &&
      [...S.tasks, ...S.experiments.flatMap((e) => e.runs)].some((t) =>
        ["queued", "running"].includes(t.status),
      )
    ) {
      if (await load()) render();
    }
  } catch {
  } finally {
    polling = false;
  }
}, 3000);

function showEvidence(ref) {
  const source = S.task?.checkpoint.sources.find((s) => s.ref === ref);
  if (!source) {
    toast("引用编号不在本次证据快照中：" + ref);
    return;
  }
  const html = `<h2>[${esc(ref)}] ${esc(source.paper_title)}</h2><p class="muted">${esc(source.filename)} · ${source.page ? "第" + source.page + "页" : "无页码"} ${source.synthetic ? "· 合成资料" : ""}</p><pre class="pre">${esc(source.content)}</pre>`;
  if ($("#evidence-pane")) $("#evidence-pane").innerHTML = html;
  else modal(html);
}
function evidenceView(t) {
  return evidenceProgress(t) + evidenceTableView(t);
}
function evidenceTableView(t) {
  const table = t.checkpoint.evidence_table,
    matrix = t.checkpoint.comparison_matrix;
  if (!table)
    return '<div class="card empty">尚未生成结构化证据。逐篇处理完成后显示证据表；失败文献可从检查点恢复。旧任务保持原有版本。</div>';
  const labels = {
    question: "研究问题",
    method: "方法",
    dataset: "数据集与任务",
    model: "模型",
    metric: "指标定义",
    results: "结果",
    limitations: "局限",
  };
  const names = Object.fromEntries(table.papers.map((p) => [p.paper_id, p.title]));
  return `<div class="card"><h2>结构化文献证据表</h2><p class="muted">原句经过程序逐字匹配；字段归纳仍需核查，不等同于语义正确性证明。</p><div class="table-wrap"><table class="evidence-table"><thead><tr><th>文献</th>${Object.values(
    labels,
  )
    .map((v) => `<th>${v}</th>`)
    .join("")}</tr></thead><tbody>${table.papers
    .map(
      (p) =>
        `<tr><td>${esc(p.title)}</td>${Object.keys(labels)
          .map(
            (k) =>
              `<td>${esc(p[k].value)}${p[k].evidence.map((e) => `<details><summary class="muted">[${esc(e.ref)}] 原句</summary><p>${esc(e.quote)}</p><button class="quote-link" data-ref="${esc(e.ref)}">完整片段</button></details>`).join("")}</td>`,
          )
          .join("")}</tr>`,
    )
    .join(
      "",
    )}</tbody></table></div></div><div class="card" style="margin-top:20px"><h2>实验可比性对照矩阵</h2><div class="table-wrap"><table><thead><tr><th>文献对</th><th>数据集 / 模型 / 指标</th><th>判断</th><th>依据与限制</th></tr></thead><tbody>${(matrix?.pairs || []).map((p) => `<tr><td>${esc(names[p.left])}<br>↔ ${esc(names[p.right])}</td><td>${esc(p.dimensions.dataset)} / ${esc(p.dimensions.model)} / ${esc(p.dimensions.metric)}</td><td>${esc(p.judgment)}</td><td>${esc(p.reason)}<p class="muted">${esc(p.rule_adjustment)}</p>${p.source_refs.map((r) => `<button class="quote-link" data-ref="${esc(r)}">[${esc(r)}]</button>`).join(" ")}</td></tr>`).join("") || `<tr><td colspan="4">${matrix ? "仅一篇文献，无需两两比较" : "等待矩阵生成"}</td></tr>`}</tbody></table></div></div>`;
}
function repairsView(t) {
  const cp = t.checkpoint;
  return `<div class="card"><h2>编号复核问题</h2>${(cp.issue_review?.issues || []).map((i) => `<div class="repair-item"><b>${esc(i.id)} · ${esc(i.severity)}</b><p>${esc(i.claim)}</p><p class="muted">原因：${esc(i.reason)}</p><p>修改要求：${esc(i.requested_fix)}</p></div>`).join("") || '<p class="muted">尚未发现编号问题，或该任务为旧版本。</p>'}<details><summary>已通过检查 / 待确认事项</summary><pre class="pre">${esc(JSON.stringify({ passed: cp.issue_review?.passed_checks, uncertain: cp.issue_review?.uncertain }, null, 2))}</pre></details></div>${[
    1, 2,
  ]
    .filter((n) => cp["acceptance_" + n])
    .map(
      (n) =>
        `<div class="card" style="margin-top:18px"><h2>第 ${n} 轮修复验证</h2>${cp["acceptance_" + n].checks.map((c) => `<div class="repair-item"><b>${esc(c.issue_id)} · ${{ resolved: "已解决", unresolved: "未解决", uncertain: "待确认" }[c.status]}</b><p>${esc(c.reason)}</p><blockquote>${esc(c.quote || "")}</blockquote></div>`).join("")}<p class="muted">${esc(cp["acceptance_" + n].summary)}</p></div>`,
    )
    .join("")}`;
}
function callAudit(t) {
  return `<h2>调用尝试明细</h2><p class="muted">未知用量显示“未知”，不会将失败调用误认为免费。旧日志不能补回缺失数据。</p><div class="table-wrap"><table><thead><tr><th>步骤</th><th>状态</th><th>输入 / 输出</th><th>耗时</th></tr></thead><tbody>${(t.calls || []).map((c) => `<tr><td>${esc(c.stage)}${c.error ? `<p class="muted">${esc(c.error)}</p>` : ""}</td><td>${esc(c.status)}</td><td>${c.usage_known ? c.prompt_tokens + " / " + c.completion_tokens : "未知 / 旧记录"}</td><td>${c.elapsed.toFixed(1)}s</td></tr>`).join("")}</tbody></table></div>`;
}

function evidenceProgress(t) {
  const p = t.checkpoint.evidence_progress,
    m = t.checkpoint.comparison_progress;
  if (!p) return "";
  const fields = {
    question: "研究问题",
    method: "方法",
    dataset: "数据集",
    model: "模型",
    metric: "指标",
    results: "结果",
    limitations: "局限",
  };
  const names = {
    found: "已找到证据",
    not_found_initial: "当前片段未找到",
    not_found_checked: "已检查范围内未找到",
  };
  return `<div class="card" style="margin-bottom:18px"><h2>证据流程 · V${esc(p.version)}</h2><p>抽取完成 ${p.completed} / ${p.total} 篇；比较完成 ${m?.completed_pairs || 0} / ${m?.total_pairs ?? (p.total * (p.total - 1)) / 2} 对</p><p class="muted">覆盖率是检查片段数 / 冻结片段总数，不代表全文已充分理解。失败不等于未报告。</p><div class="table-wrap"><table><tr><th>文献 / 状态</th><th>检查范围</th><th>字段状态</th></tr>${Object.values(
    p.papers || {},
  )
    .map(
      (x) =>
        `<tr><td>${esc(x.title)}<br>${tag(x.status)}${x.error ? `<p>${esc(x.error)}</p>` : ""}</td><td>${x.checked_chunks} / ${x.total_chunks} 片段<br>补检索 ${x.supplement_rounds} 次</td><td>${Object.entries(
          x.fields || {},
        )
          .map(([k, v]) => `${fields[k]}：${names[v] || esc(v)}`)
          .join("<br>")}</td></tr>`,
    )
    .join("")}</table></div></div>`;
}
function editBudget() {
  const t = S.task;
  modal(
    `<h2>增加恢复预算</h2><form id="budget-form"><label class="field"><span>累计调用上限（包含已用调用）</span><input name="max_calls" type="number" min="${t.config.max_calls}" max="240" value="${t.config.max_calls}" required></label><label class="field"><span>累计 token 阈值</span><input name="max_tokens" type="number" min="${t.config.max_tokens}" max="2000000" value="${t.config.max_tokens}" required></label><p class="muted">增加预算会允许后续更多付费调用，保存后仍需点击恢复。</p>${button("保存预算")}</form>`,
  );
  $("#budget-form").onsubmit = async (e) => {
    e.preventDefault();
    const d = Object.fromEntries(new FormData(e.target));
    try {
      await api("/tasks/" + t.id + "/budget", "PUT", {
        max_calls: Number(d.max_calls),
        max_tokens: Number(d.max_tokens),
      });
      $("#dialog").close();
      await openTask(t.id, false);
    } catch (err) {
      toast(err.message);
    }
  };
}
nav("overview");
