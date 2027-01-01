# 普通书目校补与复用

[MolWeave 机理谱](https://github.com/JuuWaii/molweave) · MolWeave contributors · 许可见根目录 LICENSE 和 NOTICE。

本模块使用 Python 3.11 标准库和随项目提供的 `molweave.literature`。全部操作在内存中完成，无网络、文件或存储访问。服务层负责本机项目权限、联网授权、预览绑定、查重、保存和撤回。

[逐行核对署名](../../MANUAL.md#核对署名和文章号)时，来源编号与草稿非空行可不同。若按原刊把数字页码移成文章号，必须显式给出 `pages=""`，省略将沿用原值。两项并存也有效。服务核对同一原件与预览，署名诊断不进入普通副本。

## 接口

- `stored_view(reference)` 只比较已存普通候选的同 DOI 来源。`apply_stored(row, snapshot, index)` 将经服务端核实的单份来源、字段摘要与手工改动记入新副本，作者不能按位置拆分拼接。`check_stored(row)` 在导出与复用前核对该副本内部的一致性。实际流程见[本机校补](../../MANUAL.md#校补与本机复用)。

- `compare(reference, *, options)` 接收同一 DOI 的 Crossref 和用户选择的第二来源独立题录，`options` 的键为 `crossref` 和 `openalex`（默认）或 `europe_pmc`。欧洲记录还须核对精确查询的 DOI 与 MED/PMC 标识，副本保留 `options[].identity`。某来源缺失可传 `None`。结果包含原题录、两份独立字段、差异字段名和提示。遇到 DOI 或来源不一致会拒绝。作者姓名和排列顺序按来源保留，请对照原文判断。
- `make_record(fields, *, plan_id, reference=None, comparison=None, basis)` 手填或校补普通书目。新建至少提供 `title`、`authors`、`journal` 和 `date`。可补 `doi`、`volume`、`issue`、`pages`、`article_number`、`issn`、`document_type`、`language`、`keywords` 和 `classifications`。只允许校补普通未核实候选，已有 DOI 不可更换或清空。无 DOI 可离线校补。保存的 `curation` 含校补前字段、可用的比对结果及人工依据。
- `reuse_record(reference, *, plan_id)` 为目标方案生成独立记录，仅复制完整且可安全导出的公开题录字段与已知来源名。原项目 ID、搜索历史、网址、原文核验、分区、原用户备注及比对详情均不复制。旧记录只有年份时保留年精度。

作者、关键词和分类分别用字符串数组。日期可写 YYYY、YYYY-MM 或 YYYY-MM-DD。依据为单行文本，可填写出版物、页码和 DOI 编号。请勿填入网址、路径、联系方式或凭据。程序拒绝控制字符、常见标签注入和敏感格式，无法判断自由文本是否包含保密内容。

已存来源校补的 `bib-` 标识按本次快照生成，以免重复撤回。其他副本仍使用 `reference_key` 生成标识。查重口径保持一致。有 DOI 时按规范 DOI，无 DOI 时使用题名、首作者、刊名与年份。记录独立存入 `project.curated`，原题录不变。所有核验、收录及分区标记重置，须另行勾选才进入普通 RIS、ENW、CSL-JSON 或 ZIP。人工依据留在校补记录中，分享含书目记录的 ZIP 前请检查内容。

## 测试

在项目根目录运行 `python -m pytest -q tests/curation`。覆盖离线双源差异、作者顺序、日期精度、无 DOI 标识、历史记录清洗、内置公开题录复用、注入拦截和普通 RIS/ENW 导出。测试不调用真实在线服务。
