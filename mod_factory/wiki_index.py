"""将 Wiki 正文按章节编入本地 SQLite 全文索引。"""
import hashlib
import json
import os
import re
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

from .paths import knowledge_mode
from .wiki_source import LICENSE, MIRROR, PIN, SITE, cache_root, mirror_files, official_pages


class Article(HTMLParser):
    """只保留 MediaWiki 正文，保留表格行、代码和原页面章节锚点。"""

    void = set("area base br col embed hr img input link meta param source track wbr".split())
    breaks = {"p", "li", "tr", "div", "pre", "dt", "dd", "section"}

    def __init__(self):
        super().__init__()
        self.stack = []
        self.sections = []
        self.buffer = []
        self.path = {}
        self.anchor = ""
        self.heading = None

    def flush(self):
        body = "\n".join(line.strip() for line in "".join(self.buffer).splitlines() if line.strip())
        if body:
            self.sections.append((" / ".join(self.path.values()), self.anchor, body))
        self.buffer.clear()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = (attrs.get("class") or "").split()
        if not self.stack and "mw-parser-output" not in classes:
            return
        skip = bool(self.stack and self.stack[-1][1]) or tag in {"style", "script", "nav"} or bool(
            {"mw-editsection", "noprint", "toc", "navbox", "reference"} & set(classes))
        if tag not in self.void:
            self.stack.append((tag, skip))
        if skip:
            return
        if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.flush()
            self.heading = []
            self.anchor = attrs.get("id", "")
        elif self.heading is not None and attrs.get("id"):
            self.anchor = attrs["id"]
        elif tag in self.breaks or tag == "br":
            self.buffer.append("\n")

    def handle_endtag(self, tag):
        if tag in self.void:
            return
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                skip = self.stack[i][1]
                del self.stack[i:]
                break
        else:
            return
        if skip:
            return
        if self.heading is not None and tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            level = int(tag[1])
            self.path = {k: v for k, v in self.path.items() if k < level}
            label = " ".join("".join(self.heading).split())
            self.path[level] = label
            self.anchor = self.anchor or label.replace(" ", "_")
            self.heading = None
        elif tag in ("th", "td"):
            self.buffer.append(" | ")
        elif tag in self.breaks:
            self.buffer.append("\n")

    def handle_data(self, data):
        if self.stack and not self.stack[-1][1]:
            if not any(tag == "pre" for tag, _ in self.stack):
                data = re.sub(r"\s+", " ", data)
            (self.heading if self.heading is not None else self.buffer).append(data)


def chunks(body, size=1050):
    while len(body) > size:
        cut = body.rfind("\n", size // 2, size)
        if cut < 0:
            cut = body.rfind(" ", size // 2, size)
        if cut < 0:
            cut = size
        yield body[:cut]
        body = body[cut:].lstrip()
    if body:
        yield body


def articles(source, cache):
    if source == "official":
        for title, revision, html in official_pages(cache):
            yield title, revision, html, "official/" + str(revision) + ".json"
    else:
        for name, file in mirror_files(cache):
            html = file.read_text(encoding="utf-8-sig")
            title = re.search(r'"wgPageName"\s*:\s*("(?:\\.|[^"\\])*")', html)
            revision = re.search(r'"wgRevisionId"\s*:\s*(\d+)', html)
            if not title or not revision:
                raise ValueError(f"镜像页面缺少标题或修订号：{name}")
            yield json.loads(title[1]).replace("_", " "), int(revision[1]), html, "blobs/" + file.name


def install(records, metadata, cache):
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=cache, suffix=".sqlite", delete=False) as f:
        temporary = Path(f.name)
    try:
        with closing(sqlite3.connect(temporary)) as db:
            db.executescript("""
                CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
                CREATE TABLE pages(title TEXT PRIMARY KEY, revision INTEGER NOT NULL, raw_file TEXT NOT NULL);
                CREATE VIRTUAL TABLE passages USING fts5(title, section, body, anchor UNINDEXED,
                    tokenize='unicode61');
            """)
            pages = {}
            unpublished = []
            files = count = 0
            for title, revision, html, raw_file in records:
                files += 1
                if revision == 0 and title.startswith("Modding:") and 'class="noarticletext' in html:
                    unpublished.append(title)
                    continue
                if not title.startswith("Modding:") or revision < 1:
                    raise ValueError(f"无效的 Wiki 页面：{title} ({revision})")
                if pages.get(title, 0) >= revision:
                    continue
                # 镜像的旧重定向可能缓存了同一标题的早期正文。每个标题保留最高修订号。
                if title in pages:
                    count -= db.execute("SELECT count(*) FROM passages WHERE title=?", (title,)).fetchone()[0]
                    db.execute("DELETE FROM passages WHERE title=?", (title,))
                article = Article()
                article.feed(html)
                article.close()
                article.flush()
                if not article.sections:
                    raise ValueError(f"未能提取 {title} 的正文。")
                pages[title] = revision
                db.execute("INSERT OR REPLACE INTO pages VALUES(?,?,?)", (title, revision, raw_file))
                for section, anchor, body in article.sections:
                    for part in chunks(body):
                        db.execute("INSERT INTO passages VALUES(?,?,?,?)", (title, section, part, anchor))
                        count += 1
            if "Modding:Index" not in pages:
                raise ValueError("同步结果缺少 Modding:Index。此前的索引继续可用。")
            digest = hashlib.sha256(json.dumps(sorted(pages.items())).encode()).hexdigest()
            info = dict(metadata, schema=1, snapshot=digest, pages=len(pages), source_files=files, passages=count,
                        unpublished=unpublished, aliases=files - len(pages) - len(unpublished),
                        indexed_at=datetime.now(timezone.utc).isoformat(), license=LICENSE)
            db.executemany("INSERT INTO meta VALUES(?,?)", [(k, json.dumps(v)) for k, v in info.items()])
            db.execute("INSERT INTO passages(passages) VALUES('optimize')")
            db.commit()
        os.replace(temporary, cache / "modding.sqlite")
        return info
    finally:
        temporary.unlink(missing_ok=True)


def sync(source="mirror", cache=None):
    if knowledge_mode() == "skills-only":
        raise ValueError("仅使用 Skill 时无法同步 Wiki。个人使用可选择 personal 模式。")
    cache = cache_root(cache)
    if source == "mirror":
        meta = {"source": MIRROR, "version": PIN, "edition": "2025-04 (v1.2.0)", "language": "en"}
    elif source == "official":
        meta = {"source": SITE, "version": "official-revisions", "edition": "live at sync", "language": "en"}
    else:
        raise ValueError(f"未知 Wiki 来源 {source}。")
    try:
        return install(articles(source, cache), meta, cache)
    except sqlite3.Error as error:
        raise ValueError(f"构建 Wiki 索引失败。请检查磁盘和 Python 的 SQLite FTS5 支持。{error}") from error
