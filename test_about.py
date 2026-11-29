"""邻域测试：四组邻居要分对、方向要对、开关要生效、渲染顺序要固定。

`python test_about.py` 直接跑。
"""

from __future__ import annotations

import sys

from graph import Edge, Graph
from nav import GROUPS, neighbors


def make() -> Graph:
    titles = {
        "a": "A 种子",
        "b": "B 被它引用",
        "c": "C 引用了它",
        "d": "D 同标签",
        "h": "方法：X",
        "t": "T 同轮（也有引用）",
        "s": "S 只有同来源",
        "u": "U 只有同会话",
        "v": "V 语义近邻",
        "e": "E 共现过",
        "f": "F 回顾型引用",
    }
    edges = [
        Edge("a", "h", "method", None, "提到「x」（方法：X）", False),
        Edge("a", "d", "tag", None, "同标签：Z", False),
        Edge("a", "b", "link", 1, "A 提到 B", False),
        Edge("c", "a", "link", 2, "C 提到 A", False),
        Edge("f", "a", "link", 3, "F 后来提到 A", True),
        Edge("a", "t", "source", 4, "同一轮：turnID 对得上", False),
        Edge("a", "t", "link", 5, "A 也提到了这一轮", False),
        Edge("a", "s", "source", 6, "同一轮：另一条", False),
        Edge("a", "u", "session", 7, "同一会话的下一轮", False),
        Edge("a", "v", "semantic", None, "embedding 邻居", False),
        Edge("a", "e", "cooccur", None, "你问过 2 次", False),
    ]
    return Graph(titles, edges, dict(titles), turns={"t": {"t"}})


def check() -> int:
    bad = 0
    g = make()
    nb = neighbors(g, "a")
    if set(nb) != set(GROUPS):
        bad += 1
        print(f"  ✗ 分组应是 {GROUPS}，实际 {set(nb)}")

    if {x.node for x in nb["概念"]} != {"h", "d"}:
        bad += 1
        print(f"  ✗ 概念组应为 h/d，实际 {[x.node for x in nb['概念']]}")

    out = {x.node for x in nb["引用"] if x.direction == "out"}
    inn = {x.node for x in nb["引用"] if x.direction == "in"}
    if out != {"b", "t"} or inn != {"c", "f"}:
        bad += 1
        print(f"  ✗ 引用方向不对：out={out} in={inn}")

    # t 同时有 source 和 link：只应出现在引用组，不该在同源组重复
    if {x.node for x in nb["同源"]} != {"s", "u"}:
        bad += 1
        print(f"  ✗ 同源组应为 s/u，实际 {[x.node for x in nb['同源']]}")
    if any(x.direction for x in nb["同源"]):
        bad += 1
        print("  ✗ 非引用组不该带方向")

    if {x.node for x in nb["近邻"]} != {"v"}:
        bad += 1
        print(f"  ✗ 语义边应归到近邻组：{[x.node for x in nb['近邻']]}")
    if {x.node for x in nb["共现"]} != {"e"}:
        bad += 1
        print(f"  ✗ 共现组不对：{[x.node for x in nb['共现']]}")

    # review=False：只去掉回顾型，其他引用还在
    nb2 = neighbors(g, "a", review=False)
    ref2 = {x.node for x in nb2["引用"]}
    if "f" in ref2:
        bad += 1
        print("  ✗ review=False 时回顾型边没被排除")
    if {"b", "c"} - ref2:
        bad += 1
        print(f"  ✗ review=False 误伤了普通引用：{ref2}")
    if [x.node for x in nb2["概念"]] != [x.node for x in nb["概念"]]:
        bad += 1
        print("  ✗ review=False 影响了概念组")

    # 关掉语义类：近邻组应消失
    kinds = tuple(k for k in ("tag", "method", "link", "source", "session", "cooccur"))
    nb3 = neighbors(g, "a", kinds=kinds)
    if nb3["近邻"]:
        bad += 1
        print("  ✗ 关掉 semantic 后近邻组还在")

    # 缺节点：五组都在，但都是空的
    nb4 = neighbors(g, "不存在")
    if any(nb4.values()) or set(nb4) != set(GROUPS):
        bad += 1
        print(f"  ✗ 缺节点应返回空组：{nb4}")

    # 证据与标记：引用 b 应带记录号，f 应标回顾型
    b = next(x for x in nb["引用"] if x.node == "b")
    f = next(x for x in nb["引用"] if x.node == "f")
    if b.n != 1 or not b.evidence:
        bad += 1
        print(f"  ✗ 邻居没带记录号/证据：{b}")
    if not f.review:
        bad += 1
        print(f"  ✗ 回顾型没被标记：{f}")

    print(f"邻域分组：{'通过' if not bad else '失败'}")
    return bad


def check_render() -> int:
    """渲染：顺序固定、每组截断并报剩余数、回顾型有标记。"""
    bad = 0
    from cli import _render_about

    g = make()
    text = "\n".join(_render_about(g, neighbors(g, "a"), limit=10))
    idx = [text.index(name) for name in GROUPS if name in text]
    if idx != sorted(idx):
        bad += 1
        print(f"  ✗ 组顺序不对：{text}")
    if "（回顾型）" not in text:
        bad += 1
        print("  ✗ 回顾型邻居没有标记")

    # 截断：13 个 tag 邻居里 n0 还有 method（去重后 12），显示 5 剩 7
    titles = {"a": "A 种子", **{f"n{i}": f"N{i}" for i in range(12)}}
    edges = [Edge("a", f"n{i}", "tag", None, f"同标签：Z{i % 2}", False) for i in range(12)]
    edges.append(Edge("a", "n0", "method", None, "方法", False))
    g2 = Graph(titles, edges, dict(titles), turns={})
    text2 = "\n".join(_render_about(g2, neighbors(g2, "a"), limit=5))
    if "还有 7 条" not in text2:
        bad += 1
        print(f"  ✗ 截断后没报剩余数：\n{text2}")
    bullets = [l for l in text2.splitlines() if l.strip().startswith("·")]
    if len(bullets) != 5:
        bad += 1
        print(f"  ✗ 应只显示 5 条，实际 {len(bullets)}")
    print(f"邻域渲染：{'通过' if not bad else '失败'}")
    return bad


def check_concept_expand() -> int:
    """记录种子经过方法枢纽时，要把同方法的其他记录也带出来一行。"""
    bad = 0
    from cli import _render_about

    titles = {
        "a": "A 种子",
        "h": "方法：X",
        "m1": "M1 也用了",
        "m2": "M2 也用了",
        "z": "Z 无关",
    }
    edges = [
        Edge("a", "h", "method", 1, "提到「x」（方法：X）", False),
        Edge("m1", "h", "method", 2, "提到「x」", False),
        Edge("m2", "h", "method", 3, "提到「x」", False),
    ]
    g = Graph(titles, edges, dict(titles), turns={})
    text = "\n".join(_render_about(g, neighbors(g, "a"), limit=5, seed="a"))
    if "另外 2 条" not in text:
        bad += 1
        print(f"  ✗ 没带出同方法的其他记录：\n{text}")
    if "M1 也用了" not in text:
        bad += 1
        print(f"  ✗ 没列出成员标题：\n{text}")
    print(f"概念展开：{'通过' if not bad else '失败'}")
    return bad


def check_concept_members() -> int:
    """--concept：按标签名找到所有记录；名字不唯一要能报候选。"""
    bad = 0
    from nav import concept_members

    titles = {"a": "A", "b": "B", "c": "C"}
    edges = [
        Edge("a", "b", "tag", None, "同标签：记忆插件", False),
        Edge("b", "c", "tag", None, "同标签：记忆插件", False),
        Edge("a", "c", "tag", None, "同标签：另一个", False),
    ]
    g = Graph(titles, edges, dict(titles), turns={})
    members, names = concept_members(g, "记忆插件")
    if set(members) != {"a", "b", "c"}:
        bad += 1
        print(f"  ✗ 成员应是 a/b/c，实际 {members}")
    members2, _ = concept_members(g, "记忆")
    if members2 != members:
        bad += 1
        print(f"  ✗ 唯一片段应能匹配：{members2}")
    _, names_all = concept_members(g, "不存在")
    if "记忆插件" not in names_all:
        bad += 1
        print(f"  ✗ 找不到时应列出候选：{names_all}")
    print(f"标签成员：{'通过' if not bad else '失败'}")
    return bad


def check_list_methods_switch() -> int:
    """--methods 也要尊重 --no-method，且把导出时被跳过的方法说出来。"""
    bad = 0
    import contextlib
    import io

    from cli import _list_methods
    from graph import EDGE_KINDS

    g = make()
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = _list_methods(g, tuple(k for k in EDGE_KINDS if k != "method"))
    if rc != 0 or "--no-method" not in buf.getvalue():
        bad += 1
        print(f"  ✗ 关掉方法边时应提示，而不是照常列出：{buf.getvalue()!r}")

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        _list_methods(g, tuple(EDGE_KINDS))
    text = buf.getvalue()
    if "X" not in text or "条记录" not in text:
        bad += 1
        print(f"  ✗ 打开时没列出方法枢纽：{text!r}")

    g.meta = {"methods_skipped": {"大方法": "命中 45 条，超过上限 40，会变成大团块"}}
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        _list_methods(g, tuple(EDGE_KINDS))
    text = buf.getvalue()
    if "大方法" not in text or "45" not in text:
        bad += 1
        print(f"  ✗ 没把导出时跳过的方法说出来：{text!r}")
    print(f"方法列表开关：{'通过' if not bad else '失败'}")
    return bad


def check_concept_expand_evidence() -> int:
    """二跳成员要能凭 ID、记录号和原话核对；截短标题相同也必须分得开。"""
    bad = 0
    from cli import _render_about

    prefix = "项目庚：手眼标定的两套方案里的第一套"
    titles = {"a": "A 种子", "h": "方法：X", "m1": prefix + "甲", "m2": prefix + "乙"}
    edges = [
        Edge("a", "h", "method", 1, "提到「x」（方法：X）", False),
        Edge("m1", "h", "method", 2, "提到「x」（方法：X） 原话：…甲…", False),
        Edge("m2", "h", "method", 3, "提到「x」（方法：X） 原话：…乙…", False),
    ]
    if titles["m1"][:18] != titles["m2"][:18]:
        bad += 1
        print("  ✗ 对照前提不成立：两个标题前 18 字应相同")
    g = Graph(titles, edges, dict(titles), turns={})
    text = "\n".join(_render_about(g, neighbors(g, "a"), limit=5, seed="a"))
    for want in ("[m1]", "[m2]", "#2", "#3", "提到「x」", "原话"):
        if want not in text:
            bad += 1
            print(f"  ✗ 二跳预览缺 {want!r}：\n{text}")

    # 缺证据的方法边要明说，不能只留一个截短标题
    g2 = Graph(
        {"a": "A 种子", "h": "方法：X", "x": "X 没留原话"},
        [Edge("a", "h", "method", 1, "提到「x」", False), Edge("x", "h", "method", None, "", False)],
        {},
        turns={},
    )
    text2 = "\n".join(_render_about(g2, neighbors(g2, "a"), limit=5, seed="a"))
    if "缺证据" not in text2 or "[x]" not in text2:
        bad += 1
        print(f"  ✗ 缺证据的二跳成员没标出来：\n{text2}")
    print(f"二跳成员核对：{'通过' if not bad else '失败'}")
    return bad


def check_line_ref() -> int:
    """记忆侧 source:line 是物理行号，不是图节点，不能被模糊匹配悄悄接住。"""
    import contextlib
    import io

    from cli import _complain

    bad = 0
    g = make()
    nid, hits = g.resolve("opencode:2789")
    if nid is not None:
        bad += 1
        print(f"  ✗ 物理行号被解析成了节点：{nid}")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        _complain(g, "opencode:2789", hits)
    if "物理行号" not in buf.getvalue():
        bad += 1
        print(f"  ✗ 没给出明确提示：{buf.getvalue()!r}")
    print(f"物理行号不是节点：{'通过' if not bad else '失败'}")
    return bad


def check_map() -> int:
    """导航方位：分量、出口、地标距离、附近转乘站、种子自身割点。"""
    import contextlib
    import io

    from cli import _show_map
    from graph import EDGE_KINDS
    from nav import map_view

    bad = 0
    titles = {"s": "S", "a": "A", "b": "B", "c": "C", "d": "D", "m": "方法：X"}
    edges = [
        Edge("s", "a", "link", 1, "…", False),
        Edge("a", "b", "link", 2, "…", False),
        Edge("a", "c", "link", 3, "…", False),
        Edge("s", "d", "link", 4, "…", False),
        Edge("b", "m", "method", None, "提到「x」（方法：X）", False),
    ]
    g = Graph(titles, edges, dict(titles), turns={})
    mv = map_view(g, "s")
    if (mv.component, mv.degree) != (6, 2):
        bad += 1
        print(f"  ✗ 分量/出口不对：{mv.component}/{mv.degree}")
    if mv.landmarks != (("m", 3),):
        bad += 1
        print(f"  ✗ 地标不对：{mv.landmarks}")
    if mv.bridges != (("a", 1), ("b", 2)):
        bad += 1
        print(f"  ✗ 转乘站不对：{mv.bridges}")
    if mv.seed_split != 2:
        bad += 1
        print(f"  ✗ 种子割点不对：{mv.seed_split}")
    no_method = tuple(k for k in EDGE_KINDS if k != "method")
    mv2 = map_view(g, "s", kinds=no_method)
    if mv2.component != 5 or mv2.landmarks:
        bad += 1
        print(f"  ✗ 关方法后不对：{mv2}")
    g2 = Graph({"z": "Z"}, [], {}, turns={})
    mv3 = map_view(g2, "z")
    if (mv3.component, mv3.degree, mv3.seed_split, mv3.landmarks, mv3.bridges) != (1, 0, 0, (), ()):
        bad += 1
        print(f"  ✗ 孤立点不对：{mv3}")
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        _show_map(g, "s", tuple(EDGE_KINDS), True)
    text = buf.getvalue()
    for want in ("所在分量：6", "3 跳  [m]《方法：X》", "1 跳  [a]《A》", "站在转乘站上"):
        if want not in text:
            bad += 1
            print(f"  ✗ 输出缺 {want!r}：\n{text}")
    print(f"导航方位：{'通过' if not bad else '失败'}")
    return bad


def check_frontier() -> int:
    """k 跳分层：距离、入口边、反向、exclude、并行边取最强。"""
    from graph import EDGE_KINDS
    from nav import frontier

    bad = 0
    titles = {"s": "S", "a": "A", "b": "B", "c": "C"}
    edges = [
        Edge("s", "a", "link", 1, "sa", False),
        Edge("a", "b", "link", 2, "ab", False),
        Edge("b", "c", "link", 3, "bc", False),
    ]
    g = Graph(titles, edges, dict(titles), turns={})
    f2 = frontier(g, "s", depth=2)
    if [e.node for e in f2.get(2, [])] != ["b"] or f2[2][0].via != "a":
        bad += 1
        print(f"  ✗ 二跳分层不对：{f2}")
    if f2[2][0].edge.kind != "link" or f2[2][0].reverse:
        bad += 1
        print(f"  ✗ 二跳入口边不对：{f2[2][0]}")
    f3 = frontier(g, "s", depth=3)
    if [e.node for e in f3.get(3, [])] != ["c"] or f3[3][0].via != "b":
        bad += 1
        print(f"  ✗ 三跳分层不对：{f3}")
    fx = frontier(g, "s", depth=2, exclude={"a"})
    if set(fx) != {2} or [e.node for e in fx[2]] != ["b"]:
        bad += 1
        print(f"  ✗ exclude 没生效：{fx}")

    # 反向：边是 a→s，从 s 走到 a 就是逆
    g2 = Graph({"s": "S", "a": "A"}, [Edge("a", "s", "link", 1, "as", False)], {}, turns={})
    f1 = frontier(g2, "s", depth=1)
    if not f1[1][0].reverse:
        bad += 1
        print(f"  ✗ 反向入口没标出来：{f1[1][0]}")

    # 并行边：同一对节点 link+source，默认取 link；关掉 link 取 source
    g3 = Graph(
        {"s": "S", "a": "A"},
        [Edge("s", "a", "link", 1, "l", False), Edge("s", "a", "source", 2, "s", False)],
        {},
        turns={},
    )
    if frontier(g3, "s", depth=1)[1][0].edge.kind != "link":
        bad += 1
        print("  ✗ 并行边没取最强")
    no_link = tuple(k for k in EDGE_KINDS if k != "link")
    if frontier(g3, "s", depth=1, kinds=no_link)[1][0].edge.kind != "source":
        bad += 1
        print("  ✗ 关掉 link 后没改取 source")
    # 上一跳重名时，输入边顺序不能改变入口。
    titles = {"s": "S", "a": "重名", "b": "重名", "c": "C"}
    edges = [
        Edge("s", "b", "link"), Edge("s", "a", "link"),
        Edge("b", "c", "link", 2, "b"), Edge("a", "c", "link", 3, "a"),
    ]
    forward = frontier(Graph(titles, edges), "s")
    backward = frontier(Graph(titles, list(reversed(edges))), "s")
    if forward[2] != backward[2] or forward[2][0].via != "a":
        bad += 1
        print("  ✗ 重名入口随输入边顺序改变")
    print(f"k 跳分层：{'通过' if not bad else '失败'}")
    return bad


def check_depth_render() -> int:
    """--depth 渲染：depth1 不变、depth2 保留预览且去重、depth3 关预览。"""
    from cli import _render_about
    from graph import EDGE_KINDS
    from nav import neighbors

    bad = 0
    titles = {"s": "S", "hub": "方法：X", "m1": "M1", "m2": "M2", "m3": "M3", "a": "A"}
    edges = [
        Edge("s", "hub", "method", 1, "提到「x」（方法：X）", False),
        Edge("m1", "hub", "method", 2, "提到「x」（方法：X）", False),
        Edge("m2", "hub", "method", 3, "提到「x」（方法：X）", False),
        Edge("m3", "hub", "method", 4, "提到「x」（方法：X）", False),
        Edge("m1", "a", "link", 5, "m1 提到 a", False),
    ]
    g = Graph(titles, edges, dict(titles), turns={})
    nb = neighbors(g, "s")
    base = "\n".join(_render_about(g, nb, limit=8, seed="s"))
    one = "\n".join(_render_about(g, nb, limit=8, seed="s", depth=1))
    if base != one:
        bad += 1
        print("  ✗ depth 默认值和 1 不一致")
    two = "\n".join(
        _render_about(g, nb, limit=8, seed="s", kinds=tuple(EDGE_KINDS), review=True, depth=2)
    )
    if "↳" not in two or "更远 · 2 跳 · 1" not in two or "《M3》" not in two:
        bad += 1
        print(f"  ✗ depth 2 预览/去重不对：\n{two}")
    if two.count("《M1》") != 1:
        bad += 1
        print(f"  ✗ 预览成员在二跳层重复了：\n{two}")
    three = "\n".join(
        _render_about(g, nb, limit=8, seed="s", kinds=tuple(EDGE_KINDS), review=True, depth=3)
    )
    if "↳" in three or "更远 · 2 跳 · 3" not in three or "更远 · 3 跳 · 1" not in three:
        bad += 1
        print(f"  ✗ depth 3 关预览/分层不对：\n{three}")
    if "《M1》" not in three or "《A》" not in three:
        bad += 1
        print(f"  ✗ depth 3 成员/三跳缺失：\n{three}")
    # 两个方法枢纽共享成员，且 M1 已经是一跳邻居。
    titles["other"] = "方法：Y"
    edges.extend([
        Edge("s", "m1", "link"), Edge("s", "other", "tag"),
        Edge("m2", "other", "method"), Edge("m3", "other", "method"),
    ])
    g = Graph(titles, edges)
    two = "\n".join(_render_about(g, neighbors(g, "s"), seed="s", depth=2))
    if "[m1]" in two or two.count("  · 《M1》") != 1 or two.count("[m2]") != 1 or two.count("[m3]") != 1:
        bad += 1
        print(f"  ✗ 一跳与两个方法预览之间重复：\n{two}")
    no_method = tuple(k for k in EDGE_KINDS if k != "method")
    without = "\n".join(_render_about(
        g, neighbors(g, "s", no_method), seed="s", kinds=no_method, depth=2
    ))
    if "↳" in without:
        bad += 1
        print(f"  ✗ 关方法边后标签邻居仍显示方法预览：\n{without}")
    print(f"跳数渲染：{'通过' if not bad else '失败'}")
    return bad


def main() -> int:
    bad = check() + check_render() + check_concept_expand() + check_concept_members()
    bad += check_list_methods_switch() + check_concept_expand_evidence() + check_line_ref()
    bad += check_map() + check_frontier() + check_depth_render()
    print("全部通过" if not bad else f"**{bad} 处失败**")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
