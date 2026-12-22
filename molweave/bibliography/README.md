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

3. 查看导入提示。在一般文库中勾选并保存普通书目，可下载 RIS 或 EndNote 标签文件。导入不会自动勾选、核验或授予严格引用资格。未提供的 DOI 保持为空，只有年份时保留年份。

## 格式和限制

| 导出内容 | 识别要点 |
| --- | --- |
| [RefWorks](https://refworks.com/RWShibboleth/help/508help/RefWorks_Tagged_Format.htm) 与 [CNKI 变体](https://zotero-chinese.com/translators/9e3b2f72-ef16-48c8-96d7-5c8898523097) | 每条以 `RT` 开始，识别 `A1`、`T1`、`JF`、`YR`、`OP`、`DS` 等，支持无空格紧跟汉字的作者。 |
| [NoteExpress](https://lib.ecnu.edu.cn/_upload/article/files/a3/7c/34f74c0347ad83eed2de676ac887/2b432804-9155-4242-9723-3d1c7fc41ac4.pdf#page=14) | 支持 `{Reference Type}: Journal Article`、`{Author}` 等标签及中文字段。 |
| [中文自定义字段](https://www.sciengine.com/doi/pdf/E35FD50507D94262B293B3F6FDF04EB0#page=3) | 可用 `题名：…`、`Source-文献来源: …` 等逐行字段，记录间留空行且首字段一致。支持含题名、载体和年份或日期表头的逗号或制表符文本。自动识别时归入 NoteExpress 字段解析。 |
| RIS 和 [EndNote Tagged](https://docs.endnote.com/docs/endnote/2025/v1/windows/en/content/08import/creating_a_taggedenimprtfl.htm) | RIS 每条以 `TY  -` 开始、`ER  -` 结束。EndNote 标签从 `%0` 开始，多位作者可逐行用 `%A`。 |
| BibTeX 子集 | 仅解析花括号、双引号、数字字面量，保留普通文本。请先去除宏、拼接表达式、前导定义与 `@comment`。不运行 TeX。 |

- 每批至多 500 条、200 万字符。二进制文献库、PDF、排版后的普通参考文献列表和表格工作簿请先导出为上表中的纯文本。未知字段会忽略。不同平台或版本的自定义模板须先用少量条目核对。
- 缺题名、载体或有效年份的条目跳过并提示。缺作者或作者列表疑似截断的记录留待补充。一般字段最多 600 字符，作者最多 500 人，关键词和分类各最多 100 项。不确定的中英文混排姓名请在文本中用分号分开。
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

`parse(text, *, source="auto", format="auto")` 返回 `records`、`warnings`、`source`、`format`、`total`、`skipped`。无有效题录、结构错误或超限时抛出中文 `ValueError`。来源可选 `auto/cnki/wanfang/vip/import`，格式可选 `auto/refworks/noteexpress/ris/endnote/bibtex`。混合来源批次用 `import`，各条保留独立来源。批次保留重复记录，工作台交给 `literature.normalize_references` 与 `merge_references` 统一去重。

在仓库根目录运行 `python -m pytest tests/bibliography`。测试包含自制格式样本、按[《物理学报》公开页面](https://wulixb.iphy.ac.cn/article/doi/10.7498/aps.74.20250277)转录的题录、异常输入与普通书目导出回读。未通过平台账户下载，未测试商业客户端本身。
