"""查询日志：本地记录"你问过什么"，供导出器生成共现边。

只写自己的 data/queries.jsonl（已 gitignore），不碰记忆库。
坏行、坏编码、坏类型一律跳过——日志坏了不该让导出失败。
"""

from __future__ import annotations

import json
import time
from pathlib import Path

QueryRef = tuple[str, int]

# 日志行缓存：同一进程里 --about 可能核对好几条边，别每条都重读。
# 键带 mtime/size，日志追加或替换后自动失效。
_ROW_CACHE: dict[tuple[str, int, int], dict[QueryRef, dict]] = {}


def _rows_by_ref(path: Path) -> dict[QueryRef, dict] | None:
    """物理行号 → 查询行。文件不在返回 None；坏行、空行不占条目但占行号。"""
    try:
        st = path.stat()
    except OSError:
        return None
    key = (str(path.resolve()), st.st_mtime_ns, st.st_size)
    if key not in _ROW_CACHE:
        _ROW_CACHE[key] = {row["_query_ref"]: row for row in read_queries(path)}
    return _ROW_CACHE[key]


def verify_refs(
    path: Path, refs: list[QueryRef], src: str, dst: str
) -> list[tuple[QueryRef, str]]:
    """逐条核对 (文件名, 物理行号) 是否仍指向这条查询。

    文件名 + 行号只在"日志只追加、不被替换"时足够；这里按行内容再核一次，
    追加不影响旧行号，替换/截断/同名另一份日志会当场露出来。
    """
    rows = _rows_by_ref(path)
    out: list[tuple[QueryRef, str]] = []
    for ref in refs:
        ref = (str(ref[0]), int(ref[1]))
        if rows is None:
            out.append((ref, "日志不在"))
            continue
        row = rows.get(ref)
        if row is None:
            out.append((ref, "行号对不上"))
            continue
        if {row.get("src"), row.get("dst")} != {src, dst}:
            out.append((ref, "不是这条查询"))
        elif row.get("default") is not True:
            out.append((ref, "不是默认查询"))
        else:
            out.append((ref, "ok"))
    return out


def log_query(
    path: Path | None,
    graph: str,
    src: str,
    dst: str,
    paths,
    default: bool = True,
) -> bool:
    """记一笔。返回是否写成功；`--no-log` 时 path 传 None。"""
    if path is None:
        return False
    row = {
        "ts": int(time.time()),
        "graph": graph,
        "src": src,
        "dst": dst,
        "found": bool(paths),
        "hops": [len(p.nodes) - 1 for p in paths],
        "default": bool(default),  # 只有默认开关下的查询才算"注意力"
    }
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return True
    except OSError:
        return False  # 记不上不影响查询本身


def read_queries(path: Path) -> list[dict]:
    out: list[dict] = []
    try:
        with path.open("r", encoding="utf-8", errors="replace") as f:
            for line_number, line in enumerate(f, 1):
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError:
                    continue  # 坏行跳过，不连累整份日志
                if not isinstance(row, dict):
                    continue
                if not isinstance(row.get("src"), str) or not isinstance(row.get("dst"), str):
                    continue  # 类型不对的一律不收，免得后面 unhashable
                row["_query_ref"] = (path.name, line_number)
                out.append(row)
    except OSError:
        return []
    return out
