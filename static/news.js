import { $, esc, S, api, toast, title, modal, button } from "./core.js";
import { bindImports } from "./library.js";
let newsData = null,
  newsOffset = 0,
  newsTimer = null,
  newsQuery = "",
  newsStarred = false,
  newsUnread = false,
  newsRequest = 0,
  newsSource = "";
export function renderNews() {
  $("#main").innerHTML =
    title(
      "论文动态",
      "北京时间每天 09:00 追踪研究方向，保留真实来源与版本变化。",
      button("立即更新", 'id="news-refresh"') + button("订阅设置", 'id="news-settings"', "subtle"),
    ) + '<section id="news-content"><div class="loading">正在加载论文动态…</div></section>';
  loadNews();
}
async function loadNews() {
  const request = ++newsRequest;
  clearTimeout(newsTimer);
  try {
    const data = await api(
      `/news?q=${encodeURIComponent(newsQuery)}&starred=${newsStarred}&unread=${newsUnread}&offset=${newsOffset}&source=${encodeURIComponent(newsSource)}`,
    );
    if (S.page !== "news" || request !== newsRequest) return;
    newsData = data;
    drawNews();
    if (data.runs.some((r) => r.status === "running")) newsTimer = setTimeout(loadNews, 4000);
  } catch (e) {
    if (S.page === "news") $("#news-content").textContent = e.message;
  }
}
function newsLink(value) {
  try {
    const u = new URL(value);
    return u.protocol === "https:" && !u.username && !u.password ? u.href : "#";
  } catch {
    return "#";
  }
}
function newsSourceLink(p) {
  return newsLink(
    p.url ||
      (!String(p.id).startsWith("openalex:")
        ? "https://arxiv.org/abs/" + encodeURIComponent(p.id) + "v" + p.version
        : ""),
  );
}
function newsBadge(p) {
  return p.source === "OpenAlex"
    ? (p.venue_key === "acl" ? "ACL" : "NeurIPS") +
        " · 正式会议论文 · " +
        (p.publication_year || "年份未提供")
    : "arXiv · 预印本 · v" + p.version;
}
function newsTime(t) {
  return t
    ? new Date(typeof t === "number" ? t * 1000 : t).toLocaleString("zh-CN", {
        timeZone: "Asia/Shanghai",
        hour12: false,
      })
    : "—";
}
const addNewsHighlights = () => {
  const run = newsData.runs.find((r) => r.result.digest?.items?.length);
  if (!run) return;
  const block = document.createElement("section");
  block.className = "card";
  block.style.marginBottom = "20px";
  block.innerHTML = `<h2>最近一期中文精选 · ${newsTime(run.started)}</h2><p class="muted">精选依据关键词匹配与更新时间，以下为模型基于摘要的解读。</p>${run.result.digest.items.map((i) => `<details class="news-history"><summary>${esc(i.title_zh)}</summary><p class="muted">${esc(i.venue || i.source || "")}</p><p>${esc(i.summary)}</p><p><b>推荐理由：</b>${esc(i.reason)}</p><a target="_blank" rel="noopener noreferrer" href="${esc(newsSourceLink(i))}">查看来源 ↗</a></details>`).join("")}`;
  $("#news-search").before(block);
};
function drawNews() {
  const d = newsData,
    s = d.settings,
    last = d.runs[0];
  const summaries = {};
  for (const run of d.runs) {
    for (const item of run.result.digest?.items || []) {
      const key = item.id;
      if (!summaries[key]) summaries[key] = item;
    }
  }
  $("#main h1").nextElementSibling.textContent =
    `${s.enabled ? "北京时间每天 " + String(s.hour).padStart(2, "0") + ":" + String(s.minute).padStart(2, "0") + " 自动更新" : "自动更新已暂停"} · ${s.topics.join(" / ")}`;
  $("#news-content").innerHTML =
    `<div class="notice">来源可选 arXiv、ACL 与 NeurIPS。预印本回看 ${s.lookback_days} 天、最多检查300条；正式会议论文经 OpenAlex 按会议来源检索近 ${s.publication_years || 3} 个自然年，每场最多200条。会议与年份为索引元数据，可通过原文页面核对；不是全网穷尽检索。已收录记录长期保留，回看范围不会删除历史资料。中文解读仅依据标题和摘要，未经全文核验。${esc(s.schedule_note)}</div><div class="stats"><div class="card stat"><div><strong>${d.total}</strong><label>当前筛选结果</label></div></div><div class="card stat"><div><strong>${last?.result.new ?? "—"} / ${last?.result.updated ?? "—"}</strong><label>最近发现 / 版本更新</label></div></div><div class="card stat"><div><strong style="font-size:16px">${last ? esc({ running: "更新中", completed: "抓取完成", partial: "部分来源失败", failed: "抓取失败", interrupted: "更新中断" }[last.status]) : "尚未更新"}</strong><label>${newsTime(last?.started)}</label></div></div><div class="card stat"><div><strong style="font-size:14px">${newsTime(s.next_run)}</strong><label>下次北京时间</label></div></div></div>${last?.error ? `<div class="notice">更新失败：${esc(last.error)}。已保存的论文仍可查看。</div>` : ""}${last?.result.truncated ? '<div class="notice">本轮部分来源超过检索上限，覆盖不完整；可缩小订阅主题或时间范围。</div>' : ""}${last?.result.digest?.error ? `<div class="notice">中文解读未完成：${esc(last.result.digest.error)}。原始论文与摘要已保存。</div>` : ""}${last?.result.source_errors?.length ? `<div class="notice">部分来源未更新：${last.result.source_errors.map((e) => esc(e.source + ": " + e.error)).join("；")}。成功抓取的论文已保存。</div>` : ""}<form id="news-search" class="toolbar filter-bar"><input name="q" type="text" placeholder="搜索标题、摘要或会议名称" value="${esc(newsQuery)}"><select name="source" aria-label="论文来源">${[
      ["", "全部来源"],
      ["arxiv", "arXiv 预印本"],
      ["acl", "ACL 正式会议论文"],
      ["neurips", "NeurIPS 正式会议论文"],
    ]
      .map(
        ([v, label]) => `<option value="${v}" ${newsSource === v ? "selected" : ""}>${label}</option>`,
      )
      .join(
        "",
      )}</select><label><input type="checkbox" name="starred" ${newsStarred ? "checked" : ""}>仅收藏</label><label><input type="checkbox" name="unread" ${newsUnread ? "checked" : ""}>仅未读</label>${button("筛选", "", "subtle")}</form><div class="news-list">${
      d.papers
        .map((row) => {
          const p = row.paper,
            a = p.digest || (summaries[p.id]?.version === p.version ? summaries[p.id] : null);
          return `<article class="card news-card"><div class="panel-head"><div><span class="tag">${esc(newsBadge(p))}</span> <span class="tag">${row.is_read ? "已读" : "未读"}</span><h2 style="margin-top:12px">${esc(a?.title_zh || p.title)}</h2>${a ? `<p class="muted">${esc(p.title)}</p>` : ""}</div><button class="button subtle small" data-news-star="${esc(p.id)}">${row.starred ? "★ 已收藏" : "☆ 收藏"}</button></div><p class="muted">${esc(p.authors.slice(0, 8).join(", "))}${p.authors.length > 8 ? " 等" : ""}</p>${p.venue ? `<p class="muted">${esc(p.venue)} · 记录来源：OpenAlex</p>` : ""}<p class="muted">发表日期：${newsTime(p.published)} · ${p.source === "OpenAlex" ? "索引发表日期（非收录日）" : "最近修订"}：${newsTime(p.updated)} · 首次发现：${newsTime(row.first_seen)}</p><p>${p.topics.map((t) => `<span class="tag">${esc(t)}</span>`).join(" ")}</p>${a ? `<p class="news-summary">${esc(a.summary)}</p><p><b>推荐理由：</b>${esc(a.reason)}</p><p class="muted">模型依据摘要归纳，仅供筛选阅读方向。</p>` : '<p class="muted">关键词命中以上研究方向；本篇暂无中文解读。</p>'}<details><summary>原始摘要</summary><p class="news-summary">${esc(p.abstract || "索引未提供可用摘要，请访问官方论文页面；不会用标题编造摘要。")}</p></details><div class="toolbar" style="margin-top:18px"><a class="button subtle small" target="_blank" rel="noopener noreferrer" href="${esc(newsSourceLink(p))}">论文原文页面 ↗</a>${p.pdf_url ? `<a class="button subtle small" target="_blank" rel="noopener noreferrer" href="${esc(newsLink(p.pdf_url))}">${p.source === "OpenAlex" ? "官方 PDF" : "PDF"} ↗</a>` : '<span class="muted">暂无官方 PDF 直链，可访问原文页面</span>'}<button class="button subtle small" data-news-read="${esc(p.id)}">${row.is_read ? "标为未读" : "标为已读"}</button></div></article>`;
        })
        .join("") ||
      '<div class="card empty">暂无匹配论文。可以点击“立即更新”，或调整研究方向与筛选条件。</div>'
    }</div><div class="toolbar" style="margin:20px 0">${button("上一页", 'id="news-prev" ' + (newsOffset === 0 ? "disabled" : ""), "subtle")}<span>${d.total ? newsOffset + 1 : 0}–${Math.min(newsOffset + 40, d.total)} / ${d.total}</span>${button("下一页", 'id="news-next" ' + (newsOffset + 40 >= d.total ? "disabled" : ""), "subtle")}</div><section class="card"><h2>最近更新记录</h2>${d.runs.map((r) => `<details class="news-history"><summary>${newsTime(r.started)} · ${esc({ running: "执行中", completed: "抓取完成", partial: "部分来源失败", failed: "失败", interrupted: "已中断" }[r.status])} · 新发现 ${r.result.new ?? 0} / 修订 ${r.result.updated ?? 0}</summary><p>源命中 ${r.result.source_total ?? "—"} 条，检查 ${r.result.fetched ?? 0} 条，方向匹配 ${r.result.matched ?? 0} 条。</p>${(r.result.sources || []).map((m) => `<p>${esc(m.source)}：${m.status === "failed" ? esc(m.error) : `检查 ${m.fetched} / 命中 ${m.source_total} 条；主题匹配 ${m.matched} 条${m.truncated ? "（达到上限）" : ""}`}</p>`).join("")}<p>中文解读：${esc({ completed: "已生成", failed: "失败", empty: "空正文", truncated: "输出截断", skipped: "无新论文或未配置模型", disabled: "已关闭" }[r.result.digest?.status] || "未执行")}；调用 ${r.result.digest?.calls || 0} 次；输入 / 输出 tokens：${r.result.digest?.usage_known ? `${r.result.digest.input_tokens} / ${r.result.digest.output_tokens}` : "— / 未知"}</p>${r.error ? `<p>${esc(r.error)}</p>` : ""}</details>`).join("") || '<p class="muted">尚无更新记录</p>'}</section>`;
  $("#news-refresh").disabled = d.runs.some((r) => r.status === "running");
  $("#news-refresh").onclick = async () => {
    try {
      await api("/news/refresh", "POST", {});
      await loadNews();
    } catch (e) {
      toast(e.message);
    }
  };
  $("#news-settings").onclick = editNewsSettings;
  addNewsHighlights();
  bindImports(newsData);
  $("#news-search").onsubmit = (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    newsQuery = String(f.get("q"));
    newsSource = String(f.get("source") || "");
    newsStarred = f.has("starred");
    newsUnread = f.has("unread");
    newsOffset = 0;
    loadNews();
  };
  $("#news-prev").onclick = () => {
    newsOffset = Math.max(0, newsOffset - 40);
    loadNews();
  };
  $("#news-next").onclick = () => {
    newsOffset += 40;
    loadNews();
  };
  document.querySelectorAll("[data-news-star],[data-news-read]").forEach(
    (b) =>
      (b.onclick = async () => {
        const id = b.dataset.newsStar || b.dataset.newsRead,
          row = d.papers.find((p) => p.id === id);
        try {
          await api(
            "/news/papers/" + encodeURIComponent(id),
            "PUT",
            b.dataset.newsStar ? { starred: !row.starred } : { is_read: !row.is_read },
          );
          await loadNews();
        } catch (e) {
          toast(e.message);
        }
      }),
  );
}
function editNewsSettings() {
  const s = newsData.settings;
  modal(
    `<h2>每日论文订阅</h2><form id="news-settings-form"><fieldset><legend>论文来源（至少选择一个）</legend>${[
      ["arxiv", "arXiv 预印本"],
      ["acl", "ACL 正式会议论文"],
      ["neurips", "NeurIPS 正式会议论文"],
    ]
      .map(
        ([v, label]) =>
          `<p><label><input type="checkbox" name="sources" value="${v}" ${(s.sources || ["arxiv", "acl", "neurips"]).includes(v) ? "checked" : ""}>${label}</label></p>`,
      )
      .join(
        "",
      )}</fieldset><label class="field"><span>正式论文回看自然年数（1–10，含今年）</span><input type="number" name="publication_years" min="1" max="10" value="${s.publication_years || 3}" required></label><label class="field"><span>研究方向（每行一个英文词组，最多10个）</span><textarea name="topics" required>${esc(s.topics.join("\n"))}</textarea></label><div class="form-grid"><label class="field"><span>北京时间：小时</span><input type="number" name="hour" min="0" max="23" value="${s.hour}" required></label><label class="field"><span>分钟</span><input type="number" name="minute" min="0" max="59" value="${s.minute}" required></label><label class="field"><span>回看天数（1–60）</span><input type="number" name="lookback_days" min="1" max="60" value="${s.lookback_days}" required></label></div><p><label><input type="checkbox" name="enabled" ${s.enabled ? "checked" : ""}>每天自动更新</label></p><p><label><input type="checkbox" name="ai_summary" ${s.ai_summary ? "checked" : ""}>用现有模型生成中文解读（每次最多1次模型调用，精选最多8篇新增或修订论文）</label></p><p class="muted">按来源稳定编号去重，修订版本保留收藏状态。正式发表记录和预印本分别保留，不凭相似标题自动合并。摘要不会自动混入研究项目的全文证据。</p>${button("保存订阅")}</form>`,
  );
  $("#news-settings-form").onsubmit = async (e) => {
    e.preventDefault();
    const f = new FormData(e.target);
    try {
      await api("/news/settings", "PUT", {
        sources: f.getAll("sources"),
        publication_years: Number(f.get("publication_years")),
        topics: String(f.get("topics"))
          .split("\n")
          .map((t) => t.trim())
          .filter(Boolean),
        hour: Number(f.get("hour")),
        minute: Number(f.get("minute")),
        lookback_days: Number(f.get("lookback_days")),
        enabled: f.has("enabled"),
        ai_summary: f.has("ai_summary"),
      });
      $("#dialog").close();
      await loadNews();
    } catch (err) {
      toast(err.message);
    }
  };
}
