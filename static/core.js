const $ = (s) => document.querySelector(s),
  esc = (s) =>
    String(s ?? "").replace(
      /[&<>"']/g,
      (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c],
    );
const labels = {
  news: "论文动态",
  overview: "项目概览",
  papers: "文献资料库",
  tasks: "协作任务",
  memories: "长期记忆",
  experiments: "执行评测",
  settings: "模型与预算",
};
const statusNames = {
  queued: "排队中",
  running: "执行中",
  completed: "已完成",
  needs_review: "待复核",
  failed: "失败",
  cancelled: "已取消",
  interrupted: "已中断",
  pending: "待审核",
  approved: "已批准",
  rejected: "已拒绝",
  archived: "已归档",
};
const strategies = { single: "单智能体", multi: "多智能体 · 无记忆", memory: "多智能体 · 长期记忆" };
const S = {
  page: "overview",
  project: localStorage.getItem("research-project") || "",
  projects: [],
  papers: [],
  tasks: [],
  memories: [],
  experiments: [],
  settings: {},
  task: null,
  tab: "process",
};
async function api(path, method = "GET", body) {
  const r = await fetch("/api" + path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  let d;
  try {
    d = await r.json();
  } catch {
    throw Error("服务未返回有效数据");
  }
  if (!r.ok) throw Error(typeof d.detail === "string" ? d.detail : JSON.stringify(d.detail));
  return d;
}
function toast(t) {
  const target=$("#dialog").open?$("#dialog"):document.body;
  if($("#toast").parentElement!==target)target.append($("#toast"));
  $("#toast").textContent = t;
  $("#toast").style.display = "block";
  clearTimeout(window.toastTimer);
  window.toastTimer = setTimeout(() => ($("#toast").style.display = "none"), 5000);
}
function modal(html) {
  $("#modal").innerHTML = html;
  $("#dialog").showModal();
}
$("#close-modal").onclick = () => $("#dialog").close();
const tag = (s) => `<span class="tag ${esc(s)}">${esc(statusNames[s] || s)}</span>`;
const date = (t) => new Date(t * 1000).toLocaleString();
const title = (h, p, buttons = "") =>
  `<div class="page-head"><div><h1>${h}</h1><p class="muted">${p}</p></div><div class="toolbar">${buttons}</div></div>`;
const button = (text, attrs = "", style = "") =>
  `<button class="button ${style}" ${attrs}>${text}</button>`;
function markdown(text) {
  let html = "",
    inList = false,
    table = [];
  const inline = (s) =>
    esc(s)
      .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
      .replace(
        /\[(S\d+)\]/g,
        '<span class="citation" data-ref="$1" role="button" tabindex="0">[$1]</span>',
      );
  const flush = () => {
    if (table.length) {
      html +=
        '<div class="table-wrap"><table>' +
        table
          .filter((r) => !/^\s*\|?[\s:|\-]+\|?\s*$/.test(r))
          .map(
            (r, i) =>
              "<tr>" +
              r
                .replace(/^\||\|$/g, "")
                .split("|")
                .map((c) => `<${i ? "td" : "th"}>${inline(c.trim())}</${i ? "td" : "th"}>`)
                .join("") +
              "</tr>",
          )
          .join("") +
        "</table></div>";
      table = [];
    }
  };
  for (const line of String(text || "").split("\n")) {
    if (line.trim().startsWith("|")) {
      table.push(line.trim());
      continue;
    }
    flush();
    const li = /^\s*(?:[-*]|\d+\.)\s+(.+)/.exec(line);
    if (li) {
      if (!inList) {
        html += "<ul>";
        inList = true;
      }
      html += "<li>" + inline(li[1]) + "</li>";
      continue;
    }
    if (inList) {
      html += "</ul>";
      inList = false;
    }
    const h = /^(#{1,3})\s+(.+)/.exec(line);
    if (h) html += `<h${h[1].length}>${inline(h[2])}</h${h[1].length}>`;
    else if (line.trim()) html += "<p>" + inline(line) + "</p>";
  }
  flush();
  if (inList) html += "</ul>";
  return html;
}
export {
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
};
