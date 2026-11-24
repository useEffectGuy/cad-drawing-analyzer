#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""由 L2 标签链及其量算锚点生成、校验 L3 可追溯工程量行。"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cad_common import Out, add_output_args  # noqa: E402
from contracts import stamp, validate  # noqa: E402

BUNDLE_SCHEMA = "tzp.quantity_lines/1.0"


def _load_json(path: str) -> dict:
    if not os.path.isfile(path):
        return {}
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _feature(anchor: dict) -> str:
    spec = anchor.get("spec")
    if isinstance(spec, dict) and spec:
        return "；".join(str(k) for k in spec if str(k).strip()) or "待确认"
    if spec:
        return str(spec)
    if anchor.get("layer"):
        return f"图层：{anchor['layer']}"
    return "待确认"


def _evidence(anchor: dict) -> list:
    evidence = []
    layer = anchor.get("layer") or None
    raw = anchor.get("evidence")
    source_file = ""
    if isinstance(raw, dict) and raw.get("source_file"):
        source_file = str(raw["source_file"])
        pages = raw.get("pages") or []
        suffix = f"#pages={','.join(str(p) for p in pages)}" if pages else ""
        evidence.append({
            "type": "SHEET", "ref": source_file + suffix,
            "drawing_no": os.path.basename(source_file), "layer": layer,
        })
    sources = anchor.get("sources") or []
    if isinstance(sources, str):
        sources = [sources]
    for source in sources:
        source = str(source)
        if not source or source == source_file:
            continue
        evidence.append({
            "type": "SHEET", "ref": source,
            "drawing_no": os.path.basename(source), "layer": layer,
        })
    return evidence


def _data_gaps(work_dir: str) -> dict:
    """把量算阶段的 pending/alerts/unclassified 带入 L3，避免缺量在汇总层静默。"""
    quantities = _load_json(os.path.join(work_dir, "quantities.json"))
    gaps = {
        "pending": list(quantities.get("pending") or []),
        "alerts": list(quantities.get("alerts") or []),
        "unclassified": quantities.get("unclassified") or {},
    }
    has_gap = bool(gaps["pending"] or gaps["alerts"]
                   or (gaps["unclassified"] or {}).get("entity_count"))
    return gaps if has_gap else {}


def build_quantity_lines(work_dir: str) -> dict:
    labels = _load_json(os.path.join(work_dir, "label_chains.json"))
    if not labels:
        raise RuntimeError(f"缺少 label_chains.json：{work_dir}")

    items = []
    review_required = []
    for chain in labels["items"]:
        embedded_chain = {k: v for k, v in chain.items() if k != "anchors"}
        boq = chain.get("boq") or {}
        project_code = boq.get("project_code")
        for anchor in chain.get("anchors") or []:
            evidence = _evidence(anchor)
            line_id = f"Q{len(items) + 1:06d}"
            notes = []
            if not project_code:
                notes.append("无权威 GB/T 50500 编码映射，组价前需复核")
                review_required.append(line_id)
            item = {
                "line_id": line_id,
                "label_chain": embedded_chain,
                "project_code": project_code,
                "name": anchor.get("name") or chain["subitem"]["name"] or "未命名工程量",
                "feature": _feature(anchor),
                "unit": anchor.get("unit") or "项",
                "quantity": anchor.get("quantity", 0),
                "source_level": "DIRECT" if evidence else "PENDING",
                "evidence": evidence,
                "confidence": chain.get("confidence", 0.0),
                "drawing_no": (evidence[0].get("drawing_no") if evidence else None),
                "notes": notes,
            }
            errors = validate(item, "quantity_line")
            if errors:
                raise RuntimeError(f"工程量行契约校验失败（{line_id}）：" + "；".join(errors[:3]))
            items.append(item)

    bundle = {
        "schema": BUNDLE_SCHEMA,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "source": {"work_dir": os.path.abspath(work_dir)},
        "total": len(items),
        "review_required": review_required,
        "items": items,
    }
    gaps = _data_gaps(work_dir)
    if gaps:
        bundle["data_gaps"] = gaps
    return stamp(bundle, "quantity_lines")


def main():
    ap = argparse.ArgumentParser(description="L3 可追溯工程量行构建")
    ap.add_argument("work_dir", help="work 目录（含 label_chains.json）")
    ap.add_argument("--out", default=None, help="输出 quantity_lines.json 路径")
    add_output_args(ap)
    args = ap.parse_args()
    out = Out.from_args(args)

    bundle = build_quantity_lines(args.work_dir)
    path = args.out or os.path.join(args.work_dir, "quantity_lines.json")
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(bundle, f, ensure_ascii=False, indent=2)
    out.ok("工程量行", path, f"{bundle['total']} 条",
           f"待复核编码 {len(bundle['review_required'])} 条")


if __name__ == "__main__":
    main()
