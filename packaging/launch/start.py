"""Run the bundled local app in isolated mode, without per-user Python paths."""

import os
import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))


def verify_files():
    import hashlib
    import json

    files = json.loads((ROOT / "MANIFEST.json").read_bytes())
    for name, expected in files.items():
        path = (ROOT / name).resolve()
        if not path.is_relative_to(ROOT) or not path.is_file():
            raise SystemExit(f"缺少包内文件 {name}，请重新完整解压。")
        with path.open("rb") as source:
            if hashlib.file_digest(source, "sha256").hexdigest() != expected:
                raise SystemExit(f"包内文件校验失败 {name}，请核对 ZIP。")
    print(f"SHA-256 OK ({len(files)} files)")


def check_frequency_math(np):
    """Exercise the bundled LAPACK routines on a small matrix, without an engine."""
    from molweave.compute import _infrared

    matrix = np.array([[2.0, 1.0], [1.0, 2.0]])
    q, r = np.linalg.qr(matrix)
    values, vectors = np.linalg.eigh(matrix)
    if not (
        np.allclose(q @ r, matrix)
        and np.allclose(np.linalg.svd(matrix, compute_uv=False), [3.0, 1.0])
        and np.allclose(values, [1.0, 3.0])
        and np.allclose((vectors * values) @ vectors.T, matrix)
    ):
        raise RuntimeError("频率分析所需的 NumPy 线性代数自检失败，请核对便携包。")

    # Arithmetic only. A display-normalized arrow would give 4 rather than 1.
    test = {
        "frequencies_cm1": [125.0],
        "step_angstrom": 0.005,
        "mass_normalized_cartesian_modes": [[[0.5, 0, 0], [-0.5, 0, 0]]],
    }
    sample = _infrared._stencil(
        test, np.array([[1, 0, 0]] + [[0] * 3] * 2 + [[-1, 0, 0]] + [[0] * 3] * 2)
    )
    if sample["groups"][0]["strength_e2_u"] != 1:
        raise RuntimeError("质量归一简正坐标与偶极导数的投影自检失败。")


def example_project(project, plan_id="xtb-gfn2"):
    """Prepare a fresh in-memory example, without creating a user project."""
    from molweave import __version__, chemistry, visual

    system = project["systems"][0]
    system["id"] = "s1"
    project.update(
        version=__version__,
        selected_plan_id=plan_id,
        structures=[visual.prepare_structure(system)],
    )
    project["plans"] = chemistry.propose_plans(project)
    return project


def check_local_previews():
    """Exercise the matching planner and query builder without starting either job."""
    from molweave import chemistry, literature

    project = example_project(chemistry.xtb_frequency_example())
    standard = chemistry.relax_xtb_plan(project)
    tight = chemistry.relax_xtb_plan(project, precision="tight")
    if (
        standard.get("precision", "standard") != "standard"
        or tight.get("precision") != "tight"
        or tight.get("accuracy") != 0.0001
    ):
        raise RuntimeError("标准与精细松弛方案自检失败，请核对程序版本。")
    view = literature.preview_search(
        project, tight, terms=["CO2"], sources=["crossref"], limit=2, page=2
    )
    if view["page"] != 2 or view["queries"][0]["params"].get("offset") != 2:
        raise RuntimeError("文献选页预览自检失败，请核对程序版本。")


def check_distance_and_journal():
    """Verify a water-dimer preview and a single-journal query using local inputs."""
    from math import isclose

    from molweave import chemistry, ensemble, literature

    project = example_project(chemistry.xtb_distance_example())
    plan = chemistry.distance_xtb_plan(project)
    scan = {"anchor_a": 1, "anchor_b": 4, "start_angstrom": 2.6, "stop_angstrom": 3.2, "count": 3}
    preview = ensemble.prepare_distance_frames(project, scan=scan)
    distances = preview["distances_angstrom"]
    expected = (2.6, 2.9, 3.2)
    if (
        plan.get("batch_source") != "distance"
        or len(preview["frames"]) != len(expected)
        or len(distances) != len(expected)
        or not all(isclose(a, b, abs_tol=1e-6) for a, b in zip(distances, expected, strict=True))
    ):
        raise RuntimeError("水二聚体距离序列自检失败，请核对程序版本。")

    from molweave import journal_lookup
    from molweave.literature import doi_file, doi_finder, journals
    from molweave.server import WEB

    sources = ["crossref", "doaj", "openalex"]
    view = literature.preview_search(
        project,
        plan,
        terms=["water dimer"],
        sources=sources,
        journal_issn="2434561x",
        openalex_journals_only=True,
    )
    code = "2434-561X"
    filters = {q["source"]: q.get("journal_issn") for q in view["queries"]}
    alex = view["queries"][-1]
    catalog = journals.local_journals("Acta Physica Sinica")
    peek = journal_lookup.preview(journal_lookup.Query(plan_id=plan["id"], name="物理学报"))
    if (
        view.get("journal_issn") != code
        or filters != dict.fromkeys(sources, code)
        or not alex.get("openalex_journals_only")
        or not alex["params"]["filter"].endswith(
            ",primary_location.source.type:journal,type:article|review,primary_location.source.issn:"
            + code
        )
        or not any(
            r["display_name"] == "物理学报" and "1000-3290" in r["issns"] for r in catalog["rows"]
        )
        or peek["queries"][0]["endpoint"] != "https://api.openalex.org/sources"
        or peek["use_openalex_key"]
    ):
        raise RuntimeError("刊名和单刊 ISSN 预览自检失败，请核对程序版本。")

    if b"export function previewDeparture(" not in (WEB / "assets" / "preview-leave.js").read_bytes():
        raise RuntimeError("缺少离开页面时的预览撤销模块，请核对程序包。")

    from molweave.curation._fields import project_fields

    # Literal synthetic citation. No database request or saved project.
    example = {
        "id": "demo",
        "title": "CO 表面教学示例",
        "journal": "离线演示刊",
        "date": "2025",
        "volume": "2",
        "pages": "13-16",
        "authors": ["示例甲"],
    }
    local = doi_file.results(
        "%0 Journal Article\n%T CO 表面教学示例\n%A 示例甲\n%J 离线演示刊\n%D 2025\n"
        "%V 2\n%P 13\n%R 10.5555/synthetic-demo\n",
        "auto",
        example,
        project_fields(example),
        set(),
    )
    if (
        local["returned"] != 1
        or local["format"] != "endnote"
        or not local["items"][0]["can_apply"]
        or b"export function fileFinder(" not in (WEB / "assets" / "doi-file.js").read_bytes()
    ):
        raise RuntimeError("本机 DOI 题录对照或界面资源不符。")
    locator = doi_finder.preview(
        project,
        "sample",
        {"mode": "index", "issn": code, "year": "2025", "volume": "2", "locator": "03"},
    )
    if (
        locator["endpoint"] != "https://api.crossref.org/works"
        or locator["params"]["filter"] != "issn:" + code
        or locator["params"]["query.bibliographic"] != "2025 2 03"
        or b"export function referenceUpdates("
        not in (WEB / "assets" / "reference-updates.js").read_bytes()
        or b"export function doiFinder(" not in (WEB / "assets" / "doi-finder.js").read_bytes()
    ):
        raise RuntimeError("本机 DOI 查找预览或界面文件不符，请核对程序版本。")


def check_solvent_preview():
    """The paired example must not silently fall back to the gas-only plan."""
    import json

    from molweave import chemistry
    from molweave.compute import _alpb, _media

    project = example_project(chemistry.xtb_alpb_example(), "xtb-alpb")
    plan = chemistry.alpb_xtb_plan(project)
    if (
        plan.get("id") != "xtb-alpb"
        or plan.get("engines") != ["xtb-alpb"]
        or plan.get("solvent") != "acetonitrile"
        or plan.get("solvent_zh") != "乙腈"
        or plan.get("convention") != "gsolv"
    ):
        raise RuntimeError("乙腈 ALPB 配对方案自检失败，请核对程序版本。")
    gas, _ = _alpb._jobs(project, plan, _media.SECONDS)
    jobs = _media.inputs(gas, ["water", "acetonitrile"], "0" * 32, "0" * 64)
    if list(jobs) != ["gas", "water", "acetonitrile"] or any(
        json.loads(payload).get("solvent", "gas") != code for code, payload in jobs.items()
    ):
        raise RuntimeError("多介质对照输入自检失败，请核对程序版本。")


def check_software_citation():
    """Check the same offline citation data offered by the workbench, without a project."""
    from molweave import __version__, attribution

    files = attribution.software_files()
    citation = attribution.software_citation()
    versions = {
        "CITATION.cff": f'version: "{__version__}"',
        "MolWeave.ris": f"ET  - {__version__}",
        "MolWeave.enw": f"%7 {__version__}",
        "MolWeave.bib": f"  version = {{{__version__}}},",
    }
    if (
        citation.get("version") != __version__
        or citation.get("license_url") != attribution.LICENSE_URL
        or not all(
            marker.encode() in files.get(name, b"").splitlines()
            and attribution.SOURCE.encode() in files[name]
            and attribution.AUTHOR.encode() in files[name]
            for name, marker in versions.items()
        )
    ):
        raise RuntimeError("软件引用与运行版本或来源不符，请核对发行包。")


def check_csl():
    """Exercise the bundled parser and writer without registering a project."""
    import json
    from datetime import date

    from molweave import bibliography, checklist, literature
    from molweave.examples import CSL_EXAMPLE, JOURNAL_EXAMPLE
    from molweave.literature import comparison

    journal = bibliography.parse(JOURNAL_EXAMPLE)
    if (
        journal["format"] != "gb-journal"
        or [r["number"] for r in journal["entries"] if r["accepted"]] != ["2", "5", "8"]
        or [r["metadata_incomplete"] for r in journal["records"]] != [False, True, False]
        or journal["skipped"] != 1
    ):
        raise RuntimeError("期刊引用文本离线解析自检失败，请核对发行包。")
    sample = bibliography.parse_items(
        "FN Clarivate Web of Science\nVR 1.0\nPT B\nER\nPT J\nAU Demo, X\nAF Demo, Xiao\n"
        "TI 虚构教学题录\nSO Fictional Journal\nDT Article\nPY 1997\nAR 010301\n"
        "CR IGNORED-REF, 1999\nER\nEF\n"
    )
    if (
        sample["format"] != "wos"
        or sample["skipped"] != 1
        or [r["index"] for r in sample["entries"] if r["accepted"]] != [2]
        or sample["records"][0]["authors"] != ["Demo, Xiao"]
        or sample["records"][0]["article_number"] != "010301"
        or "IGNORED-REF" in str(sample)
    ):
        raise RuntimeError("WoS 纯文本离线解析自检失败，请核对发行包。")
    entries = bibliography.parse(CSL_EXAMPLE)["records"]
    data = literature.export_csl(entries, kind="bibliography")
    items = json.loads(data)
    if len(items) != 2 or any(
        not item.get("id") or any(item[k] != ref[k] for k in ("title", "author", "type", "issued"))
        for item, ref in zip(items, json.loads(CSL_EXAMPLE), strict=True)
    ):
        raise RuntimeError("CSL-JSON 离线读写自检失败，请核对发行包。")
    plan = {"id": "binding-wb97xd", "method": "wB97XD", "basis": "6-31++G(d,p)"}
    project = {
        "plans": [plan],
        "selected_plan_id": plan["id"],
        "literature": literature.normalize_references(entries, plan, source="import"),
        "selected_literature_ids": [],
        "reference_filter": {"scheme": "jcr", "ranks": ["Q1", "Q2"]},
        "rankings": {},
    }
    from molweave.import_review import prepare
    from molweave.models import ImportPreview

    review, trial = prepare(
        dict(project, events=[], warnings=[]),
        plan,
        ImportPreview(
            plan_id=plan["id"], text=JOURNAL_EXAMPLE, review_items=True, selected_indices=[3, 1]
        ),
    )
    if (
        review["selected_indices"] != [1, 3]
        or review["skipped"] != 1
        or review["added"] != 2
        or trial["search_history"][-1]["returned"] != 2
        or len(project["literature"]) != len(entries)
    ):
        raise RuntimeError("按原条号选择题录的本机预览自检失败，请核对发行包。")
    view = checklist.build(project, date.today())
    report = json.loads(literature.export_checklist(view, format="json"))
    if (
        report["summary"]["total"] != len(entries)
        or any(any(r["eligible"].values()) or r["selected"] for r in report["rows"])
        or not literature.export_checklist(view, format="csv").startswith(b"\xef\xbb\xbf")
    ):
        raise RuntimeError("文献核对清单未正确隔离普通示例，请核对发行包。")
    matrix = comparison.matrix([comparison.column(i, plan, view) for i in (1, 2)])
    if matrix["counts"]["no_doi"] != 2 * len(entries) or matrix["counts"]["shared"]:
        raise RuntimeError("跨项目证据对照未按原位置分列无 DOI 题录，请核对发行包。")


def check_site_inputs():
    """Exercise the five-cell teaching geometry without starting an engine."""
    from molweave import (
        __version__,
        site_grid,
        site_grid_compare,
        site_grid_local,
        site_methods,
        site_receive,
        site_report,
    )
    from molweave.chemistry.periodic import cp2k_text
    from molweave.examples import EXAMPLES
    from molweave.server import WEB
    from molweave.site_energy import ACTIONS
    from molweave.visual.formats import read_poscar

    systems = next(e["systems"] for e in EXAMPLES if e["name"] == "MgO(001) 与水的双面位点对照")
    a, b, s, ga, gb = points = [read_poscar(system["text"]) for system in systems]
    for i, point in enumerate(points, 1):
        deck = cp2k_text({"id": f"s{i}", "cell": point.cell, "atoms": point.atoms}, d3=True)
        if "SCHEME MONKHORST-PACK 5 5 1\n" not in deck or "RUN_TYPE ENERGY_FORCE\n" not in deck:
            raise RuntimeError("位点示例的单点输入不一致，请检查发行包。")
    if (
        not ACTIONS
        or site_grid.grid.LEVELS != {"a": (500, 60), "b": (750, 60), "c": (500, 85), "d": (750, 85)}
        or "/site-grid/verify" not in site_grid.ACTIONS
        or tuple(s.split("/")[-1] for s in site_grid_local.ACTIONS)
        != ("local", "run", "cancel", "result", "review", "local-revoke")
        or tuple(s.split("/")[-1] for s in site_grid_compare.ACTIONS)
        != ("compare-options", "compare", "compare-download", "compare-revoke")
        or b"export function validComparison("
        not in (WEB / "assets" / "site-grid-compare.js").read_bytes()
        or (site_grid_local.POINT_SECONDS, site_grid_local.TOTAL_SECONDS) != (600, 4800)
        or b"export function localGridController("
        not in (WEB / "assets" / "site-grid-run.js").read_bytes()
        or b"export function gridController(" not in (WEB / "assets" / "site-grid.js").read_bytes()
        or site_methods.METHODS != {"cp2k-pbe": "PBE", "cp2k-pbe-d3": "PBE-D3"}
        or __version__ not in site_report.VERSIONS
        or "/api/report/site/check" not in site_receive.ROUTES
        or not a.cell == b.cell == s.cell == ga.cell == gb.cell
        or len(s.atoms) != 8
        or len(ga.atoms) != 6
        or ga.atoms == gb.atoms
        or a.atoms != s.atoms + ga.atoms
        or b.atoms != s.atoms + gb.atoms
    ):
        raise RuntimeError("位点对照示例不完整，请检查发行包。")


def check_chemical_hits():
    """Check literal cues locally without contacting any upstream."""
    from molweave.literature.matching import direct_hits

    words = ["CO", "Co", "Pt(111)", "adsorption"]
    if (
        direct_hits("Co‐adsorption 与 CO₂", words) != ["adsorption"]
        or direct_hits("CO on Pt (111)", words) != ["CO", "Pt(111)"]
        or direct_hits("Co 与 Contrasting sites", words) != ["Co"]
    ):
        raise RuntimeError("检索命中字样核对失败，请检查发行包。")


def check_byline():
    """A partial byline must carry positions without copying a free-form name."""
    from molweave.literature.byline import crossref_byline, valid_review

    parsed = crossref_byline([{"name": "OMITTED"}, {"family": "示例甲"}])
    hint = parsed.get("byline_review")
    if (
        parsed.get("authors") != ["示例甲"]
        or not valid_review(hint, parsed["authors"])
        or hint["issues"] != [{"position": 1, "reason": "name_only"}]
    ):
        raise RuntimeError("署名核对自检失败，请检查发行包。")


def check_domestic_dates():
    """The optional local filter must leave every outbound request unchanged."""
    from molweave import literature
    from molweave.cnjournals._dates import date_bounds

    options = {
        "terms": ["氢键", "物理化学学报"],
        "sources": ["cnjournals", "cn_crossref", "cn_doaj"],
        "date_from": "2024-02-29",
        "date_to": "2024-02-29",
    }
    default = literature.preview_search({}, {}, **options)
    expanded = literature.preview_search({}, {}, **options, include_partial_dates=True)
    if (
        date_bounds("2024-02") != ("2024-02-01", "2024-02-29")
        or default.get("include_partial_dates") is not False
        or expanded.get("include_partial_dates") is not True
        or default["queries"] != expanded["queries"]
    ):
        raise RuntimeError("国内期刊日期范围自检失败，请核对发行包。")


def check_terms():
    """Exercise the bundled dictionary and both directions without a project or network."""
    import json

    from molweave import term_helper

    terms = ["羰基 氧化加成", "carbonyl oxidative addition", "有机化学", "Co"]
    result = term_helper.suggest(json.dumps({"terms": terms}).encode())
    forward, reverse, journal, ambiguous = result["rows"]
    for row, expected in ((forward, terms[1]), (reverse, terms[0])):
        if not any(s["kind"] == "equivalent" and s["text"] == expected for s in row["suggestions"]):
            raise RuntimeError("本机中英词表自检失败，请核对发行包。")
    if journal["suggestions"] or ambiguous["suggestions"]:
        raise RuntimeError("中英词表未保留期刊或歧义缩写，请核对发行包。")


def check_lammps_msd():
    from molweave.ensemble import msd

    sample = msd.parse(msd.EXAMPLES["walk"])
    v = msd.analyze(sample, units="metal", first=1, last=4, timestep="0.002", atom_type=4)
    row = v["rows"][1]
    if (
        row["time_ps"] != 0.02
        or row["single"]["total"] != 1
        or abs(row["window"]["x"] - 14 / 3) > 1e-12
        or v["rows"][-1]["single"]["total"] != 36
    ):
        raise RuntimeError("LAMMPS 均方位移的镜像、单位或时间原点不符，请核对程序包。")
    try:
        msd.parse(msd.EXAMPLES["wrapped"])
    except ValueError as exc:
        if "ix iy iz" in str(exc):
            return
    raise RuntimeError("均方位移未拦截缺少镜像的文件，请核对程序包。")


def check_periodic_rdf():
    from molweave.ensemble import lammps_dump, rdf, rdf_neighbors

    source = rdf.parse(rdf.EXAMPLE)
    view = rdf.analyze(
        source, box=[8, 8, 8], center="Ar", neighbor="Ne", radius=4, bins=4, source_type="example"
    )
    if [row["count"] for row in view["rows"]] != [1, 2, 3, 1] or view["rows"][-1]["n"] != 1.75:
        raise RuntimeError("周期轨迹最小镜像与壳层边界无法复核，请检查程序包。")

    dump = lammps_dump.parse(lammps_dump.EXAMPLE)
    converted, snapshot = dump.analyze(
        units="metal",
        first=2,
        last=4,
        mapping=[{"type": 4, "symbol": "Ar"}, {"type": 9, "symbol": "Ne"}],
        box=[8, 8, 8],
        center="Ar",
        neighbor="Ne",
        radius=4,
        bins=4,
        source_type="example",
    )
    if [row["count"] for row in converted["rows"]] != [1, 1, 3, 0] or rdf.parse(
        snapshot.decode()
    ).frames != dump.frames[1:]:
        raise RuntimeError("LAMMPS dump 的 ID、坐标或步号核对失败，请检查程序包。")

    series = dump.select(
        units="metal", mapping=converted["dump"]["mapping"], first=2, last=4, box=[8] * 3
    )
    selected = rdf.selection(
        series, box=[8] * 3, center="Ar", neighbor="Ne", radius=4, bins=4, source_type="example"
    )
    detail = rdf_neighbors.resolve(
        series,
        selected,
        [r["cumulative"] for r in converted["rows"]],
        first=2,
        dump=dump,
        frame=2,
        shell=3,
    )
    near, far = detail["members"]
    if (near["id"], near["shift"], near["delta"], near["region"], far["region"], far["half"][0]) != (
        23,
        [-1, 0, 0],
        [-2, 0, 0],
        "shell",
        "outside",
        True,
    ):
        raise RuntimeError("周期轨迹近邻的原编号、方向或边界无法复核。")


def check_neighbors():
    """Bounded local distance calculation. No workbench data or solver."""
    from copy import deepcopy

    from molweave import chemistry, ensemble
    from molweave.examples import EXAMPLES, glyme_trajectory

    example = next(p for p in EXAMPLES if p["name"] == "二甘醇二甲醚与锂离子")
    project = example_project(deepcopy(example))
    plan = next(p for p in project["plans"] if p["id"] == "xtb-gfn2")
    demo = glyme_trajectory(chemistry.xtb_batch_example())
    selection = demo["neighbors"]
    stats = ensemble.neighbor_statistics(
        project,
        plan,
        system_id=demo["system_id"],
        text=demo["text"],
        center=selection["center"],
        element=selection["element"],
        cutoffs=selection["cutoffs"],
    )
    counts = [f["counts"] for f in stats["frames"]]
    swaps = [s["same_count_changes"] for s in stats["summaries"]]
    if counts != [[2, 3, 3], [2, 2, 3], [0, 2, 3]] or swaps != [1, 1, 0]:
        raise RuntimeError("近邻统计或未舍入距离判定自检失败，请核对便携包。")
    frame = ensemble.neighbor_structure(
        project,
        plan,
        system_id=demo["system_id"],
        text=demo["text"],
        stats=stats,
        frame=2,
        cutoff_index=1,
        focus_atom=5,
    )
    statuses = {row["atom"]: row["status"] for row in frame["atoms"]}
    if frame["center_xyz"] != [0.25, 0, 0] or statuses != {2: "retained", 5: "entered", 8: "left"}:
        raise RuntimeError("原帧近邻位置或进出状态自检失败，请核对便携包。")


def check_lithium():
    """Verify the optional RKS input route without probing or starting PySCF."""
    import json
    from copy import deepcopy

    from molweave import chemistry, compute, lithium
    from molweave.examples import EXAMPLES

    example = next(p for p in EXAMPLES if p["name"] == "二甘醇二甲醚与锂离子")
    p = example_project(deepcopy(example), lithium.PLAN)
    plan = chemistry.li_pbe0_plan(p)
    p["plans"].append(plan)
    job = json.loads(compute.li_pbe0_input(p, plan))
    if (
        job["reference"],
        job["medium"],
        len(job["atoms"]),
        job["charge"],
        job["multiplicity"],
        job["grid_level"],
        job["max_cycle"],
        job["conv_tol"],
    ) != ("RKS", "gas", 24, 1, 1, 3, 80, 1e-10):
        raise RuntimeError("单锂含氧簇气相单点输入自检失败，请核对便携包。")


def check_ranking_impact():
    """Exercise the empty intersection without a project, a licensed table or a network."""
    from molweave import ranking_impact, workflow
    from molweave.literature.rank_changes import table_info

    query = ranking_impact.Preview(
        plan_id="example",
        updated_at="test",
        scheme="jcr",
        action="replace",
        text="journal,issn,year,category,rank,source\nSynthetic,,2021,Test,Q3,test only",
    )
    counts, unused = table_info(workflow.table_rows(query), query.scheme, [], samples=True)
    if counts["used"] or counts["unused"] != 1 or unused[0]["number"] != 1:
        raise RuntimeError("分区表影响预览自检失败，请核对安装包。")


def check_research_doc():
    """Create a tiny, editable manuscript entirely in memory. No office suite needed."""
    from io import BytesIO
    from xml.etree.ElementTree import fromstring
    from zipfile import ZipFile

    from molweave.research_ooxml import Section, document

    sample = Section(
        "研究问题", ["电子能与构型"], ["核对输入"], [("体系", "总电荷"), ("H₂O", "0")], (4680, 4680)
    )
    with ZipFile(BytesIO(document("水 & 结构", [sample]))) as z:
        doc = fromstring(z.read("word/document.xml"))
        if (
            z.testzip()
            or "水 & 结构" not in "".join(doc.itertext())
            or doc.find(".//{*}numPr") is None
            or doc.find(".//{*}tblHeader") is None
            or fromstring(z.read("word/footer.xml")).findtext(".//{*}instrText") != "PAGE"
        ):
            raise RuntimeError("研究方案的中文文本、列表、表头或页码不可用，请核对安装包。")


def check_li_basis():
    """Check topology and both spherical basis sizes, without probing the optional engine."""
    from molweave.compute import _li_basis_worker as worker
    from molweave.examples import EXAMPLES
    from molweave.frontier_records import LI_BASIS, describe
    from molweave.li_basis_receive import geometry
    from molweave.server import WEB

    example = next(p for p in EXAMPLES if p["name"] == "单水合锂")
    text = example["systems"][0]["text"]
    atoms = [[e, list(map(float, pos))] for e, *pos in (s.split() for s in text.splitlines()[2:])]
    data = worker.job(atoms, worker.digest(text.encode()), "0" * 64)
    view = describe(data, LI_BASIS)
    points = list(worker.points(data, "0" * 12))
    script = (WEB / "assets" / "li-basis.js").read_bytes()
    received = geometry(atoms)
    receiver = (WEB / "assets" / "li-receive.js").read_bytes()
    pair = (WEB / "assets" / "li-pair.js").read_bytes()
    if (
        view["electrons"] != 12
        or view["scf_count"] != 10
        or [p["basis_functions"] for p in points] != [33, 9, 24, 33, 33, 57, 14, 43, 57, 57]
        or [p["electrons"] for p in points] != [12, 2, 10, 2, 10] * 2
        or b"liBasisController" not in script
        or received["lithium"] != 2
        or received["distances"] != [{"oxygen": 1, "distance_angstrom": 1.95}]
        or b"/api/li-basis/" not in receiver
        or b"liReceiver" not in receiver
        or b"li-pair.js" not in receiver
        or b"validateLiPair" not in pair
    ):
        raise RuntimeError("单锂换基组复算输入或前端模块自检失败，请核对便携包。")


def check_assembly():
    """Check a rigid, offline water pair without touching a user project."""
    from molweave import assembly
    from molweave.examples import WATER_DIMER
    from molweave.server import WEB

    rows = WATER_DIMER.splitlines()[2:]
    parts = [
        {
            "xyz": "3\nWater (Angstrom)\n" + "\n".join(part),
            "charge": 0,
            "multiplicity": 1,
            "confirmed": True,
        }
        for part in (rows[:3], rows[3:])
    ]
    view = assembly._preview(
        assembly.Placement(
            a=parts[0],
            b=parts[1],
            anchor_a=1,
            anchor_b=1,
            distance=2.9,
            direction="+x",
            from_a=None,
            align_b=None,
            twist=0,
        )
    )
    if (
        not view["water_pair"]
        or view["fragments"] != [[1, 2, 3], [4, 5, 6]]
        or (view["nearest"]["global_a"], view["nearest"]["global_b"]) != (2, 4)
        or abs(view["nearest"]["distance"] - 1.9428) > 1e-10
        or b"/api/assembly/" not in (WEB / "assets" / "assembly.js").read_bytes()
    ):
        raise RuntimeError("双片段几何、编号或结构入口自检失败。")


def check_neutral_cp():
    """Create the five point descriptors from a water/methanol guess. No engine."""
    from molweave import assembly, workflow
    from molweave.chemistry import neutral_cp as scheme
    from molweave.compute import _neutral, _neutral_worker
    from molweave.models import NewProject
    from molweave.server import WEB

    def fragment(xyz):
        return {"xyz": xyz, "charge": 0, "multiplicity": 1, "confirmed": True}

    v = assembly._preview(
        assembly.Placement(
            a=fragment("3\nWater\nO 0 0 0\nH .9572 0 0\nH -.239 .927 0"),
            b=fragment(
                "6\nMethanol\nO 0 0 0\nC 1.42 0 0\nH -.32 .9 0\nH 1.8 1 0\nH 1.8 -.5 .89\nH 1.8 -.5 -.89"
            ),
            anchor_a=1,
            anchor_b=1,
            distance=2.9,
            direction="+x",
            from_a=None,
            align_b=None,
            twist=0,
        )
    )
    p = workflow.prepare(NewProject(name="离线自检", **scheme.draft(v)))
    p.update(plans=[scheme.plan(p)], selected_plan_id=scheme.PLAN)
    data = _neutral.prepare(p)
    if (
        not v["neutral_cp"]["available"]
        or [s["electrons"] for s in _neutral_worker.points(data, "0" * 12)] != [28, 10, 10, 18, 18]
        or scheme.PLAN.encode() not in (WEB / "assets" / "neutral-cp.js").read_bytes()
    ):
        raise RuntimeError("双中性片段分组、电子数或五点输入自检失败。")


def check_pubchem():
    """Preview only. An installation check must not send a query."""
    from molweave import pubchem_data
    from molweave.server import WEB

    script = (WEB / "assets" / "pubchem.js").read_bytes()
    preview = pubchem_data.query("cid", "702")
    if (
        b"/api/pubchem/" not in script
        or b"pubchemController" not in script
        or len(preview["requests"]) != 1
        or not preview["requests"][0].startswith(
            "https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/cid/702/property/"
        )
    ):
        raise RuntimeError("PubChem 本机预览或结构入口自检失败。")


def check_frontier():
    """Offline input, axis and occupation check. No engine discovery or SCF."""
    from molweave.compute import _frontier_worker as worker
    from molweave.frontier_records import describe

    atoms = [["H", [0.0, 0.0, 0.0]], ["H", [0.0, 0.0, 0.74]]]
    geometry = worker.digest(worker.xyz(atoms))
    job = worker.job("hf-sto3g", atoms, geometry, geometry, [])
    view = describe(job)
    if (
        view["electrons"] != 2
        or view["grid"]["size"] != 49
        or view["geometry_sha256"] != geometry
        or worker.indices(job) != [(1, "HOMO", "homo.cube"), (2, "LUMO", "lumo.cube")]
    ):
        raise RuntimeError("前线轨道网格或占据边界自检失败，请核对便携包。")


def check_xrd():
    """Diamond basis cancellation, with no optional interpreter lookup or launch."""
    from molweave.examples import SILICON
    from molweave.powder import geometry
    from molweave.visual.formats import read_poscar

    source = read_poscar(SILICON)
    rows = geometry(source.cell, source.atoms, 1.540598, 10, 90)["reflections"]
    gone = {tuple(r["hkl"]): r["cancelled"] for r in rows}
    if (
        len(gone) != 484
        or gone[(1, 1, 1)]
        or gone[(2, 2, 0)]
        or not gone[(2, 0, 0)]
        or not gone[(-2, -2, -2)]
        or any(r["f2"] is not None for r in rows)
    ):
        raise RuntimeError("晶体硅的粉末衍射峰位或相消检查失败，请核对便携包。")


def check_esp():
    """Grid guard and edge interpolation only. No external calculation."""
    import numpy as np

    from molweave.compute import _esp
    from molweave.compute import _esp_worker as worker
    from molweave.frontier_records import ESP, describe

    atoms = [["H", [0.0, 0.0, 0.0]], ["H", [0.0, 0.0, 0.74]]]
    sha = worker.digest(worker.xyz(atoms))
    job = worker.job("hf-sto3g", atoms, sha, sha, [])
    view = describe(job, ESP)
    _, origin, step = worker.grid(job)
    rho = np.zeros((worker.SIZE,) * 3)
    rho[24, 24, 24] = 2 * worker.ISO
    cuts = _esp.surface(rho, rho, origin, step)
    if (
        view["grid"]["margin_bohr"] != 5.5
        or view["task"] != "esp"
        or cuts["point_count"] != 6
        or cuts["minimum_au"] != 0.001
        or min(abs(origin[0] + i * step[0]) for i in range(worker.SIZE)) <= 0.003
    ):
        raise RuntimeError("静电势共同网格或格边插值自检失败，请核对便携包。")


def check_reference_trace():
    """No credentials or network access. Only check the single-work preview."""
    from molweave import reference_trace

    view = reference_trace.preview("https://doi.org/10.5555/LOCAL-ONLY")
    if (
        view["doi"] != "10.5555/local-only"
        or view["query"]["url"] != "https://api.crossref.org/works/10.5555/local-only"
        or view["query"]["params"]
    ):
        raise RuntimeError("参考文献追溯目标自检失败，请核对便携包。")


def check_citing():
    """Only construct the fixed two-step preview and an isolated synthetic page."""
    from molweave import citing_report, citing_works
    from molweave.storage import timestamp

    view = citing_works.preview(
        citing_works.Query(
            plan_id="local-check",
            doi="10.5555/offline-only",
            date_from="2024-01-01",
            date_to="2025-12-31",
            page=1,
            limit=5,
            work_type="article",
        )
    )
    second = view["queries"][1]["params"]
    if (
        view["use_openalex_key"]
        or "cites:" not in second["filter"]
        or second["sort"] != "publication_date:desc"
        or not citing_report.example(timestamp())["demo"]
    ):
        raise RuntimeError("被引检索离线预览或演示自检失败，请核对便携包。")


def check_stored():
    """An incomplete local source cannot grant an exportable paper or issue a lookup."""
    from molweave import curation

    doi = "10.5555/synthetic-local-check"
    ref = {
        "id": "ref-local-check",
        "doi": doi,
        "sources": ["import"],
        "source_records": [
            {
                "source": "import",
                "mode": "import",
                "doi": doi,
                "date": "2020",
                "metadata_incomplete": True,
            }
        ],
    }
    view = curation.stored_view(ref)
    if (
        view["doi"] != doi
        or len(view["options"]) != 1
        or view["options"][0]["usable"]
        or view["options"][0]["fields"]["date"] != "2020"
    ):
        raise RuntimeError("本机已存题录对照或完整性检查失败，请核对便携包。")


def check_reading():
    """Local screening needs neither an AI configuration nor a public source."""
    from molweave import focus_screen, search_returns
    from molweave.literature.reading import match_query_title, screen_titles
    from molweave.server import WEB

    refs = [
        {"id": "sample-A", "title": "二维 MoS₂ 的吸附", "sources": ["import"]},
        {"id": "sample-B", "title": "CO adsorption"},
        {"id": "sample-C", "title": "Co complexes"},
    ]
    focus = focus_screen.assess(refs[0], {"first": ["MoS2"], "also": ["吸附"], "separate": ["二维"]})
    rows = screen_titles({"method": "PBE"}, refs, ["MoS2", "CO"])["rows"]
    if (
        [row["status"] for row in rows] != ["matched", "review", "missed"]
        or rows[0]["hits"] != ["MoS2"]
        or any(row["ai_eligible"] for row in rows)
        or match_query_title("Water dimer BSSE", ["PBE0", "BSSE"])[1] != ["BSSE"]
        or focus["status"] != "conflict"
        or focus["first"]["hits"] != [{"term": "MoS2", "start": 3, "end": 7}]
        or b"export function focusRows(" not in (WEB / "assets" / "focus-screen.js").read_bytes()
        or search_returns.archive({"search_history": []})
    ):
        raise RuntimeError("本机题名初筛或候选来源检查失败，请核对便携包。")


def check_conformer():
    """Load the selection and offline verification code without invoking a solver."""
    from molweave import compute, conformer_pbe0
    from molweave.compute import _conformer_worker as worker

    choice = conformer_pbe0.Choice(plan_id="rdkit-conformers", source_run_id="a" * 12, ranks=[2, 1])
    if (
        choice.ranks != [2, 1]
        or not callable(compute.conformer_pbe0_input)
        or not callable(compute.verify_conformer_pbe0)
        or not callable(compute.run_conformer_pbe0)
        or worker.SETTINGS.get("method") != "PBE0"
        or worker.SETTINGS.get("basis") != "def2-SVP"
        or worker.SETTINGS.get("pyscf_version") != "2.15.0"
    ):
        raise RuntimeError("构象复算入口或方法设置异常，请核对便携包。")


def check_gaussian_exchange():
    """Only inspect local code. Never probe a Gaussian binary, VMD or user files."""
    from molweave import (
        compute,
        g09_combined,
        g09_input,
        g09_optimization,
        g09_pair,
        g09_thermo,
        g09_vibrations,
        gaussian_exchange,
        gaussian_records,
    )
    from molweave.compute import _g09_exchange, _g09_vibrations

    for status in ("converged", "exhausted"):
        result = g09_optimization.parser.parse(g09_optimization._EXAMPLES[status])
        if (
            result["status"] != status
            or not result["synthetic"]
            or result["step_count"] != 3
            or not result["trailing_orientation_line"]
            or result["steps"][-1]["delta_previous_kj_mol"] >= 0
            or result["steps"][-1]["criteria"][2]["flag"] != ("YES" if status == "converged" else "NO")
        ):
            raise RuntimeError("合成示例的优化步、终止信号和位移判据核对失败，请核对便携包。")

    for name, ok in (("rotated", True), ("different", False)):
        pair = g09_pair.pair.inspect(g09_optimization._EXAMPLES["converged"], g09_pair._EXAMPLES[name])
        if (
            not pair["synthetic"]
            or pair["can_prepare"]
            or pair["can_download"] != ok
            or (ok and pair["vibrations"]["negative_count"] != 1)
            or (not ok and pair["vibrations"] is not None)
        ):
            raise RuntimeError("合成示例的优化末步与独立频率核对失败，请核对便携包。")

    audit = g09_thermo.parser.parse(g09_thermo._EXAMPLES["lesson"])
    if (
        not audit["synthetic"]
        or audit["low_count"] != 1
        or audit["terms"][-1]["total"]["printed"] != "-74.005137"
        or not any(row["key"] == "total_ts" for row in audit["checks"])
    ):
        raise RuntimeError("合成热化学示例的校正与总量核对失败，请核对便携包。")
    try:
        g09_thermo.parser.parse(g09_thermo._EXAMPLES["conflict"])
    except g09_thermo.parser.InvalidThermo as exc:
        if "ZPE" not in str(exc):
            raise RuntimeError("合成热化学冲突示例的诊断不符。") from None
    else:
        raise RuntimeError("未识别合成热化学示例中的重复零点能，请核对便携包。")

    geometry = g09_input.parser.parse(g09_input._EXAMPLES["water"])
    if (
        not geometry["synthetic"]
        or geometry["formula"] != "H2O"
        or geometry["electrons"] != 10
        or geometry["source_sha256"] not in geometry["xyz"]
        or not geometry["xyz"].endswith("H -0.76 0 0.59\n")
    ):
        raise RuntimeError("Gaussian 输入示例的电子态、来源或结构核对失败，请核对便携包。")
    try:
        g09_input.parser.parse(g09_input._EXAMPLES["checkpoint"])
    except ValueError as exc:
        if "检查点" not in str(exc):
            raise RuntimeError("Gaussian 输入检查点示例的诊断不符。") from None
    else:
        raise RuntimeError("未拒绝只读检查点的 Gaussian 输入，请核对便携包。")

    combined = g09_combined.parser.parse(g09_combined._EXAMPLES["matched"])
    if (
        not combined["synthetic"]
        or combined["opt"]["step_count"] != 3
        or combined["freq"]["mode_count"] != 3
        or combined["checks"]["energy_delta_eh"] != 0
        or not combined["opt"]["end_line"] < combined["link_line"] < combined["freq"]["scf_line"]
        or not combined["thermo"]
    ):
        raise RuntimeError("连算示例的优化、频率或热化学核对失败，请核对便携包。")
    try:
        g09_combined.parser.parse(g09_combined._EXAMPLES["conflict"])
    except g09_combined.parser.InvalidCombined as exc:
        if "结构与优化末步不一致" not in str(exc):
            raise RuntimeError("连算构型冲突诊断不符。") from None
    else:
        raise RuntimeError("未识别连算示例中的构型冲突，请核对便携包。")

    sample = _g09_vibrations.parse(g09_vibrations._EXAMPLE)
    if (
        sample["mode_count"] != 3
        or not sample["has_raman"]
        or sample["modes"][1]["near_indices"] != [3]
        or sample["modes"][2]["ir_km_mol"] != 0
    ):
        raise RuntimeError("合成示例的振型和打印列核对失败，请核对便携包。")

    if (
        _g09_exchange.ROUTE != gaussian_records.ROUTE
        or gaussian_records.ROUTE != "#P SP PBE1PBE/6-31G(d,p) SCF=Tight Int=UltraFine NoSymm 5D"
        or not all(
            callable(fn)
            for fn in (
                compute.gaussian_conformer_inputs,
                compute.check_gaussian_conformers,
                compute.verify_gaussian_conformers,
            )
        )
        or set(gaussian_exchange.ACTIONS)
        != {f"/conformer-g09/{k}" for k in ("preview", "inputs", "check", "save", "result", "download")}
    ):
        raise RuntimeError("Gaussian 09 交接入口或固定参数异常，请核对便携包。")


def check_geometry():
    """No rendering or engine launch is needed to validate the installed entry point."""
    from molweave import geometry, visual

    request = geometry.Selection(
        plan_id="rdkit-conformers", source="rdkit", source_run_id="a" * 12, rank=1, renderer="local"
    )
    if request.rank != 1 or not callable(visual.render_geometry):
        raise RuntimeError("结果构型出图入口自检失败，请核对便携包。")


def check_text_planning():
    """A name and a question must not inherit an example geometry or spin."""
    from molweave import chemistry, workflow
    from molweave.models import NewProject

    project = workflow.prepare(
        NewProject(name="水与乙醇", direction="气相分子间相互作用与氢键如何分析")
    )
    (system,) = project["systems"]
    choices = chemistry.project_plans(project)
    if (
        system["format"] != "description"
        or system["text"] != project["name"]
        or system["charge"] is not None
        or system["multiplicity"] is not None
        or system["fragments"]
        or project["solvent"]
        or project["structures"]
        or len(choices) < 2
        or any(p["ready"] or not p["blockers"] for p in choices)
    ):
        raise RuntimeError("纯文字规划的输入或待补条件不符，请核对安装包。")

    from molweave import complete_model
    from molweave.literature import preview_search
    from molweave.server import WEB

    text = workflow.prepare(NewProject(name="水分子", direction="气相基态单点能"))
    text["updated_at"] = text["created_at"]
    model, view = complete_model.prepare(
        text,
        complete_model.Query(
            system_id="s1",
            source="example",
            format="xyz",
            text="",
            charge=0,
            multiplicity=1,
            plan_id=None,
            updated_at=text["updated_at"],
        ),
    )
    if (
        text["structures"]
        or model["selected_plan_id"] is not None
        or view["structure"]["formula"] != "H2O"
        or not any(p["id"] == "pbe0-svp" and p["ready"] for p in view["plans"])
        or b"export function completeModel(" not in (WEB / "assets" / "complete-model.js").read_bytes()
    ):
        raise RuntimeError("补充结构预览或配套界面不完整，请核对安装包。")

    from molweave import sibling_energy, sibling_geometry

    items = [{"energy_eh": n} for n in ("-76.000001", "-76.0")]
    sibling_energy._relative(items, 2)
    sample = [
        {
            "index": 1,
            "coordinates": [[0, 0, 0.2], [0, 0, 0], [0, 1, 0], [1, 0, 0]],
            "original_sha256": "0" * 64,
        }
    ]
    axis = sibling_geometry.measure(
        sibling_geometry.Metric(kind="height", atoms=[1, 2, 3, 4]), ["N", "H", "H", "H"], sample
    )
    if (
        items[0]["relative_kj_mol"] != "-0.00262549964"
        or items[1]["relative_kj_mol"] != "0"
        or model.get("model_question_sha256") != complete_model.question_binding(text)
        or axis["values"][0]["value"] != -0.2
        or b"export function axisMetric(" not in (WEB / "assets" / "sibling-geometry.js").read_bytes()
        or b"export function siblingEnergy(" not in (WEB / "assets" / "sibling-energy.js").read_bytes()
    ):
        raise RuntimeError("同源单点的参照、单位换算或配套界面不完整，请核对安装包。")

    from molweave import examples, metal_pair, metal_spin

    aqua = next(case for case in examples.EXAMPLES if case["name"] == "六水合铁(II)")
    coordination = workflow.prepare(NewProject(**{k: v for k, v in aqua.items() if k != "description"}))
    coordination["plans"] = chemistry.project_plans(coordination)
    worksheet = metal_spin.prepare(
        metal_spin.model(coordination),
        metal_spin.Selection(
            center=1,
            donors=[2, 5, 8, 11, 14, 17],
            oxidation=2,
            closed_shell_ligands=True,
            multiplicities=[1, 5],
        ),
    )
    if (
        worksheet["structure"]["electrons"] != 84
        or worksheet["d_electrons"] != 6
        or worksheet["states"][1]["n_beta"] != 40
        or len(worksheet["angles"]) != 15
        or b"export function metalSpin(" not in (WEB / "assets" / "metal-spin.js").read_bytes()
    ):
        raise RuntimeError("配位与自旋准备单的示例、电子数或界面不完整，请核对安装包。")

    atoms, trial = metal_pair.model(
        worksheet["structure"], metal_spin.Selection(**worksheet["selection"]), "pbe"
    )
    if (
        len(atoms) != 19
        or len(trial["waters"]) != 6
        or trial["settings"]["xc"] != "pbe,pbe"
        or trial["settings"]["auxbasis"] != "def2-universal-jkfit"
        or b"export function pairRecords(" not in (WEB / "assets" / "metal-pair.js").read_bytes()
    ):
        raise RuntimeError("两态试算的六水结构、设置或重核界面不完整，请核对安装包。")

    from molweave import metal_compare, metal_compare_files

    if (
        set(metal_compare.MODELS) != {"compare", "compare-export", "compare-revoke"}
        or "comparison.svg" not in metal_compare_files.FILES
        or b"export function comparison(" not in (WEB / "assets" / "metal-compare.js").read_bytes()
    ):
        raise RuntimeError("两态结果的复核与交付模块不完整，请核对安装包。")

    from datetime import date

    from molweave import (
        bib_files,
        bib_return,
        journal_retry,
        path_geometry,
        reference_day,
        xtb_pair,
        xtb_pbe0_api,
        xtb_thermo,
    )
    from molweave.bibliography import delivery
    from molweave.literature import preview_dois

    _, returned = delivery.read(
        "TY  - JOUR\nAU  - Example\nTI  - Local\nJF  - Test\nPY  - 2000\nDO  - 10.5555/local-check\nER  -"
    )
    if (
        bib_return.compare(returned, returned)[0]["matched"] != 1
        or b"export function returnBaseline(" not in (WEB / "assets" / "bib-return.js").read_bytes()
    ):
        raise RuntimeError("核对交付书目入口或解析器不完整，请核对安装包。")

    endpoints = path_geometry.inspect(*path_geometry.EXAMPLE)
    if (
        not path_geometry.seed(endpoints, "arc", 7, [4, 1, 3, 5], "positive")["ready"]
        or path_geometry.seed(endpoints, "linear", 7, [], None)["ready"]
        or b"export function pathSeed(" not in (WEB / "assets" / "path-seed.js").read_bytes()
        or b"export function player(" not in (WEB / "assets" / "path-seed-view.js").read_bytes()
    ):
        raise RuntimeError("构型路径的几何检查或界面不完整，请核对安装包。")

    from molweave import path_neb_runner
    from molweave.compute import _neb

    seed = path_geometry.seed(endpoints, "arc", 7, [4, 1, 3, 5], "positive")
    job = path_neb_runner.build(seed)
    if (
        _neb.Band(job).x.shape != (7, 5, 3)
        or b"export function pathNeb(" not in (WEB / "assets" / "path-neb.js").read_bytes()
        or b"export function resultView(" not in (WEB / "assets" / "path-neb-view.js").read_bytes()
    ):
        raise RuntimeError("本机能量路径的准备或界面不完整，请核对安装包。")

    from molweave.compute import _curvature

    if (
        _curvature.STEPS != (0.005, 0.010)
        or _curvature.PROBE != 0.05
        or b"export function validCurvature(" not in (WEB / "assets" / "path-curvature.js").read_bytes()
        or b"export function curvatureView("
        not in (WEB / "assets" / "path-curvature-view.js").read_bytes()
    ):
        raise RuntimeError("峰顶曲率的双步长核对或界面不完整，请核对安装包。")

    from molweave.compute import _path_budget

    butane = path_geometry.inspect(*path_geometry.BUTANE)
    if (
        not path_geometry.seed(butane, "arc", 7, [1, 2, 3, 4], "positive")["ready"]
        or _path_budget.estimate([6] * 4 + [1] * 10)["allowed_images"] != [5, 7, 9]
        or _path_budget.estimate([6] * 10 + [1] * 22)["allowed_images"] != [5]
        or b"export function pathBudget(" not in (WEB / "assets" / "path-budget.js").read_bytes()
    ):
        raise RuntimeError("正丁烷示例、路径预算或界面不完整，请核对安装包。")

    from molweave import path_descent_runner

    if (
        path_descent_runner.EVALUATIONS != 481
        or b"export function descentStage(" not in (WEB / "assets" / "path-descent.js").read_bytes()
        or b"export function descentView(" not in (WEB / "assets" / "path-descent-view.js").read_bytes()
    ):
        raise RuntimeError("两侧松弛核对或界面不完整，请核对安装包。")

    from molweave import end_replay, path_g09, path_match, path_pbe0, path_replay

    if (
        path_replay.VERSIONS
        != (
            "0.122.0",
            "0.123.0",
            "0.124.0",
            "0.125.0",
            "0.126.0",
            "0.127.0",
            "0.128.0",
            "0.129.0",
            "0.130.0",
        )
        or end_replay.VERSIONS
        != ("0.124.0", "0.125.0", "0.126.0", "0.127.0", "0.128.0", "0.129.0", "0.130.0")
        or end_replay.EXCHANGE != "/api/end-replay/exchange"
        or not (WEB / "assets" / "path-exchange.js").is_file()
        or path_g09.UPLOADS != ("/api/path-g09/preview", "/api/path-g09/download")
        or path_match.UPLOADS != ("/api/path-match/preview", "/api/path-match/download")
        or path_pbe0.PREPARE != "/api/path-pbe0/prepare"
        or not all(
            (WEB / "assets" / name).is_file()
            for name in (
                "path-pbe0.js",
                "path-pbe0-data.js",
                "path-pbe0-view.js",
                "path-energy.js",
                "path-g09.js",
                "path-g09-data.js",
                "path-g09-view.js",
                "path-match.js",
                "path-match-data.js",
                "path-match-view.js",
            )
        )
        or b"export function validEndReplay(" not in (WEB / "assets" / "end-replay.js").read_bytes()
        or b"export function pathReplay(" not in (WEB / "assets" / "path-replay.js").read_bytes()
        or b"export function replayView(" not in (WEB / "assets" / "path-replay-view.js").read_bytes()
    ):
        raise RuntimeError("两侧松弛 ZIP 的离线接收或回放不完整，请核对安装包。")

    from molweave import path_minima

    if (
        len(path_minima.ACTIONS) != 7
        or b"export function minimaStage(" not in (WEB / "assets" / "path-minima.js").read_bytes()
        or b"export function minimaView(" not in (WEB / "assets" / "path-minima-view.js").read_bytes()
    ):
        raise RuntimeError("两侧末态频率核对不完整，请核对安装包。")

    practice = bib_files.exercise()
    _, left = delivery.read(practice["baseline"]["endnote"])
    _, right = delivery.read(practice["received"]["csl-json"])
    if (
        bib_return.compare(left, right, files=True)[0]["changed"] != 2
        or b"export function filesRequest(" not in (WEB / "assets" / "bib-files.js").read_bytes()
    ):
        raise RuntimeError("核对两份书目的练习或入口不完整，请核对安装包。")

    europe = preview_dois(["10.5555/local-check"], source="europe_pmc")
    if (
        not europe["queries"][0]["endpoint"].startswith(
            "https://www.ebi.ac.uk/europepmc/webservices/rest/search?query=DOI%3A%22"
        )
        or b"export function doiCompare(" not in (WEB / "assets" / "doi-compare.js").read_bytes()
    ):
        raise RuntimeError("Europe PMC 本机 DOI 预览或校补入口不完整，请核对安装包。")

    if (
        xtb_pbe0_api.ACTIONS[0] != "/xtb/frequencies/thermo-pair/pbe0/preview"
        or b"export function pbe0Review(" not in (WEB / "assets" / "xtb-pbe0.js").read_bytes()
        or b"export function result(" not in (WEB / "assets" / "xtb-pbe0-view.js").read_bytes()
    ):
        raise RuntimeError("PBE0 两点复核入口或结果视图不完整，请核对安装包。")

    if (
        xtb_pair.ACTIONS[1] != "/xtb/frequencies/thermo-pair/preview"
        or b"export function pairMatches(" not in (WEB / "assets" / "xtb-pair.js").read_bytes()
        or b"export function pairReport(" not in (WEB / "assets" / "xtb-pair-view.js").read_bytes()
    ):
        raise RuntimeError("两份气相热化学对照入口或结果视图不完整，请核对安装包。")

    if (
        xtb_thermo.ACTIONS[0] != "/xtb/frequencies/thermo/preview"
        or b"export function xtbThermo(" not in (WEB / "assets" / "xtb-thermo.js").read_bytes()
        or b"export function report(" not in (WEB / "assets" / "xtb-thermo-view.js").read_bytes()
    ):
        raise RuntimeError("气相热校正入口或结果视图不完整，请核对安装包。")

    if (
        reference_day.window_start(date(2028, 2, 29)) != date(2026, 2, 28)
        or b"export function referencePanel(" not in (WEB / "assets" / "reference-day.js").read_bytes()
    ):
        raise RuntimeError("文献核对日期或两年范围显示不完整，请核对安装包。")

    from molweave.literature.terms import suggest_terms

    retry_rows = suggest_terms(["自旋", "spin", "Co"], words_only=True)["rows"]
    if (
        journal_retry.ROUTE != "/literature/journal-retry"
        or retry_rows[0]["suggestions"][0]["text"] != "spin"
        or retry_rows[1]["suggestions"][0]["text"] != "自旋"
        or retry_rows[2]["suggestions"]
        or b"export function journalEntry(" not in (WEB / "assets" / "journal-retry.js").read_bytes()
    ):
        raise RuntimeError("同刊换词模块、词表或检索界面不完整，请核对安装包。")

    for name, terms in (
        ("二氧化钛锐钛矿表面和水", ["TiO2", "anatase", "water"]),
        ("铂 (111) 表面的 CO", ["Pt(111)", "carbon monoxide"]),
    ):
        case = workflow.prepare(NewProject(name=name, direction="比较位点吸附能"))
        plans = chemistry.project_plans(case)
        if (
            [p["id"] for p in plans] != ["cp2k-pbe-d3", "cp2k-pbe", "pw-pbe"]
            or any(p["ready"] or not p.get("surface_study") for p in plans)
            or preview_search(case, plans[0])["terms"] != [*terms, "adsorption", "PBE-D3"]
            or b"surface_study" not in (WEB / "assets" / "surface-plan.js").read_bytes()
        ):
            raise RuntimeError("晶面吸附的规划或公开检索词自检失败，请核对安装包。")


def check_questions():
    """One in-memory preparation, two questions, no project or engine."""
    from molweave import question_report, questions, workflow
    from molweave.examples import EXAMPLES
    from molweave.models import NewProject

    water = next(x for x in EXAMPLES if x["name"] == "水二聚体")
    data = NewProject.model_validate({k: v for k, v in water.items() if k in NewProject.model_fields})
    view = questions.overview(workflow.prepare(data), ["氢键相互作用能", "振动光谱与红外频率"])
    first = [row["plans"][0]["id"] for row in view["rows"]]
    if first != ["binding-wb97xd", "vibration-b3lyp"] or not question_report.archive(view):
        raise RuntimeError("多问题规划与路线简报自检失败，请核对便携包。")
    for row, plan_id, terms in zip(
        view["rows"],
        ("pbe0-svp", "vibration-b3lyp"),
        (["PBE0", "def2-SVP"], ["B3LYP", "infrared spectroscopy"]),
        strict=True,
    ):
        if not any(
            focus["terms"] == terms
            for guide in row["search_guides"]
            if guide["plan_id"] == plan_id
            for focus in guide["focuses"]
        ):
            raise RuntimeError("研究问题与检索建议不符，请核对便携包。")


def check_grid():
    """Validate three series of generated decks, never execute or probe a configured CP2K program."""
    from copy import deepcopy

    from molweave import solid, workflow
    from molweave.examples import EXAMPLES

    sample = next(x for x in EXAMPLES if x["name"] == "晶体硅")
    project = example_project(deepcopy(sample), "cp2k-pbe")
    decks = solid.grid_inputs(project, workflow.selected(project))
    for key, cut, rel in (("a", 500, 60), ("b", 650, 60), ("c", 500, 80), ("d", 650, 80)):
        block = f"      CUTOFF {cut}\n      REL_CUTOFF {rel}\n".encode()
        if block not in decks[key] or b"RUN_TYPE ENERGY_FORCE" not in decks[key]:
            raise RuntimeError("CP2K 网格输入自检失败，请核对便携包。")
    sampling = solid.kpoint_inputs(project, workflow.selected(project))
    for key, size in zip("abc", (3, 4, 5), strict=True):
        expected = decks["a"].replace(b"PROJECT mw_s1_pbe_a\n", f"PROJECT mw_s1_pbe_k_{key}\n".encode())
        expected = expected.replace(
            b"MONKHORST-PACK 4 4 4", f"MONKHORST-PACK {size} {size} {size}".encode()
        )
        if sampling[key] != expected:
            raise RuntimeError("CP2K k 点输入自检失败，请核对便携包。")

    volumes = solid.volume_inputs(project, workflow.selected(project))
    if list(volumes) != list("abcdefg") or volumes["d"] != decks["a"].replace(
        b"PROJECT mw_s1_pbe_a\n", b"PROJECT mw_s1_pbe\n"
    ):
        raise RuntimeError("CP2K 七点或参考输入自检失败，请核对便携包。")
    for key, pct in zip("abcdefg", range(94, 107, 2), strict=True):
        edge = 5.43 * (pct / 100) ** (1 / 3)
        if (
            f"A {edge:.12f} ".encode() not in volumes[key]
            or b"MONKHORST-PACK 4 4 4" not in volumes[key]
        ):
            raise RuntimeError("CP2K 体积与固定 k 网格自检失败，请核对便携包。")


def check():
    from io import BytesIO

    import fastapi
    import numpy as np
    import uvicorn
    from PIL import Image
    from rdkit import Chem

    import molweave
    from molweave import (
        assistant,
        bibliography,
        chemistry,
        cnjournals,
        compute,
        curation,
        ensemble,
        frequencies,
        li_comparison,
        literature,
        solid,
        visual,
    )

    functions = (
        assistant.preview,
        assistant.advise,
        bibliography.parse,
        curation.compare,
        curation.make_record,
        curation.reuse_record,
        cnjournals.preview,
        cnjournals.search,
        cnjournals.catalog,
        cnjournals.match_journal,
        chemistry.propose_plans,
        chemistry.xtb_ready,
        chemistry.batch_xtb_plan,
        chemistry.relax_xtb_plan,
        chemistry.frequency_xtb_plan,
        chemistry.xtb_frequency_example,
        chemistry.xtb_relax_example,
        chemistry.xtb_batch_example,
        chemistry.xtb_distance_example,
        chemistry.distance_xtb_plan,
        chemistry.alpb_solvents,
        ensemble.compare_alpb,
        ensemble.prepare_xtb_frames,
        ensemble.prepare_distance_frames,
        ensemble.compare_xtb,
        ensemble.prepare_relaxation,
        ensemble.summarize_relaxation,
        ensemble.summarize_frequencies,
        ensemble.render_frequency_mode,
        ensemble.displace_frequency_mode,
        frequencies.register,
        li_comparison.register,
        ensemble.compare_li_frames,
        ensemble.li_comparison_files,
        compute.run_xtb_batch,
        compute.run_xtb_relaxation,
        compute.run_xtb_frequencies,
        compute.verify_xtb_relaxation,
        compute.verify_xtb_frequencies,
        compute.verify_xtb_distance,
        compute.verify_xtb_frames,
        compute.xtb_input,
        compute.write_alpb_inputs,
        compute.run_xtb_alpb,
        compute.verify_xtb_alpb,
        cnjournals.preview_crossref,
        cnjournals.preview_doaj,
        cnjournals.search_doaj,
        literature.preview_dois,
        literature.lookup_dois,
        compute.write_xtb_inputs,
        literature.preview_search,
        compute.capabilities,
        ensemble.analyze_trajectory,
        ensemble.measure_trajectory,
        ensemble.run_calculation,
        literature.review_reference,
        literature.search_literature,
        solid.capabilities,
        solid.grid_inputs,
        solid.grid_capability,
        solid.run_grid,
        solid.verify_grid,
        solid.replay_grid,
        solid.kpoint_inputs,
        solid.run_kpoints,
        solid.verify_kpoints,
        solid.replay_kpoints,
        solid.volume_inputs,
        solid.run_volume,
        solid.verify_volume,
        solid.replay_volume,
        visual.run_pymol,
    )
    if not all(map(callable, functions)) or not (ROOT / "web/index.html").is_file():
        raise RuntimeError("Missing application files")
    buffer = BytesIO()
    Image.new("RGB", (4, 4)).save(buffer, format="PNG")
    if Chem.MolFromSmiles("O").GetNumAtoms() != 1 or np.dot([1, 2], [3, 4]) != 11:
        raise RuntimeError("RDKit or NumPy check failed")
    check_frequency_math(np)
    check_local_previews()
    check_distance_and_journal()
    check_solvent_preview()
    check_software_citation()
    check_csl()
    check_site_inputs()
    check_chemical_hits()
    check_byline()
    check_domestic_dates()
    check_terms()
    check_neighbors()
    check_periodic_rdf()
    check_lammps_msd()
    check_lithium()
    check_frontier()
    check_li_basis()
    check_pubchem()
    check_assembly()
    check_neutral_cp()
    check_esp()
    check_xrd()
    from struct import unpack_from

    from molweave import mrc_handoff, report_check
    from molweave.infrared import CURVE_MODULE
    from molweave.method_reader import MODULE
    from molweave.server import STUDY_ROUTES, TASK_FINDER, WEB

    handoff = (WEB / "assets" / "mrc-handoff.js").read_bytes()
    viewer = {
        "view": b"export function mountView(",
        "field": b"export const offset=",
        "mesh": b"export function surface(",
        "plots": b"export const units=",
        "worker": b"self.onmessage",
    }
    field = mrc_handoff.mrc.convert(mrc_handoff.example(), "difference")
    if (
        b"/api/mrc/" not in handoff
        or b"export function mrcHandoff(" not in handoff
        or any(
            marker not in (WEB / "assets" / f"mrc-{module}.js").read_bytes()
            for module, marker in viewer.items()
        )
        or len(field.data) != 1024 + 9 * 7 * 5 * 4
        or unpack_from("<f", field.data, 1024 + 4 * (4 + 9 * (3 + 7 * 2)))[0] != 0.0
        or unpack_from("<f", field.data, 1024 + 4 * (5 + 9 * (3 + 7 * 2)))[0] != np.float32(0.001)
        or field.data[208:216] != b"MAP DD\x00\x00"
        or field.view["shape"] != [9, 7, 5]
        or field.view["levels"] != [0.001, -0.001]
        or not field.view["commands"].startswith("set normalize_ccp4_maps, 0\nload field.mrc,")
    ):
        raise RuntimeError("PyMOL 体数据交接模块或 MRC 网格检查失败。请核对完整安装包。")

    from molweave import screening, screening_library, screening_receive, search_summary

    summary = (WEB / "assets" / "search-summary.js").read_bytes()
    if not all(
        token in summary
        for token in (
            search_summary.ACTIONS[0].removesuffix("/preview").encode(),
            b"export function summaryController(",
            b"export function verifiedSummary(",
            b"MolWeave-Search-Summary.zip",
        )
    ):
        raise RuntimeError("缺少多轮汇总模块或接口不符。请核对完整安装包。")

    decisions = (WEB / "assets" / "screening-decisions.js").read_bytes()
    if not all(
        token in decisions
        for token in (
            screening.ACTIONS[0].removesuffix("/open").encode(),
            b"export function screeningController(",
            b"export function verifiedScreening(",
            b"MolWeave-Screening.zip",
        )
    ):
        raise RuntimeError("缺少本机筛读模块或接口不符。请核对完整安装包。")

    bridge = (WEB / "assets" / "screening-library.js").read_bytes()
    if not all(
        token in bridge
        for token in (
            b"export function screeningLibrary(",
            b"export function verifiedLibraryPreview(",
            b"export function verifiedLibraryAddition(",
            b"library_preview_id",
        )
    ) or screening_library.ACTIONS != tuple(
        screening.ACTIONS[0].removesuffix("/open") + "/library/" + name for name in ("preview", "add")
    ):
        raise RuntimeError("拟保留题录核对模块或接口不符。请核对完整安装包。")

    receiver = (WEB / "assets" / "screening-receive.js").read_bytes()
    if (
        molweave.__version__ not in screening_receive.PRIVATE
        or molweave.__version__ not in screening_receive.PUBLIC
        or screening_receive.ROUTE.encode() not in receiver
        or not all(
            token in receiver
            for token in (
                b"export function screeningReceiver(",
                b"export function verifiedReceipt(",
                b"X-MolWeave-Private",
                b"X-MolWeave-Summary",
            )
        )
    ):
        raise RuntimeError("缺少检索与筛读收件模块或接口不符。请核对完整安装包。")

    checker = (WEB / "assets" / "report-check.js").read_bytes()
    if (
        molweave.__version__ not in report_check.VERSIONS
        or report_check.ROUTE.encode() not in checker
        or b"export function reportChecker(" not in checker
    ):
        raise RuntimeError("核对报告 ZIP 模块缺失或版本不符。请核对完整安装包。")

    reader = MODULE.read_bytes()
    if not all(token in reader for token in (b"export function analyze(", b"export function note(")):
        raise RuntimeError("缺少本机方法段识别模块。请核对完整安装包。")
    spectrum = CURVE_MODULE.read_bytes()
    if not all(
        token in spectrum
        for token in (b"export async function parseCurve(", b"export async function report(")
    ):
        raise RuntimeError("缺少红外曲线对照模块。请核对完整安装包。")
    finder = TASK_FINDER.read_bytes()
    if not all(
        token in finder for token in (b"export function findTools(", b"export function toolRoute(")
    ):
        raise RuntimeError("缺少本机工具导航模块。请核对完整安装包。")
    routes = STUDY_ROUTES.read_text(encoding="utf-8")
    if not all(
        token in routes
        for token in (
            f"export const version = '{molweave.__version__}'",
            "export const studyRoutes",
            "export function routeMarkdown(",
        )
    ):
        raise RuntimeError("研究路线缺失或版本不符。请核对完整安装包。")
    check_research_doc()
    check_ranking_impact()
    check_grid()
    check_text_planning()
    check_questions()
    check_geometry()
    check_conformer()
    check_gaussian_exchange()
    check_reference_trace()
    check_citing()
    check_stored()
    check_reading()
    print(f"MolWeave {molweave.__version__} / Python {sys.version.split()[0]}")
    print(f"FastAPI {fastapi.__version__} / Uvicorn {uvicorn.__version__}")
    print("OK - local modules, RDKit, NumPy, Pillow. No server or simulator started.")


def launch():
    if sys.argv[1:] == ["--check"]:
        verify_files()
        check()
    else:
        if (ROOT / "runtime").is_dir() and (ROOT / ".molweave-xtb/state.json").is_file():
            from xtb_setup import activate

            activate()
        if not sys.argv[1:]:
            # The server owns the listener and opens the actual bound URL. Do not
            # pre-select a port here, or race a second instance for the same port.
            sys.argv.extend(["--port", "0"])
            desktop = (
                sys.platform in {"win32", "darwin"}
                and not os.environ.get("SSH_CONNECTION")
                or os.environ.get("DISPLAY")
                or os.environ.get("WAYLAND_DISPLAY")
            )
            if desktop:
                sys.argv.append("--open")
                print("正在打开默认浏览器。若未打开，请访问下方本机地址。", flush=True)
            else:
                print("未检测到图形桌面，请在本机浏览器访问下方地址。", flush=True)
            print("保持窗口开启，按 Ctrl+C 停止工作台。", flush=True)
        runpy.run_module("molweave", run_name="__main__", alter_sys=True)


if __name__ == "__main__":
    launch()
