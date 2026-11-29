#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
图智通冒烟测试 —— 纯 stdlib unittest，无 pytest 依赖。

运行：
    python tests/smoke_test.py
    python -m unittest discover -s tests -p "smoke_test.py" -v

测试数据在临时目录现场生成（tests/fixtures/make_mini_dxf.py），不写入版本库。
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SCRIPTS = os.path.join(ROOT, "scripts")
PACKAGE_MODULES = os.path.join(ROOT, "modules", "project_profile_report")
MODULE_SRC = os.path.join(PACKAGE_MODULES, "src")
PACKAGE_SAMPLE = os.path.join(PACKAGE_MODULES, "tests", "sample_cases", "basic")
sys.path.insert(0, SCRIPTS)
sys.path.insert(0, MODULE_SRC)
sys.path.insert(0, os.path.join(HERE, "fixtures"))

from make_mini_dxf import build  # noqa: E402
from make_quantity_dxf import build as build_quantity  # noqa: E402


def run(script: str, *args) -> subprocess.CompletedProcess:
    cmd = [sys.executable, os.path.join(SCRIPTS, script)] + [str(a) for a in args]
    return subprocess.run(
        cmd, cwd=ROOT, capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=180,
    )


def load(path: str):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def build_vector_pdf(path: str) -> str:
    """构造真正的矢量 PDF（文字 > 20 字符 + 直线/矩形/填充曲线），用于 PDF 通道回归。

    matplotlib 预览 PDF 的文字会被转成字形轮廓，pdfplumber 只能读到个位数字符，
    会被判为扫描件；矢量通道必须用带文本层的 PDF 验证。
    """
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas

    c = canvas.Canvas(path, pagesize=A4)
    c.setFont("Helvetica", 10)
    c.drawString(40, 800, "Plan A3 1:100 No.JS-01 Structural Plan Sheet 3")
    c.line(40, 700, 540, 700)
    c.line(40, 650, 540, 650)
    c.rect(60, 400, 200, 150)
    c.rect(300, 400, 150, 120)
    p = c.beginPath()
    p.moveTo(100, 200)
    p.curveTo(150, 260, 250, 260, 300, 200)
    c.drawPath(p, stroke=1, fill=1)
    c.showPage()
    c.save()
    return path


class SmokeTest(unittest.TestCase):
    """44 条端到端断言：主链、深链、缓存、契约、PDF/多图、报告模型与几何量算。"""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="tzp_smoke_")
        cls.dxf = build(os.path.join(cls.tmp, "mini.dxf"))
        cls.work = os.path.join(cls.tmp, "work")
        os.makedirs(cls.work, exist_ok=True)

        cls.inventory_json = os.path.join(cls.work, "inventory.json")
        cls.catalog_json = os.path.join(cls.work, "catalog.json")
        cls.classified_json = os.path.join(cls.work, "catalog_classified.json")
        cls.quantity_json = os.path.join(cls.work, "quantities.json")
        cls.wbs_json = os.path.join(cls.work, "wbs.json")
        cls.excel = os.path.join(cls.work, "工程量汇总统计.xlsx")
        cls.report = os.path.join(cls.work, "分析报告.md")
        cls.pipeline_work = os.path.join(cls.tmp, "pipeline_work")
        cls.summary_json = os.path.join(cls.pipeline_work, "summary.json")
        cls.quantity_dxf = build_quantity(os.path.join(cls.tmp, "quantity.dxf"))
        cls.quantity_golden_json = os.path.join(cls.tmp, "quantity_golden_q.json")
        cls.pdf = os.path.join(cls.tmp, "mini_rendered.pdf")
        cls.vector_pdf = build_vector_pdf(os.path.join(cls.tmp, "vector.pdf"))

        cls._ok("cad_render.py", cls.dxf, "--out", cls.pdf)
        cls._ok("inspect_dxf.py", "--inventory", cls.tmp, "--out", cls.inventory_json)
        cls._ok("extract_catalog.py", cls.dxf, "--out", cls.catalog_json)
        cls._ok("classify_discipline.py", cls.catalog_json, "--out", cls.classified_json)
        cls._ok("measure_dxf.py", cls.dxf, "--out", cls.quantity_json)
        cls._ok("measure_dxf.py", cls.quantity_dxf, "--out", cls.quantity_golden_json)
        cls._ok("map_wbs.py", cls.quantity_json,
                "--catalog", cls.classified_json, "--out", cls.wbs_json)
        cls._ok("aggregate.py", cls.work, "--out", cls.excel, "--report", cls.report)
        cls._ok("run_pipeline.py", cls.dxf, "--work", cls.pipeline_work,
                "--profile", "standard", "--quiet")

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    @classmethod
    def _ok(cls, script, *args):
        result = run(script, *args)
        if result.returncode != 0:
            raise AssertionError(
                f"{script} 退出码 {result.returncode}\nSTDOUT:\n{result.stdout}\nSTDERR:\n{result.stderr}"
            )
        return result

    def test_01_inventory(self):
        data = load(self.inventory_json)
        self.assertGreaterEqual(data["total_files"], 1)

    def test_02_convert_detect(self):
        result = run("cad_convert.py", "--detect")
        self.assertIn(result.returncode, (0, 2), result.stderr)

    def test_03_catalog(self):
        data = load(self.catalog_json)
        self.assertTrue(data["items"])

    def test_04_classify(self):
        data = load(self.classified_json)
        self.assertTrue(data["items"])
        for item in data["items"]:
            self.assertIn("专业", item)

    def test_05_measure(self):
        data = load(self.quantity_json)
        self.assertGreater(data["summary"]["block_total"], 0)

    def test_06_wbs(self):
        data = load(self.wbs_json)
        self.assertGreater(data["division_count"], 0)

    def test_07_aggregate_excel(self):
        from openpyxl import load_workbook

        wb = load_workbook(self.excel)
        self.assertGreaterEqual(len(wb.sheetnames), 2)

    def test_08_pipeline(self):
        summary = load(self.summary_json)
        self.assertEqual(summary["failed"], [])

    # ---- Batch H 追加 6 条 ----

    def test_09_pipeline_resume(self):
        """二次 --resume 后所有已跑 stage 的 status == skipped"""
        w = os.path.join(self.tmp, "resume_work")
        self._ok("run_pipeline.py", self.dxf, "--work", w,
                 "--profile", "standard", "--quiet")
        self._ok("run_pipeline.py", self.dxf, "--work", w,
                 "--profile", "standard", "--resume", "--quiet")
        summary = load(os.path.join(w, "summary.json"))
        self.assertTrue(summary["stages"], "resume 后 summary 应有 stages")
        for e in summary["stages"]:
            self.assertEqual(
                e["status"], "skipped",
                f"{e['id']} resume 后应为 skipped，实际 {e['status']}")

    def test_10_pipeline_deep(self):
        """--profile deep 整条链 failed == []"""
        w = os.path.join(self.tmp, "deep_work")
        self._ok("run_pipeline.py", self.dxf, "--work", w,
                 "--profile", "deep", "--quiet")
        summary = load(os.path.join(w, "summary.json"))
        self.assertEqual(summary["failed"], [])

    def test_11_pipeline_quiet(self):
        """--quiet 时 stdout 只有 1 行（产物路径）"""
        w = os.path.join(self.tmp, "quiet_work")
        result = run("run_pipeline.py", self.dxf, "--work", w,
                     "--profile", "standard", "--quiet")
        self.assertEqual(result.returncode, 0, result.stderr)
        lines = [l for l in result.stdout.splitlines() if l.strip()]
        self.assertEqual(len(lines), 1,
                         f"--quiet 应只输出 1 行，实际 {len(lines)}:\n{result.stdout}")

    def test_12_measure_pdf_vector(self):
        """matplotlib 渲染 PDF 后 measure_pdf 能读取 page 统计"""
        pdf_json = os.path.join(self.tmp, "pdf_q.json")
        self._ok("measure_pdf.py", self.pdf, "--out", pdf_json)
        data = load(pdf_json)
        totals = data["totals"]
        self.assertEqual(totals["pages"], 1)
        self.assertGreaterEqual(totals["scanned_pages"], 0)
        self.assertGreaterEqual(totals["text_char_count"], 0)

    def test_13_yaml_missing(self):
        """rules/discipline_dict.yaml 缺失时 classify_discipline 抛错（非静默）"""
        yaml_path = os.path.join(ROOT, "rules", "discipline_dict.yaml")
        yaml_bak = yaml_path + ".bak"
        try:
            os.rename(yaml_path, yaml_bak)
            # 清掉 lru_cache（cad_common 加载时缓存）
            sys.path.insert(0, SCRIPTS)
            import cad_common as _cc
            if hasattr(_cc.load_discipline_dict, "cache_clear"):
                _cc.load_discipline_dict.cache_clear()
            result = run("classify_discipline.py",
                         self.catalog_json, "--out",
                         os.path.join(self.tmp, "should_fail.json"))
            self.assertNotEqual(
                result.returncode, 0,
                f"YAML 缺失时应抛错退出，实际 rc=0\nSTDOUT:{result.stdout}\nSTDERR:{result.stderr}")
        finally:
            if os.path.exists(yaml_bak):
                os.rename(yaml_bak, yaml_path)

    def test_14_markdown_yaml_consistency(self):
        """gb50300_map.yaml divisions.keys() 与 gb50300-division.md 分部集合相等"""
        yaml_path = os.path.join(ROOT, "rules", "gb50300_map.yaml")
        with open(yaml_path, encoding="utf-8") as f:
            y = yaml.safe_load(f)
        yaml_divisions = set(y["divisions"].keys())

        md_path = os.path.join(ROOT, "references", "gb50300-division.md")
        with open(md_path, encoding="utf-8") as f:
            md_text = f.read()
        # 表格格式：| 序号 | 分部工程 | 涵盖专业 |
        md_divisions = set(
            re.findall(r'^\|\s*\d+\s*\|\s*([^|]+?)\s*\|', md_text, re.MULTILINE)
        )
        self.assertEqual(
            yaml_divisions, md_divisions,
            f"YAML 分部 {sorted(yaml_divisions)} != MD 分部 {sorted(md_divisions)}")

    # ---- Phase 0/1 追加 6 条 ----

    def test_15_quantity_fixture_golden(self):
        """工程量测试图：回归基线逐项对齐金标准，面积通道不再静默归零"""
        data = load(self.quantity_golden_json)
        expected = load(os.path.join(HERE, "fixtures", "quantity_expected.json"))
        reg = expected["regression"]

        self.assertEqual(data["summary"], reg["summary"])
        self.assertEqual(
            {b["block_name"]: b["quantity"] for b in data["block_table"]},
            reg["block_counts"])
        self.assertEqual(
            {r["layer"]: r["total_length_m"] for r in data["length_table"]},
            reg["layer_length_m"])
        self.assertEqual(
            {r["layer"]: r["total_area_m2"] for r in data["area_table"]},
            reg["layer_area_m2"])

        target = expected["target"]
        wall_area = next(r["total_area_m2"] for r in data["area_table"]
                         if r["layer"] == "A-WALL")
        self.assertEqual(wall_area, target["room_area_m2"])
        pipe_len = next(r["total_length_m"] for r in data["length_table"]
                        if r["layer"] == "P-PIPE")
        self.assertEqual(pipe_len, target["pipe_length_m"])

    def test_16_contracts_check(self):
        """schemas/ 与 config/ 全量自检通过（含跨配置一致性）"""
        result = run("contracts.py", "--check")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("[OK]", result.stdout)

    def test_17_intermediate_schema_stamp(self):
        """每个中间产物必须携带 schema 版本字段"""
        cases = (
            (self.inventory_json, "tzp.inventory/1.0"),
            (self.catalog_json, "tzp.catalog/1.0"),
            (self.quantity_json, "tzp.quantities/1.0"),
            (self.wbs_json, "tzp.wbs/1.0"),
            (os.path.join(self.pipeline_work, "label_chains.json"), "tzp.label_chains/1.0"),
            (os.path.join(self.pipeline_work, "quantity_lines.json"), "tzp.quantity_lines/1.0"),
            (self.summary_json, "tzp.pipeline.summary/1.0"),
        )
        for path, expected in cases:
            self.assertEqual(load(path).get("schema"), expected,
                             f"{os.path.basename(path)} 缺少 schema={expected}")

    def test_18_config_semantics(self):
        """配置语义：扣减优先级闭合、洞口阈值两处一致、市政/园林不套 GB50300"""
        import contracts

        units = contracts.require_config_keys("units")
        self.assertEqual(units["length"]["output"], "m")
        self.assertEqual(units["precision"]["area_m2"], 3)

        th = contracts.require_config_keys("thresholds")
        dp = contracts.require_config_keys("deduction_priority")
        self.assertEqual(th["deduction"]["opening_min_area_m2"],
                         dp["opening_rule"]["min_area_m2"])
        self.assertEqual(dp["order"], ["基础", "柱", "梁", "墙", "板"])
        for member, rule in dp["rules"].items():
            for dep in rule.get("deduct") or []:
                self.assertGreater(dp["order"].index(dep), -1,
                                   f"{member}.deduct 引用了未登记构件 {dep}")

        disc = contracts.require_config_keys("disciplines")
        by_code = {d["code"]: d for d in disc["disciplines"]}
        self.assertEqual(len(by_code), len(disc["disciplines"]), "专业代码重复")
        self.assertEqual(by_code["MUNI"]["acceptance_standard"], "MUNICIPAL")
        self.assertEqual(by_code["LAND"]["acceptance_standard"], "LANDSCAPE")
        self.assertEqual(by_code["PLUMB"]["boq_profession"], "03")

    def test_19_contract_validation(self):
        """正式产物契约：合法样本通过，缺特征/非法来源级别/无证据被拒"""
        import contracts

        chain = {
            "discipline": {"code": "STRU", "name": "结构"},
            "unit_work": {"name": "主体结构工程"},
            "division": {"name": "主体结构", "gb50300_code": "03"},
            "subitem": {"name": "混凝土"},
            "boq": {"project_code": "010502001", "project_name": "矩形柱",
                    "feature_template": "混凝土强度等级:{grade}", "unit": "m3"},
            "acceptance_standard": "GB50300",
            "confidence": 0.9,
            "evidence": [{"type": "LAYER", "ref": "S-COLUMN"}],
        }
        line = {
            "line_id": "Q0001",
            "label_chain": chain,
            "project_code": "010502001",
            "name": "矩形柱",
            "feature": "C30；500×500",
            "unit": "m3",
            "quantity": 1.25,
            "source_level": "DIRECT",
            "evidence": [{"type": "ENTITY", "ref": "建施-01:E000123"}],
            "confidence": 1.0,
            "formula": "0.5×0.5×5.0",
        }
        self.assertEqual(contracts.validate(line, "quantity_line"), [])

        bad_level = dict(line, source_level="GUESS")
        self.assertTrue(contracts.validate(bad_level, "quantity_line"))
        no_evidence = dict(line, evidence=[])
        self.assertTrue(contracts.validate(no_evidence, "quantity_line"))
        empty_feature = dict(line, feature="")
        self.assertTrue(contracts.validate(empty_feature, "quantity_line"),
                        "项目特征不得为空串")

        entity = {"entity_id": "建施-01:E1", "dxf_type": "LWPOLYLINE",
                  "layer": "A-WALL", "layer_role": "MEASURABLE",
                  "bbox": [0, 0, 8000, 5000], "source": "VECTOR", "confidence": 1.0}
        self.assertEqual(contracts.validate(entity, "entity"), [])

        index = {
            "schema": "tzp.drawing_index/1.0",
            "sheets": [{"sheet_id": "建施-01", "frame_bbox": [0, 0, 42000, 29700],
                        "status": "OK", "scale_ratio": 100}],
            "units": {"drawing_unit": "mm", "factor_to_mm": 1.0,
                      "calibrated_by": "INSUNITS", "confidence": 1.0},
        }
        self.assertEqual(contracts.validate(index, "drawing_index"), [])
        bad_index = json.loads(json.dumps(index))
        bad_index["sheets"][0]["status"] = "DONE"
        self.assertTrue(contracts.validate(bad_index, "drawing_index"))

    def test_20_area_engine_deterministic(self):
        """闭合多段线与 HATCH 的面积必须算得出（防回归：曾静默归零）"""
        import ezdxf
        from measure_dxf import entity_area

        doc = ezdxf.new("R2010")
        msp = doc.modelspace()
        poly = msp.add_lwpolyline([(0, 0), (8000, 0), (8000, 5000), (0, 5000)],
                                  close=True)
        hatch = msp.add_hatch()
        hatch.paths.add_polyline_path([(0, 0), (4000, 0), (4000, 3000), (0, 3000)],
                                      is_closed=True)
        self.assertAlmostEqual(entity_area(poly), 40_000_000, places=3)
        self.assertAlmostEqual(entity_area(hatch), 12_000_000, places=3)

    # ---- Phase 2 追加 3 条 ----

    def test_21_unit_scale_calibration(self):
        """1:100 / A3 / INSUNITS=mm → MODEL_1_TO_1；无证据 → UNKNOWN + PENDING_ASSUMED"""
        import ezdxf

        from entity_pool import DXFEntityPool
        from unit_scale import calibrate

        result = calibrate(DXFEntityPool(self.quantity_dxf))
        expected = load(os.path.join(HERE, "fixtures", "quantity_expected.json"))
        for key, value in expected["regression"]["scale"].items():
            if key == "factor_to_mm":
                self.assertAlmostEqual(result[key], value, places=6)
            else:
                self.assertEqual(result[key], value, f"scale.{key} 不符")
        bbox = result["frame_bbox"]
        self.assertAlmostEqual(bbox[2] - bbox[0], 42000, places=3)
        self.assertAlmostEqual(bbox[3] - bbox[1], 29700, places=3)
        self.assertEqual(result["pending"], [])

        doc = ezdxf.new("R2010")
        doc.header["$INSUNITS"] = 0  # 无单位：必须按 mm 假定并标记 PENDING
        doc.modelspace().add_line((0, 0), (1000, 0),
                                  dxfattribs={"layer": "A-WALL"})
        path = os.path.join(self.tmp, "no_scale.dxf")
        doc.saveas(path)
        unknown = calibrate(path)
        self.assertEqual(unknown["geometry_state"], "UNKNOWN")
        self.assertEqual(unknown["status"], "PENDING_ASSUMED")
        self.assertEqual(unknown["factor_to_mm"], 1.0)
        self.assertTrue(unknown["pending"])

    def test_22_frame_not_measured(self):
        """图框只做比例校准依据，不得进入线长/面积量算"""
        data = load(self.quantity_golden_json)
        self.assertNotIn("A-FRAME", [r["layer"] for r in data["length_table"]])
        self.assertNotIn("A-FRAME", [r["layer"] for r in data["area_table"]])
        self.assertIn("A-FRAME", data["excluded"]["FRAME"]["layers"])
        self.assertEqual(data["layer_roles"]["A-FRAME"], "FRAME")
        self.assertEqual(data["layer_roles"]["A-WALL"], "MEASURABLE")
        self.assertEqual(data["scale"]["geometry_state"], "MODEL_1_TO_1")

    def test_23_unknown_layer_not_silently_dropped(self):
        """未识别图层必须进 unclassified 与 pending，不得静默丢弃或混入量算"""
        import ezdxf

        doc = ezdxf.new("R2010")
        doc.header["$INSUNITS"] = 4
        doc.layers.add("MYSTERY-LAYER")
        msp = doc.modelspace()
        msp.add_line((0, 0), (1000, 0), dxfattribs={"layer": "MYSTERY-LAYER"})
        msp.add_line((0, 0), (2000, 0), dxfattribs={"layer": "A-WALL"})
        path = os.path.join(self.tmp, "unknown_layer.dxf")
        doc.saveas(path)

        out = os.path.join(self.tmp, "unknown_layer_q.json")
        self._ok("measure_dxf.py", path, "--out", out)
        data = load(out)
        self.assertEqual(data["layer_roles"]["MYSTERY-LAYER"], "UNKNOWN")
        self.assertEqual([r["layer"] for r in data["length_table"]], ["A-WALL"])
        self.assertEqual(data["length_table"][0]["total_length_m"], 2.0)
        self.assertEqual(data["unclassified"]["entity_count"], 1)
        self.assertIn("MYSTERY-LAYER", data["unclassified"]["layers"])
        self.assertTrue(data["pending"])


    # ---- PPR 模块追加 3 条 ----

    def test_24_project_profile_extraction(self):
        """概况抽取：字段带 value/source/confidence，缺失为 null，未知来源低置信度"""
        from missing_item_checker import check_missing_items
        from profile_extractor import extract_project_profile

        profile = extract_project_profile(PACKAGE_SAMPLE)
        self.assertEqual(profile["schema"], "tzp.project_profile/1.0")
        self.assertTrue(profile["module"]["enabled"])

        common = profile["common"]
        self.assertEqual(common["project_name"]["value"], "滨河路综合楼建设工程")
        self.assertEqual(common["project_name"]["source"]["type"], "TITLE_BLOCK")
        self.assertAlmostEqual(common["project_name"]["confidence"], 0.9)
        self.assertEqual(common["design_stage"]["value"], "施工图设计")
        self.assertEqual(common["drawing_count"]["value"], "6 张")
        self.assertEqual(common["discipline_scope"]["value"], "建筑、结构、给排水、电气")
        self.assertIsNone(common["supervisor"]["value"])
        self.assertAlmostEqual(common["contract_amount"]["confidence"], 0.5)

        codes = [d["code"] for d in profile["detected_disciplines"]]
        self.assertEqual(codes, ["ARCH", "STRU", "PLUMB", "ELEC"])
        self.assertIn("arch_floor_count", profile["by_discipline"]["ARCH"]["fields"])
        self.assertEqual(
            profile["by_discipline"]["STRU"]["fields"]["stru_seismic"]["value"], "7 度")

        missing = check_missing_items(profile)
        self.assertEqual(missing["schema"], "tzp.missing_items/1.0")
        by_id = {item["field_id"]: item for item in missing["items"]}
        self.assertEqual(by_id["supervisor"]["status"], "MISSING")
        self.assertTrue(by_id["supervisor"]["needs_review"])
        self.assertEqual(by_id["contract_amount"]["status"], "LOW_CONFIDENCE")
        low_ids = [i["field_id"] for i in missing["items"]
                   if i["status"] == "LOW_CONFIDENCE"]
        self.assertEqual(low_ids, ["contract_amount"])

    def test_25_report_bundle(self):
        """报告组装：报告包文件齐全、章节与免责声明完整、原工程量未被修改"""
        from profile_extractor import extract_project_profile, load_work_sources
        from report_assembler import assemble_project_report

        quantities_path = os.path.join(PACKAGE_SAMPLE, "quantities.json")
        with open(quantities_path, "rb") as f:
            before = f.read()

        sources = load_work_sources(PACKAGE_SAMPLE)
        profile = extract_project_profile(sources)
        out_dir = os.path.join(self.tmp, "report_bundle")
        result = assemble_project_report(profile, sources, out_dir=out_dir)

        self.assertTrue(result["enabled"])
        names = sorted(os.path.basename(p) for p in result["files"])
        self.assertEqual(names, sorted([
            "project_report.md", "project_profile.json", "missing_items.json",
            "engineering_quantities.csv", "bundle_manifest.json"]))

        report_path = os.path.join(out_dir, "project_report.md")
        with open(report_path, "r", encoding="utf-8") as f:
            report = f.read()
        for keyword in ("报告摘要", "项目概况", "编制依据与图纸识别说明",
                        "工程量汇总与明细", "主要材料设备汇总",
                        "指标分析与异常提示", "缺项与复核清单", "附录",
                        "不替代正式预算", "需复核"):
            self.assertIn(keyword, report)

        with open(os.path.join(out_dir, "engineering_quantities.csv"),
                  "r", encoding="utf-8-sig") as f:
            self.assertTrue(f.readline().startswith("类别,名称,规格,数量,单位,来源"))

        manifest = load(os.path.join(out_dir, "bundle_manifest.json"))
        self.assertEqual(manifest["schema"], "tzp.report_bundle/1.0")
        self.assertEqual(len(manifest["files"]), 4)

        with open(quantities_path, "rb") as f:
            self.assertEqual(before, f.read(), "PPR 不得修改原有工程量结果")

    def test_26_project_profile_module_switch(self):
        """模块开关关闭：返回 enabled=False 且不创建任何文件"""
        from profile_extractor import extract_project_profile
        from report_assembler import assemble_project_report

        profile = extract_project_profile(PACKAGE_SAMPLE)
        out_dir = os.path.join(self.tmp, "disabled_bundle")
        result = assemble_project_report(
            profile, {"work_dir": PACKAGE_SAMPLE}, out_dir=out_dir,
            config={"enable_project_profile_report": False})
        self.assertFalse(result["enabled"])
        self.assertEqual(result["files"], [])
        self.assertFalse(os.path.exists(out_dir))

        off_profile = extract_project_profile(
            PACKAGE_SAMPLE, config={"enable_project_profile_report": False})
        self.assertFalse(off_profile["module"]["enabled"])
        self.assertEqual(off_profile["common"], {})


    def test_27_label_chain(self):
        """L2 标签链：每条链通过契约校验、带证据与置信度，且不改写 WBS/工程量"""
        from contracts import validate

        with open(self.quantity_json, "rb") as f:
            quantities_before = f.read()
        with open(self.wbs_json, "rb") as f:
            wbs_before = f.read()

        out = os.path.join(self.work, "label_chains.json")
        self._ok("build_label_chain.py", self.work, "--out", out)
        data = load(out)

        self.assertEqual(data["schema"], "tzp.label_chains/1.0")
        self.assertGreater(data["total"], 0)
        self.assertEqual(data["total"], len(data["items"]))
        for item in data["items"]:
            self.assertEqual(validate(item, "label_chain"), [])
            self.assertTrue(item["evidence"])
            self.assertTrue(item["unit_work"]["name"])
            self.assertGreaterEqual(item["confidence"], 0)
            self.assertLessEqual(item["confidence"], 1)
            if item["discipline"]["name"] != "未识别":
                self.assertNotEqual(item["discipline"]["code"], "UNKNOWN")

        with open(self.quantity_json, "rb") as f:
            self.assertEqual(quantities_before, f.read(), "标签链不得改写工程量")
        with open(self.wbs_json, "rb") as f:
            self.assertEqual(wbs_before, f.read(), "标签链不得改写 WBS")

    # ---- Phase 4 追加 2 条 ----

    def test_28_pipeline_with_report(self):
        """--with-report：流水线末尾生成 5 件报告包，并登记到 summary"""
        w = os.path.join(self.tmp, "report_work")
        self._ok("run_pipeline.py", self.dxf, "--work", w,
                 "--profile", "standard", "--with-report", "--quiet")

        summary = load(os.path.join(w, "summary.json"))
        self.assertEqual(summary["failed"], [])
        self.assertEqual(summary["report_bundle"]["status"], "ok")
        self.assertEqual(
            os.path.basename(summary["deliverables"]["report_bundle"]),
            "report_bundle")

        bundle_dir = os.path.join(w, "report_bundle")
        self.assertTrue(os.path.isdir(bundle_dir))
        self.assertEqual(sorted(os.listdir(bundle_dir)), sorted([
            "project_report.md", "project_profile.json", "missing_items.json",
            "engineering_quantities.csv", "bundle_manifest.json"]))

        with open(os.path.join(bundle_dir, "project_report.md"),
                  "r", encoding="utf-8") as f:
            report = f.read()
        self.assertIn("报告摘要", report)
        self.assertIn("不替代正式预算", report)

    def test_29_pipeline_default_no_report(self):
        """不带 --with-report：不生成 PPR，standard 契约交付物登记完整"""
        self.assertFalse(
            os.path.exists(os.path.join(self.pipeline_work, "report_bundle")),
            "默认流水线不得生成 report_bundle")

        summary = load(self.summary_json)
        self.assertNotIn("report_bundle", summary)
        self.assertNotIn("report_bundle", summary["deliverables"])
        self.assertEqual(
            sorted(summary["deliverables"]),
            ["catalog", "excel", "label_chains", "quantity_lines", "report"])
        for name in ("工程量汇总统计.xlsx", "分析报告.md", "catalog.json",
                     "label_chains.json", "quantity_lines.json"):
            self.assertTrue(
                os.path.isfile(os.path.join(self.pipeline_work, name)),
                f"既有交付物 {name} 不应缺失")


    # ---- 统一量算、多图与报告模型追加 8 条 ----

    def test_30_pdf_only_standard_pipeline(self):
        """PDF-only 几何量算进入 quantities/WBS/L2/L3/Excel/Markdown"""
        work = os.path.join(self.tmp, "pdf_only_work")
        self._ok("run_pipeline.py", self.vector_pdf, "--work", work,
                 "--profile", "standard", "--quiet")
        summary = load(os.path.join(work, "summary.json"))
        self.assertEqual(summary["failed"], [])
        quantities = load(os.path.join(work, "quantities.json"))
        rows = quantities["length_table"] + quantities["area_table"]
        self.assertTrue(rows)
        # 单 PDF 分支必须与 DXF/合并分支同构：缺口字段与来源摘要不得缺失
        for key in ("source_summary", "block_expansion", "pending", "alerts"):
            self.assertIn(key, quantities)
        self.assertEqual(quantities["pending"], [])
        self.assertEqual(quantities["alerts"], [])
        self.assertTrue(all(row.get("source") == "PDF_VECTOR" for row in rows))
        self.assertTrue(all(row.get("evidence", {}).get("pages") for row in rows))
        self.assertGreater(load(os.path.join(work, "wbs.json"))["division_count"], 0)
        self.assertGreater(load(os.path.join(work, "label_chains.json"))["total"], 0)
        self.assertGreater(load(os.path.join(work, "quantity_lines.json"))["total"], 0)
        for name in ("工程量汇总统计.xlsx", "分析报告.md"):
            self.assertTrue(os.path.isfile(os.path.join(work, name)))

    def test_31_mixed_dxf_pdf_quantities(self):
        """DXF/PDF 混合输入统一合并，PDF 证据不与 DXF 图层混合"""
        source = os.path.join(self.tmp, "mixed_input")
        os.makedirs(source, exist_ok=True)
        shutil.copyfile(self.dxf, os.path.join(source, "mixed.dxf"))
        shutil.copyfile(self.vector_pdf, os.path.join(source, "混合平面图.pdf"))
        work = os.path.join(self.tmp, "mixed_work")
        self._ok("run_pipeline.py", source, "--work", work,
                 "--profile", "standard", "--quiet")
        quantities = load(os.path.join(work, "quantities.json"))
        self.assertEqual(quantities["source_summary"]["files"], 2)
        pdf_rows = [row for row in quantities["length_table"] + quantities["area_table"]
                    if row.get("source") == "PDF_VECTOR"]
        self.assertTrue(pdf_rows)
        self.assertTrue(all(row.get("sources") for row in pdf_rows))
        self.assertTrue(os.path.isfile(os.path.join(work, "pdf_quantities.json")))

    def test_32_runtime_signature_tracks_all_inputs(self):
        """运行代码、配置、规则、Schema 与依赖变化都会改变缓存签名"""
        from run_pipeline import _runtime_signature

        root = os.path.join(self.tmp, "signature_root")
        paths = {}
        for folder, name in (("scripts", "a.py"), ("config", "a.yaml"),
                             ("rules", "a.yaml"), ("knowledge", "a.yaml"),
                             ("modules", "a.py"), ("schemas", "a.json")):
            folder_path = os.path.join(root, folder)
            os.makedirs(folder_path, exist_ok=True)
            path = os.path.join(folder_path, name)
            with open(path, "w", encoding="utf-8") as f:
                f.write("initial")
            paths[folder] = path
        requirements = os.path.join(root, "requirements.txt")
        with open(requirements, "w", encoding="utf-8") as f:
            f.write("ezdxf")
        paths["requirements"] = requirements

        previous = _runtime_signature(root)
        for key, path in paths.items():
            with open(path, "a", encoding="utf-8") as f:
                f.write("\nchanged")
            current = _runtime_signature(root)
            self.assertNotEqual(previous, current, f"{key} 变化未使缓存失效")
            previous = current

    def test_33_deep_multi_drawing_and_failure_isolation(self):
        """deep 六阶段逐图产出；单图 CIO 失败不影响其他图"""
        source = os.path.join(self.tmp, "multi_deep_input")
        first = build(os.path.join(source, "a.dxf"))
        build(os.path.join(source, "b.dxf"))
        work = os.path.join(self.tmp, "multi_deep_work")
        self._ok("run_pipeline.py", source, "--work", work,
                 "--profile", "deep", "--quiet")
        summary = load(os.path.join(work, "summary.json"))
        self.assertEqual(summary["failed"], [])
        self.assertFalse(any("仅处理首张" in w for w in summary["warnings"]))
        for base in ("a", "b"):
            for suffix in ("_分析数据.json", "_CIO.json", "_空间识别数据.json",
                           "_CIO_工序识别数据.json", "_CIO_材料识别数据.json",
                           "_CIO_材料行.json", "_CIO_审图结果.json"):
                self.assertTrue(os.path.isfile(os.path.join(work, base + suffix)),
                                base + suffix)

        from run_pipeline import Ctx, deep_cio
        bad = os.path.join(source, "bad.dxf")
        with open(bad, "w", encoding="utf-8") as f:
            f.write("not a dxf")
        isolated_work = os.path.join(self.tmp, "deep_failure_isolation")
        os.makedirs(isolated_work, exist_ok=True)
        ctx = Ctx(source, isolated_work)
        ctx.inv = {"items": [{"path": first, "format": "dxf"},
                             {"path": bad, "format": "dxf"}]}
        result = deep_cio(ctx)
        self.assertEqual(result["status"], "degraded")
        statuses = sorted(item["status"] for item in result["data"]["items"])
        self.assertEqual(statuses, ["failed", "ok"])
        self.assertTrue(os.path.isfile(os.path.join(isolated_work, "a_CIO.json")))

    def test_34_l3_l4_contract_validation(self):
        """L3 清单编码可为 null；L4 标注计数与净用量明确区分"""
        from cad_material import build_material_lines
        from contracts import validate

        bundle = load(os.path.join(self.pipeline_work, "quantity_lines.json"))
        self.assertGreater(bundle["total"], 0)
        for item in bundle["items"]:
            self.assertEqual(validate(item, "quantity_line"), [])
            self.assertIsNone(item["project_code"])
            self.assertTrue(item["evidence"])

        material = {"by_category": {"混凝土": {
            "count": 1,
            "specs": [{"spec": "C30", "count": 1}],
            "items": [{"entity_id": "E1", "matched_text": "C30"}],
        }}}
        cio = {"project_meta": {"source_file": "sample.dxf"}}
        lines = build_material_lines(material, cio)
        self.assertEqual(lines["schema"], "tzp.material_lines/1.0")
        self.assertEqual(lines["items"][0]["basis"], "COUNT")
        self.assertEqual(lines["items"][0]["unit"], "个")
        self.assertIn("不等同于材料净用量", lines["items"][0]["notes"][0])
        self.assertEqual(validate(lines["items"][0], "material_line"), [])

    def test_35_report_model_aggregates_multi_drawing_materials(self):
        """统一报告模型保留逐图材料，并向 PPR 提供跨图汇总"""
        from profile_extractor import load_work_sources
        from report_model import load_report_model

        work = os.path.join(self.tmp, "report_model_work")
        os.makedirs(work, exist_ok=True)
        for base, count in (("a", 1), ("b", 2)):
            material = {
                "schema": "tzp.material/1.0", "total_hits": count, "raw_hits": count,
                "category_count": 1,
                "by_category": {"混凝土": {
                    "count": count, "specs": [{"spec": "C30", "count": count}],
                    "items": [{"entity_id": base, "matched_text": "C30"}],
                }},
            }
            with open(os.path.join(work, f"{base}_CIO_材料识别数据.json"),
                      "w", encoding="utf-8") as f:
                json.dump(material, f, ensure_ascii=False)
            with open(os.path.join(work, f"{base}_CIO_材料行.json"),
                      "w", encoding="utf-8") as f:
                json.dump({"schema": "tzp.material_lines/1.0", "items": []}, f)

        model = load_report_model(work)
        self.assertEqual(model["schema"], "tzp.report_model/1.0")
        self.assertEqual(sorted(model["materials_by_drawing"]), ["a", "b"])
        self.assertEqual(model["materials"]["total_hits"], 3)
        self.assertEqual(model["materials"]["by_category"]["混凝土"]["specs"][0]["count"], 3)
        self.assertEqual(len(model["material_lines_by_drawing"]), 2)
        sources = load_work_sources(work)
        self.assertEqual(sources["materials"]["total_hits"], 3)
        self.assertEqual(sources["report_model"]["schema"], "tzp.report_model/1.0")

    def test_36_doc_renderers_consume_report_model(self):
        """Word/Excel 深链报告通过同一模型适配层生成"""
        from doc_report import build_excel_report, build_word_report
        from openpyxl import load_workbook

        material = {"total_hits": 1, "category_count": 1, "by_category": {
            "混凝土": {"count": 1, "specs": [{"spec": "C30", "count": 1}], "items": []}
        }}
        pipeline = {"base": "sample", "data": {"material": material}}
        word = os.path.join(self.tmp, "model_report.docx")
        excel = os.path.join(self.tmp, "model_report.xlsx")
        build_word_report(pipeline, word)
        build_excel_report(pipeline, excel)
        self.assertTrue(os.path.getsize(word) > 0)
        wb = load_workbook(excel)
        self.assertIn("材料清单", wb.sheetnames)
        self.assertEqual(wb["材料清单"]["A2"].value, "混凝土")

    def test_37_quantity_lines_do_not_truncate_anchors(self):
        """同一标签链超过 10 个量算锚点时，L3 仍逐条完整生成"""
        from build_label_chain import build_label_chains
        from build_quantity_lines import build_quantity_lines

        work = os.path.join(self.tmp, "anchors_work")
        os.makedirs(work, exist_ok=True)
        entries = [{"名称": f"墙面{i}", "数量": 1, "单位": "m²",
                    "图层": "A-WALL", "规格": {}, "来源": ["a.dxf"], "证据": None}
                   for i in range(12)]
        wbs = {"schema": "tzp.wbs/1.0", "standard": "GB 50300-2013",
               "divisions": {"建筑装饰装修": {"抹灰": {"一般抹灰": entries}}}}
        with open(os.path.join(work, "wbs.json"), "w", encoding="utf-8") as f:
            json.dump(wbs, f, ensure_ascii=False)
        labels = build_label_chains(work)
        with open(os.path.join(work, "label_chains.json"), "w", encoding="utf-8") as f:
            json.dump(labels, f, ensure_ascii=False)
        lines = build_quantity_lines(work)
        self.assertEqual(len(labels["items"][0]["anchors"]), 12)
        self.assertEqual(lines["total"], 12)
        self.assertEqual(len({item["line_id"] for item in lines["items"]}), 12)

    # ---- 图纸识别质量专项（漏看/错看）追加 7 条 ----

    def test_38_bulge_polyline_area(self):
        """带弧段（bulge）多段线按离散化求面积，不再把弧拉直"""
        import ezdxf
        from measure_dxf import entity_area

        doc = ezdxf.new("R2010")
        msp = doc.modelspace()
        bulged = msp.add_lwpolyline(
            [(0, 0), (1000, 0), (1000, 1000, 1.0), (0, 1000)],
            format="xyb", close=True)
        area = entity_area(bulged)
        # 1000×1000 方形一条边换成半圆：面积变化量约为 π·500²/2
        self.assertLess(abs(abs(area - 1_000_000) - math.pi * 500 ** 2 / 2), 1000,
                        f"弧段面积偏差异常：{area}")
        straight = msp.add_lwpolyline(
            [(0, 0), (1000, 0), (1000, 1000), (0, 1000)], close=True)
        self.assertAlmostEqual(entity_area(straight), 1_000_000, places=3)

    def test_39_hatch_hole_area(self):
        """HATCH 内岛（洞口）从面积中扣除，不再把洞加进去"""
        import ezdxf
        from measure_dxf import entity_area

        doc = ezdxf.new("R2010")
        hatch = doc.modelspace().add_hatch()
        hatch.paths.add_polyline_path(
            [(0, 0), (10000, 0), (10000, 10000), (0, 10000)], is_closed=True)
        hatch.paths.add_polyline_path(
            [(4000, 4000), (6000, 4000), (6000, 6000), (4000, 6000)], is_closed=True)
        self.assertAlmostEqual(entity_area(hatch), 96_000_000, delta=1000)

    def test_40_block_internal_geometry_measured(self):
        """MEASURABLE 层块内图元参与线长统计，块内图层 0 继承插入层"""
        import ezdxf
        from measure_dxf import measure_dxf

        doc = ezdxf.new("R2010")
        doc.header["$INSUNITS"] = 4
        msp = doc.modelspace()
        blk = doc.blocks.new("PIPE_SEG")
        blk.add_line((0, 0), (10000, 0))
        msp.add_blockref("PIPE_SEG", (0, 0), dxfattribs={"layer": "P-PIPE"})
        msp.add_line((0, 5000), (10000, 5000), dxfattribs={"layer": "P-PIPE"})
        path = os.path.join(self.tmp, "block_geometry.dxf")
        doc.saveas(path)

        data = measure_dxf(path)
        pipe = next(r for r in data["length_table"] if r["layer"] == "P-PIPE")
        self.assertEqual(pipe["total_length_m"], 20.0)
        self.assertEqual(pipe["block_expanded_m"], 10.0)
        self.assertEqual(data["block_expansion"]["entities_expanded"], 1)

    def test_41_ellipse_length_and_area(self):
        """椭圆参与线长统计；全椭圆计入面积，椭圆弧不计"""
        import ezdxf
        from measure_dxf import measure_dxf

        doc = ezdxf.new("R2010")
        doc.header["$INSUNITS"] = 4
        msp = doc.modelspace()
        msp.add_ellipse((0, 0), major_axis=(5000, 0, 0), ratio=0.5,
                        dxfattribs={"layer": "A-WALL"})
        msp.add_ellipse((0, 0), major_axis=(5000, 0, 0), ratio=0.5,
                        start_param=0, end_param=math.pi / 2,
                        dxfattribs={"layer": "A-WALL"})
        path = os.path.join(self.tmp, "ellipse.dxf")
        doc.saveas(path)

        data = measure_dxf(path)
        length = next(r for r in data["length_table"] if r["layer"] == "A-WALL")
        self.assertGreater(length["total_length_m"], 24.0)
        area = next(r for r in data["area_table"] if r["layer"] == "A-WALL")
        self.assertAlmostEqual(area["total_area_m2"], round(math.pi * 5000 * 2500 / 1e6, 2),
                               places=2, msg="仅全椭圆计入面积")

    def test_42_catalog_compact_rows_and_out_of_catalog_fuzzy(self):
        """紧凑目录不并行；单字专业前缀可识别；详图N 不误当图号；文件名按图名匹配"""
        import ezdxf

        from extract_catalog import DRAWING_NO_PATTERN, extract_catalog

        self.assertIsNotNone(DRAWING_NO_PATTERN.fullmatch("水-1"))
        self.assertIsNotNone(DRAWING_NO_PATTERN.fullmatch("建施-01"))
        self.assertIsNone(DRAWING_NO_PATTERN.fullmatch("节点详图3"))

        doc = ezdxf.new("R2010")
        msp = doc.modelspace()
        rows = [
            (3060, ["图纸目录", "序号", "图号", "图名", "规格"]),
            (3000, ["", "1", "水-1", "一层平面图", "1:100"]),
            (2940, ["", "2", "电-1", "照明平面图", "1:100"]),
            (2880, ["", "3", "建施-01", "门窗详图", "1:100"]),
        ]
        for y, cells in rows:
            for x, text in zip((1000, 1600, 2200, 3000, 4000), cells):
                if text:
                    msp.add_text(text, height=60, dxfattribs={"insert": (x, y)})
        path = os.path.join(self.tmp, "一层平面图.dxf")
        doc.saveas(path)

        catalog = extract_catalog(path)
        self.assertEqual(catalog["total_sheets"], 3, "行距 60 的紧凑目录不得并行丢行")
        self.assertEqual({e["图号"] for e in catalog["items"]},
                         {"水-1", "电-1", "建施-01"})
        self.assertEqual(catalog["out_of_catalog_files"], [],
                         "文件名与图名一致时不应报目录外")

    def test_43_data_gaps_reach_quantity_lines_and_reports(self):
        """图层 0 图纸触发阻断提示，pending/缺口进入 L3、Excel 与 Markdown"""
        import ezdxf

        doc = ezdxf.new("R2010")
        doc.header["$INSUNITS"] = 4
        msp = doc.modelspace()
        msp.add_line((0, 0), (3000, 0))
        msp.add_line((0, 1000), (3000, 1000))
        source = os.path.join(self.tmp, "layer0_input")
        os.makedirs(source, exist_ok=True)
        doc.saveas(os.path.join(source, "未分层.dxf"))

        work = os.path.join(self.tmp, "layer0_work")
        self._ok("run_pipeline.py", source, "--work", work,
                 "--profile", "standard", "--quiet")
        quantities = load(os.path.join(work, "quantities.json"))
        self.assertTrue(quantities["alerts"], "未分层图纸应产生阻断级提示")
        self.assertGreaterEqual(quantities["unclassified"]["ratio"], 1.0)

        lines = load(os.path.join(work, "quantity_lines.json"))
        self.assertTrue(lines.get("data_gaps"), "L3 必须携带量算缺口")

        with open(os.path.join(work, "分析报告.md"), encoding="utf-8") as f:
            report = f.read()
        self.assertIn("数据缺口", report)

        summary = load(os.path.join(work, "summary.json"))
        self.assertTrue(any("未识别图层" in w for w in summary["warnings"]))

    def test_44_nested_block_marked(self):
        """嵌套块在 block_table 中标注子块，交人工确认构件拆分"""
        import ezdxf
        from measure_dxf import measure_dxf

        doc = ezdxf.new("R2010")
        doc.header["$INSUNITS"] = 4
        msp = doc.modelspace()
        single = doc.blocks.new("单门")
        single.add_line((0, 0), (0, 900))
        double = doc.blocks.new("双门")
        double.add_blockref("单门", (0, 0))
        double.add_blockref("单门", (1000, 0))
        msp.add_blockref("双门", (0, 0), dxfattribs={"layer": "A-DOOR"})
        msp.add_blockref("单门", (0, 0), dxfattribs={"layer": "A-DOOR"})
        path = os.path.join(self.tmp, "nested_block.dxf")
        doc.saveas(path)

        data = measure_dxf(path)
        entry = next(b for b in data["block_table"] if b["block_name"] == "双门")
        self.assertEqual(entry["nested"]["child_blocks"], {"单门": 2})
        self.assertNotIn("nested", next(b for b in data["block_table"]
                                        if b["block_name"] == "单门"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
