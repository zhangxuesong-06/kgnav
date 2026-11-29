"""CLI：输入一对节点，输出可读的路径。

§5 门槛一：从输入走到可读输出不超过 15 行，换算法只改一个字符串。
run() 现在 14 行，别往里加东西。
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from graph import CN, EDGE_KINDS, Edge, Graph, graph_file, load, looks_like_line_ref
from nav import (
    Bidirectional,
    GROUPS,
    Navigator,
    concept_members,
    cut_kinds,
    dead_end,
    frontier,
    map_view,
    method_members,
    neighbors,
)
from querylog import QueryRef, log_query, verify_refs

HERE = Path(__file__).parent
LOG = HERE / "data" / "queries.jsonl"
NAVIGATORS = {"dijkstra": Navigator, "bidirectional": Bidirectional}  # 加算法时只往这里加一项
NAVIGATOR = "dijkstra"  # ← 换算法只改这一个字符串


def run(
    g: Graph,
    src: str,
    dst: str,
    kinds: tuple[str, ...],
    k: int,
    why: bool = False,
    review: bool = True,
    log_path: str | None = None,
):
    nav = NAVIGATORS[NAVIGATOR](kinds=kinds, k=k, review=review)
    paths = nav.route(g, src, dst)
    present = {e.kind for e in g.edges if e.kind in kinds}  # 图里真有的边类，不是配置里有几类
    _header(g, src, dst, nav.name, present, kinds, review)
    if not paths:
        print(dead_end(g, src, dst, kinds, review))
        return paths
    for i, p in enumerate(paths, 1):
        print(f"路径 {i}   cost {p.cost:<6.2f} confidence {p.confidence:<5.2f} {len(p.nodes) - 1} 跳")
        print("  " + _chain(g, p, why, log_path))
        print("  " + p.note + "\n")
    if len(paths) < k:
        print(f"只找到 {len(paths)} 条走法（要 {k} 条）。缺边是常态，不为凑数降门槛。")
    return paths


def _chain(g: Graph, p, why: bool = False, log_path: str | None = None) -> str:
    parts = [f"《{g.title(p.nodes[0])}》"]
    for dst, edge in zip(p.nodes[1:], p.hop_edges):
        # (逆)：那句话其实在 B 里，是 B 提到了 A，不是 A 指向 B。
        # 后来的记录提到先前的记录，常只是在讨论，不是真关系——标出来让人自己判。
        back = "(逆)" if edge.kind == "link" and edge.src == dst else ""
        parts.append(f" ─{CN[edge.kind]}{back}→ 《{g.title(dst)}》")
    line = "".join(parts)
    if why:
        line += "\n" + "\n".join(
            "   证据 " + _ev(edge, dst, log_path) for dst, edge in zip(p.nodes[1:], p.hop_edges)
        )
    return line


def _ev(edge: Edge, dst: str, log_path: str | None = None) -> str:
    if edge.kind == "cooccur":
        return _query_evidence(edge.quote, edge.query_refs, edge.src, edge.dst, log_path)
    back = " ←反向" if edge.kind == "link" and edge.src == dst else ""
    if edge.n:
        quote = f"「{edge.quote}」" if edge.quote else ""
        return f"#{edge.n}{back}{quote}"
    if edge.quote:
        return f"{back}「{edge.quote}」"
    return "—（这条边没有留下证据）"


def _ref_log_path(name: str, override: str | None) -> Path:
    if override:
        return Path(override).expanduser()
    p = HERE / "data" / name
    return p if p.exists() else Path(name)


def _query_evidence(
    summary: str,
    refs: tuple[QueryRef, ...],
    a: str,
    b: str,
    log_path: str | None = None,
) -> str:
    """查询汇总 + 日志行；逐行核对，追加不影响旧行号，替换/缺日志会当场标出来。"""
    head = f"查询汇总：{summary}。" if summary else ""
    if not refs:
        return head + "缺少原始查询行引用（旧图）"
    if not a or not b:
        return head + "日志行：" + "、".join(f"{name}:{line}" for name, line in refs)
    parts = []
    for name in sorted({ref[0] for ref in refs}):
        group = [ref for ref in refs if ref[0] == name]
        path = _ref_log_path(name, log_path)
        for ref, status in verify_refs(path, group, a, b):
            mark = "" if status == "ok" else f"（{status}）"
            parts.append(f"{ref[0]}:{ref[1]}{mark}")
    return head + "日志行：" + "、".join(parts)


def _header(
    g: Graph,
    src: str,
    dst: str,
    nav: str,
    present: set[str],
    kinds: tuple[str, ...],
    review: bool = True,
) -> None:
    shown = "/".join(CN[x] for x in EDGE_KINDS if x in present) or "无"
    flag = "" if review else "    已排除回顾型引用"
    print(f"查询：《{g.title(src)}》 → 《{g.title(dst)}》    {nav}    边类型：{shown}（{len(present)}/{len(kinds)}）{flag}")
    print("─" * 72)


def _show_method(g: Graph, name: str, kinds: tuple[str, ...] = tuple(EDGE_KINDS)) -> int:
    """以方法为中心列出词面命中的记录；提到不等于实际使用。"""
    if "method" not in kinds:
        print("方法边被开关关掉了（--no-method），先打开再看。")
        return 0
    exact = [n for n in g.titles if g.title(n) == f"方法：{name}"]
    cands = exact or [
        n for n in g.titles if g.title(n).startswith("方法：") and name in g.title(n)
    ]
    if not cands:
        why = (g.meta.get("methods_skipped") or {}).get(name)
        if why:
            print(f"没有这个方法：{name}。导出时跳过了它：{why}")
        else:
            print(f"没有这个方法：{name}。先看有哪些：python cli.py --methods")
        return 2
    if len(cands) > 1:
        print(f"《{name}》命中了 {len(cands)} 个方法，说清楚点：")
        for n in cands:
            print(f"  {g.title(n)}")
        return 2
    hub = cands[0]
    members = sorted(
        {
            e.src if e.dst == hub else e.dst
            for e in g.edges
            if hub in (e.src, e.dst) and e.kind == "method"
        }
    )
    print(f"《{g.title(hub)}》—— {len(members)} 条记录提到它")
    print("─" * 72)
    for m in members:
        print(f"  {m:<12}{g.title(m)}")
    return 0


def _list_methods(g: Graph, kinds: tuple[str, ...] = tuple(EDGE_KINDS)) -> int:
    if "method" not in kinds:
        print("方法边被开关关掉了（--no-method），先打开再看。")
        return 0
    hubs = [n for n in g.titles if g.title(n).startswith("方法：")]
    skipped = g.meta.get("methods_skipped") or {}
    if not hubs:
        print("图里还没有方法枢纽。检查 data/methods.json 后重新导出。")
        _print_skipped(skipped)
        return 0
    for h in sorted(hubs, key=g.title):
        n = sum(1 for e in g.edges if h in (e.src, e.dst) and e.kind == "method")
        print(f"  {g.title(h)[3:]:<12}{n} 条记录")
    _print_skipped(skipped)
    return 0


def _print_skipped(skipped: dict[str, str]) -> None:
    """导出时没建枢纽的方法要在这里说清，否则 --methods 少了谁没人知道。"""
    if not skipped:
        return
    print(f"\n另有 {len(skipped)} 个方法在导出时被跳过：")
    for name, why in list(skipped.items())[:8]:
        print(f"  {name}：{why}")


def _clip(text: str, width: int = 40) -> str:
    return text if len(text) <= width else text[:width] + "…"


def _member_preview(g: Graph, members, limit: int = 2) -> str:
    """二跳成员：稳定 ID + 支持这条边的记录号 + 原话。

    标题仍截短（阅读用），定位靠 ID——两个同前缀成员截断后一样，只有 ID 能分开。
    """
    parts = []
    for m in members[:limit]:
        ev = f"#{m.n}「{_clip(m.evidence)}」" if m.n and m.evidence else (
            f"「{_clip(m.evidence)}」" if m.evidence else "缺证据"
        )
        parts.append(f"[{m.node}]《{g.title(m.node)[:18]}》 {ev}")
    more = "…" if len(members) > limit else ""
    return "；".join(parts) + more


def _frontier_evidence(edge: Edge, log_path: str | None) -> str:
    if edge.kind == "cooccur":
        return _query_evidence(edge.quote, edge.query_refs, edge.src, edge.dst, log_path)
    if edge.n:
        return f"#{edge.n}「{edge.quote}」" if edge.quote else f"#{edge.n}"
    if edge.quote:
        return f"「{edge.quote}」"
    return "缺证据"


def _render_about(
    g: Graph,
    nb: dict,
    limit: int = 8,
    seed: str | None = None,
    log_path: str | None = None,
    kinds: tuple[str, ...] = tuple(EDGE_KINDS),
    review: bool = True,
    depth: int = 1,
) -> list[str]:
    """把邻域渲染成行。概念在最前，每组截断并报剩余数；方法枢纽会展开一行成员。"""
    lines: list[str] = []
    shown_nodes = {x.node for items in nb.values() for x in items}
    previewed: set[str] = set()
    preview_methods = depth == 1 or (depth == 2 and "method" in kinds)
    for group in GROUPS:
        items = nb.get(group, [])
        if not items:
            continue
        lines.append(f"{group} · {len(items)}")
        for x in items[:limit]:
            tag = CN[x.kind]
            if group == "引用":
                tag = ("它引用 " if x.direction == "out" else "引用它的 ") + tag
            ev = f"#{x.n}「{x.evidence}」" if x.n and x.evidence else (
                f"#{x.n}" if x.n else (f"「{x.evidence}」" if x.evidence else "")
            )
            if x.kind == "cooccur":
                ev = _query_evidence(x.evidence, x.query_refs, seed or "", x.node, log_path)
            mark = "（回顾型）" if x.review else ""
            tail = f"  {ev}" if ev else ""
            lines.append(f"  · 《{g.title(x.node)}》  [{tag}]{mark}{tail}")
            # 方法枢纽再走一跳：把"还谁提到过它"直接写出来，并且每条都能凭 ID 和记录号回查
            if preview_methods and group == "概念" and seed and g.title(x.node).startswith("方法："):
                members = method_members(g, x.node, exclude=seed, review=depth == 1 or review)
                if depth == 2:
                    members = [
                        m for m in members if m.node not in shown_nodes and m.node not in previewed
                    ]
                if members:
                    lines.append(
                        f"      ↳ 另外 {len(members)} 条也提到它：{_member_preview(g, members)}"
                    )
                    if depth == 2:  # depth 2 保留预览，二跳层不重复预览里的成员
                        previewed.update(m.node for m in members[:2])
        if len(items) > limit:
            lines.append(f"  …还有 {len(items) - limit} 条")
    if depth >= 2 and seed:
        layers = frontier(
            g,
            seed,
            depth=depth,
            kinds=kinds,
            review=review,
            exclude=shown_nodes | previewed,
        )
        for d in range(2, depth + 1):
            entries = layers.get(d, [])
            lines.append("")
            lines.append(f"更远 · {d} 跳 · {len(entries)}")
            if not entries:
                lines.append(f"  {d} 跳没有新的节点（都已在上面的组里）。")
                continue
            for e in entries[:limit]:
                rev = "(逆)" if e.reverse else ""
                ev = _frontier_evidence(e.edge, log_path)
                lines.append(
                    f"  · 《{g.title(e.node)}》  经《{g.title(e.via)}》[{CN[e.edge.kind]}{rev}]  {ev}"
                )
            if len(entries) > limit:
                lines.append(f"  …还有 {len(entries) - limit} 条")
    return lines


def _show_concept(g: Graph, name: str, kinds: tuple[str, ...] = tuple(EDGE_KINDS)) -> int:
    """以标签为中心：这个标签下有哪些记录。"""
    if "tag" not in kinds:
        print("标签边被开关关掉了（--no-tag），先打开再看。")
        return 0
    members, names = concept_members(g, name)
    if not members:
        print(f"没有唯一匹配的标签：{name}")
        print("可选：" + "、".join(names) if names else "（图里还没有标签边，先在 data/tags.json 里写）")
        return 0
    print(f"《标签：{name}》—— {len(members)} 条记录")
    print("─" * 72)
    for m in members:
        print(f"  {m:<12}{g.title(m)}")
    return 0


def _show_map(g: Graph, name: str, kinds: tuple[str, ...], review: bool) -> int:
    """导航方位：分量、出口、附近地标、附近转乘站。"""
    nid, hits = g.resolve(name)
    if not nid:
        _complain(g, name, hits)
        return 2
    mv = map_view(g, nid, kinds, review)
    flag = "" if review else "    已排除回顾型引用"
    print(f"《{g.title(nid)}》    {nid}    导航方位{flag}")
    print("─" * 72)
    if mv.degree:
        kinds_txt = "、".join(f"{CN[k]} {n}" for k, n in mv.exits)
        print(f"所在分量：{mv.component} 个节点；1 跳出口：{mv.degree} 个（{kinds_txt}）")
    else:
        print(f"所在分量：{mv.component} 个节点；没有出口。")
        cut = cut_kinds(g, nid, kinds, review)
        if cut:
            print(f"它只连着被当前开关关掉的边（{'、'.join(cut)}），换个开关再看。")
        else:
            print("用 --about 看它是否挂到了方法/标签骨架。")
    if mv.landmarks:
        print("地标（方法枢纽，4 跳内）：")
        for lid, d in mv.landmarks[:5]:
            print(f"  {d} 跳  [{lid}]《{g.title(lid)}》")
    else:
        print("4 跳内没有方法枢纽。")
    if mv.bridges:
        print("转乘站（2 跳内，去掉它会分开这附近）：")
        for bid, d in mv.bridges[:5]:
            print(f"  {d} 跳  [{bid}]《{g.title(bid)}》")
    else:
        print("2 跳内没有转乘站。")
    if mv.seed_split > 1:
        print(f"你正站在转乘站上：去掉它会把这附近分成 {mv.seed_split} 块。")
    return 0


def _show_about(
    g: Graph,
    name: str,
    kinds: tuple[str, ...],
    review: bool,
    limit: int,
    log_path: str | None = None,
    depth: int = 2,
) -> int:
    if limit < 1:
        print("--about-limit 至少是 1。")
        return 2
    nid, hits = g.resolve(name)
    if not nid:
        _complain(g, name, hits)
        return 2
    nb = neighbors(g, nid, kinds, review)
    flag = "" if review else "    已排除回顾型引用"
    label = "1 跳邻域" if depth == 1 else f"1 跳邻域 + 更远（{depth} 跳）"
    print(f"《{g.title(nid)}》    {nid}    {label}{flag}")
    print("─" * 72)
    lines = _render_about(g, nb, limit, nid, log_path, kinds, review, depth)
    if lines:
        print("\n".join(lines))
        return 0
    cut = cut_kinds(g, nid, kinds, review)
    if cut:
        print(f"它只连着被当前开关关掉的边（{'、'.join(cut)}），换个开关再看。")
    else:
        print("这个节点没有任何边。")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="在个人笔记图上做路径查询")
    ap.add_argument("src", nargs="?", help="起点：标题、#记录号、或标题片段")
    ap.add_argument("dst", nargs="?", help="终点")
    ex = ap.add_mutually_exclusive_group()
    ex.add_argument("--method", help="以某个方法为中心：看它落到哪些记录（举一反三）")
    ex.add_argument("--methods", action="store_true", help="列出所有方法枢纽")
    ex.add_argument("--about", help="以某个节点为中心：看它的邻域（新的主入口）")
    ex.add_argument("--map", help="以某个节点为中心：看导航方位（分量、地标、转乘站）")
    ex.add_argument("--concept", help="以某个标签为中心：看这个标签下有哪些记录")
    ap.add_argument("--about-limit", type=int, default=8, help="每组最多显示几条")
    ap.add_argument("--depth", type=int, choices=(1, 2, 3), default=None, help="--about 的跳数：1/2/3，默认 2")
    ap.add_argument("-k", type=int, default=3, help="要几条候选路径")
    ap.add_argument("--no-semantic", action="store_true", help="整类关掉语义近邻边，再跑一遍看区别")
    ap.add_argument("--no-link", action="store_true", help="整类关掉显式链接边")
    ap.add_argument("--no-source", action="store_true", help="整类关掉同来源边")
    ap.add_argument("--graph", default="fake_graph.json", help="data/ 下的图文件名")
    ap.add_argument("--why", action="store_true", help="每一跳把那句证据也打出来")
    ap.add_argument("--no-review", action="store_true", help="整类关掉回顾型引用（后来的记录提到先前的），做对照")
    ap.add_argument("--no-session", action="store_true", help="整类关掉同会话链（同一会话里相邻两轮）")
    ap.add_argument("--no-cooccur", action="store_true", help="整类关掉共现边（被同一次查询一起问过）")
    ap.add_argument("--no-tag", action="store_true", help="整类关掉手工标签边")
    ap.add_argument("--no-method", action="store_true", help="整类关掉方法枢纽（同方法边）")
    ap.add_argument("--no-log", action="store_true", help="这次查询不写进 data/queries.jsonl（不产生共现证据）")
    ap.add_argument("--queries-log", help="核对共现证据时读的查询日志；默认按图里的文件名去 data/ 找")
    a = ap.parse_args()

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    if a.depth is not None and not a.about:
        print("--depth 只能和 --about 一起用。")
        return 2

    off = {
        "semantic": a.no_semantic,
        "session": a.no_session,
        "cooccur": a.no_cooccur,
        "tag": a.no_tag,
        "method": a.no_method,
        "link": a.no_link,
        "source": a.no_source,
    }
    kinds = tuple(k for k in EDGE_KINDS if not off.get(k, False))
    gp = graph_file(a.graph)
    if not gp.is_file():
        print(f"没有这张图：{a.graph}")
        avail = sorted(p.name for p in (HERE / "data").glob("*.json"))
        if avail:
            print("data/ 里现有的：" + "、".join(avail))
        print("生成真实图：python from_memory.py --mem-home <目录>")
        return 2
    g = load(gp)
    if a.methods:
        return _list_methods(g, kinds)
    if a.method:
        return _show_method(g, a.method, kinds)
    if a.map:
        return _show_map(g, a.map, kinds, not a.no_review)
    if a.about:
        return _show_about(
            g, a.about, kinds, not a.no_review, a.about_limit, a.queries_log, a.depth or 2
        )
    if a.concept:
        return _show_concept(g, a.concept, kinds)
    if not a.src or not a.dst:
        if a.src and not a.dst:
            print(f"只给了一个节点：《{a.src}》。用 --about 看它的邻域，或补上终点找路径。")
        print("用法：")
        print("  python cli.py --about <节点>        # 看它周围有什么（主入口）")
        print("  python cli.py <src> <dst>           # 看这两条怎么连上的")
        print("  python cli.py --methods / --method <名字>")
        return 2
    if a.k < 1:
        # 只在配对查询里校验：--about / --methods 用不到 k，别拿它挡路
        print("-k 至少是 1：0 条候选没有意义。")
        return 2
    src, hit_s = g.resolve(a.src)
    dst, hit_d = g.resolve(a.dst)
    if not src or not dst:
        _complain(g, a.src if not src else a.dst, hit_s if not src else hit_d)
        return 2
    if src == dst:
        print(f"同一个节点：《{g.title(src)}》，用不着找路。")
        return 0
    default = not (a.no_review or any(off.values()))
    paths = run(g, src, dst, kinds, a.k, a.why, not a.no_review, a.queries_log)
    if not a.no_log and not log_query(LOG, gp.name, src, dst, paths, default=default):
        print("（提示：查询日志没写进去，共现边不会增长——看看 data/ 的权限。）", file=sys.stderr)
    return 0


def _complain(g: Graph, name: str, hits: list[str]) -> None:
    if looks_like_line_ref(name):
        print(f"「{name}」是记忆侧的物理行号，不是图节点。导图时用 #记录号 或节点 ID。")
    elif hits:
        print(f"《{name}》命中了 {len(hits)} 个节点，说清楚点：")
        for nid in hits[:10]:
            print(f"  {nid}  {g.title(nid)}")
    else:
        print(f"图里没有这个节点：{name}（共 {len(g.titles)} 个节点）")


if __name__ == "__main__":
    raise SystemExit(main())
