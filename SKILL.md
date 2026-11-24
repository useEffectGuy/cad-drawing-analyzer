---
name: 图智通
description: 图智通：DXF/DWG/PDF 图纸识别、目录与专业判定、工程量与分部分项、报告与审图问答。触发词：CAD/DXF/DWG/PDF、施工图、审图、算量、工程量、图纸问答。
---
# 图智通（CAD 图纸识别与工程量统计分析）

> **图智通 tuzhitong** —— "图"+"智"+"通"：看图、懂图、通图。

## 一、定位

面向**工程图纸识别与工程量统计分析**：十大分部（GB 50300-2013 附录 B）+ 消防专项；DXF/DWG/PDF 全格式，PDF 矢量直解、扫描兜底；Excel 分专业 sheet + 总汇总；百张以内批量。

## 二、场景路由（先查表，再执行）

```text
输入（DXF / DWG / PDF / 目录）
  └─ scripts/run_pipeline.py          ← 唯一编排入口
       ├─ standard：inventory → normalize → catalog → classify
       │              → measure / tables → wbs → labels → quantity_lines → aggregate
       └─ deep    ：inventory → normalize → inspect → cio
                      → space → process → material → rules（逐图执行，隔离单图失败）
```

**默认先跑主链路**，然后只读 `work/summary.json`；阶段缺项或需单点复算时，再查单步命令。

### 2.1 主链路

| 场景 | 命令 | 产出 |
|---|---|---|
| 读整套图 / 出工程量（默认） | `python scripts/run_pipeline.py <输入> --work work` | `summary.json`、`quantities.json`、`label_chains.json`、`quantity_lines.json`、Excel、Markdown |
| 语义深链：CIO/空间/工序/材料/审图 | 同上 `--profile deep` | 每张 DXF 分别生成 CIO、空间、工序、材料、L4 材料行与审图产物；单图失败不阻断其他图 |
| 两条链一次跑完 | 同上 `--profile all` | 以上全部 + `summary.json` |
| 流水线顺带出报告包（L4） | 同上追加 `--with-report` | `work/report_bundle/`（报告 + 概况 + 缺项 + 工程量 CSV + manifest），并登记到 `summary.json` |
| 断点续跑 / 强制重算 / 只跑指定阶段 | `--resume` / `--force` / `--only catalog,wbs` / `--skip tables` | 命中缓存的阶段显示 `skipped` |

### 2.2 单步命令（按需调用）

| 场景 | 命令 |
|---|---|
| 输入清点 | `python scripts/inspect_dxf.py --inventory <文件或目录...> --out work/inventory.json` |
| DWG→DXF / 探测 | `python scripts/cad_convert.py <图.dwg> --out <图.dxf>`；`cad_convert.py --detect` |
| PDF 通道 / 切片 | `python scripts/render_pdf.py <图.pdf> --detect-channel`；`--out work/pdf --tile --dpi 200` |
| 图纸目录识别 | `python scripts/extract_catalog.py <输入> --out work/catalog.json` |
| 图签 / 图框 | `python scripts/detect_titleblock.py <图.dxf> --out work/meta.json` |
| 专业分类 | `python scripts/classify_discipline.py work/catalog.json --out work/catalog_classified.json` |
| DXF 几何 | `python scripts/measure_dxf.py <图.dxf> --out work/quantities.json` |
| 比例校准 / 图层角色 | `python scripts/unit_scale.py <图.dxf> --out work/scale.json`；`entity_pool.py <图.dxf>` |
| PDF 表格 / 几何 | `python scripts/parse_tables.py <图.pdf> --out work/tables.json`；`measure_pdf.py <图.pdf> --out work/pdf_quantities.json` |
| 分部分项 WBS | `python scripts/map_wbs.py work/quantities.json --catalog work/catalog_classified.json --out work/wbs.json` |
| L2 语义标签链 | `python scripts/build_label_chain.py work --out work/label_chains.json` |
| L3 可追溯工程量行 | `python scripts/build_quantity_lines.py work --out work/quantity_lines.json` |
| 汇总出表 | `python scripts/aggregate.py work --out work/工程量汇总统计.xlsx --report work/分析报告.md` |
| CIO 契约 | `python scripts/cad_cio.py <图.dxf> --out work/<图名>_CIO.json --validate` |
| 空间 / 工序 / 材料 / 审图 | `cad_space.py <图.dxf> --out work`；`cad_process.py`、`cad_material.py`、`cad_rules.py` 使用 `<图名>_CIO.json --out work` |
| 图谱问答 | `cad_graph.py build <CIO> --out work/graph.json`；`cad_graph.py query work/graph.json --ask "..."` |
| 预览 / 对比 | `cad_render.py <图.dxf> --out preview.png`；`compare_revisions.py <旧.dxf> <新.dxf> --out work/diff.json` |
| 单图快速分析 | `python scripts/cad_analyze.py <图.dxf> --out <目录> --excel` |
| 全套交付 | `python scripts/doc_report.py <图.dxf> --out <目录> --format both --pdf` |
| 文档工具 | `doc_table.py`（create/read/edit）、`doc_word.py`（create/to-pdf）、`doc_convert.py <src> --to xlsx` |

DWG 无转换器时 `cad_convert --detect` 会打印安装指引，不硬解析 DWG 二进制。

### 2.3 可选模块：PPR 项目概况与报告

| 场景 | 命令 | 产出 |
|---|---|---|
| 抽项目概况 | `python modules/project_profile_report/src/profile_extractor.py work --out work/project_profile.json` | 概况 JSON（字段带 value/source/confidence） |
| 缺项检查 | `python modules/project_profile_report/src/missing_item_checker.py work/project_profile.json --out work/missing_items.json` | 缺项与低置信度清单 |
| 一键报告包 | `python modules/project_profile_report/src/report_assembler.py work --out work/report_bundle` | `project_report.md`、概况 JSON、缺项清单、工程量 CSV、manifest |

该模块通过 `scripts/report_model.py` 只读复用现有产物，不改工程量算法；多图材料保留 `materials_by_drawing` 原始边界，并在 `materials` 中汇总，不会用后一张图覆盖前一张图。开关位于 `modules/project_profile_report/config/module.yaml` 的 `enable_project_profile_report`；关闭时不产生报告文件。主链路加 `--with-report` 才在末尾自动组装报告包。

## 三、中间产物目录（每次任务在 workspace 生成）

```text
work/
├── inventory.json / catalog.json / catalog_classified.json
├── normalized/*.dxf
├── quantities.json                 # DXF/PDF 统一工程量汇总视图
├── tables.json / pdf_quantities.json / wbs.json
├── label_chains.json               # standard 默认生成的 L2 四级标签链
├── quantity_lines.json             # standard 默认生成的 L3 可追溯工程量行
├── <图名>_CIO.json、<图名>_空间识别数据.json
├── <图名>_CIO_工序识别数据.json、<图名>_CIO_材料识别数据.json
├── <图名>_CIO_材料行.json、<图名>_CIO_审图结果.json
├── 工程量汇总统计.xlsx / 分析报告.md
├── report_bundle/            # 可选：--with-report 生成的报告包（5 件）
├── summary.json              # 阶段状态 + 计数 + 交付物清单
└── .pipeline/manifest.json         # 输入与完整运行时签名，--resume 用
```

## 四、关键设计决策

### 1. 图纸目录优先原则
先检索"图纸目录"表格结构化解析 → catalog.json。目录与逐张识别结果互相校验。无目录时逐张检测图框补建。

### 2. PDF 双通道读取
- **矢量 PDF**：pdfplumber 直接提取文字/线条/表格，精度最高
- **扫描 PDF**：渲染成高清切片图 → 视觉模型读图，低置信度字段标注"待人工核对"，不得当作确定数据汇总
- **矢量几何量算**：pdfplumber 读取 `page.lines / page.rects / page.curves`；主流水线用 `--pdf-scale` 换算（1:100 传 100），扫描页自动跳过并标记。PDF 行保留来源文件、页码和比例，与 DXF 共同进入 `quantities.json`、WBS、L2/L3 和各报告；`pdf_quantities.json` 仅保存原始页级结果
- **混合文件**逐张判定，逐张选通道

### 3. 分部分项划分依据
GB 50300-2013 附录 B 十大分部为主线。映射数据在 `rules/gb50300_map.yaml`，脚本只查表，不在代码里维护副本。

### 4. 专业覆盖
五个核心专业：**建筑、结构、给排水、暖通、电气**；扩展专业 **智能建筑、建筑节能、电梯、消防** 的指引已补齐（`references/disciplines/`），消防另有专项规则库 `rules/fire_rules.yaml`。每个专业独立指引文件，按需加载。

### 5. 契约与缓存
- L0 图元/图纸索引、L1 感知、L2 标签链、L3 工程量行、L4 材料行分层校验；CIO 是 deep 的图元语义输入。
- 无权威 GB/T 50500 映射时 `project_code=null`；材料 `COUNT` 仅表示标注次数，净用量必须另有配合比、密度或理论重量依据。
- `--resume` 签名覆盖输入、全部运行时代码、配置、规则、知识库、Schema、可插拔模块和依赖文件，避免代码或规则变化后误用旧产物。

### 6. 多图与报告模型
- deep 六阶段逐张 DXF 执行，产物按图名隔离；多图阶段记录每张图状态，部分成功为 `degraded`。
- `report_model.py` 输出 `tzp.report_model/1.0`，standard Excel/Markdown、单图 Word/PDF/Excel 和 PPR 均通过该模型或适配器取数。
- 报告模型同时保留 `materials_by_drawing`、`material_lines_by_drawing` 与跨图 `materials` 汇总，材料证据不跨图覆盖。

### 7. 几何量算口径
- 带 bulge 的 LWPOLYLINE/POLYLINE 用 `ezdxf.path` 离散化后求面积，不把弧段拉直；HATCH 按环嵌套深度奇偶抵消，内岛（洞口）扣除；CIRCLE/ELLIPSE 计入线长，圆与全椭圆计入面积。
- MEASURABLE 层 INSERT 的块内图元递归展开参与线长/面积，深度上限 `geometry.block_expand_max_depth`；块内图层 0 继承插入层，展开量在 `block_expanded_m` / `block_expanded_m2` 单列。
- 嵌套块计数仍只取外层实例，但 `block_table[].nested` 标注子块与叶子图元数，提示构件可能被拆散。
- 未识别图层占比超 `pending.unclassified_block_ratio` 时输出阻断级 `alerts`，并随 `pending` 进入 L3 `data_gaps` 与汇总表「数据缺口」区。

## 五、参考文档索引

| 文件 | 何时读 |
|---|---|
| `references/formats.md` | DWG/PDF 打不开、依赖缺失、格式与版本兼容判断 |
| `references/catalog.md` | 目录表缺失、图框识别效果差 |
| `references/discipline-codes.md` | 专业误判、图号前缀规则 |
| `references/quantity-rules.md` | 算量口径、扣减争议 |
| `references/gb50300-division.md` | WBS 分部/子分部/分项层级核对 |
| `references/disciplines/architecture.md` | 建筑面积、装饰装修口径 |
| `references/disciplines/structure.md` | 混凝土/模板/砌体量取 |
| `references/disciplines/plumbing.md` | 给排水专业口径 |
| `references/disciplines/hvac.md` | 暖通专业口径 |
| `references/disciplines/electrical.md` | 电气专业口径 |
| `references/disciplines/intelligent-building.md` | 智能建筑（弱电）专业口径 |
| `references/disciplines/energy-efficiency.md` | 建筑节能专业口径 |
| `references/disciplines/elevator.md` | 电梯专业口径 |
| `references/disciplines/fire-protection.md` | 消防专业口径、消防系统与验收规范 |
| `references/reporting.md` | 改 Excel/报告模板结构 |
| `references/dxf_entities.md` | 新增 DXF 实体解析 |
| `references/analysis_dimensions.md` | 扩展分析维度与判断要点 |
| `schemas/cio_schema.json` | 改 CIO 字段或校验规则 |
| `schemas/{entity,perception_bundle,label_chain,quantity_line,material_line,drawing_index}.schema.json` | 改五层输出契约（L0→L4） |
| `config/units.yaml` | 改计量单位与小数位（代码内禁止硬编码换算） |
| `config/thresholds.yaml` | 改置信度、几何容差、洞口扣减阈值、待确认规则 |
| `config/deduction_priority.yaml` | 改构件扣减优先级（按地区/合同切换） |
| `config/disciplines.yaml` | 改专业注册、验收体系与清单专业归属 |
| `modules/project_profile_report/config/*.yaml` | 改 PPR 概况字段、专业扩展字段、报告章节与模块开关 |
| `scripts/contracts.py` | 统一加载/校验/版本戳入口；`--check` 做全量契约自检 |
| `scripts/report_model.py` | 调整报告数据装载、逐图 deep 产物或跨图材料汇总 |
| `knowledge/layer_standards/base.yaml` | 改图层角色判定（MEASURABLE/FRAME/ANNOTATION…） |
| `rules/discipline_dict.yaml` | 改专业词典与图层关键词 |
| `rules/gb50300_map.yaml` | 改 WBS 映射表 |
| `rules/{default_rules,process_rules,material_dict}.yaml` | 改审图/工序/材料规则 |
| `rules/fire_rules.yaml` | 改消防专项审图规则（净距/碰撞/重复图元等） |

## 六、注意事项

- **不要编造数据**。所有数字必须来自脚本实际解析结果，缺失就如实写"未提取到"。
- **大图纸控制输出量**。明细可能上万条，报告只展示前 N 条并注明"完整数据见 JSON"。
- **专业识别是概率判断**。置信度低于 50% 时提示可能是多专业综合图或图层命名不规范。
- **CIO 契约不可破坏**。任何模块输出都必须符合 `schemas/cio_schema.json`。
- **配置是唯一真相源**。单位换算、精度、置信度、扣减优先级只能从 `config/` 读取；脚本内出现魔法数字或内置阈值副本视为缺陷。改动后用 `python scripts/contracts.py --check` 自检。
- **中间产物必须带 `schema` 版本字段**。字段登记在 `scripts/contracts.py` 的 `INTERMEDIATE`，新增产物需同步登记。
