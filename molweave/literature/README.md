# 文献、分区与引用

适配 MolWeave v0.130.0，兼容 0.1–0.129 项目。打包保留 `catalog.json`、`molweave.cnjournals`、`molweave.bibliography` 和 `molweave.curation`，无需附带原文或用户分区表。

## 复查文献更新

[用户操作与限制](../../MANUAL.md#复查文献更新)对应 `updates.py`。`inspect` 分开解读原文的 `updated-by` 与通知的 `update-to`，保留日期精度和来源。列表请求显式取两个字段。`/works/{DOI}` 精确请求仍取单条原始响应。标题标记作补充拦截，不能反推未标注的文献有效。按本轮规范 DOI 合并风险，不靠近似题名或来源优先级，不用旧检索记录作永久判据。

独立复查由 `reference_updates.py` 绑定预览和下载，沿用 DOI 格式、HTTPS 及队列限制。程序只读已保存选择，可另填公开 DOI。默认无网络，不重试、不跟查、不写项目。`report.html` 和 `updates.json` 只保留有限证据及缺项，不授予任何分区或引用资格。

## 命中和检索排序

`matching.py` 为通用检索、国内专刊、逐次回放和手工题名初筛提供同一字面判定。比较副本处理全角、下标、正负号和紧邻的三位面指数。完整短语按序匹配，普通英文词有边界，化学式保留大小写和计量。手工初筛进一步把短记号交给人判断。参见[按原词筛选](../../MANUAL.md#核对题名和摘要命中)。

[题名初筛](../../MANUAL.md#题名初筛)的分组视图使用 `matching.title_groups`。每项取首个明确片段，按原串的 Unicode 码点返回半开区间。字形标准化只用于比较，原串与当前文库的题名分开保留。分组允许单个汉字作字面提示，短拉丁记号和歧义大小写仍交人工判断。`molweave.focus_screen` 从当前一般文库或 `search_returns.verified` 的单轮位置读取。追加组和旁列只影响本机阅读，不改变来源评分、人工决定、书目勾选或对外请求。

在候选的检索分内，完整题名词每个 2 分，摘要独有词 1 分，完整命中体系词另加 4 分。未完整命中的短语只取独立普通英文词，合计最多 3 分。国内 OpenAlex 已在请求中预览的中文对应词单列计分。分数只辅助排序。展示题名不同的记录逐位置回看，不用其命中替主标题加分。同一题名再次检索时按当次结果更新候选说明，不追溯修改旧清单。

从 0.93 起，通用 Europe PMC、DOAJ 当次有 1–24,000 字符的可核摘要时，`return_snapshot` 增加有序 `abstract_hits`，只保存原检索词的子集。旧项目重放缺此字段时显示未核。摘要正文不落盘。`partial_title_hits` 从每个原位置重算。上游返回、本机排序、筛读决定和原文核验分别处理。

## Crossref 署名缺项

`byline.crossref_byline` 为通用、国内入口和精确 DOI 回读保留结构化姓名顺序。仅检查前 100 个原位置，姓名字段合计上限 200 字，单个原字段超过 4096 字直接略过。只用 `name` 的有无说明缺项。可选 `byline_review` 仅有计数、位置与固定枚举，不进入历史检索指纹或普通副本。按来源保留差异，不改 DOI 去重和原有导出资格。见[核对署名和文章号](../../MANUAL.md#核对署名和文章号)。

## WoS 期刊题录

[核心合集纯文本](../bibliography/README.md#web-of-science-核心合集)依照本机逐条导入规则保存。保留 `import_format=wos` 与印刷、电子刊号的来源记录。与已有题录合并时不借用其他版本的字段拼配刊号。两个刊号均有效、不同且与主记录一致时，普通书目写两行 RIS `SN`、两行 ENW `%@` 或一个以分号分隔的 CSL `ISSN`。这些格式回读保留刊号，不恢复版别或 WoS 核验身份。普通书目和严格引用均须独立勾选。

## 按分句定位方法

`method_clues.mjs` 随包独立加载，识别范围见[读方法段](../../MANUAL.md#读方法段)。扫描只在当前浏览器处理，保留原始 UTF-16 下标。规范化全角、下标和破折号时保持位置长度，重叠词项在相同起点取完整长写法。不完整或不支持的修饰不能退回更短的基组。优化、频率与单点按局部动词提示，不跨分句组合。否定、引述、计划等语境会限制整句的词项判断。多层级、缺少步骤和缩写歧义仍需人工核查。

服务只根据保存的方案与可选可见题录返回受控对照词和提示，不从题名、方向或关键词补出方法。原文与笔记不进入项目证据、检索、AI 或报告。开发回归运行 `node --test tests/literature/method_clues.test.mjs`。

## 跨项目证据对照

`evidence_compare.py` 在同一检查日分别调用各项目的 `workflow.reference_state` 与 `checklist.evaluated`。严格门槛仍由原 `matching_references` 决定。只有各列独立完成日期、SCIE、分区、原文步骤及方案限定的核验后，`comparison.py` 才把可分享字段按规范 DOI 并排。无有效 DOI 的记录各自成组。标题、日期或其他题录差异供核对，不能替用户裁决。

看同一 DOI 的证据时请保留每列 `project,position` 和该行的 `locator,cited_method,cited_basis,relevance,eligible`。例如 `10.3390/ijms26125806` 的两条水二聚体路线定位到不同计算步骤，不能拿一行代表另一行。个人核对的原文与备注留在原项目。交付仅对照，不生成跨项目严格引用。详见[本机练习](../../MANUAL.md#跨项目证据对照)。

## 跨项目合并书目

`merged.Library` 只处理服务端复核过的已保存普通书目。题名、作者整组及已有 CSL 姓名结构、刊名、日期精度、卷期、页码、文章号、语种、类型和标识符用于比对。渠道与普通书目位置单列，人工依据、关键词和核验材料不进入对外文件。相近提示按题名忽略标点和大小写，缺 DOI 时还核对首位作者、年份与题名开头或结尾 8 字。提示不参与合并。多版本由用户整条选择，三个格式共享同一顺序，详见[合并操作](../../MANUAL.md#跨项目合并书目)。

## 离线收件

[核对检索与筛读](../../MANUAL.md#核对检索与筛读)使用 `screening_receive.py`。读取单个原生汇总或私人筛读 ZIP，不需要项目。复用 `search_summary.public_round` 和 `aggregate` 重建各轮与上游计数，按发送端版本核对 JSON、CSV 和清单。两份私人包仅按相同的公开汇总原字节摘要与原行序对照。决定不进入接收人的本机筛读、普通书目、AI 或证据清单。

## 本机筛读

从[本机筛读](../../MANUAL.md#本机筛读)继续同一项目、同一方案、相同轮次的人工核对。`screening.py` 重用 `search_summary.review_pages`，按已核对的有序清单摘要和原位置恢复决定。`screening_store.py` 只在本机单独保存固定状态与理由码及定位、修订和校验摘要。`screening_export.py` 经用户另行确认后给出可读表格、题录定位和统计。普通书目选择、严格文献、公开汇总和报告均不读取该文件。

[从拟保留到普通书目](../../MANUAL.md#从拟保留到普通书目)只在原筛读中作用于同批已保存的 `keep` 项。`screening_library.py` 从原始清单回指当前方案题录，无 DOI 仅按来源指纹，校补仅按原条目关联。服务重新计算可导出性，复用 `records.selected_bibliography` 检查整个草稿。确认后仅返回本次新增 ID，浏览器在本页追加，填写过的普通书目仍由用户单独保存。表格、报告与普通书目下载不增加私有字段。

## 多轮汇总

在[多轮汇总](../../MANUAL.md#多轮汇总)核对同一项目当前方案的 2–12 轮已存清单。服务复用 `search_returns.verified` 和补查的参数复建，按历史原编号对规范 DOI 做集合运算。来源统计保留入口与上游两层，状态按请求数计。无 DOI 的位置始终独列，已有校补只用于导航。汇总只读，不联网，不更改选集。独立 ZIP 提供完整选中范围和公开题录，原普通书目与严格引用分别导出。

## 文献核对日

`molweave.reference_day` 在请求内固定本机日，`window_start` 回推两个日历年，闰日回推为 2 月 28 日，含首尾。库调用需要复现指定日时显式传 `as_of`。检索的起止日和候选日期选项独立于严格引用。缺少完整发表日时保持原精度，不补造日期。

读取和保存响应共用 `storage.public_project`。选集验证使用当天的副本，原题录与历史不会因浏览、选择或跨夜重写。完整报告保存核对日，旧报告不增补日期。详见[用户手册](../../MANUAL.md#文献核对日)。

## 同刊换词

`molweave.journal_retry` 在当前项目内复用 `search_returns.verified` 和 `retrieval.restore`，逐次核对已发送的公开条件，按国内目录单一主刊号保留刊名或刊号槽位。`terms.suggest_terms(..., words_only=True)` 给主题行完整译词与相关备选，避免在替换时把化学式当作全称。与通用词表展示分开，原上游参数和 OpenAlex 扩展规则保持不变。新记录可保存 `page_stats` 区分上游空页和中文首词题名筛除，只存有限计数。对照与临时换词均不签发联网票，需重新预览和确认。

## 本次返回与两次对照

交互式主题检索在合并前保留每个来源本页通过适配器的条目。`search_info["return_items"]` 只传必要题名字段、来源位置和核对标记给项目层。`search_returns` 按每次记录和原有来源生成独立清单。题名核对沿用本机词界与化学式规则，国内期刊使用当次 `topics`，不拿限定刊名作主题。各次相同 DOI 的题名可能不同，无 DOI 不按题名合并。当前校补稿仅供跳转，不替代当时题名。

可按[核对两次检索](../../MANUAL.md#核对两次检索)查看和复用，导出清单在项目 ZIP 的 `literature/search-returns.json`。只有新发起的检索才需要另行授权。对照本身不联网、不代选、不补分区。

## 按方案选词

`plan_terms.guide(project, plan)` 只接收本机按单一问题重建的方案。方法和基组用精确映射，目标及主题只从与该路线相关的受控词和既有词表中选取。题文可调整目标词的优先顺序，不能把其中的自由文本当作建议。分组给出用词依据，每个检索重点都可再编辑。无匹配时不借用其他方案的关键词。查回后仍需核对原文方法、日期、SCIE 和各套分区证据。详见[按方案选词](../../MANUAL.md#按方案选词)。

## 先读哪几篇

在“文献与导出”的一般文库打开题名初筛。默认采用当前方案的公开方法和主题建议词，也可以自己填最多 8 行，每行一个 1–64 字的词或短语。自填词取代建议词，只在本机使用，不保存或传给模型。初筛不改变一般书目、候选、严格文献的选择或核验。关闭或重启后可重新初筛。

- 例如用 `MoS2`、`吸附`、`adsorption` 三行查看材料题名。任何一项明确出现都计作命中。中文查连续字串，英文按词界匹配，整行短语不拆分、不翻译。普通英文词忽略大小写，常见字母间连字符可对应空格。`ion` 不命中 `solution`，`MoS2` 可命中 `MoS₂`。同音、词形、否定语境和化学同义名需自行核对。
- 单字、两字母短词和化学式大小写有歧义时请人工判断。例如分别查 `CO` 和 `Co`，只提示字面写法相同的短词。题名缺失或格式异常也待判断。未命中仍可读正文，命中也不能证明原文采用某个方法。请回到原件核对方法、基组和适用条件。
- 可选的 AI 阅读顺序只接受本人逐条选择的 2–6 个未核公开在线候选。查看模型、去向与完整发送正文后，每次另行授权。发送的题名数据仅含临时代号和已存原题名，另有固定任务与预设公开主题。外部服务会收到这些题名，请先检查公开范围。本机服务也可能记录或转发请求。只接收完整代号排列，结果仅供当次阅读参考，不计入项目、文献导出、原文核验、SCIE 或任一分区。

`molweave.literature.reading.screen_titles(plan, records, terms)` 按传入的当前方案可见题录原序返回命中词和理由。只有独立的 `public_title(reference)` 能给出允许预览的题名。要求规范 DOI、记录标识、已存在线渠道、检索时间和来源定位自洽，所有已存版本题名除空白外完全一致。最多核对 32 个版本，超出时整条仅限本地。作者缺项不单独否定原题名。无 DOI、导入混合、校补、复用、已审核、来源不明或冲突、题名超 400 字或含疑似敏感内容、链接、指令等均仅限本机。检查只判断已存数据是否一致，不能认证原文真伪或保证识别出所有隐私。初筛不联网，不读取结构正文，不根据作者、年份、期刊或分区评分。

## 文献核对清单

在“文献与导出”打开清单，先看已保存的严格筛选、合格篇数、已勾选及仍有效的篇数。切换页面上的筛选但未保存时，清单仍按上一次保存的条件计算。合格且未勾选的论文不会自动加入正式引用。勾选失效时，回原条目检查原因并重新勾选保存。

- 同一篇可分别满足 JCR JIF Q1/Q2 和中科院大类 1/2 区。交集只计一次。JCR 按生效的 JIF 数据年逐学科列示，发布年另列。中科院使用大类历史版，最晚 2025 年。收录索引另核，ESCI 不计入 SCIE。学科命中档位仍须同时满足方案、日期和题录等条件。
- 发表日期按核对日向前推两个公历年，含两端，闰日回退至 2 月 28 日。只知年月或年份即使完全在时间窗内也不能通过。待补项逐篇统计，同一篇可有多项，不能相加当作篇数。
- 原文核对只支持列出的步骤。查看方案与论文的方法、基组或表示方式、条件差异和原文位置。内置参照也可能只是候选。空白不代表相同或不适用。用户原文核对与用户导入的受信分区表各自独立。
- 清单含当前方案全部原始题录和独立的手工或复用书目。校补副本与对应原文按原条目计一次，沿用原证据。仅普通书目不能参与严格核验，普通书目的勾选不影响本清单。

例如在内置氢键示例检查 `wB97XD / 6-31++G(d,p)`。搜索 DOI `10.3390/molecules30234525`，可对照 `PMC12692938` 中的几何和振动步骤。使用内置表、核对日 2026-12-21 时，两个 JCR 学科均为 Q2，按一篇计算，中科院大类为化学 3 区。只保存 Q1 时即便该文符合 JCR 两档并集也不在已存档位中。现场日期、导入表和方案会改变结果。此文不能证明其他分子簇均为极小点。

`reference_checklist` 接收同一核对日的 `reference_state` 结果、独立普通书目和逐条 `matching_references` 判定，只读生成明细。`export_checklist(view, format="csv")` 或 `format="json"` 导出整个当前方案。筛选或搜索清单不会裁剪文件。CSV 采用 UTF-8 BOM，每篇一行，公式前缀按文本处理。JSON 按体系保留各分类数组及每一原因的作用范围。没有题录时不生成附件。清单独立于已有文库和报告 ZIP。

文件保留方案方法、题名、刊物、卷期页或文章号、DOI、日期、公开方法证据、分区及严格选择状态。用户原文核对自由文字、受信表原始出处、原始检索条件、项目和题录内部标识不随文件分享。分享前仍应核对题名和学科等书目字段是否适合公开。

## 引用 MolWeave

`molweave.literature.software.credit_lines()` 返回可直接复制的 `zh` 和 `en`。以下示例对应 0.130.0，实际取当前运行版本，无须先建项目。

> 本工作使用 MolWeave 机理谱 0.130.0（MolWeave contributors，https://github.com/JuuWaii/molweave）。
>
> This work used MolWeave 机理谱 version 0.130.0 by MolWeave contributors (https://github.com/JuuWaii/molweave).

`citation_files()` 直接返回前三种文件的 UTF-8 字节。服务另读取根目录 [CITATION.cff](../../CITATION.cff) 原件，四种格式任选其一。报告 ZIP 的 `software/` 另附 `ATTRIBUTION.txt`。软件引文只含公开软件信息，独立于期刊、作者校补、候选、严格筛选和分区统计。

| 文件 | 使用方式 |
| --- | --- |
| `MolWeave.ris` | 在 EndNote 选择 Reference Manager (RIS)。[COMP](https://www1.citavi.com/sub/manual3/en/importing_ris.htm) 表示计算机程序 |
| `MolWeave.enw` | 选择 [EndNote Import](https://docs.endnote.com/docs/endnote/2025/v1/windows/en/content/08import/creating_a_taggedenimprtfl.htm)，记录类型为 Computer Program。两种标签格式均以[作者名末尾的逗号](https://docs.endnote.com/docs/endnote/2025/windows/v1/content/03editref/author_and_editor_names.htm)保留集体署名 |
| `MolWeave.bib` | 使用支持 [GitHub 软件引用](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/about-citation-files)的 `@software` 样式，集体作者使用双层花括号。部分旧 BibTeX 样式不识别此类型 |
| `CITATION.cff` | 采用 [CFF 1.2.0](https://citation-file-format.github.io/1.2.0/schema.json)，作者为一个团队实体。用 `license-url` 指向[自定义许可](https://github.com/JuuWaii/molweave/blob/main/LICENSE) |

不同导入过滤器的版本字段映射可能不同，RIS 与 ENW 在备注中也保留版本。未填写软件 DOI、机构或发布日期，备注中的版权年份不代表发布日期。

## Li⁺ 与中性配体两片段反平衡

`li-cp-pbe0-svp` 单独查询 PBE0、def2-SVP 与反平衡等，内置相关论文仅作候选。愿意核对原文时，需逐条确认 gas-phase Li⁺ 与中性配体整体均为单重态、固定几何下以 RKS PBE0/def2-SVP 做两片段反平衡校正，提交 `li_counterpoise=true`，说明原文定位与差异。该项不证明差分密度步骤，不接受整簇单点的声明替代。手动核实仍需滚动时间窗、SCIE 与相应分区独立满足条件。

## 单锂簇方法证据

`li-pbe0-svp` 不沿用水二聚体或其他体系的严格证据。内置单点方法参照只列为候选。新检索题录的手工原文核验另需 `li_gas_single_point=true`，声明已核实单锂含氧簇气相、+1 单重态、整簇固定几何单点。方法与基组栏分别填 `RKS PBE0` 和 `def2-SVP`。普通书目、分区表或用户声明均不能自行满足全部严格条件。

## 检索与导入

- `search_literature(project, plan)` 默认离线。返回列表，另存其 `.warnings` 和 `.search_info`，后者含实际查询、UTC 检索时间、各源状态及数量。某源超时、限流或无有效记录时保留其余结果。
- 0.91.0 的晶面吸附路线仅接受 `chemistry.surface.PUBLIC_ZH` 中的公开标签，按方案追加 `adsorption` 和方法词。晶面需在同字段明确相邻且唯一。区别 `CO`、`Co` 与含糊的 `co`。关键词建议和预览均不确认联网。

- `preview_search(project, plan, *, terms=None, sources=None, date_from=None, date_to=None, limit=15, page=1, journal_issn=None, openalex_journals_only=False, include_partial_dates=False, wait_seconds=10)` 在本机按已识别的中英文体系名、分子式、方向和方法生成建议，展示将发出的请求参数。用户可修改 1–12 个公开词、来源、起止日期、页码及每源每页 1–50 条的上限。近 1/2/5/10 年或自定义区间均传入具体日期，全部年份从 `1000-01-01` 起，各库实际收录范围不同。预览后逐次授权才向 `search_literature` 传 `online=True` 与预览中的检索条件。检索词本身可透露研究方向，须先确认。旧接口只传 `online=True` 时仍用固定主题词查询 Crossref。
- 默认 [Crossref](https://api.crossref.org/works) 和 [Europe PMC](https://europepmc.org/RestfulWebService)，另可选 [OpenAlex](https://api.openalex.org/works)、国内 OpenAlex（`cnjournals`）、国内 Crossref（`cn_crossref`）、DOAJ（`doaj`）和国内 DOAJ（`cn_doaj`）。国内入口按本机目录限定 ISSN。可将完整刊名、目录别名或 ISSN 单列为一个词，另列主题词。Crossref 按首词查标题，全部词参与书目检索，建议将常用体系名放在首位。分子式和罕见别名可能减少召回。保留标题或摘要命中理由，词语匹配不能证明方法适用。国内入口对缺日或缺月的记录要求整个已知年月区间落在选定日期范围内，只给年份的当年题录可能因此缺席。
- `include_partial_dates=True` 只应用于显式选择的国内入口，可与通用来源混选。预览与执行传同一布尔值。仅对本页实际返回的年或年月做公历区间相交检查。默认要求完整包含，开启后仅部分相交的候选在对应的 `source_records[].date_match` 标记 `partial=True`，同一 DOI 仍只计一篇。两种策略的请求参数相同。原始日期与来源保留，缺具体日期仍无法核准严格引用。参见 [国内期刊日期判断与去重前计数](../cnjournals/README.md)。
- 主题查文两步传同一 `wait_seconds`。通常每入口 10 秒，单次连接或读取最多 8 秒。只选一个入口时可显式选 30 秒，预算含排队、连接和最后一次读取，不发给上游。切换条件后重新预览并确认。历史中的[单独带入](../../MANUAL.md#只补查一个来源)会核对原记录与当前参数生成逻辑，只恢复同页适用条件，不沿用等待选择、授权或密钥。
- 七个入口共用四个上游服务。`queries` 和 `providers` 各项有 `upstream`，题录分别保留 `sources`、`source_records` 和去重的 `upstreams`。一个 DOI 在多个入口出现仍计一条。对同一上游按所选顺序查询，遇 HTTP 429 则标记限流，跳过同一上游剩余请求。其他已选上游独立运行，不会自动换源或重试。Crossref 的通用查询、国内查询和 DOI 补录在进程内串行，遵守[公共接口访问限制](https://www.crossref.org/documentation/retrieve-metadata/rest-api/access-and-authentication/)。
- 本机解析文件用 `bibliography.parse`，把 `records` 传入 `normalize_references(records, plan, source="import", rankings=...)`。每批至多 500 条，须有题名、载体和年份。`merge_references` 按方案及规范 DOI 合并，缺 DOI 时比较题名、第一作者、载体和年份，保留各源记录及冲突。不同 DOI 不合并。内置原文证据优先，人工核对后题录变化需重新核对。
- `filter_references` 可组合筛选日期、语种、国内归属、文献类型、来源、刊名和分区。JCR JIF Q1–Q4 与中科院大类 1–4 区独立，可选未分区或不限。国内归属依据明确国别或国内目录中一致的 ISSN 和刊名，证据见 `domestic_evidence`。冲突保留未知并提示。语言、作者或导入平台均不足以认定国内期刊。

## 中英检索词助手

部分国内期刊在检索服务中只收录英文题名。可在检索词编辑区打开本机词表，按分组查词或对当前公开词逐行核对。助手不读项目结构、凭据或历史记录，不调用模型或外部服务。中英表达仅供选词，不能证明专业译名、方法或分区，也不保证命中。

例如在国内 Crossref 入口分两行填写 `有机化学` 和 `羰基 氧化加成`。也可把刊名换成单独一行的 `0253-2786`。第一行保留为期刊条件，第二行可选 `carbonyl oxidative addition`。核对修改前后的差别再采用，必要时撤销。换词后重新预览实际请求，确认来源、页码、日期与刊号，每次另行授权才会查询。

| 原词 | 等义检索表达 | 仅供扩展的相关主题 |
| --- | --- | --- |
| 水二聚体 | water dimer | water cluster 还包含其他规模的团簇 |
| 氢键 | hydrogen bond | hydrogen bond donor 与 hydrogen bond acceptor 分别指给体和受体 |
| 电解液 | electrolyte solution | electrolyte 还可包含固态电解质 |
| 二甘醇二甲醚、二乙二醇二甲醚（任选一名） | diglyme | 不与乙二醇二甲醚混用 |

仅处理完整词条及部分用空格分开的双主题词，保留原次序。未知片段、混合语言或未收录的组合没有建议时，保留原词或分行核对。普通英文名称可忽略大小写，已收录的化学式须核对大小写。对 `CO` 与 `Co`、`NO` 与 `No`、`C` 与 `C++`、`MD` 等短词不猜含义。只填可公开的词，每次 1–12 行，每行 1–96 字。

Python 的 `term_catalog()` 返回带版本号的中英文、分组和别名表。`suggest_terms(terms)` 按输入顺序返回从零开始的行号、说明和建议，不改动输入。建议中的 `ids` 可逐个回查词表。`equivalent` 是等义检索表达，`related` 仅供另行扩展。助手不创建联网预览或查询授权。

## OpenAlex 本次访问方式

默认匿名访问。同一网络出口可能共用额度。若有自己的 [OpenAlex 密钥](https://help.openalex.org/api/authentication/)，可在预览前选择本次使用，检查来源和请求地址后再在确认区填写。切勿把密钥粘进检索词或 DOI。重新检索、翻页和切换项目都需重新预览与确认。

- 按刊名联网查 ISSN、普通检索、国内 OpenAlex、OpenAlex DOI 补录、双源核对中的 OpenAlex 请求及“谁引用了它”支持该选择。同一批可以包含多个请求，每个请求都可能占用额度。Crossref、DOAJ、Europe PMC 及其国内入口不会收到此请求头。
- Python 调用方在授权后才向 `search_literature`、`journals.lookup_journals` 或 `lookup_dois` 传入可选关键字 `openalex_api_key`。预览函数不接收凭据。`validate_openalex_key` 仅检查未加前缀的原始格式，不能验证权限。密钥只进入 `https://api.openalex.org` 的 `Authorization: Bearer` 请求头。程序不读取环境密钥、不写入 URL、项目或历史，不跟随重定向，发现上游回显时拒收该响应。
- HTTP 401、403 标为 `auth_error`，429 标为 `rate_limited`。本批同一上游剩余项标为 `skipped`，不自动改为匿名。其他已选上游独立完成。认证结果不改变原文、方法、SCIE、JCR 或中科院分区的核验要求。

## 按刊名找 ISSN

从 `molweave.literature` 导入 `journals`。查刊不检索文章，结果不进入项目、历史或书目。

1. `journals.local_journals("物理学报")` 查本机 64 种期刊，能同时看到《物理学报》和《化学物理学报》。可改用 `Acta Physica Sinica`、别名或 `1000-3290` 核对，空串列出目录。优先列出完整名称匹配，再列出部分匹配。
2. 本机找不到的期刊可单独预览 `journals.preview_journals("The Journal of Chemical Physics")`。只填写可公开的短刊名（最多 120 字），不要附上项目或联系方式。确认是本次要查的刊名和固定参数后，由工作台验证单次授权，再调用 `journals.lookup_journals(name)`，对 OpenAlex 的 `/sources` 发起一次查询。限制 `type:journal` 并仅取首批最多 10 项，保留返回顺序。失败时可回到本机目录。改词重查须再次确认。
3. 逐项对照[来源元数据](https://help.openalex.org/data/sources/attributes/)中的规范刊名、别名、来源标识与刊号。相似刊名、海外版和同名期刊可能同时出现，不能只凭首项选择。缺少有效 ISSN 的记录无法选用。ISSN-L 单列展示，不用来填补期刊的 ISSN 列表。短提示不代表版权、收录、分区或论文方法的核验结果。
4. 明确选择一个具体 ISSN 后，再核对主题词、日期和来源。文章检索需单独预览和确认，不能沿用查刊授权。

0.40.0 另提供 `crossref_journals.preview_crossref_journals(name)`。预览只在本机生成，`local_suggestion` 只供手动重填。经工作台单独确认后才可调用 `crossref_journals.lookup_crossref_journals(name)`，匿名访问一次 [Crossref REST API](https://www.crossref.org/documentation/retrieve-metadata/rest-api/access-and-authentication/)。刊名查 `/journals` 首批最多 8 项，单个 ISSN 直接查 `/journals/{ISSN}`。后者必须在同一响应的 `ISSN` 列表中找到该号。仅以 `issn-type` 标注已核刊号的印刷版或网络版。检查 `catalog_matches` 内的标题和刊号依据以及冲突提示。无结果、限流或近似匹配时，不自动换源或追加查询。

0.42.0 起，上述两个联网查刊函数接受仅限关键字的 `wait_seconds=10` 或 `30`。更长的连接与读取等待只供本次查刊，期限内不重试、不换源。服务端绑定预览，不能把时限传入文章检索。常用刊号按源码中的 `contract.md` 由服务根据已核对的结果生成，本模块不写常用列表。共享刊号与本机目录冲突会提示复核。保存的历史快照不给论文或期刊授予任何证据。

## 按单个 ISSN 限定期刊

1. 在通用 Crossref、DOAJ、OpenAlex 中选一个或多个来源。填写一个刊号和公开主题词，可查目录外中外期刊。预览时省略 `terms` 会建议主题词，确认前可修改。国内目录入口仍按原有刊名、别名和刊号操作，不与本字段混用。混选不兼容来源时请主动重选。
2. `journal_issn` 只接受一个 8 位 ASCII 字符串，中间可加短横，末位可用大小写 X。按 [ISSN 国际中心规则](https://www.issn.org/understanding-the-issn/what-is-an-issn/)核对模 11 校验位，例如 `1000324x` 规范为 `1000-324X`。全零、空串、多个刊号及附加标记会被拒绝。未限定时省略此字段。校验通过不能证明刊号真实存在。
3. [Crossref 过滤器](https://www.crossref.org/documentation/retrieve-metadata/rest-api/rest-api-filters/)使用 `filter` 内的 `issn:2470-1343`。[DOAJ 文章字段检索](https://doaj.org/api/v4/swagger.json)使用 `bibjson.journal.issns:"2470-1343"` 与题名、年份条件取交集。原日期、数量、页码和检索词仍然有效。修改或删除刊号后需重新预览并授权。
4. 本机复核 Crossref 的 `ISSN` 数组，或 DOAJ 的 `bibjson.journal.issns` 和标明类型的 `issn`、`pissn`、`eissn`。只收录题录实际列出指定刊号的文章。仅列同刊另一个版本的条目会漏检，可另行选择该号查询。DOAJ 两组标识相互冲突、刊号缺失、错误或不匹配时排除，计入 `providers[].rejected_issn`。空页不自动放宽条件。
5. [OpenAlex 筛选](https://help.openalex.org/api/filtering/)对指定刊号使用 `primary_location.source.issn`，同时限定 `primary_location.source.type:journal,type:article|review`。本机先核对主来源和文献类型，再核对主来源的 ISSN 数组。前者不符计入 `rejected_journal_type`，后者不符计入 `rejected_issn`，不会重复计算。只在其他位置或 ISSN-L 中出现的刊号不能通过。
6. 不指定刊号时，可单独开启“只查期刊论文和综述”（`openalex_journals_only=True`）。此选项只影响通用 OpenAlex，核对主来源与文献类型，不要求具体刊号。省略或关闭此项且未指定刊号时保留原宽口径。指定刊号时即使关闭此项，仍执行第 5 步的核对。
7. 预览、历史、`source_records` 和 RIS/ENW 备注保留单刊及仅期刊条件。同篇文章跨入口、跨刊号或不限刊号重复命中时保留各次来源差异。检索条件不会填入题录 ISSN 字段，也不用于认定国内归属、方法、SCIE 或两套分区。

例如将 `sources=["crossref","doaj"]`、`journal_issn="24701343"` 和 `terms=["hydrogen bond"]` 交给 `preview_search` 可限定 ACS Omega。中文示例可选通用 DOAJ、`2096-5125`、`锂离子` 和全部年份，查看[《全球能源互联网》题录](https://doaj.org/article/b4efbff084c743bd9ff6c8edbc161812)。检索结果与排序随收录情况变化。

## 指定检索页

每个选中入口一次只请求指定页，不访问返回的下一页链接、游标或中间页。页码 `page` 为 1–10 的整数，`limit` 为每源每页 1–50 条。省略页码按第 1 页，沿用旧 URL。改条件或复用历史时需要重新预览并单独授权。离线推荐、导入和 DOI 补录不分页。

| 来源 | 第 2–10 页实际参数 |
| --- | --- |
| [Crossref](https://api.crossref.org/swagger-docs) 及其国内入口 | `rows=limit`，`offset=(page-1)×limit`。例如第 3 页每页 15 条时偏移 30 |
| [OpenAlex](https://developers.openalex.org/guides/page-through-results) 及其国内入口 | `per_page=limit` 和 `page` |
| [DOAJ](https://doaj.org/api/v4/swagger.json) 及其国内入口 | `pageSize=limit` 和 `page` |
| [Europe PMC 首次响应示例](https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=TITLE%3A%22hydrogen%20bond%22&pageSize=1&format=json) | 仅支持首页。选择其他页时请主动取消 Europe PMC 再预览，软件不跟随 `nextCursorMark` |

`queries` 记录实际参数和地址，`providers` 记录各入口的页码、上限、状态与可用数量。题录的 `source_records` 保留来源、页码、上限及过滤前的页内序号 `position`（从 1 起）。同一 DOI 跨页重复时保留不同页的记录，原有作者与核验要求不变。历史中的 `returned` 是本次去重返回数，`added` 是并入当前方案后新增的题录数。重复出现不提高证据等级。

上游排序会变化，改动每页数量也会改变起点。页面为空或未满时可能有条目被过滤，不能判断已穷尽。若响应明示的页码、偏移或每页上限与请求不同，该页拒收。遇限流时由有效的 `Retry-After` 秒数或 GMT 日期给出等待秒数 `retry_after_seconds` 和建议重试时间 `retry_at`（UTC），不自动重试。缺少可用时间时只提示稍后重新预览。参见 [Crossref 的访问建议](https://www.crossref.org/documentation/retrieve-metadata/rest-api/tips-for-using-the-crossref-rest-api/)。

## DOAJ 文章检索

两个 DOAJ 入口均默认关闭。按[官方 API 说明](https://doaj.org/api/docs)查询固定地址 `https://doaj.org/api/search/articles/`，一次只查授权页，每页最多 50 条，两个入口合计每秒至多两次请求。预览中的 `params.expression` 编码在 URL 路径内，首页仅发送 `pageSize`，后续页另加 `page`。公开词和年份可在完整 URL 中看见。确认前请核对，软件不会自动访问返回的下一页、原文或作者链接。

- 通用入口首词查题名，若有其余词，要求至少一个命中题名或摘要。上游按发表年份筛选，本机按已知日期精度检查区间。比如输入 `hydrogen bond` 可查题名含该短语的论文。
- 国内入口限定目录刊号，支持同刊不同纸本与电子 ISSN。可分别输入 `《全球能源互联网》`、`锂离子` 并选择全部年份。返回的刊名、刊号、版本和日期由本机复核。两个入口命中同一文献时保留各自来源记录。
- `source_records` 中的 `journal_languages` 表示期刊语种，`language` 表示文章元数据明示的语种。只有前者时，文章语种为 `unknown`。仅有年、月时不补日，不以入库或更新时间代替发表日。缺作者时保留候选供核对。无 DOI 但其他必要字段完整时，普通书目与候选 RIS、ENW 可保留固定 DOAJ 文章链接。
- 按 [DOAJ 使用条款](https://doaj.org/terms/)，文章和期刊元数据适用 CC0。全文版权另计。DOAJ 命中不证明原文方法、SCIE 收录或分区，所有核验仍独立执行。

## 离线复用多篇追溯清单

浏览器直接打开 1–4 份单篇清单，按相同的规范 DOI 对照不同父论文，逐条保留原编号。支持 0.21.0、0.22.0、0.23.0、0.24.0、0.25.0、0.26.0、0.27.0、0.28.0、0.29.0、0.30.0、0.31.0、0.32.0、0.33.0、0.34.0、0.35.0、0.36.0、0.37.0、0.38.0、0.39.0、0.40.0、0.41.0、0.42.0、0.43.0、0.44.0、0.45.0、0.46.0、0.47.0、0.48.0、0.49.0、0.50.0、0.51.0、0.52.0、0.53.0、0.54.0、0.55.0、0.56.0、0.57.0、0.58.0、0.59.0、0.60.0、0.61.0、0.62.0、0.63.0、0.64.0、0.65.0、0.66.0、0.67.0、0.68.0、0.69.0、0.70.0、0.71.0、0.72.0、0.73.0、0.74.0、0.75.0、0.76.0、0.77.0、0.78.0、0.79.0、0.80.0、0.81.0、0.82.0、0.83.0、0.84.0、0.85.0、0.86.0、0.87.0、0.88.0、0.89.0、0.90.0、0.91.0、0.92.0、0.93.0、0.94.0、0.95.0、0.96.0、0.97.0、0.98.0、0.99.0、0.100.0、0.101.0、0.102.0、0.103.0、0.104.0、0.105.0、0.106.0、0.107.0、0.108.0、0.109.0、0.110.0、0.111.0、0.112.0、0.113.0、0.114.0、0.115.0、0.116.0、0.117.0、0.118.0、0.119.0、0.120.0、0.121.0、0.122.0、0.123.0、0.124.0、0.125.0、0.126.0、0.127.0、0.128.0、0.129.0 与 0.130.0。未开放、缺失、截断和重复条目不增加共同来源数。只有用户明确转入补录并再次预览授权才向所选服务查询。见[离线操作和限制](../../MANUAL.md#离线比对参考文献)。

## 谁引用了它

已有方法论文，想找近期应用时，在“文献与导出”从现有题录带入一个公开 DOI，或粘贴 DOI 或规范 doi.org 链接。也可先打开离线合成演示，练习选取和下载。示例标识不能补录或作为实际查询清单重开。

1. 例如填写 CP2K 论文 DOI `10.1063/5.0007045`，选择 2024-01-01 至 2025-12-31、论文、第 1 页、每页 5 条。起止日都包含在内。可选 1800–2099 年的日期、论文或综述或不限类型、第 1–10 页和每页 1–20 条。
2. 本机预览两步请求。确认后，先向固定的 `api.openalex.org/works/doi:` 发送这个 DOI，核对原工作的 DOI、工作 ID、题名及撤稿等标记。符合条件后，用返回的工作 ID 替换预览中的 `W...`，向同一服务的 `/works` 查询 `cites:W...` 指定的一页，按发表日期降序。每个请求限 10 秒和 2,500,000 字节响应。支持匿名和单次密钥，失败不自动重试或切换来源。翻页需重新预览和确认。
3. 按原页顺序查看。**可补录**表示 [OpenAlex 的引用索引](https://help.openalex.org/data/works/citations/) 在这条工作的 `referenced_works` 里列出了原工作 ID，且 DOI、日期、类型和必要题录字段通过本机检查。引用可能只出现在背景介绍中。请核对原文中实际使用的方法、基组与适用条件。作者、SCIE、JCR JIF 和中科院分区均需单独核验。
4. 手动选取至多 8 个不同的可补录 DOI，再到 DOI 补录入口核对并单独授权。查看引用关系或下载清单不会把题录写入项目，也不会联系所列论文的出版商。

**如何读统计**　总数来自当次过滤条件下的 `meta.count`，未知时留空。本页可补录、待核、跳过三项之和等于本页实际返回条数。缺 DOI、短缺或异常的参考列表、日期精度不足等会列为待核。1 月 1 日可能只表示年份，只有覆盖整年时才允许带入。原工作本身、已识别的撤稿或提醒、越界日期、类型不符及未列原工作 ID 的非空完整列表会跳过。同页重复项只计首次，同一 DOI 或工作 ID 对应矛盾记录时整组排除。跨页可能重复、漏项或变化。空页不能证明没有论文引用它。

**分享和重开**　单页 JSON 含来源、条件、查询时间、原工作 DOI 与 ID、页内序号、题名和刊名短提示、日期、类型、状态及选择，不含摘要、作者列表、完整参考列表、凭据或项目资料。只打开 0.30.0、0.31.0、0.32.0、0.33.0、0.34.0、0.35.0、0.36.0、0.37.0、0.38.0、0.39.0、0.40.0、0.41.0、0.42.0、0.43.0、0.44.0、0.45.0、0.46.0、0.47.0、0.48.0、0.49.0、0.50.0、0.51.0、0.52.0、0.53.0、0.54.0、0.55.0、0.56.0、0.57.0、0.58.0、0.59.0、0.60.0、0.61.0、0.62.0、0.63.0、0.64.0、0.65.0、0.66.0、0.67.0、0.68.0、0.69.0、0.70.0、0.71.0、0.72.0、0.73.0、0.74.0、0.75.0、0.76.0、0.77.0、0.78.0、0.79.0、0.80.0、0.81.0、0.82.0、0.83.0、0.84.0、0.85.0、0.86.0、0.87.0、0.88.0、0.89.0、0.90.0、0.91.0、0.92.0、0.93.0、0.94.0、0.95.0、0.96.0、0.97.0、0.98.0、0.99.0、0.100.0、0.101.0、0.102.0、0.103.0、0.104.0、0.105.0、0.106.0、0.107.0、0.108.0、0.109.0、0.110.0、0.111.0、0.112.0、0.113.0、0.114.0、0.115.0、0.116.0、0.117.0、0.118.0、0.119.0、0.120.0、0.121.0、0.122.0、0.123.0、0.124.0、0.125.0、0.126.0、0.127.0、0.128.0、0.129.0 或 0.130.0 下载的真实清单（最多 128 KiB）。本机核对摘要和字段只能检查结构一致性，不能认证来源或证明原文真实。详见 [OpenAlex 查询示例](https://help.openalex.org/how-to/api-recipes/)。

## 从一篇论文追溯它引用的文献

题名和刊名中的普通折行（LF、CRLF 或 CR 及邻接缩进）显示为单个空格。显示前会检查折成空格和跨行拼接两种文本，疑似联系方式、网址、标签或指令的字段整项省略。不会拼接跨行 DOI，也不解码带转义尖括号的旧式 SICI 标识。此类 DOI 计入异常项，可按原编号核对论文。

1. 在“文献与导出”从有 DOI 的题录带入，或在追溯入口粘贴一个公开 DOI。例如 CP2K 论文 `10.1063/5.0007045`，或《有机化学》论文 `10.6023/cjoc202408004`。先选“本机预览”，核对唯一 DOI 和固定地址 `https://api.crossref.org/works/{doi}`。预览不联网。
2. 单独同意并查询一次。只读取 Crossref 为这篇论文返回的参考列表。按原顺序查看，或在本机按刊名、题名、年份、DOI 和状态筛选。序号按 Crossref 返回顺序从 1 起算，可能与论文正文的引文编号不同。引用关系本身不能证明方法、基组或期刊分区。
3. 最多勾选 8 个首次出现且未指回本篇的 DOI。可先下载独立 JSON，包含原论文 DOI、来源、查询时间、条数、列表及当前选择。查看列表或下载清单不向项目添加题录。要取得文献题录，再将所选 DOI 带入补录，核对来源和公开范围后另行确认。新题录按原规则进入候选，原文方法、SCIE 和两套分区均须另核。

**怎样读条数**　声明数取 `reference-count` 或 `references-count`。缺失、冲突或非法均为未知。不读取表示被引次数的 `is-referenced-by-count`。实际条数取 `reference` 数组长度。列表未提供、格式异常或空列表都不能证明论文没有引用文献。仅处理前 1,000 项，超过部分单列。已处理项分为可查的唯一 DOI、重复 DOI、指回本篇、无 DOI、条目或 DOI 异常。重复指向首次出现的位置。指回本篇只说明标识相同，不能据此判断作者自引。

**请求与隐私**　`molweave.literature.trace.preview_trace(doi)` 复用现有 DOI 补录校验。仅在服务验证并消费一次性授权后调用 `trace.fetch_trace(doi)`，与已有 Crossref 查询共享限流，单次请求含排队预算 10 秒，响应体上限 2,500,000 字节。返回的单篇记录须与原 DOI 一致。不会自动重试、换源、递归追溯或访问返回链接。仅保留通过检查的结构化 DOI、年份、题名与刊名短提示，题名至多 180 字，刊名至多 120 字。可疑字段留空，不从无结构文本、作者或联系方式抽取信息。缺字段时仍可按序号核对。分享前请确认原论文、引用关系和勾选结果适合公开。

## 按 DOI 精确补录

1. 调用 `preview_dois(dois, source="crossref")` 离线检查 1–8 项输入。一次选一个来源，默认 Crossref，也可选 `source="openalex"` 或 `source="europe_pmc"`。支持常用 ASCII DOI、`doi:` 前缀和规范 `doi.org` 或 `dx.doi.org` 链接。统一小写并按首次出现顺序去重，展示每条 GET 请求。含账号、查询串、锚点、嵌套网址、路径或不可识别字符时整批不发送。含特殊符号的早期 DOI 可改用本地书目导入。
2. 核对公开范围并单独授权，服务层消费一次性预览后调用 `lookup_dois(project, plan, dois=view["dois"], source=view["sources"][0], online=True)`。Crossref 和 OpenAlex 只向所选的 `https://api.crossref.org/works/` 或 [OpenAlex 单条查询接口](https://help.openalex.org/api/get-single-entities/) `https://api.openalex.org/works/doi:` 追加已编码的 DOI。按序请求，整批时间预算 45 秒。忽略原输入网址，不访问出版商页面，不发体系、项目名、邮箱或其他个人信息。禁止重定向和静默切换来源，拒收 DOI 不一致的返回值。
3. 每项结果保存在 `.search_info["providers"]`，含来源、DOI、状态、数量及提示。未找到只说明该源本次未返回相应记录。部分失败保留成功项，限流后停止发送剩余项。题录缺作者或署名可能截断时标记 `partial`，不可直接导出。OpenAlex 优先采用论文署名，保留原序，1 月 1 日可能是占位日期，保守处理为年。已过两年但书目完整的记录可选入普通书目。
4. 仅返回本批候选，由服务层与项目题录合并后重算分区。相同 DOI 的新题录保留为待比对来源，不用较完整的作者、标题或日期覆盖旧项。各源规范化字段在 `source_records`，差异字段名见 `metadata_differences`。旧项目未保存的字段保持缺失。DOI 命中不证明计算方法、基组或相关性。

**Europe PMC 精确补录。** `_europe_doi.py` 在原 HTTPS 通道上只请求 `www.ebi.ac.uk/europepmc/webservices/rest/search`，单个 `DOI:"…"`，固定 JSON、4 项、core 字段，不携带应用密钥或访问全文。单项最多 10 秒，批次仍限 45 秒。核对响应条数、可见查询回显、每项 DOI、期刊类型和记录号。仅接受一项，或可互证且保留字段一致的 MED 与 PMC 镜像，后者取 MED。`pageInfo` 按字符串保留在页码，不能自动认定为文章号。`source_id` 保留来源与编号。空页、歧义、拒绝访问和超时分开报告。双源对照仍先查 Crossref，再查已选的 OpenAlex 或 Europe PMC，预览及查看差异不会写项目。详见[用户步骤](../../MANUAL.md#同-doi-双源对照)。

## 比对与校补

**优先查看本机已有的版本。** 例如从 Crossref 补录后作者缺失，后来又在同一项目和方案取得同 DOI 的 OpenAlex 题录，可以从原候选的校补入口查看已存来源。逐项对照题名、署名、刊名、时间、页码或文章号等。查看不联网，也不会改变原件的完整性。

1. 逐条核对来源、取回时间和缺项。保留作者原序，中文姓名的姓、名和拼写请对照出版物核实。OpenAlex 的 1 月 1 日可能是占位，已按年保存的日期继续只显示年。检索结果页码不作为论文页码。
2. 明确选择一个可用版本，查看相对当前草稿会改动及清空的字段，再整体带入。缺项留空，不从其他来源拼接。可以撤回或手动修订。另填核对依据，预览并确认后才形成普通书目副本，导出前还需勾选保存。
3. 本机记录使用了哪个版本、采用时的公开书目字段和之后改动的字段名。普通 RIS、ENW、CSL-JSON 只带最终书目与公开来源标识，不带私人依据、原件、来源快照或检索词。副本不能代替原文核对，不授予 SCIE、JCR JIF 或中科院分区资格。

`molweave.literature.stored.stored_sources(reference)` 按原顺序对照 `source_records` 的前 32 个版本，跳过 DOI 不符和来源不明的记录。只有公开渠道、时间、定位和字段一致且未标为残缺的版本才可带入。旧记录缺来源依据、署名截断、年份或刊号冲突、本地导入等只供对照。可疑字段会整项隐藏。此检查不能证明来源真实，也不代表已经核实。没有可用版本时可按原文手工校补，或另行授权双源比对。

双源比对需要另行预览并授权同一个 DOI 的两个请求。两份独立结果交给 `curation.compare`，用户可对照原文逐字段确认。以[这篇锂离子吸附文章](https://www.whxb.pku.edu.cn/article/2016/1000-6818/WHXB20160429.shtml)为例，2026-12-22 实测 Crossref 可提取“刘忠范”，另有一条作者数据无法识别，OpenAlex 返回“忠范 刘”。请核实姓名和次序，避免把不完整的署名直接写入个人文库。

手工新建、校补及复用产生独立的 `project.curated` 条目，仅供普通书目。原题录、对照值和校补依据留于本机项目。勿将副本传给 `merge_references`、`apply_rankings` 或 `review_reference`。普通 RIS/ENW 备注标明操作及来源，省略个人校补依据、原始选项和原项目检索词。严格引用及候选导出均跳过这些副本。

## 严格引用和普通书目

- `review_reference(reference, plan, review)` 登记用户亲自核对的候选原文。须有对应的 `reference_id/plan_id/doi`、`confirmed=true`、原文 HTTPS 链接 `source_url` 及 `method/basis/locator/relevance`。无轨道基组时注明力场或表示方式。题录须有日级日期、作者、刊名、标题、卷、页码或文章号。缺项、截断、过期、跨方案、已核对的方法均不可覆盖。链接仅记录。原始关联见 `original_match`，人工核对见 `user_review`，软件不能自行证明用户声明真实。
- `import_rankings(text, scheme=...)` 解析受信 UTF-8 CSV，分别存入 `project["rankings"]["jcr"]` 或 `["cas"]`。导入、核对、撤回、选择及导出前用 `apply_rankings(references, rankings)` 重算。检索、核对、重算均可传 `as_of=date(...)` 固定测试日。生产按本地当天往前两年，含首尾，闰日回退至 2 月 28 日。
- `rank_changes.contrast` 按题录编号对照两次实际核验结果，不以最佳档位推断能否保留。只认同一方案、同一筛选前后都符合条件的已选项。换表可能改变 SCIE 收录依据，须同时核对另一体系资格。清除后按原有公开依据重算。普通书目选集不变。
- 2026-12-29 对照昆明医科大学机构库，仅复核 2025 数据年度 Multidisciplinary Sciences 三刊的 Q1 名次与 JIF。依次为 Nature Communications 9/141（18.1）、Scientific Data 17/141（7.2）、Scientific Reports 21/141（4.9）。逐刊链接见源码 `rankings.py` 和根 README。旧报告保留生成时的快照，中科院大类历史版与论文原文证据均独立。
- 严格集按 `eligible.jcr` 或 `eligible.cas` 分别筛选。要求近两年、SCIE、已核实的期刊题录及相关方法步骤，且该体系处于前两区。ESCI、收录冲突和日期不完整均不通过。会议、图书和学位论文不套用期刊分区。`verified` 表示至少一个体系满足要求，`quartile` 仅显示最佳 JCR 学科区。来源见 `article_evidence/scie_evidence/rankings/evidence`。导入行标记 `origin=user`，不能据此自动通过方法核验。
- 普通书目可选录所有年份、未知分区、无 DOI 和非 SCIE 的完整题录。至少提供作者、题名、载体和年份。缺 DOI 时省略相应字段。普通书目和待核候选均不自动成为方法证据。

| 调用方式 | 写入文件 | 传入范围 |
| --- | --- | --- |
| `export_endnote(references, out_dir)` | `references.ris` 与 `references.enw` | 已按所选体系、区和方案复核并勾选的严格引用 |
| `export_bibliography(references, out_dir)` | `bibliography.ris` 与 `bibliography.enw` | 用户另选的普通书目，备注保留核实状态 |
| `export_candidates(references, out_dir)` | `candidates.ris` 与 `candidates.enw` | 未合格且题录完整的待核候选，建议导入临时库 |

传入独立的已有目录，禁止覆盖。输出为 UTF-8，空选择不写文件。EndNote 分别选 Reference Manager (RIS) 或 [EndNote Import](https://docs.endnote.com/docs/endnote/2025/v1/windows/en/content/08import/creating_a_taggedenimprtfl.htm)，同组任选一份导入。文章号用 C7 和 %]，页码另存，备注用 N1 和 %Z。

## 用 CSL-JSON 离线写作

保存严格引用或普通书目后，下载相应的 `.csl.json` 文件。候选文件单独存放，供查阅原文和补全题录。每组只需导入一种格式。未选文献或没有可导出条目时，该组不生成空文件。

| 文件 | Python 的 `kind` | 适用范围 |
| --- | --- | --- |
| `references.csl.json` | `references` | 已保存并通过当前筛选的严格文献，仅支持实际核对过的步骤 |
| `bibliography.csl.json` | `bibliography` | 独立保存的普通书目，可含无 DOI 的文章、图书和人工校补副本 |
| `candidates.csl.json` | `candidates` | 当前方案下题录完整的未核候选，建议用临时库 |

**Pandoc** 可直接读取下载的文件。在 Markdown 正文里用方括号包住 `@` 和条目的完整 `id`，例如 `[@mw-0123456789abcdef0123]`（请换成文件里的实际值）。把正文和书目放在同一目录，运行以下命令生成 Word 文档。

```sh
pandoc paper.md --citeproc --bibliography=bibliography.csl.json -o paper.docx
```

**Zotero** 可尝试从文件导入 CSL-JSON。导入后请抽查作者的姓名顺序、页码和文章号。不同样式显示的字段可能不同。旧版题录、团体署名和无法确认姓与名的作者按 `literal` 原样输出，部分样式会显示整名。仅在导入时已有明确的 `family`、`given` 且整组署名与当前记录一致时保留拆分。人工校补或复用的副本按显示姓名导出。

**在 MolWeave 中复用**时，选择本地题录导入，打开 `.json` 文件或粘贴整个数组，预览后确认。每批 1–500 条，最多 200 万字符。仅支持[官方 CSL 数据格式](https://resource.citationstyles.org/schema/v1.0/input/json/csl-data.json)的常用子集。导回的题录按本地来源重新核对，文件里的标识、备注、链接、分区或核验声明不能授予严格引用资格。

- `issued.date-parts` 保留已知年、月、日的精度。只知道年份时写成 `[[2024]]`。卷、期、页码和文章号分别写入 `volume`、`issue`、`page` 和 `number`。样式可能只显示页码和文章号之一。未确认的 DOI、ISSN 和语种省略。
- 期刊文章和科研综述使用 `article-journal`，综述另标 `genre="Review article"`，避免被排版为对特定作品的评论。导入时跳过独立评论类型 `review`。会议论文用 `paper-conference`，其他资料用 `document`，载体均存入 `container-title`。图书和学位论文用 `book`、`thesis`，出版或授予单位存入 `publisher`。
- `id` 由规范 DOI 或题名、首位作者、载体和年份派生，同一题录跨选集可复用。无 DOI 题录更正上述字段后，引用键可能改变。合并多个文件前请去重。`note` 只标明本次导出用途，`source` 只列已知来源名称。检索词、个人笔记、原文核对内容和项目内部标识均不写入。
- Python 调用 `export_csl(references, kind="bibliography")` 返回无 BOM 的 UTF-8 数组字节，无合格条目时返回 `b""`。接口不写文件。调用方先按当前方案、日期、分区和已保存选择确定传入集合。三种输出格式沿用相同的资格检查和首条去重顺序。

## 数据与局限

2026-12-22 核查截面包含 7 刊、106 篇、140 条方法步骤。逐 DOI 对照 Crossref 与 Europe PMC 原文的题名、作者、日期、卷期和文号。链接在各条结果中。`coverage` 的 `method_basis` 限所列步骤的方法与基组一致，`method` 为部分支持，`analysis` 为独立分析步骤，`sampling` 为构象预筛，`candidate` 待核，`user_review` 为人工来源。内置证据随窗口滚动退出，不自动更新。

[金簇晶体二聚体](https://www.nature.com/articles/s41467-025-65637-8)支持 PBE0/def2-SVP 固定几何单点与前线轨道，未覆盖水二聚体反平衡校正。[相对酸度](https://www.nature.com/articles/s41467-025-58622-8)仅支持以参比酸做 IPER 的步骤。[ETKDGv3 与 MMFF94s](https://www.mdpi.com/2079-4991/16/20/1316)仅支持预筛，未核到该刊中科院大类分区。[QCML](https://www.nature.com/articles/s41597-025-04720-7)支持 GFN2-xTB 的能量、力和 Mulliken 电荷步骤，未验证特定锂配位构型排序。[电解液二聚体](https://www.nature.com/articles/s41467-025-59955-0)使用 GBSA 优化几何，仅作为气相单点方案的背景候选。

[掺杂氧化铟](https://www.nature.com/articles/s41467-026-72876-w)的图 7d 支持在氧空位模型上以 HSE06 求分元素态密度。[非晶铟镓锌氧化物](https://www.nature.com/articles/s41598-026-40769-z)支持周期模型的缺陷电子态复核。两项均未验证铝掺杂 ZnO 的带电缺陷校正或载流子浓度。[氧化钨](https://www.nature.com/articles/s41467-025-58004-0)调整了精确交换比例，[ZnO 掺杂研究](https://www.nature.com/articles/s41598-026-37977-y)只对纯 ZnO 带隙使用 HSE06，在该方案下均列为背景候选。

[JCR 2026 发布版](https://ir.clarivate.com/news-events/press-releases/news-details/2026/Clarivate-Releases-Journal-Citation-Reports-2026/default.aspx)采用 2025 数据年度的 [JIF 学科分区](https://supportcenter.clarivate.com/s/article/Journal-Citation-Reports-Quartile-rankings-and-other-metrics?language=en_US)。收录与排名分别核查，来源为出版商及公开机构库的期刊信息。中科院大类取 2025 历史版，依据见[昆明医科大学机构库的期刊栏示例](https://ir.kmmu.edu.cn/Document/Detail/BC3869E60BB97A738C030048C0406CC1.html)。[中科院文献情报中心声明](https://nssc.ac.cn/library/dtxx/202604/t20260409_8183275.html)自 2026 年停更。2026 年论文只可对照明确标年的历史版。内置数据为有限公开证据，未附商业数据库，动态网页可能更新。

## GFN2-xTB 与 ALPB 的证据范围

`xtb-alpb` 的默认建议在体系词外加入 GFN2-xTB、ALPB、隐式溶剂与受支持的介质名，可在预览时改写。气相计算、GBSA 和 ALPB 分别匹配。[ALPB 方法原始论文](https://doi.org/10.1021/acs.jctc.1c00471)发表于 2021 年，仅用于方法背景。用户核对原文时请在方法或表示方式中明确 GFN2-xTB 和 ALPB，并说明原文是否对同一几何比较气相与隐式介质。软件不能代为核实人工声明。

| 原文位置 | 可支持的范围 |
| --- | --- |
| [Nanomaterials 第 2.1、2.6 节](https://www.mdpi.com/2079-4991/16/20/1316) | 聚合物界面模型在同一优化几何上比较真空与多种 ALPB 介质能量。仅支持这一步。JCR 2025 年度 Q2，中科院大类暂无已核实依据 |
| [Communications Chemistry 的 3D structure generation procedure](https://www.nature.com/articles/s42004-025-01881-9) | 有 ALPB 单点，未核实同几何气相对照，本库无该刊已核分区。仅作候选 |
| [Nature Communications 的 Dimer calculations](https://www.nature.com/articles/s41467-026-77857-7) | 比较真空及 ALPB 乙醇中的独立优化结果。仅作候选 |
| [Molecules 第 3.5 节](https://www.mdpi.com/1420-3049/31/19/3422) | 乙腈中做 GFN2-xTB 与 ALPB 构象采样、预优化。仅作候选 |

以上工作均不能验证聚醚锂示例的具体差值、`gsolv` 约定、力与电荷差或实验溶剂化自由能。分区与原文覆盖范围独立核验。

## 受信表

JCR 示例采用完整列。期刊全称和 ISSN 至少填一项，同时提供时须一致。每刊每年每个学科一行。六列简表可省去最后三列，未知期刊仍须另有 SCIE 依据。完整列须注明索引和独立出处，JIF 可留空。

```csv
journal,issn,year,category,rank,source,index,index_source,jif
Molecules,1420-3049,2025,"Chemistry, Multidisciplinary",Q2,https://www.mdpi.com/journal/molecules/stats,SCIE,https://www.mdpi.com/journal/molecules/,5.1
```

中科院大类示例每刊每年一行，支持升级版 2019–2023 和 2025。区号填 1 至 4，完整列的 JIF 留空。

```csv
journal,issn,year,category,rank,source
Nature Communications,2041-1723,2025,综合性期刊,1,https://ir.kmmu.edu.cn/Document/Detail/CE1BC081347834F515B8D2D1DC48F9C0.html
```

各自优先用该刊用户表最新年份的全部分类，未命中回退公开证据。只导入有权使用且核准的表。软件检查格式、ISSN 校验位、已知刊名冲突及部分错误来源，不能鉴别授权或断言用户来源真实。SJR、CiteScore、JCI、小类或新锐分区均不能替代。

## 验证

0.35.0 的查刊与单刊单元测试遍历本机目录，并以离线 HTTPS 替身模拟 OpenAlex 近似刊名、缺刊号、限流和回显。合成文章用于核对主来源、显式刊号、类型、页码、日期、跨源合并和导出。这些测试不能确认实时命中或上游可用性。

0.11.0 以本地 CSL 官方 Schema 核对导出数组，用 Pandoc 3.9 回读三类题录与全部 106 条内置公开书目信息，并以合成数据生成和检查 DOCX。测试工具不随产品分发。未启动 Zotero 或 Word 桌面客户端。

0.8.1 使用离线 HTTPS 传输替身和虚构的测试值，核对七个检索入口、双源 DOI、跨项目隔离、401/403/429、重定向与回显拦截。未用真实密钥验证在线授权或剩余额度。

在项目环境运行 `python -m pytest tests/literature`。覆盖滚动窗口、隐私预览、跨源去重、旧项目、部分失败、独立分区、原文核对、国内期刊冲突及三组导出。0.8 核对三种软件记录、集体作者、单次下载与报告归档的一致性，并检查 ALPB 与气相证据隔离。0.7 以 ACS Omega 实连两个通用入口，核对实际刊号、跨源重复、授权、重启和导出。以中文题名词复核大写 X、空页和 DOAJ 作者缺项。0.7 未实连 OpenAlex。0.6 在临时项目以公开词 `hydrogen bond` 分别实连 Crossref 和 DOAJ 第 1、2 页，验证预览、独立授权、原始位置和历史持久化。OpenAlex 实连返回 HTTP 429，正常分页只用合成响应验证。0.5 使用公开词实连两个 DOAJ 入口，检查真实作者缺项、无 DOI、按年或月发表、期刊语种和多入口去重。此前已验证其余五个检索入口及 DOI 精确补录。限流、撤稿提示、重定向和总超时用合成响应验证。RIS 用 rispy 0.10.0 独立回读，RIS 和 ENW 均用本地导入器往返检查。未启动商业 EndNote，未在 Linux 或 Windows 原生客户端实测导入。

MolWeave 机理谱 · MolWeave contributors · https://github.com/JuuWaii/molweave

Copyright (c) 2026 MolWeave contributors。下载、使用、修改和分发均须保留来源。非商业免费，商用须事先另行书面许可，详见根目录 [LICENSE](../../LICENSE) 与 [NOTICE](../../NOTICE)。

### 从已保存的题录找可能的 DOI

`doi_finder.preview` 只生成实际请求说明。`molweave.doi_finder` 绑定当前方案和原条目，另获一次确认后经现有 Crossref 通道发出一次 `query.bibliographic` 查询。按题名或单个 ISSN 加年、卷、首页或文章号，绝不组合两路自动补查。`doi_finder.results` 只按原位置列出期刊 DOI，按条目自身 ISSN 核对单刊，按返回的 `issued` 精度显示年月日。仅用户核对原刊才能将所选 DOI 填入草稿。保存、查重和普通书目勾选保持独立，不写在线检索历史或方法证据。接口参考 [Crossref REST API](https://www.crossref.org/documentation/retrieve-metadata/rest-api/)。

## 本机题录对照

`doi_file.results` 只接收当前无 DOI 的期刊原件、已解码文本、格式及项目内已有 DOI。沿用 `bibliography.parse_doi_items` 的原位置、跳过项和字段检查。题名保留符号与大小写，刊号、日期精度、卷期和首页或文章号分别核实。中英文题名有独立的人工复核门槛。同 DOI 冲突或仍有多个候选时不代选。服务端 `doi_finder` 只给有效位置和 DOI 的一次带入许可。公开检索与本机核对分开，限流时不重试，不传本机文本。此流程不改变方法、分区或引用资格。
