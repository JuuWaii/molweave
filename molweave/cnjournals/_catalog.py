"""A short, auditable journal list. Article language and author affiliation do not determine origin."""

import re
import unicodedata
from functools import lru_cache

# Display title, English title, primary ISSN, local subject, publisher or institutional record.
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
    # Keep the first 25 entries in their 0.4 order.
    (
        "结构化学（英文）",
        "Chinese Journal of Structural Chemistry",
        "0254-5861",
        "结构化学",
        "https://www.cjsc.ac.cn/class/74",
    ),
    (
        "无机化学学报",
        "Chinese Journal of Inorganic Chemistry",
        "1001-4861",
        "无机化学",
        "https://www.nju.edu.cn/kxyj/xsqk/2.htm",
    ),
    (
        "应用化学",
        "Chinese Journal of Applied Chemistry",
        "1000-0518",
        "应用化学",
        "https://portal.issn.org/resource/ISSN/1000-0518",
    ),
    (
        "分子催化",
        "Journal of Molecular Catalysis (China)",
        "1001-3555",
        "催化",
        "https://english.licp.cas.cn/sp/jm/",
    ),
    (
        "色谱",
        "Chinese Journal of Chromatography",
        "1000-8713",
        "分析化学",
        "https://www.chrom-china.com/CN/column/column212.shtml",
    ),
    (
        "计算物理",
        "Chinese Journal of Computational Physics",
        "1001-246X",
        "计算物理",
        "https://nssc.cas.cn/yjsb/xspy/py/wjgd/202209/P020250901365885026876.pdf#page=19",
    ),
    (
        "化学试剂",
        "Chemical Reagents",
        "0258-3283",
        "基础化学",
        "https://portal.issn.org/resource/ISSN/0258-3283",
    ),
    ("中国物理 B", "Chinese Physics B", "1674-1056", "物理学", "https://cpb.iphy.ac.cn/"),
    (
        "高分子材料科学与工程",
        "Polymer Materials Science and Engineering",
        "1000-7555",
        "高分子材料",
        "https://journal.scu.edu.cn/qkdh1/gckxlqk/gfzclkxygc1/qkjj.htm",
    ),
    (
        "复合材料学报",
        "Acta Materiae Compositae Sinica",
        "1000-3851",
        "复合材料",
        "https://ev.buaa.edu.cn/Research/Academic_Journals.htm",
    ),
    (
        "硅酸盐学报",
        "Journal of the Chinese Ceramic Society",
        "0454-5648",
        "无机材料",
        "https://portal.issn.org/resource/ISSN/0454-5648",
    ),
    (
        "材料工程",
        "Journal of Materials Engineering",
        "1001-4381",
        "材料工程",
        "https://jme.biam.ac.cn/CN/1001-4381/home.shtml",
    ),
    (
        "航空材料学报",
        "Journal of Aeronautical Materials",
        "1005-5053",
        "材料科学",
        "https://jam.biam.ac.cn/",
    ),
    (
        "材料保护",
        "Materials Protection",
        "1001-1560",
        "表面与防护",
        "https://portal.issn.org/resource/ISSN/1001-1560",
    ),
    ("工业水处理", "Industrial Water Treatment", "1005-829X", "环境化学", "https://www.iwt.cn/"),
    (
        "全球能源互联网",
        "Journal of Global Energy Interconnection",
        "2096-5125",
        "能源与储能",
        "https://www.gei-journal.com/cn/elsePage/aboutUs.html",
    ),
    (
        "中国化学（英文）",
        "Chinese Journal of Chemistry",
        "1001-604X",
        "综合化学",
        "https://portal.issn.org/resource/ISSN/1001-604X",
    ),
    (
        "CCS Chemistry",
        "CCS Chemistry",
        "2096-5745",
        "综合化学",
        "https://www.chemsoc.org.cn/a2987.html",
    ),
    (
        "绿色能源与环境（英文）",
        "Green Energy & Environment",
        "2468-0257",
        "能源与环境",
        "https://www.keaipublishing.com/en/journals/green-energy-and-environment/",
    ),
    (
        "Advanced Industrial and Engineering Polymer Research",
        "Advanced Industrial and Engineering Polymer Research",
        "2542-5048",
        "高分子材料",
        "https://www.keaipublishing.com/en/journals/advanced-industrial-and-engineering-polymer-research/",
    ),
    (
        "纳米材料科学（英文）",
        "Nano Materials Science",
        "2589-9651",
        "纳米材料",
        "https://www.keaipublishing.com/en/journals/nano-materials-science/",
    ),
    (
        "Green Synthesis and Catalysis",
        "Green Synthesis and Catalysis",
        "2666-5549",
        "合成与催化",
        "https://www.keaipublishing.com/en/journals/green-synthesis-and-catalysis/",
    ),
    (
        "储能与节能（英文）",
        "Energy Storage and Saving",
        "2772-6835",
        "储能",
        "https://www.xjtu.edu.cn/info/1093/2221352.htm",
    ),
    (
        "纳米能源研究（英文）",
        "Nano Research Energy",
        "2791-0091",
        "纳米材料与能源",
        "https://www.sciopen.com/journal/2791-0091",
    ),
    (
        "功能材料与器件学报",
        "Journal of Functional Materials and Devices",
        "1007-4252",
        "功能材料",
        "https://sim.cas.cn/xwzx2016/xwkd2016/202504/t20250424_7610806.html",
    ),
    # DOAJ's article feed also uses romanized titles for these journals.
    (
        "高压电器",
        "High Voltage Apparatus",
        "1001-1609",
        "电气工程",
        "https://www.zgydq.com/zh/home/",
    ),
    (
        "辽宁工程技术大学学报（自然科学版）",
        "Journal of Liaoning Technical University. Natural Science Edition",
        "1008-0562",
        "工程与自然科学",
        "https://www.lntu.edu.cn/info/1027/14071.htm",
    ),
    (
        "四川大学学报（自然科学版）",
        "Journal of Sichuan University. Natural Science Edition",
        "0490-6756",
        "自然科学",
        "https://science.scu.edu.cn/zh/info/12025/",
    ),
    (
        "通信学报",
        "Journal on Communications",
        "1000-436X",
        "通信与光纤",
        "https://www.joconline.com.cn/zh/home/",
    ),
    # The English and Chinese editions are distinct serials (2096-5117 and 2096-5125).
    (
        "全球能源互联网（英文）",
        "Global Energy Interconnection",
        "2096-5117",
        "能源与储能",
        "https://www.gei-journal.com/en/",
    ),
    (
        "超分子材料",
        "Supramolecular Materials",
        "2667-2405",
        "超分子化学",
        "https://www.keaipublishing.com/en/journals/supramolecular-materials/",
    ),
    (
        "先进粉体材料（英文）",
        "Advanced Powder Materials",
        "2772-834X",
        "粉体材料",
        "https://www.keaipublishing.com/en/journals/advanced-powder-materials/",
    ),
    (
        "材料导报：能源（英文）",
        "Materials Reports: Energy",
        "2666-9358",
        "能源材料",
        "https://www.keaipublishing.com/en/journals/materials-reports-energy/",
    ),
    (
        "盐湖研究",
        "Journal of Salt Lake Research",
        "1008-858X",
        "盐湖与溶液化学",
        "https://www.sciengine.com/JSLR/authorCenter?scroll=section_3",
    ),
    (
        "分析化学",
        "Chinese Journal of Analytical Chemistry",
        "0253-3820",
        "分析化学与溶液",
        "https://ciac.cas.cn/xwdt/zhxw/202412/t20241209_7453162.html",
    ),
    # The leading "Chinese" distinguishes two separate pharmaceutical journals.
    (
        "药物分析杂志",
        "Chinese Journal of Pharmaceutical Analysis",
        "0254-1793",
        "药物分析",
        "https://ywfx.nifdc.org.cn/CN/column/column1.shtml",
    ),
    (
        "药物分析学报（英文）",
        "Journal of Pharmaceutical Analysis",
        "2095-1779",
        "药物分析",
        "https://ppa.xjtu.edu.cn/JPAzz.htm",
    ),
    (
        "中国稀土学报",
        "Journal of the Chinese Society of Rare Earths",
        "1000-4343",
        "稀土材料与配位化学",
        "https://xtxb.cbpt.cnki.net/portal",
    ),
    (
        "稀土学报（英文版）",
        "Journal of Rare Earths",
        "1002-0721",
        "稀土材料与配位化学",
        "https://xtxb.cbpt.cnki.net/portal/journal/portal/client/news/xtxb_277eff6a-932e-47e9-89e8-c6c7f4847abc",
    ),
)

_ALIASES = {
    "1000-6818": ("Acta Physico Chimica Sinica", "Wuli Huaxue Xuebao"),
    "0567-7351": ("Huaxue Xuebao",),
    "0253-2786": ("Youji Huaxue",),
    "0251-0790": ("Gaodeng xuexiao huaxue xuebao",),
    "1005-281X": ("Huaxue Jinzhan",),
    "1000-6613": ("Huagong jinzhan",),
    "0253-9837": ("Cuihua xuebao",),
    "1000-324X": ("Wuji Cailiao Xuebao",),
    "1005-3093": ("Cailiao yanjiu xuebao",),
    "0412-1961": ("Jinshu xuebao",),
    "1000-3290": ("Wuli Xuebao",),
    "0438-1157": ("Huagong xuebao",),
    "1004-9541": ("中国化学工程学报",),
    "2095-4239": ("Chuneng kexue yu jishu",),
    "2095-4956": ("能源化学", "能源化学（英文）"),
    "0256-7679": ("高分子科学（英文版）",),
    "1005-0302": ("材料科学技术（英文）", "Journal of Materials Science and Technology"),
    "1001-0742": ("环境科学学报（英文）",),
    "0254-6108": ("Huanjing Huaxue",),
    "0254-5861": ("结构化学", "Chinese J. Struct. Chem."),
    "1001-4861": ("Wuji Huaxue Xuebao",),
    "1000-0518": ("Yingyong huaxue",),
    "1001-3555": ("Fenzi cuihua", "Journal of Molecular Catalysis"),
    "1000-8713": ("Sepu",),
    "1001-246X": ("Jisuan Wuli",),
    "0258-3283": ("Huaxue shiji",),
    "1674-1056": ("中国物理B", "Chin. Phys. B"),
    "1000-7555": ("Gaofenzi cailiao kexue yu gongcheng", "Polymer Materials Science & Engineering"),
    "1000-3851": ("Fuhe cailiao xuebao",),
    "0454-5648": ("Guisuanyan xuebao",),
    "1001-4381": ("Cailiao gongcheng", "Materials Engineering"),
    "1005-5053": ("Hangkong cailiao xuebao",),
    "1001-1560": ("Cailiao Baohu",),
    "1005-829X": ("Gongye shui chuli",),
    "2096-5125": ("Quanqiu nengyuan hulianwang",),
    "1001-604X": ("中国化学", "Zhongguo huaxue"),
    "2468-0257": ("绿色能源与环境", "Green Energy and Environment", "GEE"),
    "2542-5048": ("AIEPR",),
    "2589-9651": ("纳米材料科学",),
    "2666-5549": ("Green Synthesis & Catalysis", "GSC"),
    "2772-6835": ("储能与节能",),
    "2791-0091": ("纳米能源研究",),
    "1007-4252": ("Gongneng cailiao yu qijian xuebao",),
    "1001-1609": ("Gaoya dianqi",),
    "1008-0562": (
        "Liaoning Gongcheng Jishu Daxue Xuebao. Ziran Kexue Ban",
        "辽宁工程技术大学学报. 自然科学版",
    ),
    "0490-6756": (
        "四川大学学报. 自然科学版",
        "Sichuan Daxue Xuebao, Ziran Kexue ban",
        "Acta Scientiarum Naturalium Universitatis Szechuanensis",
    ),
    "1000-436X": ("Tongxin xuebao", "Journal of China Institute of Communications"),
    "2667-2405": ("SUPMAT",),
    "2772-834X": ("先进粉体材料",),
    "2666-9358": ("材料导报：能源", "Materials Reports. Energy", "MATRE"),
    "0253-3820": (
        "Fenxi huaxue",
        "Analytical Chemistry, Chinese",
        "CHINESE JOURNAL OF ANALYTICAL CHEMISTRY (CHINESE VERSION)",
    ),
    "0254-1793": ("Yaowu fenxi zazhi",),
    "2095-1779": ("药物分析学报",),
    "1000-4343": ("Zhongguo xitu xuebao", "Journal of the Chinese Rare Earth"),
    "1002-0721": ("稀土学报（英文）",),
}
# Supplementary identifiers are scoped to the same journal and publication country.
_EXTRA_ISSNS = {
    "2791-0091": ("2790-8119",),
    "1000-436X": ("2097-5562",),
    "2096-5117": ("2590-0358",),
}
# Publication languages are navigation hints only. Never assign them to an article.
_LANGUAGES = {
    **{
        code: ("zh",)
        for code in (
            "1005-281X",
            "1000-6613",
            "1000-3304",
            "1000-324X",
            "1005-3093",
            "0412-1961",
            "1000-3290",
            "1674-7224",
            "1006-9240",
            "0438-1157",
            "2095-4239",
            "1003-3726",
            "0254-6108",
            "1000-0518",
            "1001-3555",
            "0258-3283",
            "1000-7555",
            "1000-3851",
            "0454-5648",
            "1001-4381",
            "1005-5053",
            "1001-1560",
            "1005-829X",
            "2096-5125",
            "1007-4252",
            "1001-1609",
            "1008-0562",
            "1000-436X",
            "1008-858X",
            "0253-3820",
            "0254-1793",
            "1000-4343",
        )
    },
    **{
        code: ("en",)
        for code in (
            "0253-9837",
            "1001-8417",
            "1004-9541",
            "2095-4956",
            "0256-7679",
            "1005-0302",
            "1001-0742",
            "1674-0068",
            "0254-5861",
            "1674-1056",
            "1001-604X",
            "2096-5745",
            "2468-0257",
            "2542-5048",
            "2589-9651",
            "2666-5549",
            "2772-6835",
            "2791-0091",
            "2096-5117",
            "2667-2405",
            "2772-834X",
            "2666-9358",
            "2095-1779",
            "1002-0721",
        )
    },
    "1000-6818": ("zh", "en"),
    "0567-7351": ("zh", "en"),
    "0253-2786": ("zh", "en"),
    "0490-6756": ("zh", "en"),
}


def journal_key(value):
    text = unicodedata.normalize("NFKC", value).casefold().replace("&", "and")
    return re.sub(r"[\s.\-‐‑–—]+", "", text)


def title_matches(journal, value):
    return isinstance(value, str) and journal_key(value) in {
        journal_key(name)
        for name in (journal["name"], journal["english_name"], *journal.get("aliases", ()))
    }


@lru_cache(maxsize=1)
def _index():
    from molweave.literature.journal import journal_code

    keys = {}
    for entry in catalog():
        if any(journal_code(code) != code for code in entry["issns"]):
            raise ValueError("国内期刊目录须使用规范 ISSN。")
        for term in (entry["name"], entry["english_name"], *entry["aliases"], *entry["issns"]):
            key = journal_key(term)
            if keys.setdefault(key, entry["issn"]) != entry["issn"]:
                raise ValueError("期刊别名或刊号不唯一。")
    return keys


def match_journal(term: str) -> dict | None:
    """Resolve an entire journal name, alias or ISSN. Never infer origin from a substring."""
    if (
        not isinstance(term, str)
        or not 1 <= len(term) <= 96
        or any(unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for c in term)
    ):
        return None
    text = unicodedata.normalize("NFKC", term).strip()
    if text.startswith("《") and text.endswith("》"):
        text = text[1:-1].strip()
    code = re.fullmatch(r"(?:(?:e|p)?issn\s*:?\s*)?([0-9]{4})-?([0-9]{3}[0-9x])", text, re.IGNORECASE)
    if code:
        key = code[1] + code[2].lower()
    else:
        key = journal_key(text)
        if re.fullmatch(r"[0-9]{7}[0-9x]", key) or ".." in text:
            return None
    main = _index().get(key)
    return next((entry for entry in catalog() if entry["issn"] == main), None) if main else None


# A single OpenAlex source contains both print ISSNs. Do not give older papers the current name.
_PERIODS = {"1006-9240": (1996, 2009), "1674-7224": (2010, None)}
_NOTES = {
    "1006-9240": "1996 至 2009 年，2010 年起改为《中国科学：化学》。",
    "1674-7224": "2010 年起使用此刊号，旧刊请选《中国科学B辑：化学》。",
    "1008-858X": "在期刊官网核对主办方中国科学院青海盐湖研究所及刊号末位 X。",
    "0253-3820": "在国家科技期刊平台核对刊号。英文刊名须保留 Chinese，以免混入 Analytical Chemistry。",
    "0254-1793": "中国药学会主办。英文刊名以 Chinese 开头，另刊《药物分析学报（英文）》为 2095-1779。",
    "2095-1779": "西安交通大学主办。查《药物分析杂志》请另选 0254-1793。",
    "1000-4343": "在知网的期刊主页核对中文版刊号。英文刊 Journal of Rare Earths 为 1002-0721。",
    "1002-0721": "在编辑部的期刊简介中核对英文版刊号。查中文版《中国稀土学报》请另选 1000-4343。",
}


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
            "issns": [issn, *_EXTRA_ISSNS.get(issn, ())],
            "aliases": list(_ALIASES.get(issn, ())),
            "languages": list(_LANGUAGES.get(issn, ())),
            "category": area,
            "url": link,
            "evidence_url": "https://portal.issn.org/resource/ISSN/" + issn,
            "detail": f"{area} · " + _NOTES.get(issn, "按主刊 ISSN 核对，历史刊名与刊号请查原刊。"),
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
            "detail": hint
            + "请自行在站内检索，登录和全文使用依平台及机构授权。MolWeave 不向该站发送检索词。",
        }
        for code, name, url, hint in (
            (
                "cnki",
                "中国知网",
                "https://www.cnki.net/",
                "先查期刊全称，核对中文版和英文版各自的 ISSN。",
            ),
            (
                "wanfang",
                "万方数据知识服务平台",
                "https://www.wanfangdata.com.cn/",
                "核对发表年份及当年刊名，留意更名或改刊。",
            ),
            (
                "vip",
                "维普中文期刊服务平台",
                "https://qikan.cqvip.com/",
                "相似刊名可结合主办单位和 ISSN 区分。",
            ),
            (
                "opaj",
                "国家科技期刊平台",
                "https://opaj.napstic.cn/periodicals",
                "选用国际刊号 ISSN，国内统一连续出版物号 CN 请单独核对。",
            ),
        )
    ]
