import json
import hashlib
import io
import re
import time

from pathlib import Path
from . import store as db


def tokens(text):
    result = []
    for word in re.findall(r"[a-z0-9]+|[\u4e00-\u9fff]+", text.lower()):
        if re.match("[\u4e00-\u9fff]", word):
            result.extend(word[i : i + 2] for i in range(max(1, len(word) - 1)))
        else:
            result.append(word)
    return result


def parse(filename, raw):
    ext = Path(filename).suffix.lower()
    if ext in (".md", ".txt"):
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("gb18030")
        return [(None, text)]
    if ext == ".pdf":
        import fitz

        with fitz.open(stream=raw, filetype="pdf") as doc:
            if len(doc) > 500:
                raise ValueError("单文档最多500页")
            return [(i + 1, page.get_text()) for i, page in enumerate(doc)]
    if ext == ".docx":
        from docx import Document

        d = Document(io.BytesIO(raw))
        return [
            (
                None,
                "\n".join(
                    [p.text for p in d.paragraphs]
                    + [
                        " | ".join(cell.text for cell in row.cells)
                        for table in d.tables
                        for row in table.rows
                    ]
                ),
            )
        ]
    raise ValueError("支持 PDF、DOCX、TXT、MD 文件")


def split(text, size=1100):
    text = text.replace("\x00", "").strip()
    start = 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            cut = max(
                text.rfind("\n", start + size // 2, end), text.rfind("。", start + size // 2, end)
            )
            if cut > start:
                end = cut + 1
        if text[start:end].strip():
            yield text[start:end]
        if end == len(text):
            break
        start = max(start + 1, end - 120)


def ingest(project, filename, raw, synthetic=False, source=None):
    if len(raw) > 20 * 1024 * 1024:
        raise ValueError("单文件最大20MB")
    pages = parse(filename, raw)
    parts = [(page, chunk) for page, text in pages for chunk in split(text)]
    if not parts:
        raise ValueError("未发现可提取文本，扫描件需要先进行 OCR")
    if len(parts) > 1500:
        raise ValueError("文档片段超过1500，请拆分文件")
    digest = hashlib.sha256(raw).hexdigest()
    if db.one("SELECT id FROM papers WHERE project_id=? AND digest=?", (project, digest)):
        raise ValueError("项目内已存在相同内容的文献")
    paper = db.ident()
    title = next(
        (line.lstrip("# ").strip() for _, text in pages for line in text.splitlines() if line.strip()),
        filename,
    )[:180]
    with db.connect() as c:
        c.execute("BEGIN IMMEDIATE")
        if source:
            existing = c.execute(
                "SELECT paper_id FROM paper_sources WHERE project_id=? AND source_id=? AND version=?",
                (project, source["id"], source["version"]),
            ).fetchone()
            if existing:
                return existing["paper_id"]
            title = source["title"][:500]
        c.execute(
            "INSERT INTO papers VALUES(?,?,?,?,?,?,?)",
            (paper, project, title, filename, digest, int(synthetic), time.time()),
        )
        for i, (page, text) in enumerate(parts):
            c.execute("INSERT INTO chunks VALUES(?,?,?,?,?)", (db.ident(), paper, i, page, text))
        if source:
            c.execute(
                "INSERT INTO paper_sources VALUES(?,?,?,?,?,?)",
                (paper, project, source["id"], source["version"], db.dumps(source), time.time()),
            )
    return paper


def freeze_corpus(project, connection, paper_ids=None):
    sql = """SELECT c.*,p.title paper_title,p.filename,p.synthetic,p.digest
           FROM papers p JOIN chunks c ON p.id=c.paper_id WHERE p.project_id=?"""
    args = [project]
    if paper_ids is not None:
        if not paper_ids or len(set(paper_ids)) != len(paper_ids):
            raise ValueError("请选择至少一篇文献，不能重复选择")
        if len(paper_ids) > 24:
            raise ValueError("单次研究最多24篇文献，请选择本次研究范围。")
        sql += " AND p.id IN (" + ",".join("?" for _ in paper_ids) + ")"
        args.extend(paper_ids)
    rows = [dict(r) for r in connection.execute(sql + " ORDER BY p.created,p.id,c.ordinal", args)]
    if paper_ids is not None and set(paper_ids) != {r["paper_id"] for r in rows}:
        raise ValueError("所选文献不存在、无正文或不属于此项目")
    if len({r["paper_id"] for r in rows}) > 24:
        raise ValueError("单次研究最多24篇文献，请选择本次研究范围。")
    ids = list(dict.fromkeys(r["paper_id"] for r in rows))
    if not ids:
        return []
    marks = ",".join("?" for _ in ids)
    metadata = {
        r["paper_id"]: json.loads(r["metadata"])
        for r in connection.execute(
            f"SELECT paper_id,metadata FROM paper_sources WHERE paper_id IN ({marks})", ids
        )
    }
    for i, row in enumerate(rows):
        row["ref"] = f"S{i+1}"
        row["synthetic"] = bool(row["synthetic"])
        if row["paper_id"] in metadata:
            row["source"] = metadata[row["paper_id"]]
    return rows


def rank_chunks(chunks, query, limit=3):
    q = set(tokens(query))

    def score(ch):
        bag = set(tokens(ch["content"]))
        return len(q & bag) / (len(bag) ** 0.3 or 1)

    return sorted(chunks, key=lambda ch: (-score(ch), ch["ordinal"]))[:limit]


def initial_sources(corpus, question):
    selected = []
    for pid in dict.fromkeys(s["paper_id"] for s in corpus):
        selected.extend(rank_chunks([s for s in corpus if s["paper_id"] == pid], question, 2))
    return selected


DEMO_PAPERS = [
    (
        "01_窗口记忆基线.md",
        "窗口记忆基线：固定上下文在文献任务中的表现",
        """研究对象：文献比较任务。本文为系统演示合成资料，不对应真实发表论文。
研究问题：固定窗口能否保留多轮文献分析所需证据？
方法：保留最近8轮对话，不使用外部记忆。对照方法为全部历史拼接。
实验设置：合成的60个文献比较任务，每个任务包含4份短文档；统一使用演示模型M。以人工预置答案检查是否覆盖三个核心要点。
结果：固定窗口完成率为62%，全部历史拼接为70%；平均输入token分别为4200和11800。这里的数值仅用于演示表格抽取，不能用于真实研究结论。
局限：任务数量小、只有一种模型，未报告置信区间，也未评估长期任务迁移。
结论：固定窗口降低上下文成本，但早期证据可能被截断。""",
    ),
    (
        "02_经历检索记忆.md",
        "经历检索记忆：历史任务片段的选择性复用",
        """本文件为合成演示论文，不对应真实文献。
研究问题：检索过去的任务经历能否提升文献比较任务成功率？
方法：保存历史问题、工具结果与最终回答；采用关键词检索召回前5条历史片段。
实验设置：使用与窗口记忆基线相同的60个合成文献比较任务、模型M和核心要点检查方式。历史任务库含120个独立的合成训练任务；测试任务不写入历史库。
结果：完成率为76%，平均输入token为6400。移除检索后的完成率为63%。全部数字均为演示构造。
失败分析：相似术语对应不同任务要求时，检索到了错误经验；重复的历史片段增加了上下文开销。
局限：未测试跨领域泛化；关键词检索对同义表达不敏感。
结论：相关经历可能有帮助，但检索噪声需要管理。""",
    ),
    (
        "03_可验证程序记忆.md",
        "可验证程序记忆：将成功流程转化为可复用策略",
        """合成演示资料；所有作者、实验和指标均不代表真实发表成果。
研究问题：从成功任务中提取步骤策略是否比直接复用历史回答更稳健？
方法：将任务经验表示为适用条件、执行步骤、验证要求、失效条件。只有通过规则检查和人工复核的经验才允许复用。
实验设置：80个合成任务，含文献分析和表格分析；使用演示模型N。成功要求同时满足引用正确、计算正确和格式完整。与其他两份使用模型M和60个任务的材料不具备直接可比性。
结果：程序记忆完成率81%，原始经历检索为74%；平均调用次数分别为6.2和7.8。数值仅为演示构造。
局限：人工审核成本较高，未明确给出评审者一致性。
结论：带验证要求的流程记忆值得研究，不能将不同任务集上的81%与其他材料的76%直接比较。""",
    ),
    (
        "04_记忆污染与失效.md",
        "记忆污染研究：过期经验对协作任务的影响",
        """合成演示文献，不是真实论文。
研究问题：旧经验不再适用时，会怎样影响任务执行？
方法：在工具接口变化的合成环境中比较无记忆、无条件复用、带失效检查的记忆。
实验设置：40个合成任务，模型M。20个任务的工具输入格式发生变化，其余不变。以是否输出有效结构化结果为成功标准。
结果：在接口变化子集上，无条件复用成功率45%，带失效检查为75%，无记忆为65%。这些数字仅供演示。
局限：工具变化场景较单一，不涉及事实知识更新；没有多轮重复运行。
结论：长期记忆需要记录适用条件和更新时间。高检索相似度不等于当前经验有效。""",
    ),
    (
        "05_协作验证机制.md",
        "多智能体证据复核：事实、计算与引用的独立检查",
        """这是一份系统演示用合成研究材料。
研究问题：独立验证角色能否减少文献综述中的错误引用？
方法：规划者分解任务，文献分析者抽取方法与指标，综合者形成结论，验证者检查引用片段和可比性。数字结果使用确定性程序检查，不由模型计算。
实验设置：50个合成文献综述任务，模型N。引用准确率通过人工逐条核对，不等同于引用编号格式有效率。
结果：加入复核后引用准确率由78%提高到90%；平均调用次数由3增加至7。所有指标为构造示例。
局限：未报告人工标注协议，成本上升，验证角色可能与综合角色共享模型偏差。
结论：应同时报告质量、耗时和token成本，并将格式验证与事实正确性区分。""",
    ),
]


def seed():
    existing = db.one("SELECT id FROM projects WHERE demo=1")
    if existing:
        return existing["id"]
    p = db.ident()
    db.execute(
        "INSERT INTO projects VALUES(?,?,?,?,?,?)",
        (
            p,
            "local",
            "智能体记忆机制 · 演示研究",
            "5篇明确标注的合成研究材料，用于检验跨文献比较、证据引用与实验可比性。",
            1,
            time.time(),
        ),
    )
    for filename, title, body in DEMO_PAPERS:
        ingest(p, filename, ("# " + title + "\n\n" + body).encode("utf-8"), True)
    return p
