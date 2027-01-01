# 本地题录导入

适用于用户有权使用的知网、万方、维普等平台导出文本。解析只用 Python 3.11 标准库，不访问外部网站，不执行题录内容，也不读取附件、原始路径、账户或密钥。

## 在工作台中试用

1. 选定分析方案，在文献区选择本地导入。一次使用一种格式，可选文件或粘贴文本。文件建议用 UTF-8 或 GB18030。先检查预览中的姓名与刊名，乱码时请转换为 UTF-8 再试。
2. 可粘贴下面的**虚构格式示例**。示例无 DOI，仅用于测试。选择自动识别或 RefWorks，核实来源与导入权限后在本机合并。

   ```text
   RT Journal Article
   A1 甲某;乙某
   T1 题录导入练习，请勿引用
   JF 示例刊物
   YR 1998
   OP 5-8
   K1 材料;结构
   ```

3. 核对原序号、行号、来源和各字段。按题名、作者、刊名或 DOI 查找。翻页和筛选会保留勾选，“只选筛选结果”会改为选择当前筛选命中的全部可导入项，含其他页。“全选可导入”会选中整批可用条目。
4. 改动勾选后点“核对所选”，查看预计新增与重复或合并数。重复提示参照整批，实际新增以所选集合为准。确认导入后，再到一般文库勾选并保存普通书目，可下载 RIS、EndNote 标签文件或 CSL-JSON。未提供的 DOI 保持为空，只有年份时保留年份。

题录中的中文姓名如有空格或相邻短片段，会提示核对分隔和次序。不会自行拼接、反转或翻译姓名。页码字段里的单个数字有可能是单页或文章号，按原字段保留，明确标注的文章号另列。没有提示也要以原刊为准。导入不会自动勾选、核验或授予严格引用资格。

### 核对原交付与修改版

无需项目，可从[核对两份书目](../../MANUAL.md#核对两份书目)进入。`bib_files.process` 对两边分别调用 `delivery.read` 并复用 `bib_return.compare` 的分组逻辑。文件模式保留两边的原行和序号，单列可配对 DOI 的相对换序。`handoff.exercise` 按三种格式生成同一对虚构书目。`handoff.html` 仅接收脱敏摘要，静态展示位置、状态与差异类型。不把用户内容放进练习、日志或下载。

### 只核对交付书目

要检查同事整理后的副本，可直接选原项目的普通书目或正式参考文献，按[核对交付书目](../../MANUAL.md#核对交付书目)操作。`delivery.read` 为只读对照保留每个位置和异常，限 RIS、EndNote Tagged 和 CSL-JSON。标签署名一行一位，RIS 要求结束标记，单独 DOI 字段不可由链接代填。`molweave.bib_return` 在内存中按当前勾选和同格式真实导出重建基准。副本、核对结果及用户筛选均不写入项目。

### 从机理谱导出后再导入

在 RIS 和 EndNote 标签文件中，单独一行的关键词 `MolWeave 普通书目` 或 `MolWeave 待核实候选` 标明这份文件来自哪一类清单。重新导入时，机理谱会保留每行作者的完整姓名，把清单标签与论文主题词分开。标签不占用 100 个主题词的名额，也不赋予引用资格。早期版本重复写入的标签会在再次导出时清理，只保留当前清单对应的一个标签。原题录和已保存的项目不变。

## Web of Science 核心合集

`format="wos"` 支持有权使用的 Plain Text 全记录的期刊子集。参看 [Clarivate 标记列表导出说明](https://webofscience.zendesk.com/hc/en-us/articles/20135824927505-Saving-and-Exporting-Marked-Lists) 与[字段标签帮助存档](https://www.bibliometrix.org/documents/Field_Tags_bibliometrix.pdf)。教学示例及单元测试均为自写虚构题录，不分发数据库内容。可用[工作台步骤](../../MANUAL.md#导入-web-of-science-纯文本)离线练习。

- 识别 `FN Clarivate Web of Science` 等已知文件头、`VR 1.0`、成对 `PT … ER`、一次终止 `EF`。接受 LF、CRLF 或 CR。字段续行缩进三个半角空格。标签错位、缺失终止、制表符、拼接或超限整批拒绝。文件最多 800 万字节，正文最多 200 万字符、500 条（含跳过项），每条纳入解析的题录字段和续行合计不超过 2,048 行。
- 每条要求 `PT J`，`DT` 限 Article 或 Review，可后接 `; Early Access`。要求 `TI`、`SO` 和独立有效的 `PY`。折行处一般用空格连接，两边都是汉字时直接连接。只给年精度，不用 `PD`、`EA/EY`、`DA` 推算。会议混合类型、会议标记、明确的团体或图书作者及同一单值字段冲突均提示跳过。
- `AU` 与 `AF` 每行算一位，保留顺序和姓名内的逗号。有 AU 时仅在人数和各位置的姓名或姓与首字母都能对照时取 AF，否则保留整列 AU。无 AU 时可按 AF 提示核对。无法凭缩写排除同姓同首字母者排错。缺作者、署名截断或 AF 比 AU 人数更多时留待补全。
- `LA` 映射语种，`VL/IS` 记卷期，`BP/EP` 记页码，`AR` 记文章号，前导零保留。无法判定的卷期页或文章号留空并提示。单有 EP 不推起页。只在 `DI` 读取本文 DOI，不借用 `D2` 或 `CR`。`SN/EI` 分别校验印刷及电子 ISSN，保留两类标签和去重集合。无效标识丢弃并提示，同一字段多个不同有效标识则跳过整条。
- 不取 `CR` 或其续行、摘要、关键词、通讯信息、地址、账户、机构、计量、标识号或收录声明。来源限定 `auto/import`，按 `import` 存入。文件可被编辑，标签只作格式提示。入库不授予原文核对、分区、SCIE 或导出选集资格。

## 期刊引用文本（常见 GB/T 7714 写法）

选择自动识别或 `gb-journal`，来源选择自动或本地导入。每批仅粘贴一种格式，去掉“参考文献”等标题。先在本机预览，按原序号和行号逐条核对。确认合并后，接纳项才进入项目。以下为**虚构示例，请勿引用**。

```text
[2] 示例甲, 示例乙. 水二聚体的几何测量（虚构）[J].
示例学刊, 1997, 2(1): 4-9.
[5] 示例丙，等．锂离子与醚的相互作用（虚构）［J］．示例学刊，1998，3（2）：10-15．
[8] EXAMPLE A. A model of CO₂ (fiction)[J/OL]. Synthetic Examples, 1999, 4(3): e102.
[9] 示例丁. 虚构手册[M]. 示例出版社, 2000.
```

- 只识别部分常见写法。每条须有 `[J]` 或 `[J/OL]`、题名、刊名和逗号后的四位年份。可使用全角标点。带方括号数字编号的条目可续行，编号可不连续。无编号时每条占一个完整行。第 2 条跨两行，第 9 条专著会跳过。单条最多 16,384 字符，过多续行请先整理为一行。此功能不校验整套国标。
- 作者与题名以句点分隔，保留姓名顺序。多名西文作者可用分号隔开。第 5 条只保留已列的姓名，`等` 和 `et al.` 表示作者省略。省略或缺作者时请先核对补全。缩写、同一行多篇和 PDF 排版换行可能干扰边界，请对照原文，必要时调整分隔后重新预览。
- 如能区分，使用 `卷(期)`、`(期)`、`4-9`、`p. 4`、`文章号 010301` 或 `e102`。不明确的卷期或定位符留空待核。裸数字如 `: 010301` 只在本机逐条预览中提示原值和两种改写，按原刊核实后可明确标为 `: 文章号 010301` 或 `: 页码 123` 再预览。只保留发表年份，不从访问日期推定月日。
- 末尾可带单个明确的 DOI、`DOI:` 标记或 doi.org 链接。不跟随链接，不保留附加参数。无 DOI 仍可导入，核对 DOI 需要另行预览和同意。文本中的出版平台、收录、分区和方法声明不作为证据。

## CSL-JSON 子集

在“导入题录”窗口可点“CSL-JSON 示例”，或选择 UTF-8 的 `.json` 文件（可带开头 BOM）。也可粘贴完整数组，例如以下**虚构题录，请勿引用**。

```json
[
  {
    "id": "sample",
    "type": "article-journal",
    "title": "离线格式练习（虚构示例）",
    "container-title": "示例学刊",
    "issued": {"date-parts": [[1998, 5]]},
    "author": [{"literal": "示例甲"}, {"family": "Example", "given": "Alex"}],
    "volume": "2",
    "issue": "1",
    "page": "4-9"
  }
]
```

本机预览逐条显示可选项和跳过原因。核对所选时，字段完整数按所选原条目计算，含尚未去重的重复项。能否实际导出还取决于合并结果和普通书目的选择。

- 顶层只接受 1–500 个对象组成的数组，最多 200 万字符。单条也要放在数组内。缺少有效 `id`、`type`、`title`、载体或年份的记录跳过。不接受任意整库备份、项目 JSON、对象包裹或多个数组拼接。有重复键、过深嵌套、非有限数或结构超限时拒收整批。
- `id` 须为非空字符串或整数，仅在本批识别重复号，导入后不用它关联或覆盖旧记录。`article-journal`、`paper-conference` 和 `document` 用 `container-title`，`book`、`thesis` 用 `publisher`。综述使用 `article-journal` 加 `genre` 值 `Review article`。独立评论 `review`、软件、网页等其他类型跳过。
- `issued.date-parts` 只接受一组年、年月或年月日，年份 1000–2999。数字和对应的十进制整数字符串均可。日期区间、季节、推测日期不推定为某一天。卷、期、页码和文章号依次为 `volume`、`issue`、`page`、`number`，可用整数或字符串。可选 `DOI`、`ISSN` 和 `language`，仅区分中文、英文、其他和未知。无 DOI 也可导入。
- `author` 按数组顺序读取，支持 `literal` 整名或团体名，以及明确的 `family` 和可选 `given`。缺作者保留待补。姓名结构冲突、带独立词缀或疑似截断时不截取部分作者冒充完整署名。可核对原文后改用整名。人工副本和原有姓名字符串输出为 `literal`。
- 只收纯文本，各字段最多 600 字符，含富文本标记或嵌入链接的题录文字请先转成纯文本。未支持的额外字段会提示忽略。附件、备注、原链接、数据库来源、分区及人工审核声明不会继承。题录显示本地导入，只有合规 DOI 可由工作台构造外部链接。完整待核题录可能同时出现在独立的候选清单。
- 三类写作文件各自遵循[导出说明](../literature/README.md#用-csl-json-离线写作)。随软件附带的示例和本页示例均无学术证据价值。

## 格式和限制

| 导出内容 | 识别要点 |
| --- | --- |
| [RefWorks](https://refworks.com/RWShibboleth/help/508help/RefWorks_Tagged_Format.htm) 与 [CNKI 变体](https://zotero-chinese.com/translators/9e3b2f72-ef16-48c8-96d7-5c8898523097) | 每条以 `RT` 开始，识别 `A1`、`T1`、`JF`、`YR`、`OP`、`DS` 等，支持无空格紧跟汉字的作者。 |
| [NoteExpress](https://lib.ecnu.edu.cn/_upload/article/files/a3/7c/34f74c0347ad83eed2de676ac887/2b432804-9155-4242-9723-3d1c7fc41ac4.pdf#page=14) | 支持 `{Reference Type}: Journal Article`、`{Author}` 等标签及中文字段。 |
| [中文自定义字段](https://www.sciengine.com/doi/pdf/E35FD50507D94262B293B3F6FDF04EB0#page=3) | 可用 `题名：…`、`Source-文献来源: …` 等逐行字段，记录间留空行且首字段一致。支持含题名、载体和年份或日期表头的逗号或制表符文本。自动识别时归入 NoteExpress 字段解析。 |
| RIS 和 [EndNote Tagged](https://docs.endnote.com/docs/endnote/2025/v1/windows/en/content/08import/creating_a_taggedenimprtfl.htm) | RIS 每条以 `TY  -` 开始、`ER  -` 结束。EndNote 标签从 `%0` 开始，多位作者可逐行用 `%A`。 |
| BibTeX 子集 | 仅解析花括号、双引号、数字字面量，保留普通文本。请先去除宏、拼接表达式、前导定义与 `@comment`。不运行 TeX。 |

- 每批至多 500 条、200 万字符。二进制文献库、PDF、其他排版格式和表格工作簿请先导出为支持的纯文本。未知字段会忽略。不同平台或版本的自定义模板须先用少量条目核对。
- 缺题名、载体或有效年份的条目跳过并提示。缺作者或作者列表疑似截断的记录留待补充。一般字段最多 600 字符，作者最多 500 人，关键词和分类各最多 100 项。WoS 保持原行序，其他支持分号的格式可用分号分隔作者。
- 来源按用户选择或明确的平台标记记录。来源冲突会提示。中文题名和数据库来源均不推定出版国、语种或分区。分类原文可来自中图分类号、学科等字段。分区、收录和核查状态由独立流程处理。
- 只保留必要的结构化字段。平台地址仅允许部分不含查询和片段的 HTTPS 地址作为纯文本。请勿粘贴账号信息、私人备注或含凭据的链接。

## Python 接口

```python
from molweave import bibliography

data = "题名：导入练习\n作者：甲某\n期刊：示例刊物\n年份：1998".encode("gb18030")
text = bibliography.decode_text(data)
result = bibliography.parse(text, source="auto", format="auto")
assert result["records"][0]["doi"] == ""
```

`decode_text(data, *, encoding="auto")` 最多接收 800 万字节。自动识别 UTF-8、UTF-8 BOM、GB18030 和带 BOM 的 UTF-16，也可指定编码。工作台由浏览器解码后提交文本。

`parse(text, *, source="auto", format="auto")` 返回 `records`、`warnings`、`source`、`format`、`total`、`skipped`。来源可选 `auto/cnki/wanfang/vip/import`，格式可选 `auto/refworks/noteexpress/ris/endnote/bibtex/csl-json/gb-journal/wos`。混合来源批次用 `import`，各条保留独立来源。批次保留重复记录，工作台交给 `literature.normalize_references` 与 `merge_references` 统一去重。

无法识别、结构错误或整批超限会抛出中文 `ValueError`。原 `parse` 接口在 `gb-journal` 和 `wos` 格式额外返回 `entries`，其他格式无有效题录时抛出 `ValueError`。

### 逐条预览和选择

```python
from molweave import bibliography

text = """题名,作者,期刊,年份
虚构样本甲,甲某,示例刊,1998
缺年份,乙某,示例刊,
虚构样本丙,丙某,示例刊,1999"""
batch = bibliography.parse_items(text)
assert [e["accepted"] for e in batch["entries"]] == [True, False, True]
chosen = bibliography.select_items(batch, [3])
assert chosen["records"][0]["title"] == "虚构样本丙"
```

`parse_items(text, *, source="auto", format="auto")` 支持上述八种格式。每个 `entry` 有连续原序号 `index`、原文标号 `number`（无则为空）、含首尾的物理行号 `start_line` 与 `end_line`、可用状态 `accepted` 和提示 `warnings`。序号与行号从 1 开始。表头不算条目，带引号的多行表格单元格仍属于同一条。多个 CSL 或 BibTeX 条目可以在同一行。

跳过项占原序号，只有可用项依次对应 `records`。结构合法但全部跳过时仍可查看原因。逐条流程只保留来源平台，清空本地记录号和来源网址。可识别的可疑链接、路径等混入题录字段时会跳过该条。请预先移除私人信息，文本检查不能识别所有敏感内容。

`select_items(batch, indices)` 接收 1 至 500 个互不重复的整数原序号，拒绝布尔值、越界或已跳过的项。返回新的同型字典，按原顺序保留选中项，重算来源、数量和提示。原字典不变。两函数都不读写项目、不去重、不联网。工作台另行核对同 DOI 差异、项目现有条目和合并影响，确认后才保存。

在仓库根目录运行 `python -m pytest tests/bibliography`。测试包含自制格式样本、按[《物理学报》公开页面](https://wulixb.iphy.ac.cn/article/doi/10.7498/aps.74.20250277)转录的题录、异常输入与普通书目导出回读。未通过平台账户下载，未测试商业客户端本身。
