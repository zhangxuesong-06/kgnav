"""路径查询：Dijkstra 和双向搜索，外加多条候选和模板化解释。

换算法只替换 Navigator 子类：route 的签名和 Path 的形状不变，调用方一行不动。

这里**没有 A\\***，不是漏了。A\\* 需要一个可采纳的启发式，而这个图里唯一候选的
"语义距离"根本不存在（没有 embedding）。拿 h=0 冒充 A*，跑出来和 Dijkstra 一模一样，
那就只是给同一件事起了个新名字。等语义层真的有了再加，且必须能验证它不退化解。
"""

from __future__ import annotations

import heapq
from collections import Counter, deque
from dataclasses import dataclass

from graph import CN, EDGE_KINDS, Edge, Graph
from querylog import QueryRef


@dataclass
class Path:
    nodes: list[str]
    hop_edges: list[Edge]
    cost: float
    confidence: float
    note: str

    @property
    def edges(self) -> list[tuple[str, str, str]]:
        return [(src, dst, edge.kind) for src, dst, edge in zip(self.nodes, self.nodes[1:], self.hop_edges)]


def adjacency(
    g: Graph,
    kinds: tuple[str, ...] = tuple(EDGE_KINDS),
    review: bool = True,
) -> dict[str, list[tuple[str, Edge]]]:
    """按开关过滤后的无向邻接表。同一对节点只留最有把握的那条边。

    路径搜索和导航视图共用这一份，避免“哪条边更强”的规则写两遍再各错一次。
    """
    adj: dict[str, list[tuple[str, Edge]]] = {n: [] for n in g.titles}
    best: dict[tuple[str, str], Edge] = {}
    for edge in g.edges:
        if edge.kind not in kinds:
            continue
        if not review and edge.review:
            continue
        key = tuple(sorted((edge.src, edge.dst)))
        # 同一对节点之间只留最强的那条边：否则"同来源"和"显式链接"会各出一条路，
        # 看着是三条候选，其实是同一件事说了三遍。
        if key not in best or EDGE_KINDS[edge.kind][1] > EDGE_KINDS[best[key].kind][1]:
            best[key] = edge
    for (src, dst), edge in best.items():
        adj[src].append((dst, edge))
        adj[dst].append((src, edge))  # 关系按无向走，方向照原样记录
    return adj


class Navigator:
    name = "dijkstra"

    def __init__(
        self,
        kinds: tuple[str, ...] = tuple(EDGE_KINDS),
        k: int = 3,
        penalty: float = 5.0,
        review: bool = True,
    ) -> None:
        if k < 1:
            raise ValueError("k 至少是 1：要几条候选就写几，0 条没有意义")
        self.kinds = tuple(kinds)
        self.k = k
        self.penalty = penalty  # 已用过的边涨价，逼出第二条、第三条不同的走法
        self.review = review  # False = 整类关掉"回顾型引用"，用来对照污染有多大
        self.expansions = 0  # 弹出并结算过几个节点：换算法的唯一可测差别

    # ---- 主入口 -------------------------------------------------------
    def route(self, g: Graph, src: str, dst: str, k: int | None = None) -> list[Path]:
        k = self.k if k is None else k
        if k < 1:
            raise ValueError("k 至少是 1：要几条候选就写几，0 条没有意义")
        adj = self._adjacency(g)
        penalty: dict[tuple[str, str, str], float] = {}
        out: list[Path] = []
        self.expansions = 0
        for _ in range(k * 4):  # 允许空转几次：罚过价的边会被跳过，得再找
            if len(out) >= k:
                break
            p = self._best(g, adj, src, dst, penalty)
            if p is None:
                break
            for a, b, kind in p.edges:
                key = _key(a, b, kind)
                penalty[key] = penalty.get(key, 1.0) * self.penalty
            if p.nodes in (q.nodes for q in out):  # 同一串节点原样再来一遍，不算新路径
                continue
            out.append(p)
            near_j, near_d = 0, 99
            for j, q in enumerate(out[:-1], 1):
                d = len(set(p.nodes) ^ set(q.nodes))
                if d < near_d:
                    near_j, near_d = j, d
            if near_j and near_d <= 2:  # 只在原路线上多绕一两个点，别当第二种解释摆着
                p.note += f"（与路径 {near_j} 只差 {near_d} 个节点，算同一类解释）"
        return out

    # ---- 内部 ---------------------------------------------------------
    def _adjacency(self, g: Graph) -> dict[str, list[tuple[str, Edge]]]:
        return adjacency(g, self.kinds, self.review)

    def _best(self, g, adj, src, dst, penalty) -> Path | None:
        if src not in adj or dst not in adj:
            return None
        dist = {src: 0.0}
        prev: dict[str, tuple[str, Edge]] = {}
        heap = [(0.0, src)]
        while heap:
            d, u = heapq.heappop(heap)
            if d > dist.get(u, float("inf")):
                continue
            self.expansions += 1
            if u == dst:
                break
            for v, edge in adj[u]:
                nd = d + EDGE_KINDS[edge.kind][0] * penalty.get(_key(u, v, edge.kind), 1.0)
                if nd < dist.get(v, float("inf")) - 1e-12:
                    dist[v] = nd
                    prev[v] = (u, edge)
                    heapq.heappush(heap, (nd, v))
        if dst not in dist:
            return None

        nodes = [dst]
        hop_edges: list[Edge] = []
        cur = dst
        while cur != src:
            p, edge = prev[cur]
            hop_edges.append(edge)
            nodes.append(p)
            cur = p
        nodes.reverse()
        hop_edges.reverse()
        return self._finish(g, nodes, hop_edges)

    def _finish(self, g: Graph, nodes: list[str], hop_edges: list[Edge]) -> Path:
        # 可信度取最弱一环，而不是各边相乘：跳数已经单独显示，再乘一遍等于罚长度；
        # 而且取 min 时，note 里那句"最弱一环"就是这条路的分数本身，可对账。
        real_cost = sum(EDGE_KINDS[edge.kind][0] for edge in hop_edges)
        conf = min((EDGE_KINDS[edge.kind][1] for edge in hop_edges), default=1.0)

        p = Path(nodes, hop_edges, round(real_cost, 2), round(conf, 2), "")
        p.note = _note(g, p)
        return p

    # ---- 解释（模板，禁止模型生成）--------------------------------------
    def note(self, g: Graph, p: Path) -> str:
        return _note(g, p)


class Bidirectional(Navigator):
    """两头一起搜。给出的路径必须和 Dijkstra 一模一样，省的是展开的节点数。"""

    name = "bidirectional"

    def _best(self, g, adj, src, dst, penalty) -> Path | None:
        if src not in adj or dst not in adj:
            return None
        inf = float("inf")
        df, db = {src: 0.0}, {dst: 0.0}
        pf: dict[str, tuple[str, Edge]] = {}  # 前向：指向 src 一侧
        pb: dict[str, tuple[str, Edge]] = {}  # 后向：指向 dst 一侧
        hf, hb = [(0.0, src)], [(0.0, dst)]
        done_f, done_b = set(), set()
        best, meet = inf, None

        while hf and hb and hf[0][0] + hb[0][0] < best:
            if hf[0][0] <= hb[0][0]:
                d, u = heapq.heappop(hf)
                if u in done_f:
                    continue
                done_f.add(u)
                self.expansions += 1
                if u in db and d + db[u] < best:
                    best, meet = d + db[u], u
                for v, edge in adj[u]:
                    nd = d + EDGE_KINDS[edge.kind][0] * penalty.get(_key(u, v, edge.kind), 1.0)
                    if nd < df.get(v, inf) - 1e-12:
                        df[v] = nd
                        pf[v] = (u, edge)
                        heapq.heappush(hf, (nd, v))
            else:
                d, u = heapq.heappop(hb)
                if u in done_b:
                    continue
                done_b.add(u)
                self.expansions += 1
                if u in df and d + df[u] < best:
                    best, meet = d + df[u], u
                for v, edge in adj[u]:
                    nd = d + EDGE_KINDS[edge.kind][0] * penalty.get(_key(u, v, edge.kind), 1.0)
                    if nd < db.get(v, inf) - 1e-12:
                        db[v] = nd
                        pb[v] = (u, edge)
                        heapq.heappush(hb, (nd, v))

        if meet is None:
            return None

        nodes, hop_edges = [meet], []
        cur = meet
        while cur != src:  # 往 src 走
            p, edge = pf[cur]
            hop_edges.append(edge)
            nodes.append(p)
            cur = p
        nodes.reverse()
        hop_edges.reverse()
        cur = meet
        while cur != dst:  # 往 dst 走
            nxt, edge = pb[cur]
            hop_edges.append(edge)
            nodes.append(nxt)
            cur = nxt
        return self._finish(g, nodes, hop_edges)


@dataclass(frozen=True)
class Neighbor:
    node: str
    kind: str
    direction: str  # 只有引用边有意义：out = 它引用，in = 引用它
    evidence: str
    confidence: float
    n: int | None = None
    review: bool = False
    query_refs: tuple[QueryRef, ...] = ()


GROUPS = ("概念", "引用", "同源", "共现", "近邻")
GROUP_OF = {
    "tag": "概念",
    "method": "概念",
    "link": "引用",
    "source": "同源",
    "session": "同源",
    "cooccur": "共现",
    "semantic": "近邻",
}


def neighbors(
    g: Graph,
    node: str,
    kinds: tuple[str, ...] = tuple(EDGE_KINDS),
    review: bool = True,
) -> dict[str, list[Neighbor]]:
    """一个种子的有界邻域，按四组分开。概念排在最前——它是解释力的来源。"""
    out: dict[str, list[Neighbor]] = {name: [] for name in GROUPS}
    seen: set[tuple[str, str, str]] = set()
    for e in g.edges:
        if e.kind not in kinds or (not review and e.review):
            continue
        if e.src == node:
            other, direction = e.dst, "out"
        elif e.dst == node:
            other, direction = e.src, "in"
        else:
            continue
        if other not in g.titles:  # 悬空端点：坏数据不该冒充邻居
            continue
        key = (other, e.kind, direction)
        if key in seen:
            continue
        seen.add(key)
        group = GROUP_OF.get(e.kind)
        if group is None:
            continue
        out[group].append(
            Neighbor(
                other,
                e.kind,
                direction if group == "引用" else "",
                e.quote or "",
                EDGE_KINDS[e.kind][1],
                e.n,
                e.review,
                e.query_refs,
            )
        )
    for name in out:
        # 同一可信度下，有方向的引用优先显示"它引用"；其余按标题稳定排序
        out[name].sort(key=lambda x: (-x.confidence, x.direction != "out", g.title(x.node)))
    # 同一个邻居只出现在最靠前的组里：概念 > 引用 > 同源 > 共现 > 近邻。
    # 否则一个文件会同时以"引用它的"和"同来源"出现两次，纯噪音。
    seen_nodes: set[str] = set()
    for name in GROUPS:
        kept = []
        for x in out[name]:
            if x.node in seen_nodes:
                continue
            seen_nodes.add(x.node)
            kept.append(x)
        out[name] = kept
    return out


@dataclass(frozen=True)
class MapView:
    """导航方位：我在哪、附近有什么地标、从哪能转出去。"""

    node: str
    component: int
    degree: int
    exits: tuple[tuple[str, int], ...]  # (边类, 数量)
    landmarks: tuple[tuple[str, int], ...]  # (方法枢纽, 距离)
    bridges: tuple[tuple[str, int], ...]  # (附近转乘站, 距离)
    seed_split: int  # 移除种子后的连通块数；0=孤立，1=不是割点，>1=割点


def _reachable(
    adj: dict[str, list[tuple[str, Edge]]], start: str, without: str | None = None
) -> set[str]:
    seen = {start}
    stack = [start]
    while stack:
        u = stack.pop()
        for v, _edge in adj[u]:
            if v == without or v in seen:
                continue
            seen.add(v)
            stack.append(v)
    return seen


def _split_count(adj: dict[str, list[tuple[str, Edge]]], nodes: set[str], node: str) -> int:
    """移除 node 后，它所在的块分成几块（只在 nodes 内数）。"""
    rest = nodes - {node}
    if not rest:
        return 0
    seen: set[str] = set()
    parts = 0
    for start in rest:
        if start in seen:
            continue
        parts += 1
        seen.add(start)
        stack = [start]
        while stack:
            u = stack.pop()
            for v, _edge in adj[u]:
                if v == node or v not in nodes or v in seen:
                    continue
                seen.add(v)
                stack.append(v)
    return parts


def map_view(
    g: Graph,
    node: str,
    kinds: tuple[str, ...] = tuple(EDGE_KINDS),
    review: bool = True,
    landmark_depth: int = 4,
    bridge_radius: int = 2,
) -> MapView:
    """算导航方位；所有开关与邻域/路径同一口径。"""
    adj = adjacency(g, kinds, review)
    if node not in adj:
        return MapView(node, 0, 0, (), (), (), 0)
    dist = {node: 0}
    q = deque([node])
    while q:
        u = q.popleft()
        for v, _edge in adj[u]:
            if v not in dist:
                dist[v] = dist[u] + 1
                q.append(v)
    component = len(dist)
    exits = Counter(edge.kind for _v, edge in adj[node])
    exit_sorted = tuple(sorted(exits.items(), key=lambda kv: (-kv[1], CN.get(kv[0], kv[0]))))
    landmarks = tuple(
        sorted(
            (
                (n, d)
                for n, d in dist.items()
                if d and d <= landmark_depth and g.title(n).startswith("方法：")
            ),
            key=lambda x: (x[1], g.title(x[0])),
        )
    )
    candidates = [n for n, d in dist.items() if 0 < d <= bridge_radius and len(adj[n]) > 1]
    bridges = []
    for c in sorted(candidates, key=lambda n: (dist[n], g.title(n))):
        if len(_reachable(adj, node, without=c)) < component - 1:
            bridges.append((c, dist[c]))
    return MapView(
        node,
        component,
        len(adj[node]),
        exit_sorted,
        landmarks,
        tuple(bridges),
        _split_count(adj, set(dist), node),
    )


@dataclass(frozen=True)
class FrontierEntry:
    """一跳之外的一个节点：从哪来、走的是哪条边。"""

    node: str
    depth: int
    via: str
    edge: Edge
    reverse: bool


def frontier(
    g: Graph,
    node: str,
    depth: int = 2,
    kinds: tuple[str, ...] = tuple(EDGE_KINDS),
    review: bool = True,
    exclude: set[str] | None = None,
) -> dict[int, list[FrontierEntry]]:
    """按距离分层列出“更远”的节点，每个带一条确定的入口边。

    exclude 用于排除五组/方法预览里已经显示过的节点；被排除的节点仍参与 BFS。
    """
    adj = adjacency(g, kinds, review)
    if node not in adj:
        return {}
    dist = {node: 0}
    q = deque([node])
    while q:
        u = q.popleft()
        for v, _edge in adj[u]:
            if v not in dist:
                dist[v] = dist[u] + 1
                q.append(v)
    exclude = exclude or set()
    layers: dict[int, list[FrontierEntry]] = {}
    for n, d in dist.items():
        if d == 0 or d > depth or n in exclude:
            continue
        best: tuple[tuple, str, Edge] | None = None
        for via, edge in adj[n]:
            if dist.get(via) != d - 1:
                continue
            key = (-EDGE_KINDS[edge.kind][1], edge.kind, g.title(via), via)
            if best is None or key < best[0]:
                best = (key, via, edge)
        if best is None:
            continue
        _key_, via, edge = best
        layers.setdefault(d, []).append(
            FrontierEntry(
                n,
                d,
                via,
                edge,
                reverse=edge.kind == "link" and edge.src == n,
            )
        )
    for d in layers:
        layers[d].sort(key=lambda e: (-EDGE_KINDS[e.edge.kind][1], g.title(e.node), e.node))
    return layers


def concept_names(g: Graph) -> list[str]:
    return sorted(
        {
            e.quote[len("同标签：") :]
            for e in g.edges
            if e.kind == "tag" and (e.quote or "").startswith("同标签：")
        }
    )


def concept_members(g: Graph, name: str) -> tuple[list[str], list[str]]:
    """按标签名找成员。返回 (成员, 所有标签名)；名字不唯一或找不到时成员为空。"""
    names = concept_names(g)
    exact = [t for t in names if t == name]
    cands = exact or [t for t in names if name in t]
    if len(cands) != 1:
        return [], names
    tag = cands[0]
    members = {
        n
        for e in g.edges
        if e.kind == "tag" and e.quote == f"同标签：{tag}"
        for n in (e.src, e.dst)
    }
    return sorted(members), names


@dataclass(frozen=True)
class MethodMember:
    """方法枢纽的二跳成员：稳定节点 ID + 支持这条边的记录号和原话。"""

    node: str
    n: int | None
    evidence: str
    review: bool = False


def method_members(
    g: Graph, hub: str, exclude: str | None = None, *, review: bool = True
) -> list[MethodMember]:
    """谁提到这个方法，靠哪条记录号和哪句原话。

    CLI 的二跳预览和评测快照共用这一份，免得两边各算一遍再各错一次。
    """
    out: dict[str, MethodMember] = {}
    for e in g.edges:
        if e.kind != "method" or hub not in (e.src, e.dst) or (not review and e.review):
            continue
        node = e.src if e.dst == hub else e.dst
        if node == exclude or node in out:
            continue
        out[node] = MethodMember(node, e.n, e.quote or "", e.review)
    return [out[k] for k in sorted(out)]


def _key(a: str, b: str, kind: str) -> tuple[str, str, str]:
    return (a, b, kind) if a <= b else (b, a, kind)


def cut_kinds(g: Graph, node: str, kinds: tuple[str, ...], review: bool = True) -> list[str]:
    """这个节点上、被当前开关关掉的边类型。说清"没边"和"被开关切了"的区别。"""
    out: list[str] = []
    for e in g.edges:
        if e.src != node and e.dst != node:
            continue
        if e.kind not in kinds or (not review and e.review):
            out.append(CN[e.kind])
    return list(dict.fromkeys(out))


def dead_end(g: Graph, src: str, dst: str, kinds: tuple[str, ...], review: bool = True) -> str:
    """说清为什么此路不通。孤岛、被开关切断、"缺边"是三回事，别混成一句'没找到'。"""
    adj = adjacency(g, kinds, review)

    def why_isolated(node: str) -> str | None:
        if adj.get(node):
            return None
        cut = cut_kinds(g, node, kinds, review)
        if cut:  # 本来有边，只是全被当前开关关掉了
            return f"它只连着被当前开关关掉的边（{'、'.join(cut)}），换个开关再看"
        return "没有任何记录引用它，也不在任何已归档的轮次里"

    a_iso, b_iso = why_isolated(src), why_isolated(dst)
    if a_iso and b_iso:
        return f"此路不通。两端都是孤立点：源{a_iso}；目标{b_iso}。"
    if a_iso:
        return f"此路不通。源节点是孤立点：{a_iso}。"
    if b_iso:
        return f"此路不通。目标节点是孤立点：{b_iso}。"
    reach = _bfs(adj, src)
    if dst in reach:
        # k>=1 时不该走到这里：走得到就说明搜索本身有 bug，别再把它说成数据问题
        raise AssertionError("两端连通但没找到路径：这是搜索的问题，不是数据问题")
    other = _bfs(adj, dst)
    return (
        f"此路不通。两端都有边，但分属两个连通块（{len(reach)} 个节点 / {len(other)} 个节点）。"
        "中间缺的那条边在数据里不存在，不是没找到。"
    )


def _bfs(adj: dict[str, list], start: str) -> set[str]:
    seen = {start}
    stack = [start]
    while stack:
        for nxt, *_ in adj[stack.pop()]:
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return seen


def _note(g: Graph, p: Path) -> str:
    if not p.hop_edges:
        return f"《{g.title(p.nodes[0])}》就是它自己。"
    counts = Counter(edge.kind for edge in p.hop_edges)
    kinds = "、".join(f"{CN[k]}×{c}" for k, c in counts.items())
    weakest = min(counts, key=lambda kind: EDGE_KINDS[kind][1])
    wk, wc = CN[weakest], EDGE_KINDS[weakest][1]
    ev = list(dict.fromkeys(f"#{edge.n}" for edge in p.hop_edges if edge.n))
    if ev:
        tail = f"；证据 {'、'.join(ev)}。"
    else:
        tail = "。"
    # 这条路径能不能整条落进同一个轮次里。只能拿有归属的节点判，
    # 而且"同轮"必须所有节点都有归属才敢说——少一个就是判不了，不是同轮。
    attributed = [n for n in p.nodes if g.turns.get(n)]
    common = set(g.turns[attributed[0]]) if attributed else set()
    for n in attributed[1:]:
        common &= g.turns[n]
    missing = len(p.nodes) - len(attributed)
    span = ""
    if all(edge.kind == "link" and edge.review for edge in p.hop_edges):
        span = "；全靠回顾型引用撑着（后来的记录在讨论它们），不是原任务里的关系"
    elif len(attributed) >= 2 and not common:
        span = "；至少跨两个轮次"  # 有两个节点各自归属不同轮次，这是硬证据
    elif attributed and not missing and common:
        span = "；全程落在同一个轮次里——这是复述来源，不是新关系"
    elif attributed:
        span = f"；{missing}/{len(p.nodes)} 个节点没有轮次归属，判不出是不是同一轮"
    return (
        f"《{g.title(p.nodes[0])}》连到《{g.title(p.nodes[-1])}》，{len(p.nodes) - 1} 条边："
        f"{kinds}；最弱一环 {wk}（{wc:.2f}）就是这条路的可信度{span}{tail}"
    )
