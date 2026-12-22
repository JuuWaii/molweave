"""A short, auditable journal list. Article language and author affiliation do not determine origin."""

# Chinese title, published English title, print ISSN, local subject, publisher or institutional record.
_JOURNALS = (
    (
        "物理化学学报",
        "Acta Physico-Chimica Sinica",
        "1000-6818",
        "物理化学",
        "https://www.whxb.pku.edu.cn/",
    ),
    (
        "化学学报",
        "Acta Chimica Sinica",
        "0567-7351",
        "综合化学",
        "https://sioc-journal.cn/Jwk_hxxb/CN/rss/showRssInfo.do",
    ),
    (
        "有机化学",
        "Chinese Journal of Organic Chemistry",
        "0253-2786",
        "有机化学",
        "https://sioc-journal.cn/Jwk_yjhx/CN/rss/showRssInfo.do",
    ),
    (
        "高等学校化学学报",
        "Chemical Journal of Chinese Universities",
        "0251-0790",
        "综合化学",
        "https://en.jlu.edu.cn/Research/JOURNALS.htm",
    ),
    (
        "化学进展",
        "Progress in Chemistry",
        "1005-281X",
        "综合化学",
        "https://las.cas.cn/qk/202112/t20211202_6286201.html",
    ),
    (
        "化工进展",
        "Chemical Industry and Engineering Progress",
        "1000-6613",
        "化学工程",
        "https://hgjz.cip.com.cn/CN/1000-6613/home.shtml",
    ),
    (
        "催化学报",
        "Chinese Journal of Catalysis",
        "0253-9837",
        "催化",
        "https://www.cjcatal.com/CN/column/column1.shtml",
    ),
    (
        "高分子学报",
        "Acta Polymerica Sinica",
        "1000-3304",
        "高分子",
        "https://www.gfzxb.org/zh/info/3629/",
    ),
    (
        "无机材料学报",
        "Journal of Inorganic Materials",
        "1000-324X",
        "无机材料",
        "https://www.jim.org.cn/CN/rss/showRssInfo.do",
    ),
    (
        "材料研究学报",
        "Chinese Journal of Materials Research",
        "1005-3093",
        "材料科学",
        "https://www.cjmr.org/CN/1005-3093/home.shtml",
    ),
    (
        "金属学报",
        "Acta Metallurgica Sinica",
        "0412-1961",
        "金属材料",
        "https://www.ams.org.cn/CN/rss/showRssInfo.do",
    ),
    ("物理学报", "Acta Physica Sinica", "1000-3290", "物理学", "https://wulixb.iphy.ac.cn/"),
    (
        "中国化学快报",
        "Chinese Chemical Letters",
        "1001-8417",
        "综合化学",
        "https://www.chinchemlett.com.cn/",
    ),
    (
        "中国科学：化学",
        "Scientia Sinica Chimica",
        "1674-7224",
        "综合化学",
        "https://portal.issn.org/resource/ISSN/1674-7224",
    ),
    (
        "中国科学B辑：化学",
        "Science in China. Series B",
        "1006-9240",
        "综合化学",
        "https://www.chem.pku.edu.cn/wangjb/docs/20210330152505324949.pdf#page=19",
    ),
    (
        "化工学报",
        "CIESC Journal",
        "0438-1157",
        "化学工程",
        "https://hgxb.cip.com.cn/CN/column/column1.shtml",
    ),
    (
        "中国化学工程学报（英文版）",
        "Chinese Journal of Chemical Engineering",
        "1004-9541",
        "化学工程",
        "https://cjche.cip.com.cn/EN/column/column1.shtml",
    ),
    (
        "储能科学与技术",
        "Energy Storage Science and Technology",
        "2095-4239",
        "储能",
        "https://esst.cip.com.cn/CN/column/column1.shtml",
    ),
    (
        "能源化学（英文版）",
        "Journal of Energy Chemistry",
        "2095-4956",
        "能源化学",
        "https://www.cjcatal.com/CN/column/column312.shtml",
    ),
    (
        "高分子通报",
        "Polymer Bulletin",
        "1003-3726",
        "高分子",
        "https://www.gfztb.com/zh/info/8502/",
    ),
    (
        "高分子科学（英文）",
        "Chinese Journal of Polymer Science",
        "0256-7679",
        "高分子",
        "https://www.cjps.org/en/info/4848/",
    ),
    (
        "材料科学技术（英文版）",
        "Journal of Materials Science & Technology",
        "1005-0302",
        "材料科学",
        "https://www.jmst.org/EN/column/item1.shtml",
    ),
    (
        "环境化学",
        "Environmental Chemistry",
        "0254-6108",
        "环境化学",
        "https://portal.issn.org/resource/ISSN/0254-6108",
    ),
    (
        "环境科学学报（英文版）",
        "Journal of Environmental Sciences",
        "1001-0742",
        "环境科学",
        "https://www.rcees.ac.cn/xwdt/zhxw/202411/t20241122_7445393.html",
    ),
    (
        "化学物理学报",
        "Chinese Journal of Chemical Physics",
        "1674-0068",
        "化学物理",
        "https://dcp.ustc.edu.cn/2013/1223/c4410a39418/page.htm",
    ),
)

# A single OpenAlex source contains both print ISSNs. Do not give older papers the current name.
_PERIODS = {"1006-9240": (1996, 2009), "1674-7224": (2010, None)}


def edition_matches(issn, year):
    first, last = _PERIODS.get(issn, (None, None))
    return (first is None or year >= first) and (last is None or year <= last)


def catalog() -> list[dict]:
    """Return a fresh local catalog. Category is navigational, never an index, ranking or quartile."""
    return [
        {
            "name": title,
            "english_name": english,
            "issn": issn,
            "category": area,
            "url": link,
            "evidence_url": "https://portal.issn.org/resource/ISSN/" + issn,
            "detail": f"{area} · "
            + {
                "1006-9240": "1996 至 2009 年，2010 年起改为《中国科学：化学》。",
                "1674-7224": "2010 年起使用此刊号，旧刊请选《中国科学B辑：化学》。",
            }.get(issn, "按主刊 ISSN 核对，历史刊名与刊号请查原刊。"),
        }
        for title, english, issn, area, link in _JOURNALS
    ]


def portals() -> list[dict]:
    """Static human-operated discovery links. These are never contacted by this provider."""
    return [
        {
            "id": code,
            "name": name,
            "url": url,
            "detail": "由用户自行在站内检索，登录和全文使用依平台及机构授权。MolWeave 不向该站发送检索词。",
        }
        for code, name, url in (
            ("cnki", "中国知网", "https://www.cnki.net/"),
            ("wanfang", "万方数据知识服务平台", "https://www.wanfangdata.com.cn/"),
            ("vip", "维普中文期刊服务平台", "https://qikan.cqvip.com/"),
            ("opaj", "国家科技期刊平台", "https://opaj.napstic.cn/periodicals"),
        )
    ]
