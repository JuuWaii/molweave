# 国内期刊专查

[MolWeave 机理谱](https://github.com/JuuWaii/molweave) · MolWeave contributors · 见根目录 LICENSE 和 NOTICE。

本模块使用 Python 3.11 标准库和项目内的 `literature`。在工作台选择国内期刊来源，每行填写一个公开检索词。可点选目录，或单独一行输入中文刊名、英文刊名、已登记别名或 ISSN。例如选国内 DOAJ，将发表时间放宽至涵盖 2018 和 2023 年，再预览以下两行。

```text
全球能源互联网
锂离子
```

同一刊也可输入 `ISSN: 2096-5125`。多个刊名取并集，未指定时查询全部目录。用《》标明刊名时，未识别的刊名会提示核对。只给刊名时，Crossref 与 OpenAlex 按出版时间倒序，DOAJ 保留接口顺序。

## 选择国内刊物或指定单个 ISSN

- **按国内目录选刊**时，每行输入一个中英文刊名、已登记的罗马字别名或刊号。多个刊号请分行填写。例如选国内 DOAJ，输入 `Tongxin xuebao` 和 `光纤` 两行，可查[《通信学报》](https://www.joconline.com.cn/zh/home/)。[印刷版 1000-436X](https://portal.issn.org/resource/ISSN/1000-436X) 和[电子版 2097-5562](https://portal.issn.org/resource/ISSN/2097-5562) 在本地指向同一刊。结果只保留上游实际报告的刊号，缺失的 DOI 或语种不猜测。
- **按一个确切的 ISSN 查询**时，选择通用 Crossref、DOAJ 或两者，在指定 ISSN 框填写一个校验位有效的刊号，另填公开主题词。该入口支持目录外刊号，按单号核对文章，不扩展到另一版本。仅限通用来源，混选国内入口时须先调整来源或清除指定 ISSN。未指定时省略 `journal_issn`。
- 目录选刊和指定单号都只是查询条件。仅凭关键词、用户填写的刊号、相似刊名或中文题名，不能认定国内归属、文章语种、SCIE 收录、分区或原文核验。题录实际刊号缺失或冲突时，不使用用户填写的刊号补齐。

例如，中文刊[《全球能源互联网》](https://www.gei-journal.com/cn/elsePage/aboutUs.html)（Journal of Global Energy Interconnection，2096-5125）与英文刊 [Global Energy Interconnection](https://www.gei-journal.com/en/) 是不同的目录项。英文刊的[印刷版 2096-5117](https://portal.issn.org/resource/ISSN/2096-5117) 和[电子版 2590-0358](https://portal.issn.org/resource/ISSN/2590-0358) 同属一刊。查询英文刊可用 `energy storage`，例如[这篇储能论文](https://doi.org/10.1016/j.gloei.2020.10.004)。

## 三个可选来源

| 来源 | 离线预览 | 经本次确认后联网 | 请求目标 |
| --- | --- | --- | --- |
| cn_crossref | `preview_crossref` | `search_crossref` | [Crossref](https://www.crossref.org/documentation/retrieve-metadata/rest-api/rest-api-filters/) 的 `https://api.crossref.org/works` |
| cnjournals | `preview` | `search` | [OpenAlex](https://help.openalex.org/api/filtering/) 的 `https://api.openalex.org/works` |
| cn_doaj | `preview_doaj` | `search_doaj` | [DOAJ](https://doaj.org/api/docs) 的 `https://doaj.org/api/search/articles/` |

六个函数均接收 `(terms, date_from, date_to, limit=15, *, page=1)`。每次 1 至 12 个词，日期 YYYY-MM-DD，起点可选 1000-01-01。用关键字 `page` 选择第 1 至 10 页，`limit` 设定每个来源每页 1 至 50 条。两项都只接受整数。预览完整列出请求地址、上游和参数。调用方须先核对预览并取得本次授权。每个已选来源只发一次 GET，默认匿名，不跟随重定向、不自动重试或切换服务。每个国内入口和对应通用入口共用数据和配额，同一题录不能重复作为独立证据。

仅国内 OpenAlex 的 `search` 另接收可选关键字 `openalex_api_key`。确认时按用户选择传入，仅用于本次 `https://api.openalex.org` 的 Bearer 请求头。预览、国内 Crossref 和国内 DOAJ 不接收密钥。见[访问方式](../literature/README.md#openalex-本次访问方式)。

- **DOAJ** 仅查文章。用 `bibjson.journal.issns` 限定刊物及已核对的其他刊号。首个主题词查题名，其余词至少一个命中题名或摘要。按年查询后在本地复核日期。刊名与刊号须匹配同一目录项，国别冲突、年代不符或缺文章编号时跳过。保留上游原刊名、DOAJ 文章链接、期刊语种和文章语种，缺 DOI 时不补造。数据库更新时间不能代替出版日期。无命中不能推断期刊收录状态。
- **Crossref** 用重复的主刊 ISSN 筛选项限定期刊。首个主题词查标题，多词时再用全部主题词检索题录。中文首词须完整出现在题名中，英文检索由上游按相关性匹配。复核刊号和刊名，保留原刊名、DOI 与日期精度。取最早发表记录。若另有在线或印刷日期证明此前已发表，则不能作为起始日之后首次发表的候选。缺少语种时记为未知。作者信息缺失或疑似机构地址时标记不完整。过滤明显的撤稿或更正通知，无法据此排除全部撤稿。
- **OpenAlex** 按主刊 ISSN、日期、中英文语种和撤稿标记筛选。多个主题词要求首词并至少匹配其余词中的一个。部分英文术语加列中文对照词。保留无 DOI 记录与 OpenAlex 编号。仅保留已知出版方的 HTTPS 原文入口。若 1 月 1 日可能为占位日期，按年判断。

## 只有年或月时如何筛选

国内三个 `search*` 函数另接收仅限关键字的 `include_partial_dates=False`，只接受布尔值。默认要求已知日期所代表的全年、整月或当天完全落在起止日之间，含首尾两天。工作台显式勾选保留日期不确定的候选并重新预览、确认后，才会额外保留部分相交的年或月。按真实月末计算闰日。日期缺失、非法或完全在范围外的记录均不保留。

以 2025-01-01 至 2026-12-24 为例。

| 来源提供的发表日期 | 默认 | 勾选后 |
| --- | --- | --- |
| `2025`、`2026-11`、`2026-12-24` | 保留 | 保留 |
| `2026`、`2026-12` | 跳过 | 提示日期不确定，供核对 |
| `2026-12-25`、`2027`、无效的 `2026-02-29` | 跳过 | 跳过 |

开关仅影响本页本地判断。工作台在预览和历史中记录选择，三个底层 `preview*` 的请求地址、日期参数、主题词和页码均不变。上游未返回的记录无法靠此选项找回。通用来源沿用原策略。候选保留原日期精度，不补齐月份或日期，不自动入选，也不据此核实收录、分区、方法或主张。若同页同一 DOI 或无 DOI 记录的同一来源编号重复出现，优先保留日期完全落在范围内的记录及其原始位置。

成功或明确空页时，返回列表的 `.date_stats` 按本页去重前的原始条目计数。`checked` 表示通过其他条件、日期有效且参与判断的条数，`excluded` 表示其中按日期筛除的条数，`partial` 表示因开启选项而保留的边界条数，默认是 0。重复记录可能使计数大于去重后的条数。超时、限流或错误时该属性为 `None`。

## 选页与核对

选页、改词、换刊或调整每页条数后，都需重新预览并单独确认。只请求所选页，不下载前面的页，也不自动补齐本页。第一页沿用各接口的默认起点。例如每页 3 条查第 2 页时，各来源采用以下参数。

| 来源 | 每页条数 | 第 2 页起点 |
| --- | --- | --- |
| [Crossref](https://api.crossref.org/swagger-ui/index.html) | `rows=3` | `offset=3`，即 `(page - 1) * limit` |
| [OpenAlex](https://help.openalex.org/api/paging/) | `per_page=3` | `page=2` |
| [DOAJ](https://doaj.org/api/docs) | `pageSize=3` | `page=2` |

`url` 和 `params` 给出实际请求。若响应明确回传不同的页码、偏移量或每页条数，程序会拒收。每条结果中的 `page`、`limit`、`position` 分别表示请求页、每页上限和原始页内位置。位置从 1 起算，本地排序、过滤和去重后仍保留原值。索引和相关性排序可能改变，跨页可能重复。本页不足条数或为空都不能证明已经查完。

结果列表附 `.status`、`.warnings`、`.rate_limited`。OpenAlex 拒绝访问时返回 `auth_error`。限流时 `.rate_limited` 为真，有效的 `Retry-After` 可给出 `.retry_after_seconds` 和 `.retry_at`（UTC），未知时为 `None`。兼容旧调用，直接匿名调用 `search` 遇 429 的 `.status` 仍为 `error`，工作台统一显示 `rate_limited`。异常时不生成替代记录。未核实的题录仅供筛选，普通书目和严格参考文献的审查、合并及导出由 `literature` 负责。

## 离线目录与维护

`catalog()` 返回 64 个目录项，包括历史刊名，保留 0.7 原有 58 项的顺序。`issn` 是主刊号，`issns` 首项为主刊号。每条含 `name`、`english_name`、`aliases`、学科、出版方或机构资料链接和 ISSN 核验链接。`languages` 是已知期刊语种提示，空列表表示尚未确定，不能据此推断单篇文章的语种。学科仅供导航，目录不承诺来源覆盖、SCIE 收录、分区或文章质量。

`match_journal(term)` 只按整行匹配，返回对应的目录项副本或 `None`。例如 `Gongye shui chuli` 可定位[工业水处理](https://www.iwt.cn/)。[Nano Research Energy](https://www.sciopen.com/journal/2791-0091) 的[印刷版](https://portal.issn.org/resource/ISSN/2791-0091)和[电子版](https://portal.issn.org/resource/ISSN/2790-8119)定位同一刊。期刊归属不能由作者姓名、单位、题名文字或网站域名推断。

其他可按中文名查询的英文期刊包括[超分子材料](https://cmse.buct.edu.cn/2022/1101/c4920a173516/page.htm)（[Supramolecular Materials](https://www.keaipublishing.com/en/journals/supramolecular-materials/)）、[先进粉体材料（英文）](https://news2.csu.edu.cn/info/1002/163684.htm)（[Advanced Powder Materials](https://www.keaipublishing.com/en/journals/advanced-powder-materials/)）和[材料导报：能源（英文）](https://pilab.dhu.edu.cn/qjl/2023/0406/c17370a322415/page.htm)（[Materials Reports: Energy](https://www.keaipublishing.com/en/journals/materials-reports-energy/)）。上游如果使用英文或罗马字刊名，DOAJ 与 Crossref 题录保留原名。

### 溶液、药物分析与稀土材料选刊

以下名称和刊号用于本地选刊。表中链接指向期刊或主办机构资料。核对时先看完整刊号，再看中英文全称和主办单位。

| 中文刊名 | 英文刊名 | ISSN | 核对提示 |
| --- | --- | --- | --- |
| [盐湖研究](https://www.sciengine.com/JSLR/authorCenter?scroll=section_3) | Journal of Salt Lake Research | 1008-858X | [青海盐湖研究所](https://isl.cas.cn/xwdt/xwzx/202401/t20240131_6980701.html)主办，刊号末位是 X。 |
| [分析化学](https://ciac.cas.cn/xwdt/zhxw/202412/t20241209_7453162.html) | Chinese Journal of Analytical Chemistry | [0253-3820](https://portal.issn.org/resource/ISSN/0253-3820) | 可用 Fenxi huaxue。单独输入 Analytical Chemistry 不能选中该刊。 |
| [药物分析杂志](https://ywfx.nifdc.org.cn/CN/column/column1.shtml) | Chinese Journal of Pharmaceutical Analysis | [0254-1793](https://portal.issn.org/resource/ISSN/0254-1793) | 中国药学会主办，可用 Yaowu fenxi zazhi。 |
| [药物分析学报（英文）](https://ppa.xjtu.edu.cn/JPAzz.htm) | Journal of Pharmaceutical Analysis | [2095-1779](https://portal.issn.org/resource/ISSN/2095-1779) | 西安交通大学主办，英文全称以 Journal 开头。 |
| [中国稀土学报](https://xtxb.cbpt.cnki.net/portal) | [Journal of the Chinese Society of Rare Earths](https://xtxbe.cbpt.cnki.net/portal) | [1000-4343](https://portal.issn.org/resource/ISSN/1000-4343) | 可用 Zhongguo xitu xuebao。 |
| [稀土学报（英文版）](https://xtxb.cbpt.cnki.net/portal/journal/portal/client/news/xtxb_277eff6a-932e-47e9-89e8-c6c7f4847abc) | Journal of Rare Earths | [1002-0721](https://portal.issn.org/resource/ISSN/1002-0721) | 与中文版分别登记，两个刊号需分开核对。 |

《分析化学》的历史英文刊名 [CHINESE JOURNAL OF ANALYTICAL CHEMISTRY (CHINESE VERSION)](https://openalex.org/sources/S88565281) 仅对应 `0253-3820`。检索时保留完整版本后缀。刊名、刊号或来源国别冲突时，国内归属仍待核实。刊名中的 Chinese 不能用于判定文章语种、SCIE 收录或期刊分区。

例如在国内来源中分三行输入 `1000-4343`、`1002-0721` 和 `配位`，可预览两刊联合检索。若导入题录的刊名与刊号指向不同刊物，国内归属待核对。也可按下方人工入口查阅期刊资料，跨平台收录情况和全文权限请以各平台为准。

### 罗马字刊名示例

要复查罗马字刊名，可选择国内 DOAJ、放宽日期范围，按下面四行输入，预览每页 4 条的第 2 页。实际命中随上游改变。

```text
Gaoya dianqi
Liaoning Gongcheng Jishu Daxue Xuebao. Ziran Kexue Ban
四川大学学报. 自然科学版
锂离子
```

对应的刊名及出版地可在 ISSN 登记中核对，分别为[高压电器](https://portal.issn.org/resource/ISSN/1001-1609)、[辽宁工程技术大学学报（自然科学版）](https://portal.issn.org/resource/ISSN/1008-0562)和[四川大学学报（自然科学版）](https://portal.issn.org/resource/ISSN/0490-6756)。选刊按刊名全称或已核对别名定位，检索时限定刊号，返回题录保留原刊名。

`portals()` 提供[知网](https://www.cnki.net/)、[万方](https://www.wanfangdata.com.cn/)、[维普](https://qikan.cqvip.com/)和[国家科技期刊平台](https://opaj.napstic.cn/periodicals)的人工入口。目录和入口均不联网。

新增期刊前，先核验刊名、刊号和出版地，再在 `_catalog.py` 的 `_JOURNALS` 增加资料与证据链接。按需补充 `_ALIASES`、`_EXTRA_ISSNS`、`_LANGUAGES`。若上游合并了[历史刊号](https://www.chem.pku.edu.cn/wangjb/docs/20210330152505324949.pdf#page=19)，补充 `_PERIODS` 的出版年份。需要保留 OpenAlex 返回的原刊入口时，在 `_online.py` 的 `_PUBLISHERS` 登记域名及路径前缀。

从仓库根目录运行 `python -m pytest -q tests/cnjournals`。离线案例包括 [DOAJ 中文题录](https://doaj.org/article/9b28d0ab5e6845a6a23107de46e2e817)、[DOAJ 无 DOI 题录](https://doaj.org/article/b605375d596b4496ba0f6cadf2bf3699)、[中文期刊](https://doi.org/10.1360/zb2010-40-4-357)、[国内英文刊](https://doi.org/10.1016/j.jechem.2020.11.012)、[无 DOI 历史题录](https://openalex.org/W876428149)、[化工进展](https://hgjz.cip.com.cn/CN/Y2019/V38/I07/3253)导入、RIS/ENW 导出、同上游去重与限流。测试中使用的节选及合成边界条件不作为内置题录。
