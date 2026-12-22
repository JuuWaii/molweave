# 国内期刊专查

[MolWeave 机理谱](https://github.com/JuuWaii/molweave) · MolWeave contributors · 见根目录 LICENSE 和 NOTICE。

本模块使用 Python 3.11 标准库。工作台勾选“国内期刊”，每行填写一个公开检索词。可单独一行写完整中文刊名、英文刊名或 ISSN。例子如下。

```text
高等学校化学学报
锂离子
```

可填写多本期刊，未指定时查本地目录全部刊号。只写刊名时按出版时间倒序。多个主题词要求首词并匹配其余词中至少一个。部分英文术语会加列中文同义词，以本机预览为准。上游可能在题名之外命中，请复核题意。

## 接入

- `catalog()` 返回本地中英文刊名、ISSN、学科、出版机构或目录链接及 ISSN 核验入口。`portals()` 返回[知网](https://www.cnki.net/)、[万方](https://www.wanfangdata.com.cn/)、[维普](https://qikan.cqvip.com/)和[国家科技期刊平台](https://opaj.napstic.cn/periodicals)的人工入口。两者均不联网。
- `preview(terms, date_from, date_to, limit=15)` 离线生成实际请求的地址、参数和说明。每次 1 至 12 个词，日期为 YYYY-MM-DD，起点可选 1000-01-01，条数 1 至 50。
- `search(terms, date_from, date_to, limit=15)` 是联网接口，仅供上层校验预览、取得本次授权后调用。固定向 [OpenAlex](https://help.openalex.org/api/filtering/) 的 `https://api.openalex.org/works` 发送一次 GET。与通用 OpenAlex 共用数据，不能作为两份独立证据。无密钥、重定向、自动重试或替代来源。返回题录列表，附 `.status` 和 `.warnings`。限流、超时或异常时不生成替代记录。
- 仅接收目录中刊物的中英文论文及综述。复核主刊 ISSN、日期和撤稿标记，不按作者所属机构认定国内期刊。保留无 DOI 的记录与 OpenAlex 编号。原文链接仅保留已知出版方的 HTTPS 入口。无可靠月日或 1 月 1 日疑为占位时按年处理，查询未覆盖完整该年的记录会跳过。
- 目录学科仅供导航。上游收录和字段可能不完整。本模块不抓全文、订阅 RSS、推断分区或认定方法证据。普通书目和严格参考文献的审查、合并及导出由 `literature` 负责。

## 维护与验证

新增期刊时，先据出版方和 ISSN 数据核验中英文刊名、刊号及出版地，再在 `_catalog.py` 的 `_JOURNALS` 增加一行。检索与导入识别共用目录。若上游合并了[历史刊号](https://www.chem.pku.edu.cn/wangjb/docs/20210330152505324949.pdf#page=19)，补充 `_PERIODS` 的出版年份。仅需保留稳定的原刊入口时才在 `_online.py` 的 `_PUBLISHERS` 登记域名及路径前缀，未登记时保留元数据入口。

从仓库根目录运行 `python -m pytest -q tests/cnjournals`。测试不联网，包含[中文出版方题录](https://cjournal.hep.com.cn/0251-0790/CN/10.7503/cjcu20250054)、[无 DOI 历史题录](https://openalex.org/W876428149)、[化工进展](https://hgjz.cip.com.cn/CN/Y2019/V38/I07/3253)导入、RIS/ENW 导出、期刊冲突、限流和错误响应。
