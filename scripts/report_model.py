#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""统一报告数据模型：加载 standard/deep 产物，供各报告渲染器只读复用。"""
from __future__ import annotations

import json
import os
from datetime import datetime

REPORT_MODEL_SCHEMA = "tzp.report_model/1.0"

_DEEP_SUFFIXES = {
    "_分析数据.json": "inspect",
    "_CIO.json": "cio",
    "_空间识别数据.json": "space",
    "_CIO_工序识别数据.json": "process",
    "_CIO_材料识别数据.json": "material",
    "_CIO_材料行.json": "material_lines",
    "_CIO_审图结果.json": "rules",
}


def _load_json(path: str) -> dict:
    if not os.path.isfile(path):
        return {}
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data if isinstance(data, dict) else {}


def _new_model(work_dir: str = "") -> dict:
    return {
        "schema": REPORT_MODEL_SCHEMA,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "work_dir": os.path.abspath(work_dir) if work_dir else "",
        "catalog": {},
        "quantities": {},
        "wbs": {},
        "label_chains": {},
        "quantity_lines": {},
        "materials": {},
        "materials_by_drawing": {},
        "material_lines_by_drawing": {},
        "drawings": [],
    }


def merge_materials(materials_by_drawing: dict) -> dict:
    """跨图汇总材料标注次数，同时保留 materials_by_drawing 原始证据边界。"""
    if not materials_by_drawing:
        return {}
    categories = {}
    raw_hits = 0
    for drawing, material in sorted(materials_by_drawing.items()):
        raw_hits += material.get("raw_hits", 0)
        for category, info in (material.get("by_category") or {}).items():
            target = categories.setdefault(category, {"count": 0, "specs": {}, "items": []})
            target["count"] += info.get("count", 0)
            for spec in info.get("specs") or []:
                name = spec.get("spec", "")
                target["specs"][name] = target["specs"].get(name, 0) + spec.get("count", 0)
            for item in info.get("items") or []:
                target["items"].append(dict(item, drawing=drawing))

    by_category = {}
    for category, info in categories.items():
        specs = sorted(info["specs"].items(), key=lambda row: (-row[1], row[0]))
        by_category[category] = {
            "count": info["count"],
            "specs": [{"spec": name, "count": count} for name, count in specs],
            "items": info["items"],
        }
    return {
        "schema": "tzp.material/1.0",
        "total_hits": sum(info["count"] for info in by_category.values()),
        "raw_hits": raw_hits,
        "category_count": len(by_category),
        "by_category": by_category,
        "source_drawings": sorted(materials_by_drawing),
    }


def load_report_model(work_dir: str) -> dict:
    """从 work/ 装载统一模型，不修改任何上游产物。"""
    model = _new_model(work_dir)
    work_dir = model["work_dir"]
    catalog = _load_json(os.path.join(work_dir, "catalog_classified.json"))
    model["catalog"] = catalog or _load_json(os.path.join(work_dir, "catalog.json"))
    for key, filename in (
            ("quantities", "quantities.json"),
            ("wbs", "wbs.json"),
            ("label_chains", "label_chains.json"),
            ("quantity_lines", "quantity_lines.json")):
        model[key] = _load_json(os.path.join(work_dir, filename))

    drawings = {}
    if os.path.isdir(work_dir):
        for filename in sorted(os.listdir(work_dir)):
            for suffix, key in _DEEP_SUFFIXES.items():
                if not filename.endswith(suffix):
                    continue
                base = filename[:-len(suffix)]
                data = _load_json(os.path.join(work_dir, filename))
                if data:
                    drawings.setdefault(base, {"base": base})[key] = data
                break

    model["drawings"] = [drawings[base] for base in sorted(drawings)]
    model["materials_by_drawing"] = {
        d["base"]: d["material"] for d in model["drawings"] if d.get("material")
    }
    model["material_lines_by_drawing"] = {
        d["base"]: d["material_lines"] for d in model["drawings"] if d.get("material_lines")
    }
    model["materials"] = merge_materials(model["materials_by_drawing"])
    return model


def report_model_from_deep(pipeline: dict) -> dict:
    """把单图 run_deep() 返回值适配到同一模型，保持原返回结构不变。"""
    model = _new_model(pipeline.get("work_dir", ""))
    base = pipeline.get("base", "")
    data = pipeline.get("data") or {}
    if data:
        drawing = dict(data, base=base)
        if not drawing.get("material_lines") and model["work_dir"]:
            drawing["material_lines"] = _load_json(os.path.join(
                model["work_dir"], f"{base}_CIO_材料行.json"))
        model["drawings"] = [drawing]
        if drawing.get("material"):
            model["materials_by_drawing"] = {base: drawing["material"]}
        if drawing.get("material_lines"):
            model["material_lines_by_drawing"] = {base: drawing["material_lines"]}
        model["materials"] = merge_materials(model["materials_by_drawing"])
    return model
