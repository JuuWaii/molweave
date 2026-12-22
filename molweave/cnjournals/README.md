# 国内期刊专查

[MolWeave 机理谱](https://github.com/JuuWaii/molweave) · MolWeave contributors · 见根目录 LICENSE 和 NOTICE。

本模块使用 Python 3.11 标准库。工作台选择“国内 · Crossref”或“国内 · OpenAlex”，每行填写一个公开检索词。可以点选目录，或单独一行输入完整中文刊名、英文刊名或 ISSN。以下示例限定《物理化学学报》。

```text
物理化学学报
锂离子
```

可指定多刊，未指定时查目录全部刊号。仅输入刊名时按出版时间倒序。目录含中文刊和国内出版的英文刊，学科仅供导航。检索不按作者所属机构、题名文字或网站判断期刊国别。

## 两个可选来源

| 来源 | 离线预览 | 经本次确认后联网 | 请求目标 |
| --- | --- | --- | --- |
| cn_crossref | `preview_crossref` | `search_crossref` | [Crossref](https://www.crossref.org/documentation/retrieve-metadata/rest-api/rest-api-filters/) 的 `https://api.crossref.org/works` |
| cnjournals | `preview` | `search` | [OpenAlex](https://help.openalex.org/api/filtering/) 的 `https://api.openalex.org/works` |

四个函数均接收 `(terms, date_from, date_to, limit=15)`。每次 1 至 12 个词，日期 YYYY-MM-DD，起点可选 1000-01-01，每来源 1 至 50 条。预览完整列出请求地址、上游和参数。调用方须先核对预览并取得本次授权。每个已选来源只发一次 GET，不使用密钥、不跟随重定向、不自动重试或切换服务。两个入口分别与对应通用入口共用数据和配额，同一题录不能重复作为独立证据。

- **Crossref** 用重复的 ISSN 筛选项限定期刊。保留原文，首个主题词查标题，多词时再用全部主题词检索题录。中文首词须完整出现在题名中，英文检索由上游按相关性匹配。复核刊号和中英文刊名，保留原刊名、DOI 与日期精度。缺少语种时记为未知。若过度简略的日期跨过检索边界，则略过。作者信息缺失或疑似机构地址时标记不完整。过滤明显的撤稿或更正通知，无法据此排除全部撤稿。
- **OpenAlex** 按主刊 ISSN、日期、中英文语种和撤稿标记筛选。多个主题词要求首词并至少匹配其余词中的一个。部分英文术语加列中文对照词。保留无 DOI 记录与 OpenAlex 编号。仅保留已知出版方的 HTTPS 原文入口。若 1 月 1 日可能为占位日期，按年判断。
- 返回题录列表，附 `.status`、`.warnings`、`.rate_limited`。异常时不生成替代记录。结果可能少于上限。未核实的题录仅供筛选，普通书目和严格参考文献的审查、合并及导出由 `literature` 负责。

## 离线目录与维护

`catalog()` 返回中英文刊名、ISSN、学科及核验链接。`portals()` 提供[知网](https://www.cnki.net/)、[万方](https://www.wanfangdata.com.cn/)、[维普](https://qikan.cqvip.com/)和[国家科技期刊平台](https://opaj.napstic.cn/periodicals)的人工入口。两者均不联网。

新增期刊时，先据出版方和 ISSN 数据核验中英文刊名、刊号及出版地，再在 `_catalog.py` 的 `_JOURNALS` 增加一条记录。两个来源、Web 目录和导入识别共用该表。若上游合并了[历史刊号](https://www.chem.pku.edu.cn/wangjb/docs/20210330152505324949.pdf#page=19)，补充 `_PERIODS` 的出版年份。需要保留 OpenAlex 返回的原刊入口时，在 `_online.py` 的 `_PUBLISHERS` 登记域名及路径前缀。

从仓库根目录运行 `python -m pytest -q tests/cnjournals`。离线案例包括[中文题录](https://doi.org/10.1360/zb2010-40-4-357)、[国内英文刊](https://doi.org/10.1016/j.jechem.2020.11.012)、[无 DOI 历史题录](https://openalex.org/W876428149)、[化工进展](https://hgjz.cip.com.cn/CN/Y2019/V38/I07/3253)导入、RIS/ENW 导出、同上游去重与限流。
