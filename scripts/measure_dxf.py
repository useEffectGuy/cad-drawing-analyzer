#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
工程量量算脚本 —— 工作流步骤⑤工程量提取（DXF 几何量算通道）
用法:
    python measure_dxf.py <图纸.dxf> --out <输出目录>/quantities.json
功能:
    1. 封闭区域面积（闭合 LWPOLYLINE / POLYLINE / HATCH / 全椭圆）
    2. 线长统计（LINE / LWPOLYLINE / ARC / CIRCLE / SPLINE / ELLIPSE，按图层）
    3. 构件计数（INSERT 块参照，带属性块提取型号规格）
    4. 块内几何展开：MEASURABLE 层 INSERT 的 virtual_entities 参与线长/面积
    5. 输出 quantities.json，供后续分部分项映射与汇总
设计说明:
    型号规格提取优先级：INSERT 的 ATTRIB(tag如MODEL/SPEC/NAME) > 块内TEXT/MTEXT > 图层名/块名关键字。
    几何口径：
    - LWPOLYLINE/POLYLINE 带 bulge 时按 ezdxf 路径离散化求面积，避免弧段被拉直；
    - HATCH 按环嵌套深度做奇偶抵消，内岛（洞口）从面积中扣除；
    - 块内图层为 "0" 的图元继承 INSERT 所在图层，再按该图层角色决定是否量算。
依赖: ezdxf, openpyxl
"""
from __future__ import annotations
import argparse
import json
import math
import os
import re
import sys
from collections import Counter, defaultdict
from functools import lru_cache, partial

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from cad_common import Out, add_output_args  # noqa: E402
from cad_common import dxf_attr as _dxf_attr, round_num  # noqa: E402
from contracts import require_config_keys  # noqa: E402
from entity_pool import DXFEntityPool, EXCLUDED_ROLES, layer_role  # noqa: E402
from unit_scale import calibrate  # noqa: E402

# measure_dxf 历史上保留 2 位小数，其余脚本为 3 位；此处显式固定，避免行为漂移
_round = partial(round_num, n=2)

try:
    import ezdxf
except ImportError:
    print("[ERROR] 缺少依赖 ezdxf，请先执行: pip install ezdxf", file=sys.stderr)
    sys.exit(1)

# 规格提取正则
SPEC_PATTERNS = {
    "diameter_dn": re.compile(r"DN\d+", re.IGNORECASE),
    "diameter_phi": re.compile(r"[ΦØ]\d+", re.IGNORECASE),
    "cable": re.compile(r"(YJV|BV|VV|KVV|ZR|NH)[\w\-*×/]*", re.IGNORECASE),
    "rebar": re.compile(r"[ΦØ]\d+[@]\d+", re.IGNORECASE),
}

def _extract_spec_from_attrib(insert) -> str:
    """从 INSERT 块属性中提取型号规格。"""
    spec_parts = []
    try:
        if hasattr(insert, "attribs") and insert.attribs:
            for a in insert.attribs:
                tag = (a.dxf.tag or "").upper()
                text = (a.dxf.text or "").strip()
                if not text:
                    continue
                if any(k in tag for k in ("MODEL", "SPEC", "NAME", "型号", "规格", "编号")):
                    spec_parts.append(text)
                # 检查文本是否含规格特征
                for pat in SPEC_PATTERNS.values():
                    if pat.search(text):
                        spec_parts.append(text)
                        break
    except Exception:
        pass
    return " / ".join(dict.fromkeys(spec_parts)) if spec_parts else ""

def _extract_spec_from_layer(layer: str, block_name: str) -> str:
    """从图层名/块名中推断规格。"""
    text = f"{layer} {block_name}"
    for pat in SPEC_PATTERNS.values():
        m = pat.search(text)
        if m:
            return m.group(0)
    return ""

SCHEMA = "tzp.quantities/1.0"


@lru_cache(maxsize=1)
def _geometry_config() -> dict:
    cfg = require_config_keys("thresholds").get("geometry") or {}
    for key in ("arc_flattening_mm", "block_expand_max_depth"):
        if key not in cfg:
            raise RuntimeError(f"config/thresholds.yaml geometry 缺少 {key}")
    return cfg


def _flattening() -> float:
    """弧段离散化步长（mm），来自 config/thresholds.yaml。"""
    return float(_geometry_config()["arc_flattening_mm"])


def _shoelace(pts) -> float:
    """鞋带公式求多边形面积（绝对值）。点序不要求显式闭合。"""
    n = len(pts)
    if n < 3:
        return 0.0
    s = 0.0
    for i in range(n):
        x1, y1 = pts[i][0], pts[i][1]
        x2, y2 = pts[(i + 1) % n][0], pts[(i + 1) % n][1]
        s += x1 * y2 - x2 * y1
    return abs(s) / 2.0


def _path_points(e) -> list:
    """按弧段离散化取路径点，含 bulge/椭圆弧，避免拉直误差。"""
    from ezdxf import path as ezpath

    return [(v.x, v.y) for v in ezpath.make_path(e).flattening(_flattening())]


def _point_in_polygon(pt, poly) -> bool:
    """射线法判断点是否在多边形内。"""
    x, y = pt
    inside = False
    n = len(poly)
    for i in range(n):
        x1, y1 = poly[i]
        x2, y2 = poly[(i + 1) % n]
        if (y1 > y) != (y2 > y):
            xin = (x2 - x1) * (y - y1) / (y2 - y1) + x1
            if x < xin:
                inside = not inside
    return inside


def _centroid(pts) -> tuple:
    n = len(pts) or 1
    return (sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n)


def _hatch_area(e) -> float:
    """HATCH 净面积：按环嵌套深度奇偶抵消，内岛（洞口）扣除。"""
    from ezdxf import path as ezpath

    rings = []
    for p in ezpath.from_hatch(e):
        pts = [(v.x, v.y) for v in p.flattening(_flattening())]
        area = _shoelace(pts)
        if len(pts) >= 3 and area > 0:
            rings.append((area, pts))
    total = 0.0
    for i, (area, pts) in enumerate(rings):
        center = _centroid(pts)
        depth = sum(1 for j, (other_area, other) in enumerate(rings)
                    if j != i and other_area > area and _point_in_polygon(center, other))
        total += -area if depth % 2 else area
    return abs(total)


def _ellipse_area(e) -> float:
    """全椭圆面积；椭圆弧不构成闭合区域，返回 0。"""
    start = float(e.dxf.start_param)
    end = float(e.dxf.end_param)
    if abs(start) > 1e-9 or abs(end - 2 * math.pi) > 1e-9:
        return 0.0
    a = float(e.dxf.major_axis.magnitude)
    b = a * float(e.dxf.ratio)
    return math.pi * a * b


def entity_area(e) -> float:
    """确定性求闭合图元面积。

    ezdxf 1.x 的 LWPOLYLINE / HATCH 均无 .area() 方法，旧实现靠 try/except 会
    静默归零；此处改为读取顶点后鞋带公式计算，避免面积通道整体失效。
    带 bulge 的多段线、HATCH 内岛、全椭圆按几何语义分别处理。
    """
    t = e.dxftype()
    try:
        if t == "LWPOLYLINE":
            if not e.closed:
                return 0.0
            points = list(e.get_points())
            if any(abs(float(p[4] or 0)) > 1e-12 for p in points):
                return _shoelace(_path_points(e))
            return _shoelace([(p[0], p[1]) for p in points])
        if t == "POLYLINE":
            if not getattr(e, "is_closed", False):
                return 0.0
            if any(abs(float(getattr(v.dxf, "bulge", 0) or 0)) > 1e-12
                   for v in e.vertices):
                return _shoelace(_path_points(e))
            return _shoelace([(v.dxf.location.x, v.dxf.location.y) for v in e.vertices])
        if t == "HATCH":
            return _hatch_area(e)
        if t == "CIRCLE":
            return math.pi * float(e.dxf.radius) ** 2
        if t == "ELLIPSE":
            return _ellipse_area(e)
    except Exception:
        return 0.0
    return 0.0


def _ellipse_perimeter(e) -> float:
    pts = _path_points(e)
    return sum(math.dist(pts[i], pts[i + 1]) for i in range(len(pts) - 1))


LENGTH_TYPES = ("LINE", "LWPOLYLINE", "ARC", "CIRCLE", "SPLINE", "ELLIPSE")
AREA_TYPES = ("LWPOLYLINE", "POLYLINE", "HATCH", "CIRCLE", "ELLIPSE")
# 可承载几何的图元类型：未分层占比只按这些类型统计，避免注释文字拉低比例
GEOMETRY_TYPES = ("LINE", "LWPOLYLINE", "POLYLINE", "ARC", "CIRCLE", "SPLINE",
                  "ELLIPSE", "HATCH", "INSERT", "SOLID", "3DFACE", "REGION")


def _effective_layer(entity, inherited: str) -> str:
    """块内图层 0 继承 INSERT 所在图层（CAD 制图惯例）。"""
    layer = _dxf_attr(entity, "layer", "0")
    return inherited if layer in ("", "0") else layer


def _expand_insert(insert, inherited: str, depth: int, max_depth: int):
    """递归展开 INSERT，返回 (图元, 生效图层)；超过深度上限即停止。"""
    if depth > max_depth:
        return
    try:
        children = list(insert.virtual_entities())
    except Exception:
        return
    for child in children:
        layer = _effective_layer(child, inherited)
        if child.dxftype() == "INSERT":
            yield from _expand_insert(child, layer, depth + 1, max_depth)
        else:
            yield child, layer


def _nested_blocks(doc, name: str, max_depth: int, depth: int = 0, seen=None) -> tuple:
    """统计块定义内的嵌套子块与叶子图元数，供 block_table 标注 nested。"""
    seen = seen or set()
    if depth > max_depth or name in seen:
        return Counter(), 0
    try:
        block = doc.blocks.get(name)
    except Exception:
        return Counter(), 0
    if block is None:
        return Counter(), 0
    seen = seen | {name}
    children, leaves = Counter(), 0
    for e in block:
        if e.dxftype() == "INSERT":
            child = _dxf_attr(e, "name", "")
            children[child] += 1
            sub_children, sub_leaves = _nested_blocks(doc, child, max_depth, depth + 1, seen)
            children.update(sub_children)
            leaves += sub_leaves
        else:
            leaves += 1
    return children, leaves


def measure_dxf(dxf_path: str) -> dict:
    """量算 DXF 工程量：面积、长度、计数。

    几何量算只统计 MEASURABLE 图层；FRAME/AXIS/ANNOTATION/FILL/AUXILIARY 进
    excluded，UNKNOWN 进 unclassified（不得静默丢弃）。所有数值按比例校准结果
    factor_to_mm 换算为真实毫米。
    """
    pool = DXFEntityPool(dxf_path)
    msp = pool.msp
    scale = calibrate(pool)
    factor = float(scale["factor_to_mm"])
    stats = pool.statistics()
    max_depth = int(_geometry_config()["block_expand_max_depth"])

    # 1. 构件计数（INSERT）+ 型号规格提取
    block_qty = Counter()
    block_specs = defaultdict(Counter)  # block_name -> spec -> count
    block_layers = defaultdict(Counter)
    for e in msp:
        if e.dxftype() != "INSERT":
            continue
        if pool.role(e) in EXCLUDED_ROLES:
            continue
        name = _dxf_attr(e, "name", "UNKNOWN")
        layer = _dxf_attr(e, "layer", "0")
        block_qty[name] += 1
        block_layers[name][layer] += 1
        # 规格提取
        spec = _extract_spec_from_attrib(e)
        if not spec:
            spec = _extract_spec_from_layer(layer, name)
        if not spec:
            spec = "未标注"
        block_specs[name][spec] += 1

    block_table = []
    for name, qty in block_qty.most_common():
        specs = dict(block_specs[name])
        entry = {
            "block_name": name,
            "quantity": qty,
            "unit": "个",
            "layers": dict(block_layers[name]),
            "specs": specs,
        }
        children, leaves = _nested_blocks(pool.doc, name, max_depth)
        if children:
            entry["nested"] = {
                "child_blocks": dict(children),
                "leaf_entities": leaves,
                "note": "块内含嵌套块，构件数可能被拆散，需人工确认",
            }
        block_table.append(entry)

    # 2. 几何待量算图元：顶层 + MEASURABLE 层 INSERT 的块内展开
    measured = []  # (entity, effective_layer, role, from_block)
    expanded_entities = 0
    expanded_inserts = 0
    for e in msp:
        layer = _dxf_attr(e, "layer", "0")
        role = pool.role(e)
        measured.append((e, layer, role, False))
        if e.dxftype() != "INSERT" or role != "MEASURABLE":
            continue
        expanded_inserts += 1
        for child, child_layer in _expand_insert(e, layer, 1, max_depth):
            measured.append((child, child_layer, layer_role(child_layer), True))
            expanded_entities += 1

    # 3. 线长统计（按图层，仅 MEASURABLE）
    layer_length = defaultdict(float)
    layer_length_block = defaultdict(float)
    for e, layer, role, from_block in measured:
        t = e.dxftype()
        if t not in LENGTH_TYPES or role != "MEASURABLE":
            continue
        try:
            value = 0.0
            if t == "LINE":
                s, en = e.dxf.start, e.dxf.end
                value = math.dist((s.x, s.y), (en.x, en.y))
            elif t == "LWPOLYLINE":
                try:
                    value = e.length()
                except Exception:
                    pts = [(p[0], p[1]) for p in e.get_points()]
                    seg = 0.0
                    for i in range(len(pts) - 1):
                        seg += math.dist(pts[i], pts[i + 1])
                    if e.closed and len(pts) > 2:
                        seg += math.dist(pts[-1], pts[0])
                    value = seg
            elif t == "ARC":
                span = (e.dxf.end_angle - e.dxf.start_angle) % 360
                value = math.radians(span) * e.dxf.radius
            elif t == "CIRCLE":
                value = 2 * math.pi * e.dxf.radius
            elif t == "SPLINE":
                try:
                    value = e.length()
                except Exception:
                    value = 0.0
            elif t == "ELLIPSE":
                value = _ellipse_perimeter(e)
        except Exception:
            continue
        layer_length[layer] += value
        if from_block:
            layer_length_block[layer] += value

    length_table = [
        {
            "layer": k,
            "total_length_mm": _round(v * factor),
            "total_length_m": _round(v * factor / 1000),
            "unit": "m",
            **({"block_expanded_m": _round(layer_length_block[k] * factor / 1000)}
               if layer_length_block.get(k) else {}),
        }
        for k, v in sorted(layer_length.items(), key=lambda x: -x[1]) if v > 0
    ]

    # 4. 闭合区域面积（按图层，仅 MEASURABLE）
    layer_area = defaultdict(float)
    layer_area_block = defaultdict(float)
    for e, layer, role, from_block in measured:
        if e.dxftype() not in AREA_TYPES or role != "MEASURABLE":
            continue
        a = entity_area(e)
        if a > 0:
            layer_area[layer] += a
            if from_block:
                layer_area_block[layer] += a

    area_table = [
        {
            "layer": k,
            "total_area_mm2": _round(v * factor * factor),
            "total_area_m2": _round(v * factor * factor / 1e6),
            "unit": "m²",
            **({"block_expanded_m2": _round(layer_area_block[k] * factor * factor / 1e6)}
               if layer_area_block.get(k) else {}),
        }
        for k, v in sorted(layer_area.items(), key=lambda x: -x[1]) if v > 0
    ]

    excluded = {}
    for role in EXCLUDED_ROLES:
        count = stats["role_counts"].get(role, 0)
        if count:
            excluded[role] = {
                "entity_count": count,
                "layers": stats["role_layers"].get(role, []),
            }
    unclassified = stats["unclassified"]
    unknown_count = int(unclassified.get("entity_count") or 0)
    geometric = [e for e in pool.entities if e.dxftype() in GEOMETRY_TYPES]
    unknown_geometric = sum(1 for e in geometric if pool.role(e) == "UNKNOWN")
    unknown_ratio = round(unknown_geometric / len(geometric), 4) if geometric else 0.0
    unclassified = dict(unclassified, ratio=unknown_ratio,
                        geometric_entities=len(geometric))

    pending = list(scale.get("pending") or [])
    alerts = []
    if unknown_count:
        pending.append(
            f"{unknown_count} 个图元位于未识别图层 "
            f"{unclassified['layers']}，未计入几何量算"
        )
    block_ratio = float((require_config_keys("thresholds").get("pending") or {})
                        .get("unclassified_block_ratio", 0.0))
    if geometric and unknown_ratio > block_ratio:
        alerts.append(
            f"未识别图层图元占比 {unknown_ratio:.0%}（阈值 {block_ratio:.0%}），"
            f"疑似未分层图纸；本次几何量算可能整体为零，请人工分层或确认按图层 "
            f"{unclassified['layers']} 计量"
        )

    return {
        "schema": SCHEMA,
        "file": os.path.basename(dxf_path),
        "scale": scale,
        "layer_roles": stats["layer_roles"],
        "block_table": block_table,
        "length_table": length_table,
        "area_table": area_table,
        "block_expansion": {
            "inserts_expanded": expanded_inserts,
            "entities_expanded": expanded_entities,
            "max_depth": max_depth,
        },
        "excluded": excluded,
        "unclassified": unclassified,
        "pending": pending,
        "alerts": alerts,
        "summary": {
            "block_types": len(block_table),
            "block_total": sum(b["quantity"] for b in block_table),
            "length_layers": len(length_table),
            "area_layers": len(area_table),
        },
    }

# ---------------------------------------------------------------- 入口
def main():
    ap = argparse.ArgumentParser(description="工程量量算（工作流步骤⑤）")
    ap.add_argument("drawing", help="DXF/DWG 图纸路径")
    ap.add_argument("--out", required=True, help="输出 quantities.json 路径")
    add_output_args(ap)
    args = ap.parse_args()
    out = Out.from_args(args)

    try:
        from convert_dwg import ensure_dxf
        dxf_path = ensure_dxf(args.drawing)
    except Exception as e:
        print(f"[ERROR] {e}", file=sys.stderr)
        sys.exit(2)

    result = measure_dxf(dxf_path)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    s = result["summary"]
    out.ok(
        "量算",
        args.out,
        f"{s['block_types']} 类构件 / {s['block_total']} 个",
        f"线长图层 {s['length_layers']}",
        f"面积图层 {s['area_layers']}",
    )

if __name__ == "__main__":
    main()
