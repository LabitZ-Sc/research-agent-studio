import {
  $,
  esc,
  S,
  api,
  toast,
  date,
  strategies,
  statusNames,
  markdown,
  modal,
  button,
} from "./core.js";
let reportState = null;
export function requestValues(form) {
  const data = new FormData(form);
  const body = Object.fromEntries(data);
  body.paper_ids = data.getAll("selected_paper");
  delete body.selected_paper;
  return body;
}
export function selectionForm(form) {
  const box = document.createElement("fieldset");
  box.className = "paper-picker";
  box.innerHTML = `<legend>本次使用的文献（最多24篇）</legend><p class="muted">${S.papers.length > 24 ? "资料库超过24篇，请勾选本次研究范围。" : "默认选择当前文献，可取消不相关资料。"}</p><input type="text" placeholder="筛选文献标题" class="paper-filter">${S.papers.map((p) => `<label class="paper-option"><input type="checkbox" name="selected_paper" value="${p.id}" ${S.papers.length <= 24 ? "checked" : ""}> ${esc(p.title)} <small>${p.chunks}个片段</small></label>`).join("")}`;
  form.prepend(box);
  box.querySelector(".paper-filter").oninput = (e) =>
    box
      .querySelectorAll(".paper-option")
      .forEach((l) => (l.hidden = !l.textContent.toLowerCase().includes(e.target.value.toLowerCase())));
  form.addEventListener(
    "submit",
    (e) => {
      const n = box.querySelectorAll("input:checked").length;
      if (!n || n > 24) {
        e.preventDefault();
        e.stopImmediatePropagation();
        toast("请选择1至24篇文献");
      }
    },
    true,
  );
}
export function prepareExperiment() {
  const form = $("#experiment-form");
  selectionForm(form);
  const mode = document.createElement("label");
  mode.className = "field";
  mode.innerHTML =
    '<span>对照范围</span><select name="comparison"><option value="memory">记忆对照：无记忆 / 有记忆（2组）</option><option value="all">整体系统对照：3种策略</option></select><p class="muted">记忆对照保持证据流程、模型与预算相同。无已审核记忆时不能评估记忆收益。评分请针对原始报告 V1。</p>';
  form.prepend(mode);
  form.querySelector(".notice").textContent = S.settings.offline
    ? "离线规则演示只展示对照流程，模型调用为零。请勿将模拟结果当作实测数据。"
    : "每个问题 × 重复次数 × 所选策略数会创建真实付费任务。所有任务冻结相同全文和起始记忆；实验不生成新记忆。";
}
export function bindWorkspace(actions) {
  if ($("#workbench")) loadWorkbench(actions);
  if ($("#report-workspace")) loadReportWorkspace();
  if (S.page === "tasks" && !S.task) addTaskFilter();
  if (S.page === "papers") addPaperFilter();
  if (S.page === "experiments" && !S.task) addExperimentSummary();
  if ($("#review-form")) {
    const form = $("#review-form");
    form.previousElementSibling.textContent = "报告原稿 V1 评分";
    const note = document.createElement("p");
    note.className = "muted";
    note.textContent =
      "此处评分用于对照实验。修订版请在“研究综述”中评审；保存评分后仍需逐项复核才能批准。";
    form.prepend(note);
  }
}
async function loadWorkbench({ nav, openTask, render }) {
  const pid = S.project;
  try {
    const w = await api("/projects/" + pid + "/workbench");
    if (S.project !== pid || !$("#workbench")) return;
    $("#workbench").innerHTML = `<h2>项目待办与报告</h2><div class="metric-grid">${[
      [w.pending_reports, "报告待人工复核"],
      [w.pending_memories, "经验待审核"],
      [(w.task_counts.failed || 0) + (w.task_counts.interrupted || 0), "任务需处理"],
    ]
      .map(([n, label]) => `<div class="metric"><b>${n}</b><span>${label}</span></div>`)
      .join(
        "",
      )}</div><div class="toolbar" style="margin:15px 0"><button class="button subtle" id="edit-project">编辑研究目标</button><button class="button subtle" id="goto-memory">审核经验</button></div>${
      w.reports
        .slice(0, 8)
        .map(
          (r) =>
            `<div class="task-row" data-report-task="${r.id}"><b>${esc(r.question)}</b><p class="muted">V${r.version} · ${{ pending: "待人工复核", approved: "人工已批准", changes_requested: "需修改" }[r.review_status]} · ${date(r.created)}</p></div>`,
        )
        .join("") || '<p class="muted">导入文献并完成任务后，报告会出现在这里。</p>'
    }`;
    $("#goto-memory").onclick = () => nav("memories");
    $("#edit-project").onclick = () => editProject(nav);
    document.querySelectorAll("[data-report-task]").forEach(
      (b) =>
        (b.onclick = async () => {
          if (!(await openTask(b.dataset.reportTask))) return;
          S.tab = "report";
          render();
        }),
    );
  } catch (e) {
    if ($("#workbench")) $("#workbench").textContent = e.message;
  }
}
function editProject(nav) {
  const p = S.projects.find((x) => x.id === S.project);
  modal(
    `<h2>研究目标与范围</h2><form id="edit-project-form"><label class="field"><span>项目名称</span><input name="name" value="${esc(p.name)}" maxlength="100" required></label><label class="field"><span>研究目标、纳入标准与范围</span><textarea name="description" maxlength="1000">${esc(p.description)}</textarea></label>${button("保存")}</form>`,
  );
  $("#edit-project-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api("/projects/" + p.id, "PUT", Object.fromEntries(new FormData(e.target)));
      $("#dialog").close();
      await nav("overview");
    } catch (err) {
      toast(err.message);
    }
  };
}
function addTaskFilter() {
  const rows = [...document.querySelectorAll("#main .task-row")];
  if (!rows.length) return;
  const bar = document.createElement("div");
  bar.className = "toolbar filter-bar";
  bar.innerHTML =
    '<input placeholder="搜索研究问题" aria-label="搜索任务"><select aria-label="任务状态"><option value="">全部状态</option>' +
    Object.entries(statusNames)
      .filter(([k]) =>
        [
          "queued",
          "running",
          "completed",
          "needs_review",
          "failed",
          "cancelled",
          "interrupted",
        ].includes(k),
      )
      .map(([k, v]) => `<option value="${k}">${v}</option>`)
      .join("") +
    "</select>";
  $("#main .page-head").after(bar);
  const apply = () =>
    rows.forEach((r) => {
      const t = S.tasks.find((t) => t.id === r.dataset.task);
      r.hidden =
        !r.textContent.toLowerCase().includes(bar.querySelector("input").value.toLowerCase()) ||
        !!(bar.querySelector("select").value && t.status !== bar.querySelector("select").value);
    });
  bar.oninput = apply;
}
function addPaperFilter() {
  const table = $("#main tbody");
  if (!table) return;
  const input = document.createElement("input");
  input.placeholder = "搜索文献标题或文件名";
  input.className = "filter-bar";
  input.oninput = () =>
    [...table.rows].forEach(
      (r) => (r.hidden = !r.textContent.toLowerCase().includes(input.value.toLowerCase())),
    );
  table.closest(".table-wrap").before(input);
}
function addExperimentSummary() {
  document.querySelectorAll(".run-card").forEach((card, i) => {
    const e = S.experiments[i];
    if (!e?.summary) return;
    const box = document.createElement("div");
    box.className = "summary-panel";
    box.innerHTML = `<h3>策略汇总 · 原始报告评分</h3><p class="muted">成本包含失败运行；评分均值仅含已完成且已评分样本。有效样本不同不宜直接排名。</p><div class="table-wrap"><table><tr><th>策略</th><th>完成 / 总数</th><th>失败</th><th>评分样本</th><th>正确性 / 覆盖度</th><th>总调用 / tokens</th><th>平均API秒</th><th>使用记忆的运行</th></tr>${e.summary.map((r) => `<tr><td>${strategies[r.strategy]}</td><td>${r.finished} / ${r.runs}</td><td>${r.failed}</td><td>${r.rated}</td><td>${r.mean_correctness?.toFixed(2) ?? "—"} / ${r.mean_coverage?.toFixed(2) ?? "—"}</td><td>${r.total_calls} / ${r.total_tokens}${r.unknown_usage_calls ? "（有未知用量）" : ""}</td><td>${r.mean_api_seconds.toFixed(1)}</td><td>${r.memory_runs}</td></tr>`).join("")}</table></div>`;
    card.querySelector(".panel-head").after(box);
  });
}
async function loadReportWorkspace() {
  const tid = S.task.id;
  try {
    const data = await api("/tasks/" + tid + "/reports");
    if (S.task?.id !== tid || !$("#report-workspace")) return;
    reportState = { ...data, tid };
    drawReportWorkspace(data.versions[0]?.version);
  } catch (e) {
    if ($("#report-workspace")) $("#report-workspace").textContent = e.message;
  }
}
function drawReportWorkspace(number) {
  const data = reportState;
  if (!data?.versions.length) return;
  const v = data.versions.find((x) => x.version === number) || data.versions[0];
  const latest = data.versions[0];
  const decisions = Object.fromEntries(v.decisions.map((d) => [d.issue_id, d]));
  $("#report-workspace").innerHTML =
    `<h2>报告版本与人工复核</h2><div class="toolbar"><select id="report-version">${data.versions.map((x) => `<option value="${x.version}" ${x.version === v.version ? "selected" : ""}>V${x.version} · ${x.author === "model" ? (S.settings.offline ? "规则演示稿" : "模型原稿") : "人工修订"} · ${date(x.created)}</option>`).join("")}</select>${button("编辑最新版本", 'id="edit-report"')}${button("与上一版本对照", 'id="compare-report"', "subtle")}<a class="button subtle" href="/api/tasks/${data.tid}/export?version=${v.version}">导出当前版本</a></div><div class="notice">当前显示 V${v.version}：${esc(v.note)}。人工状态：${{ pending: "待复核", approved: "已批准", changes_requested: "需修改" }[v.review_status]}。自动验证只对应 V1；人工修改后仅重新做引用编号检查，需人工重新核验事实。</div><div class="report-split"><div class="report card">${markdown(v.content)}</div><div class="card" id="version-evidence"><h3>原文证据</h3><p>点击当前版本中的引用核对冻结原文。</p></div></div><h3>逐项问题处理</h3>${data.issues.map((i) => `<div class="repair-item"><b>${esc(i.id)} · ${esc(i.severity)}</b><p>${esc(i.claim)}</p><p class="muted">${esc(i.reason)}；要求：${esc(i.requested_fix)}</p><p>人工处理：${{ confirmed: "确认存在", dismissed: "已驳回", fixed: "已修正" }[decisions[i.id]?.decision] || "待处理"}</p>${decisions[i.id] ? `<p class="muted">${esc(decisions[i.id].note)}</p>` : ""}<button class="button subtle small" data-decide="${esc(i.id)}">记录处理依据</button></div>`).join("") || '<p class="muted">模型未记录编号问题，仍需检查全文和待确认事项。</p>'}<form id="version-assessment"><div class="form-grid"><label class="field"><span>人工状态</span><select name="status">${[
      ["pending", "待复核"],
      ["approved", "批准"],
      ["changes_requested", "要求修改"],
    ]
      .map(([k, n]) => `<option value="${k}" ${k === v.review_status ? "selected" : ""}>${n}</option>`)
      .join(
        "",
      )}</select></label><label class="field"><span>事实正确性 / 1–5</span><input name="correctness" type="number" min="1" max="5" value="${v.assessment?.correctness || 3}" required></label><label class="field"><span>覆盖度 / 1–5</span><input name="coverage" type="number" min="1" max="5" value="${v.assessment?.coverage || 3}" required></label></div><label class="field"><span>评审依据（包括待确认事项）</span><textarea name="note" required maxlength="2000">${esc(v.assessment?.note || "")}</textarea></label>${button("保存当前版本评审")}</form>`;
  $("#report-version").onchange = (e) => drawReportWorkspace(Number(e.target.value));
  $("#edit-report").onclick = () => editReport(latest);
  $("#compare-report").onclick = () => {
    const previous = data.versions.find((x) => x.version === v.version - 1);
    if (!previous) return toast("当前版本没有上一版本");
    modal(
      `<h2>V${previous.version} → V${v.version}</h2><div class="report-split"><div><h3>上一版本</h3><pre class="pre">${esc(previous.content)}</pre></div><div><h3>当前版本</h3><pre class="pre">${esc(v.content)}</pre></div></div>`,
    );
  };
  $("#report-workspace")
    .querySelectorAll("[data-ref]")
    .forEach(
      (b) =>
        (b.onclick = () => {
          const source = S.task.checkpoint.sources.find((s) => s.ref === b.dataset.ref);
          $("#version-evidence").innerHTML = source
            ? `<h3>[${esc(source.ref)}] ${esc(source.paper_title)}</h3><p>页码：${source.page || "无"}</p><pre class="pre">${esc(source.content)}</pre>`
            : "无效引用编号";
        }),
    );
  document
    .querySelectorAll("[data-decide]")
    .forEach(
      (b) => (b.onclick = () => decideIssue(v.version, b.dataset.decide, decisions[b.dataset.decide])),
    );
  $("#version-assessment").onsubmit = async (e) => {
    e.preventDefault();
    const d = Object.fromEntries(new FormData(e.target));
    d.correctness = Number(d.correctness);
    d.coverage = Number(d.coverage);
    try {
      await api(`/tasks/${data.tid}/reports/${v.version}/assessment`, "PUT", d);
      toast("版本评审已保存");
      await loadReportWorkspace();
    } catch (err) {
      toast(err.message);
    }
  };
}
function editReport(v) {
  modal(
    `<h2>修订报告 · 基于V${v.version}</h2><form id="report-edit-form"><textarea name="content" style="min-height:45vh" required maxlength="100000">${esc(v.content)}</textarea><label class="field"><span>修改说明</span><input name="note" required maxlength="2000"></label><p class="muted">保存为新版本，保留原稿；新版本需要重新人工评审。</p>${button("保存新版本")}</form>`,
  );
  $("#report-edit-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api("/tasks/" + reportState.tid + "/reports", "POST", {
        ...Object.fromEntries(new FormData(e.target)),
        base_version: v.version,
      });
      $("#dialog").close();
      await loadReportWorkspace();
    } catch (err) {
      toast(err.message);
    }
  };
}
function decideIssue(version, id, old) {
  modal(
    `<h2>${esc(id)} · 人工处理</h2><form id="issue-form"><label class="field"><span>处理结果</span><select name="decision">${[
      ["confirmed", "确认存在，仍需修改"],
      ["dismissed", "驳回模型问题"],
      ["fixed", "已修正并核对"],
    ]
      .map(([k, n]) => `<option value="${k}" ${old?.decision === k ? "selected" : ""}>${n}</option>`)
      .join(
        "",
      )}</select></label><label class="field"><span>原文、修改位置或驳回依据</span><textarea name="note" required maxlength="2000">${esc(old?.note || "")}</textarea></label>${button("保存处理")}</form>`,
  );
  $("#issue-form").onsubmit = async (e) => {
    e.preventDefault();
    try {
      await api(
        `/tasks/${reportState.tid}/reports/${version}/issues/${id}`,
        "PUT",
        Object.fromEntries(new FormData(e.target)),
      );
      $("#dialog").close();
      await loadReportWorkspace();
    } catch (err) {
      toast(err.message);
    }
  };
}
