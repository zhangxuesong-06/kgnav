"""图装载与边定义。

原则：手写的数据里只有节点和显式链接，能派生的边（同来源、同标签）一律派生，
不靠人往 JSON 里抄。这样 Day 3 把假图换成真笔记时，只要换数据源，派生逻辑不动。
"""

from __future__ import annotations

import itertools
import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from querylog import QueryRef

# 边类型 -> (cost, confidence)。
# 弱边不靠后天调参压制，靠这两列先天就贵、先天就不信。
EDGE_KINDS: dict[str, tuple[float, float]] = {
    "link": (1.0, 0.90),      # 显式链接：wikilink / 文内引用
    "source": (1.2, 0.85),    # 同来源：同一篇论文拆出的笔记
    "session": (2.0, 0.60),   # 同会话：同一会话里相邻的两轮（比同轮弱）
    "tag": (1.5, 0.70),       # 同标签：手工标签
    "method": (1.6, 0.70),    # 同方法：方法词表命中（举一反三的桥）
    "cooccur": (6.0, 0.45),   # 共现：你问过的一对。故意很贵——只在没有更强解释时兜底，不挤掉真路径
    "semantic": (3.0, 0.35),  # 语义近邻：最脏，必须能整类关掉
}

CN = {
    "link": "显式链接",
    "source": "同来源",
    "session": "同会话",
    "tag": "同标签",
    "method": "同方法",
    "cooccur": "共现",
    "semantic": "语义近邻",
}


@dataclass(frozen=True)
class Edge:
    src: str
    dst: str
    kind: str
    n: int | None = None  # 证据来自哪条记录
    quote: str = ""  # 那句原话 / 那条归属说明
    review: bool = False  # 回顾型：后来的记录在正文里提到更早的记录
    query_refs: tuple[QueryRef, ...] = ()


@dataclass
class Graph:
    titles: dict[str, str]
    edges: list[Edge]
    texts: dict[str, str] = field(default_factory=dict)  # 检索用全文，显示仍用 title
    turns: dict[str, set[str]] = field(default_factory=dict)  # 节点属于哪几轮
    meta: dict = field(default_factory=dict)  # 图 JSON 顶层的其他字段（如 methods_skipped）
    record_nodes: dict[int, str] = field(default_factory=dict)  # 原始记录号 → 它落到的节点

    def title(self, node: str) -> str:
        return self.titles.get(node, node)

    def has(self, node: str) -> bool:
        return node in self.titles

    def resolve(self, name: str) -> tuple[str | None, list[str]]:
        """精确 id → #记录号 → 精确标题 → 唯一子串 → 二字组近似。命中多个就原样返回，不猜。"""
        key = name.strip()
        if name in self.titles:
            return name, []
        if looks_like_line_ref(key):  # 记忆侧 source:line 是物理行号，不是图节点
            return None, []
        m = re.fullmatch(r"#(\d+)", key)
        if m:
            n = int(m.group(1))
            if f"r{n}" in self.titles:
                return f"r{n}", []
            if n in self.record_nodes:  # 内容去重/文件合并后没有同号节点
                return self.record_nodes[n], []
            return None, []
        m = re.fullmatch(r"r(\d+)", key)
        if m and key not in self.titles:
            n = int(m.group(1))
            if n in self.record_nodes:
                return self.record_nodes[n], []
            return None, []
        if name in set(self.titles.values()):
            return next(k for k, v in self.titles.items() if v == name), []
        hits = [k for k, v in self.texts.items() if name in v]
        if not hits:
            hits = self._fuzzy(name)
        return (hits[0], hits) if len(hits) == 1 else (None, hits)

    def _fuzzy(self, name: str, limit: int = 5) -> list[str]:
        q = {name[i : i + 2] for i in range(len(name) - 1)}
        scored = [
            (len(q & {t[i : i + 2] for i in range(len(t) - 1)}), k)
            for k, t in self.texts.items()
        ]
        scored = [x for x in scored if x[0] > 0]
        scored.sort(reverse=True)
        return [k for _, k in scored[:limit]]


def _derived_edges(nodes: list[dict]) -> list[Edge]:
    """同来源、同标签：凡是共享一个 source / tag 的节点两两连边。"""
    out: list[Edge] = []
    for field, kind in (("source", "source"), ("tags", "tag")):
        buckets: dict[str, list[str]] = defaultdict(list)
        for n in nodes:
            vals = n.get(field) or []
            if isinstance(vals, str):
                vals = [vals]
            for v in vals:
                buckets[v].append(n["id"])
        for bucket, group in buckets.items():
            label = f"同标签：{bucket}" if kind == "tag" else f"同来源：{bucket}"
            for a, b in itertools.combinations(group, 2):
                out.append(Edge(a, b, kind, None, label))
    return out


def graph_file(name: str | Path) -> Path:
    """把 --graph 的值解析成文件：先按给定路径找，再回落到仓库 data/ 下。

    cli.py 和 tags.py 共用，免得两处各写一份"data/ 前缀"逻辑再各错一次。
    """
    p = Path(name).expanduser()
    return p if p.is_file() else Path(__file__).parent / "data" / name


_LINE_REF = re.compile(r"\S+:\d+")


def looks_like_line_ref(name: str) -> bool:
    """记忆侧的 source:line（物理行号）不是图节点 ID，别拿去做模糊匹配。"""
    return bool(_LINE_REF.fullmatch(name.strip()))


def load(path: str | Path) -> Graph:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    titles = {n["id"]: n["title"] for n in raw["nodes"]}
    texts = {n["id"]: n.get("text") or n["title"] for n in raw["nodes"]}
    edges = [
        Edge(
            e["from"], e["to"], e["kind"], e.get("n"), e.get("quote") or "",
            e.get("review", False), tuple(tuple(ref) for ref in (e.get("query_refs") or ())),
        )
        for e in raw.get("links", [])
    ]
    edges += _derived_edges(raw["nodes"])

    seen: set[tuple[str, str, str, bool]] = set()
    unique: list[Edge] = []
    for e in edges:
        if e.src == e.dst:
            continue
        key = (e.src, e.dst, e.kind, e.review)
        if key in seen:
            continue
        seen.add(key)
        unique.append(e)

    g = Graph(titles, unique, texts)
    g.turns = {n["id"]: set(n.get("turns") or []) for n in raw["nodes"]}
    g.meta = {k: v for k, v in raw.items() if k not in ("nodes", "links")}
    if not isinstance(g.meta.get("methods_skipped"), dict):  # 手改过的图不该让 CLI 崩
        g.meta["methods_skipped"] = {}
    # 一条原始记录可能并进了别的节点（同内容、同轮、同一文件的另一版）
    g.record_nodes = {
        int(rec): n["id"] for n in raw["nodes"] for rec in (n.get("records") or ())
    }
    return g
