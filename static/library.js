import { $, esc, S, api, toast, modal, button } from "./core.js";
export function bindLibrary(render) {
  if (S.settings.offline || S.page !== "papers" || S.task || !S.project) return;
  const actions = $("#main .page-head .toolbar");
  const b = document.createElement("button");
  b.className = "button";
  b.textContent = "＋ 从论文动态扩充";
  b.onclick = () => openLibraryPicker(render);
  actions.prepend(b);
  const info = document.createElement("div");
  info.className = "notice";
  info.textContent =
    "资料库可持续积累文献；每次研究选择1–24篇。在线导入会下载PDF并提取正文、保留页码。来源标为“PDF正文”表示成功提取文本，不代表图表、公式已完整识别。";
  $("#main .page-head").after(info);
  const rows = [...document.querySelectorAll("#main tbody tr")];
  rows.forEach((row, i) => {
    const p = S.papers[i];
    if (!p?.source) return;
    row.cells[1].innerHTML = `<span class="tag approved">${esc(p.source.venue_key?.toUpperCase() || "arXiv")} PDF正文${p.source.source === "OpenAlex" ? "" : " · v" + p.source.version}</span><p><a target="_blank" rel="noopener noreferrer" href="${esc(p.source.url)}">来源 ↗</a></p>`;
  });
}
export function bindImports(newsData) {
  document.querySelectorAll("[data-news-read]").forEach((b) => {
    const id = b.dataset.newsRead,
      paper = newsData?.papers.find((x) => x.id === id)?.paper;
    const add = document.createElement("button");
    add.className = "button small";
    add.textContent =
      paper?.source === "OpenAlex" && !paper.pdf_url ? "无官方PDF直链" : "加入文献资料库";
    add.disabled = paper?.source === "OpenAlex" && !paper.pdf_url;
    add.onclick = () => chooseImportProject(id, newsData);
    b.after(add);
  });
}
function chooseImportProject(id, newsData) {
  if (!S.projects.length) {
    toast("请先创建研究项目");
    return;
  }
  const p = newsData?.papers.find((r) => r.id === id)?.paper;
  modal(
    `<h2>将PDF正文加入资料库</h2><p>${esc(p?.title || id)}</p><form id="news-import-form"><label class="field"><span>目标研究项目</span><select name="project">${S.projects.map((p) => `<option value="${p.id}" ${p.id === S.project ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></label><p class="muted">下载公开PDF、提取正文并保留来源页码。同一项目内同一论文版本不会重复导入；下载失败不会改用摘要。</p>${button("下载并导入全文")}</form><p id="news-import-status" role="status"></p>`,
  );
  $("#news-import-form").onsubmit = async (e) => {
    e.preventDefault();
    const target = new FormData(e.target).get("project");
    const status = $("#news-import-status"),
      submit = e.target.querySelector("button");
    submit.disabled = true;
    status.textContent = "正在下载并解析PDF，请稍候…";
    try {
      const r = await api("/projects/" + target + "/papers/from-news", "POST", { news_id: id });
      status.textContent = r.duplicate
        ? "此版本已在资料库中。"
        : `导入完成，提取 ${r.chunks} 个正文片段。`;
      toast(status.textContent);
      if (target === S.project) S.papers = await api("/projects/" + target + "/papers");
    } catch (err) {
      status.textContent = err.message;
    } finally {
      submit.disabled = false;
    }
  };
}
let libraryRequest = 0;
function openLibraryPicker(render) {
  const project = S.project;
  modal(
    `<h2>从真实论文扩充资料库</h2><p class="muted">目标项目：${esc(S.projects.find((p) => p.id === project)?.name)}。每批最多导入8篇；顺序下载并逐篇展示结果。</p><form id="library-search" class="toolbar"><input name="q" type="text" placeholder="搜索英文标题或摘要，例如 memory"><button class="button subtle">搜索</button></form><div id="library-results" style="margin:16px 0"></div><button class="button" id="library-import">导入所选PDF正文</button><div id="library-progress" role="status"></div>`,
  );
  const selected = new Set();
  let offset = 0,
    q = "",
    busy = false;
  const results = $("#library-results"),
    progress = $("#library-progress"),
    importButton = $("#library-import"),
    searchForm = $("#library-search");
  async function search() {
    const request = ++libraryRequest;
    try {
      const d = await api(`/news?q=${encodeURIComponent(q)}&offset=${offset}`);
      if (request !== libraryRequest || !results.isConnected) return;
      results.innerHTML = `<p class="muted">匹配 ${d.total} 篇 · 已选 ${selected.size} 篇</p><div class="paper-picker" style="max-height:40vh">${
        d.papers
          .map((row) => {
            const p = row.paper,
              existing = S.papers.some((x) => x.source?.id === p.id && x.source?.version === p.version);
            return `<label class="paper-option"><input type="checkbox" value="${esc(p.id)}" ${selected.has(p.id) ? "checked" : ""} ${existing || (p.source === "OpenAlex" && !p.pdf_url) ? "disabled" : ""}> ${esc(p.digest?.title_zh || p.title)}<p class="muted">${esc(p.title)} · v${p.version}${existing ? " · 已导入" : p.source === "OpenAlex" && !p.pdf_url ? " · 暂无官方PDF直链" : ""}</p></label>`;
          })
          .join("") || "<p>没有匹配论文。请调整关键词，或先更新“论文动态”。</p>"
      }</div><div class="toolbar"><button class="button subtle small" id="library-prev" ${offset === 0 ? "disabled" : ""}>上一页</button><span>${d.total ? offset + 1 : 0}–${Math.min(offset + 40, d.total)} / ${d.total}</span><button class="button subtle small" id="library-next" ${offset + 40 >= d.total ? "disabled" : ""}>下一页</button></div>`;
      results.querySelectorAll("input[type=checkbox]").forEach(
        (b) =>
          (b.onchange = () => {
            if (b.checked && selected.size >= 8) {
              b.checked = false;
              toast("每批最多8篇");
              return;
            }
            if (b.checked) selected.add(b.value);
            else selected.delete(b.value);
            results.querySelector("p").textContent = `匹配 ${d.total} 篇 · 已选 ${selected.size} 篇`;
          }),
      );
      $("#library-prev").onclick = () => {
        offset = Math.max(0, offset - 40);
        search();
      };
      $("#library-next").onclick = () => {
        offset += 40;
        search();
      };
    } catch (e) {
      results.textContent = e.message;
    }
  }
  searchForm.onsubmit = (e) => {
    e.preventDefault();
    if (busy) return;
    q = new FormData(e.target).get("q");
    offset = 0;
    search();
  };
  search();
  importButton.onclick = async () => {
    if (busy) return;
    if (!selected.size) return toast("请先选择论文");
    busy = true;
    importButton.disabled = true;
    searchForm.querySelectorAll("input,button").forEach((b) => (b.disabled = true));
    results.querySelectorAll("input,button").forEach((b) => (b.disabled = true));
    const ids = [...selected];
    progress.innerHTML = "";
    let succeeded = 0;
    for (const id of ids) {
      const line = document.createElement("p");
      line.textContent = id + "：下载并解析中…";
      progress.append(line);
      try {
        const r = await api("/projects/" + project + "/papers/from-news", "POST", { news_id: id });
        line.textContent = id + "：" + (r.duplicate ? "此版本已存在" : `导入成功，${r.chunks}个片段`);
        selected.delete(id);
        succeeded++;
      } catch (e) {
        line.textContent = id + "：" + e.message;
      }
    }
    busy = false;
    importButton.disabled = false;
    searchForm.querySelectorAll("input,button").forEach((b) => (b.disabled = false));
    toast(`本批完成：成功或已存在 ${succeeded} / ${ids.length} 篇`);
    if (S.project === project) {
      S.papers = await api("/projects/" + project + "/papers");
      if (S.page === "papers") render();
    }
    if (results.isConnected) search();
  };
}
