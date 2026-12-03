"""文档入库：按页 + 按标题切块，表格整块保留，bge-m3 向量化写入 pgvector。"""
import csv
import hashlib
import re

import numpy as np
from sentence_transformers import SentenceTransformer

from . import config, db

PAGE_RE = re.compile(r"<!--\s*page:(\d+)\s*-->")
HEAD_RE = re.compile(r"^(#{1,4})\s+(.*)$")
MAX_CHUNK = 1400


def split_pages(text: str):
    parts = PAGE_RE.split(text)
    out = []
    for i in range(1, len(parts) - 1, 2):
        out.append((int(parts[i]), parts[i + 1]))
    return out or [(1, text)]


def chunk_body(body: str):
    """按标题切，标题下的表格整块保留；超长块再按空行切。"""
    sections, cur_head, cur = [], None, []

    def flush():
        nonlocal cur
        txt = "\n".join(cur).strip()
        if txt:
            sections.append((cur_head, txt))
        cur = []

    for line in body.splitlines():
        m = HEAD_RE.match(line.strip())
        if m:
            flush()
            cur_head = m.group(2).strip()
        else:
            cur.append(line)
    flush()

    out = []
    for head, txt in sections:
        if len(txt) <= MAX_CHUNK:
            out.append((head, txt))
            continue
        buf = ""
        for para in txt.split("\n\n"):
            if buf and len(buf) + len(para) > MAX_CHUNK:
                out.append((head, buf))
                buf = para
            else:
                buf = (buf + "\n\n" + para).strip() if buf else para
        if buf:
            out.append((head, buf))
    return out


def load_manifest():
    path = config.DATA / "03_eval" / "docs_manifest.csv"
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def main():
    db.init_schema()
    model = SentenceTransformer(config.EMBED_MODEL, device="cuda")

    rows = load_manifest()
    records = []
    for m in rows:
        p = config.DATA / m["file_path"]
        if not p.exists():
            print("!! 缺失文件", m["file_path"])
            continue
        text = p.read_text(encoding="utf-8")
        for page_no, body in split_pages(text):
            for head, chunk in chunk_body(body):
                if len(chunk.strip()) < 20:
                    continue
                content = f"《{m['title']}》{(' / ' + head) if head else ''}\n{chunk}"
                records.append({
                    "doc_id": m["doc_id"], "version": m["version"], "title": m["title"],
                    "doc_type": m["doc_type"], "product_id": m["product_id"] or None,
                    "work_center": m["work_center"] or None,
                    "effective_from": m["effective_from"] or None,
                    "effective_to": m["effective_to"] or None,
                    "page": page_no, "section": head or "",
                    "content": content,
                    "hash": hashlib.md5(content.encode()).hexdigest(),
                })

    print(f"文档 {len(rows)} 份，切出 {len(records)} 个块，开始向量化…")
    vecs = model.encode(
        [r["content"] for r in records],
        batch_size=16, normalize_embeddings=True, show_progress_bar=True,
    ).astype("float32")

    with db.connect() as conn:
        conn.execute("TRUNCATE doc_chunk RESTART IDENTITY")
        conn.execute("TRUNCATE doc_meta")
        with conn.cursor() as cur:
            for m in rows:
                cur.execute(
                    """INSERT INTO doc_meta (doc_id, version, title, doc_type, product_id, work_center,
                       effective_from, effective_to, owner, file_path, pages, confidentiality)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
                       ON CONFLICT (doc_id, version) DO UPDATE SET title=EXCLUDED.title""",
                    (m["doc_id"], m["version"], m["title"], m["doc_type"], m["product_id"] or None,
                     m["work_center"] or None, m["effective_from"] or None, m["effective_to"] or None,
                     m["owner"], m["file_path"], int(m["pages"] or 0), m["confidentiality"]),
                )
            for r, v in zip(records, vecs):
                cur.execute(
                    """INSERT INTO doc_chunk (doc_id, version, title, doc_type, product_id, work_center,
                       effective_from, effective_to, page, section, content, content_hash, embedding)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (r["doc_id"], r["version"], r["title"], r["doc_type"], r["product_id"],
                     r["work_center"], r["effective_from"], r["effective_to"], r["page"],
                     r["section"], r["content"], r["hash"], v),
                )
        conn.commit()

    with db.connect(register=False) as conn:
        n = conn.execute("SELECT count(*) FROM doc_chunk").fetchone()[0]
        d = conn.execute("SELECT count(DISTINCT doc_id) FROM doc_chunk").fetchone()[0]
    print(f"入库完成：{n} 块 / {d} 个 doc_id")


if __name__ == "__main__":
    main()
