#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
汇总输出脚本 —— 工作流步骤⑦汇总输出
用法:
    python aggregate.py <work目录> --out 工程量汇总统计.xlsx --report 分析报告.md
功能:
    1. 读取 work/ 下的 catalog.json、quantities.json、wbs.json
    2. 生成 Excel：分专业 sheet + 总汇总 sheet（统一表头/样式）
    3. 生成 Markdown 分析报告
依赖: openpyxl
"""
from __future__ import annotations
import argparse
import os
import sys
from datetime import datetime
from functools import partial

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cad_common import Out, add_output_args, classify_layer  # noqa: E402
from cad_common import xlsx_auto_width as _auto_width  # noqa: E402
from cad_common import xlsx_header  # noqa: E402
from report_model import load_report_model  # noqa: E402

# 汇总表表头需要换行，保持改造前行为
_style_header = partial(xlsx_header, wrap=True)


def generate_excel(work_dir: str, out_path: str):
    """生成汇总 Excel。"""
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment, Border, Side

    model = load_report_model(work_dir)
    catalog = model["catalog"]
    quantities = model["quantities"]
    wbs = model["wbs"]

    wb = Workbook()
    wb.remove(wb.active)
    thin = Side(style="thin", color="BFBFBF")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)
    body_align = Alignment(vertical="center", wrap_text=True)

    # --- Sheet 1: 图纸目录 ---
    ws = wb.create_sheet("图纸目录")
    headers = ["序号", "图号", "图名", "专业", "规格/比例", "备注"]
    ws.append(headers)
    _style_header(ws, len(headers))
    for i, item in enumerate(catalog.get("items", []), 1):
        ws.append([
            item.get("序号", i),
            item.get("图号", ""),
            item.get("图名", ""),
            item.get("专业", ""),
            item.get("规格", ""),
            item.get("备注", ""),
        ])
    for row in ws.iter_rows(min_row=2):
        for cell in row:
            cell.border = border
            cell.alignment = body_align
    _auto_width(ws)

    # --- Sheet 2-N: 分专业工程量 ---
    disc_stats = catalog.get("discipline_stats", {})
    block_table = quantities.get("block_table", [])
    length_table = quantities.get("length_table", [])
    area_table = quantities.get("area_table", [])

    # 按专业分组 block
    from collections import defaultdict
    disc_blocks = defaultdict(list)
    for b in block_table:
        layer = list(b.get("layers", {}).keys())[0] if b.get("layers") else ""
        disc = classify_layer(layer) or "其他"
        disc_blocks[disc].append(b)

    for disc, blocks in disc_blocks.items():
        ws = wb.create_sheet(f"{disc}工程量"[:31])
        headers = ["序号", "构件名称", "规格", "数量", "单位", "所在图层"]
        ws.append(headers)
        _style_header(ws, len(headers))
        for i, b in enumerate(blocks, 1):
            specs = b.get("specs", {})
            spec_str = "；".join(f"{k}×{v}" for k, v in specs.items() if k != "未标注")
            ws.append([
                i,
                b.get("block_name", ""),
                spec_str,
                b.get("quantity", 0),
                b.get("unit", "个"),
                "、".join(b.get("layers", {}).keys()),
            ])
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                cell.border = border
                cell.alignment = body_align
        _auto_width(ws)

    # --- 线长 & 面积 sheet ---
    if length_table:
        ws = wb.create_sheet("管线长度")
        headers = ["序号", "图层", "长度(m)", "单位"]
        ws.append(headers)
        _style_header(ws, len(headers))
        for i, l in enumerate(length_table, 1):
            ws.append([i, l.get("layer", ""), l.get("total_length_m", 0), "m"])
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                cell.border = border
                cell.alignment = body_align
        _auto_width(ws)

    if area_table:
        ws = wb.create_sheet("面积统计")
        headers = ["序号", "图层", "面积(m²)", "单位"]
        ws.append(headers)
        _style_header(ws, len(headers))
        for i, a in enumerate(area_table, 1):
            ws.append([i, a.get("layer", ""), a.get("total_area_m2", 0), "m²"])
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                cell.border = border
                cell.alignment = body_align
        _auto_width(ws)

    # --- 总汇总 sheet ---
    ws = wb.create_sheet("总汇总", 0)
    ws.merge_cells("A1:F1")
    title_cell = ws["A1"]
    title_cell.value = "工程量汇总统计表"
    title_cell.font = Font(bold=True, size=16, name="微软雅黑", color="1F4E79")
    title_cell.alignment = Alignment(horizontal="center", vertical="center")
    ws.row_dimensions[1].height = 30

    ws.append([])
    ws.append(["一、图纸概况"])
    ws.cell(row=ws.max_row, column=1).font = Font(bold=True, size=12, name="微软雅黑")
    ws.append(["图纸总数", catalog.get("total_sheets", 0), "", "", "", ""])
    ws.append(["涉及专业", "、".join(disc_stats.keys()), "", "", "", ""])
    for disc, count in disc_stats.items():
        ws.append([f"  {disc}", count, "张", "", "", ""])

    ws.append([])
    ws.append(["二、工程量汇总"])
    ws.cell(row=ws.max_row, column=1).font = Font(bold=True, size=12, name="微软雅黑")
    ws.append(["专业", "构件类型数", "构件总数", "管线图层数", "面积图层数", ""])
    _style_header(ws, 6)
    for disc, blocks in disc_blocks.items():
        ws.append([
            disc, len(blocks), sum(b.get("quantity", 0) for b in blocks),
            len(length_table), len(area_table), ""
        ])
    for row in ws.iter_rows(min_row=ws.max_row - len(disc_blocks) + 1, max_row=ws.max_row):
        for cell in row:
            cell.border = border

    # 数据缺口：量算阶段未计入几何的图元/待确认项必须出现在汇总表
    gaps = list(quantities.get("pending") or [])
    alerts = list(quantities.get("alerts") or [])
    unclassified = quantities.get("unclassified") or {}
    if gaps or alerts or unclassified.get("entity_count"):
        ws.append([])
        ws.append(["三、数据缺口（未计入量算，需人工确认）"])
        ws.cell(row=ws.max_row, column=1).font = Font(bold=True, size=12, name="微软雅黑")
        for alert in alerts:
            ws.append([f"⚠️ {alert}"])
        for item in gaps:
            ws.append([f"- {item}"])
        if unclassified.get("entity_count"):
            ws.append([f"未识别图层图元：{unclassified['entity_count']} 个 / "
                       f"图层 {unclassified.get('layers')}"])
    _auto_width(ws)

    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    wb.save(out_path)
    return out_path

def generate_report(work_dir: str, out_path: str) -> str:
    """生成 Markdown 分析报告。"""
    model = load_report_model(work_dir)
    catalog = model["catalog"]
    quantities = model["quantities"]
    wbs = model["wbs"]

    lines = []
    lines.append("# 图纸分析报告")
    lines.append("")
    lines.append(f"**生成时间**：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    lines.append(f"**划分标准**：GB 50300-2013《建筑工程施工质量验收统一标准》")
    lines.append("")

    # 一、图纸概况
    lines.append("## 一、图纸概况")
    lines.append("")
    lines.append(f"- **图纸总数**：{catalog.get('total_sheets', 0)} 张")
    lines.append(f"- **目录来源**：{catalog.get('source', '未知')}")
    disc_stats = catalog.get("discipline_stats", {})
    if disc_stats:
        lines.append(f"- **涉及专业**：{len(disc_stats)} 个")
        for disc, count in disc_stats.items():
            lines.append(f"  - {disc}：{count} 张")
    lines.append("")

    # 二、图纸目录
    lines.append("## 二、图纸目录")
    lines.append("")
    lines.append("| 序号 | 图号 | 图名 | 专业 | 规格 | 备注 |")
    lines.append("|---|---|---|---|---|---|")
    for item in catalog.get("items", []):
        lines.append(f"| {item.get('序号','')} | {item.get('图号','')} | {item.get('图名','')} | {item.get('专业','')} | {item.get('规格','')} | {item.get('备注','')} |")
    lines.append("")

    # 三、分专业工程量
    lines.append("## 三、分专业工程量")
    lines.append("")
    s = quantities.get("summary", {})
    lines.append(f"- 构件类型数：{s.get('block_types', 0)}")
    lines.append(f"- 构件总数：{s.get('block_total', 0)}")
    lines.append(f"- 线长图层数：{s.get('length_layers', 0)}")
    lines.append(f"- 面积图层数：{s.get('area_layers', 0)}")
    lines.append("")
    lines.append("### 构件明细（前 20 条）")
    lines.append("")
    lines.append("| 构件名称 | 数量 | 单位 | 规格 |")
    lines.append("|---|---|---|---|")
    for b in quantities.get("block_table", [])[:20]:
        specs = b.get("specs", {})
        spec_str = "；".join(f"{k}×{v}" for k, v in specs.items() if k != "未标注")
        lines.append(f"| {b.get('block_name','')} | {b.get('quantity',0)} | {b.get('unit','个')} | {spec_str} |")
    lines.append("")

    # 四、分部分项划分
    lines.append("## 四、分部分项划分（GB 50300）")
    lines.append("")
    divisions = wbs.get("divisions", {})
    for div, subs in divisions.items():
        lines.append(f"### {div}")
        lines.append("")
        for sub, items in subs.items():
            lines.append(f"- **{sub}**")
            for subitem, entries in items.items():
                lines.append(f"  - {subitem}：{len(entries)} 项")
        lines.append("")

    # 五、数据缺口
    gaps = list(quantities.get("pending") or [])
    alerts = list(quantities.get("alerts") or [])
    unclassified = quantities.get("unclassified") or {}
    if gaps or alerts or unclassified.get("entity_count"):
        lines.append("## 五、数据缺口（未计入量算）")
        lines.append("")
        for alert in alerts:
            lines.append(f"- ⚠️ **{alert}**")
        for item in gaps:
            lines.append(f"- {item}")
        if unclassified.get("entity_count"):
            lines.append(f"- 未识别图层图元：{unclassified['entity_count']} 个；"
                         f"图层 {unclassified.get('layers')}")
        lines.append("")

    # 六、结论与建议
    lines.append("## 六、结论与建议")
    lines.append("")
    lines.append(f"本套图纸共 {catalog.get('total_sheets', 0)} 张，涉及 {len(disc_stats)} 个专业，"
                 f"识别构件 {s.get('block_total', 0)} 个，"
                 f"分部分项划分覆盖 {wbs.get('division_count', 0)} 个分部。")
    if catalog.get("out_of_catalog_files"):
        lines.append(f"")
        lines.append(f"⚠️ 发现目录外文件：{catalog['out_of_catalog_files']}，建议核对是否漏登目录。")
    if gaps or alerts:
        lines.append(f"")
        lines.append("⚠️ 本次量算存在数据缺口，汇总值为已识别部分，报价前需补齐或人工确认。")
    lines.append("")

    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return out_path

# ---------------------------------------------------------------- 入口
def main():
    ap = argparse.ArgumentParser(description="汇总输出（工作流步骤⑦）")
    ap.add_argument("work_dir", help="work 目录路径（含 catalog.json/quantities.json/wbs.json）")
    ap.add_argument("--out", required=True, help="输出 Excel 路径")
    ap.add_argument("--report", help="可选：输出 Markdown 报告路径")
    add_output_args(ap)
    args = ap.parse_args()
    out = Out.from_args(args)

    excel_path = generate_excel(args.work_dir, args.out)
    out.ok("汇总", excel_path, "Excel")

    if args.report:
        report_path = generate_report(args.work_dir, args.report)
        out.ok("报告", report_path, "Markdown")

if __name__ == "__main__":
    main()
