"""Core project transitions. Neither commands nor plan definitions come from the client."""

from __future__ import annotations

import re
from copy import deepcopy
from hashlib import sha256

from . import (
    __version__,
    assistant,
    bibliography,
    chemistry,
    compute,
    difference,
    ensemble,
    import_review,
    literature,
    lithium,
    measurements,
    records,
    rendering,
    retrieval,
    sdf_group,
    sdf_origin,
    solid,
    trajectory_batch,
    visual,
)
from .chemistry.neutral_cp import PLAN as NEUTRAL
from .literature.rankings import confirms_li_cp
from .models import Molecule, NewProject, References
from .storage import Conflict, Forbidden, Missing, encode, safe_path, timestamp, uid


def capabilities():
    engines = compute.capabilities()
    return {
        **engines,
        "xtb-alpb": engines["xtb"],
        **solid.capabilities(),
        "rdkit": {
            "available": hasattr(ensemble, "run_calculation"),
            "detail": "内置 ETKDGv3 + MMFF94s，仅筛查构象和相对势能。",
        },
        **rendering.capabilities(),
    }


def find(items, item_id):
    for item in items:
        if item["id"] == item_id:
            return item
    raise Missing("未在此项目中找到指定内容")


def selected(p):
    if not p["selected_plan_id"]:
        raise Conflict("请先选择一个方案")
    return find(p["plans"], p["selected_plan_id"])


def event(p, action, *, assessed=None, **fields):
    p["events"].append({"time": timestamp(), "action": action, **fields})
    p["warnings"] = list(dict.fromkeys(p["warnings"]))
    if action in {"select", "search", "references", "review", "unreview", "rankings"}:
        gap = "当前方向和方法尚无满足全部条件的近两年论文。待核实项不作为合格引用。"
        p["warnings"] = [w for w in p["warnings"] if w != gap]
        rows = p["literature"] if assessed is None else assessed
        if not any(r["verified"] for r in rows):
            p["warnings"].append(gap)


def prepare(data, *, required_system=None):
    """Rebuild only the original inputs. No files or plan history are read or written."""
    p = data.model_dump()
    p.update(
        id=uid(),
        created_at=timestamp(),
        version=__version__,
        schema_version=1,
        selected_plan_id=None,
        selected_literature_ids=[],
        selected_bibliography_ids=[],
        literature=[],
        curated=[],
        review_originals={},
        search_history=[],
        rankings={"jcr": [], "cas": []},
        reference_filter={"scheme": "jcr", "ranks": ["Q1", "Q2"]},
        structures=[],
        plans=[],
        results=[],
        files=[],
        figures=[],
        warnings=[],
        events=[],
    )
    for n, s in enumerate(p["systems"], 1):
        s["id"] = f"s{n}"
        if s["format"] == "description":
            continue
        try:
            structure = visual.prepare_structure(s)
        except ValueError as e:
            if required_system == s["id"]:
                raise
            p["warnings"].append(f"{s['name']}（{s['id']}）未能解析，仅供规划。{e}")
            continue
        p["structures"].append(structure)
        p["warnings"].extend(structure.get("warnings", []))
    return p


def create(store, data):
    p = prepare(data)
    p["plans"] = chemistry.project_plans(p)
    return save_new(store, p)


def save_new(store, p, *, sdf_frames=None):
    """Render the structures of a freshly prepared project and save its initial state."""
    with store.transaction(p, new=True) as bundle:
        for st in p["structures"]:
            bundle.collect(
                f"structures/{st['id']}",
                "structure",
                lambda directory, s=st: visual.render_structure(s, directory),
            )
        origin = {}
        if sdf_frames is not None:
            origin["sdf_group_sha256"] = sdf_origin.persist(bundle, sdf_frames)
        if "model_origin" in p:
            from .complete_model import binding

            origin["model_origin_sha256"] = binding(p)
        if "frame_origin" in p:
            from .frame_origin import persist

            origin["frame_origin_sha256"] = persist(bundle, p)
        if "torsion_origin" in p:
            from .torsion_point import save_origin

            origin["torsion_origin_sha256"] = save_origin(bundle, p)
        event(p, "create", **origin)
        p["structure_warnings"] = list(p["warnings"])
    return p


def selection_preview(p, request):
    """Account for records at risk before replacing the active plan and its files."""
    target = find(p["plans"], request.plan_id)["id"]
    current = p["selected_plan_id"]
    replacing = bool(current and current != target)
    counts = {
        "results": len(p["results"]),
        "files": sum(f["scope"] != "structure" for f in p["files"]),
        "selected_literature": len(p["selected_literature_ids"]),
        "selected_bibliography": len(p.get("selected_bibliography_ids", [])),
        "searches": len(p.get("search_history", [])),
        "reviews": max(
            len(p.get("review_originals", {})),
            sum(bool(r.get("user_review")) for r in p["literature"]),
        ),
        "curated": len(p.get("curated", [])),
    }
    # Earlier projects may contain retrieved articles without a separate search history.
    for name in (
        "grid_runs",
        "kpoint_runs",
        "volume_runs",
        "media_runs",
        "frontier_runs",
        "esp_runs",
        "li_basis_runs",
        "conformer_batches",
        "gaussian_batches",
        "torsion_batches",
    ):
        if p.get(name):
            counts[name] = len(p[name])
    external = any(
        set(r.get("sources", [])) - {"builtin"} or r.get("searched_at") for r in p["literature"]
    )
    at_risk = any(n for k, n in counts.items() if k not in {"curated", "files"})
    at_risk |= external or any(f["scope"] == "result" for f in p["files"])
    warnings = []
    if replacing:
        warnings = [
            "在原项目切换将移除当前方案输入、结果和图表，重置检索、导入、原文核对及两类文献勾选。",
            "保留体系、分区表与已导出的报告。手工录入、校补和复用副本按方案保存，切回后需重新勾选。",
        ]
        if at_risk:
            warnings.append("建议在新项目尝试。若确定重置，请先导出所需报告。")
        if p.get("gaussian_batches"):
            warnings.append("重置会删除 Gaussian 09 外部核对记录和交接文件，请先下载或导出。")
        if p.get("torsion_batches"):
            warnings.append("重置会删除刚性扭转扫描历史、逐点文件与曲线。请先下载批次或导出报告。")
        if p.get("conformer_batches"):
            warnings.append("重置会删除构象复算历史和逐帧文件，请先下载批次或导出报告。")
        if p.get("li_basis_runs"):
            warnings.append("重置会删除换基组复算历史及十个单点的原件。请先下载对照包或导出报告。")
        if p.get("esp_runs"):
            warnings.append("重置会删除分子表面静电势历史及其原件。请先下载静电势包或导出报告。")
        if p.get("frontier_runs"):
            warnings.append("重置会删除前线轨道对照历史及其原件。请先下载对照包或导出报告。")
        if p.get("media_runs"):
            warnings.append("重置会删除多介质对照的批次和单点原件。请先下载批次或导出报告。")
        if p.get("volume_runs"):
            warnings.append("重置会删除七点体积扫描。请先单独下载所需批次，常规报告不含这些文件。")
        if p.get("grid_runs") or p.get("kpoint_runs"):
            warnings.append(
                "重置将删除当前方案的网格敏感性实验。请先单独下载所需批次，常规报告不含这些文件。"
            )
    return {
        "plan_id": target,
        "current_plan_id": current,
        "counts": counts,
        "warnings": warnings,
        "requires_confirmation": replacing and at_risk,
    }


def original_input(p, name):
    """Allow only the fields of a fresh project, also for older saved inputs."""
    return NewProject.model_validate(
        {
            "name": name,
            "direction": p["direction"],
            "solvent": p.get("solvent", ""),
            "systems": [
                {key: system[key] for key in Molecule.model_fields if key in system}
                for system in p["systems"]
            ],
        }
    )


def fork_draft(p, request):
    """Only the original experiment inputs can be copied into the new-project editor."""
    target = find(p["plans"], request.plan_id)
    draft = original_input(p, p["name"][:116] + " · 新方案")
    return {
        "plan_id": target["id"],
        "project": draft.model_dump(),
        "warnings": [
            "仅带入原始体系、溶剂和研究方向。请核对输入与目标方案后再新建，原项目保持不变。",
            "不带入计算结果、题录、私人核查说明、分区表或授权。结构将重新准备，方案可用性可能变化。",
        ],
    }


def select(store, p, request, *, previews=None):
    sdf_origin.verify(store, p)
    view = selection_preview(p, request)
    key = getattr(request, "preview_id", None)
    confirmed = getattr(request, "confirmed", False)
    if key or confirmed or view["requires_confirmation"]:
        if not key or previews is None:
            raise Conflict("当前方案有待保留的数据，请先预览影响并选择新建或重置")
        if not confirmed:
            raise Forbidden("请先确认重置当前方案的数据，或在新项目尝试")
        previews.consume("select", p, view, key)
    plan = find(p["plans"], request.plan_id)
    if p["selected_plan_id"] == plan["id"]:
        return p
    p.pop("geometry_views", None)
    p.pop("conformer_batches", None)
    p.pop("torsion_batches", None)
    p.pop("gaussian_batches", None)
    p.pop("grid_runs", None)
    p.pop("kpoint_runs", None)
    p.pop("volume_runs", None)
    p.pop("media_runs", None)
    p.pop("frontier_runs", None)
    p.pop("esp_runs", None)
    p.pop("li_basis_runs", None)
    p.pop("search_returns", None)
    # Manually curated copies can be costly to recreate. Keep each set local to
    # its original plan and clear the export selection whenever plans change.
    if p.get("curated"):
        p.setdefault("saved_bibliographies", {})[p["selected_plan_id"]] = p["curated"]
    for key in ("files", "figures"):
        p[key] = [f for f in p[key] if f["scope"] == "structure"]
    p.update(
        selected_plan_id=plan["id"],
        literature=[],
        curated=p.get("saved_bibliographies", {}).pop(plan["id"], []),
        review_originals={},
        search_history=[],
        results=[],
        selected_literature_ids=[],
        selected_bibliography_ids=[],
        warnings=list(p["structure_warnings"]),
    )
    with store.transaction(p) as bundle:
        if plan["id"] == NEUTRAL:
            from . import neutral_cp

            bundle.collect(f"inputs/{NEUTRAL}", "plan", lambda out: neutral_cp.write_input(p, out))
        elif plan["ready"]:
            if plan["id"] in lithium.PLANS:
                bundle.collect(
                    f"inputs/{plan['id']}", "plan", lambda out: lithium.write_input(p, plan, out)
                )
            elif plan["id"] == "xtb-alpb":
                bundle.collect(
                    "inputs/xtb-alpb", "plan", lambda out: compute.write_alpb_inputs(p, plan, out)
                )
            elif "xtb" in plan["engines"]:
                bundle.collect("inputs/xtb", "plan", lambda out: compute.write_xtb_inputs(p, plan, out))
            for engine, writer in (
                ("gaussian", chemistry.write_gaussian_inputs),
                ("cp2k", chemistry.write_periodic_inputs),
            ):
                if engine in plan["engines"]:
                    bundle.collect(
                        f"inputs/{engine}", "plan", lambda directory, fn=writer: fn(p, plan, directory)
                    )
        p["literature"] = literature.search_literature(p, plan, online=False)
        p["warnings"].extend(getattr(p["literature"], "warnings", []))
        event(p, "select", plan_id=plan["id"], online=False)
        if plan["id"] == NEUTRAL:
            neutral_cp.verify_project(store, p, bundle)
    return p


def same_plan(p, request):
    plan = selected(p)
    if plan["id"] != request.plan_id:
        raise Conflict("当前方案已变更，请重新选择并预览")
    return plan


def search_preview(p, request):
    revision = getattr(request, "updated_at", None)
    if revision is not None and revision != p["updated_at"]:
        raise Conflict("项目已变更，请重新打开当前方案并核对检索词。")
    view = literature.preview_search(p, same_plan(p, request), **request.options())
    if view.get("include_partial_dates", False) is not request.include_partial_dates:
        raise Conflict("日期筛选与所选条件不一致，请重新预览")
    if view.get("wait_seconds", 10) != request.wait_seconds:
        raise Conflict("本机等待时间与所选条件不一致，请重新预览")
    retrieval.check_journal_scope(request, view)
    return retrieval.preview(view, request.use_openalex_key)


def restore_search(p, request):
    return retrieval.restore(p, same_plan(p, request), request)


def _approve_search(p, request, previews):
    if not request.consent or not request.online:
        raise Forbidden("在线扩展需要单次明确授权")
    if request.model_fields_set - {"use_openalex_key", "openalex_api_key"} == {"online", "consent"}:
        # 0.1 clients only. This path is restricted to the original fixed-vocabulary provider.
        view = {"sources": ["crossref"], "terms": [], "queries": [], "page": 1}
        retrieval.credential(request, view)
        return view, None, {}
    if not request.preview_id or not request.terms or not request.sources:
        raise Forbidden("请先核对检索词和来源，再单独确认本次联网")
    view = search_preview(p, request)
    key = retrieval.credential(request, view)
    previews.consume("literature", p, view, request.preview_id)
    # Freeze the explicit dates shown in the preview, including across midnight.
    params = {name: view[name] for name in retrieval.TOPIC_FIELDS if name in view}
    return view, key, params


def lookup(jobs, pid, request, previews):
    with jobs.writing(pid) as p:
        plan = selected(p)
        try:
            view, key, params = _approve_search(p, request, previews)
        finally:
            # A 0.45 client may test the unchecked state (403) before consenting.
            # Any actual submission, even with changed settings, spends its ticket.
            if request.preview_id and request.consent and request.online:
                previews.discard(request.preview_id)
        pending = previews.issue("search-result", p, {}, scope=("literature", pid))["preview_id"]
    try:
        refs = retrieval.fetch(literature.search_literature, p, plan, key, **params)
        with jobs.writing(pid) as current:
            # Both edited projects and newer previews supersede this response.
            previews.consume("search-result", current, {}, pending)
            if current != p:
                raise Conflict("检索期间项目已变更，本次返回未写入。请核对后重新预览。")
            return _save_search(jobs.store, current, refs, view)
    finally:
        previews.discard(pending)


def _save_search(store, p, refs, view):
    result = records.add_search(p, refs, view)
    event(
        p,
        "search",
        plan_id=p["selected_plan_id"],
        online=True,
        sources=result["sources"],
        page=view["page"],
        added=result["added"],
    )
    store.save(p)
    return p


_PREVIEW_IMPORTS = {"csl-json": "CSL-JSON", "gb-journal": "期刊引用文本"}


def _parse_bibliography(p, request):
    plan = same_plan(p, request)
    content = bibliography.parse(request.text, source=request.source, format=request.format)
    if content["format"] == "wos":
        raise Forbidden("WoS 纯文本须先逐条预览，核对所选条号并单独确认。")
    source = content["source"] if content["source"] not in {"auto", ""} else "import"
    if content["format"] == "gb-journal":
        records.prepare_journal_import(p, content)
        if not content["records"]:
            return content, source, []
    items = content["records"]
    if not 1 <= len(items) <= 500:
        raise ValueError("每次请导入 1 至 500 条书目")
    refs = literature.normalize_references(items, plan, source=source, rankings=p["rankings"])
    if not refs:
        raise ValueError("没有可加入当前项目的有效题录，请核对格式、题名、刊名与年份")
    return content, source, refs


def _import_view(p, request, content, refs):
    if content["format"] not in _PREVIEW_IMPORTS:
        raise ValueError("此预览仅接受 CSL-JSON 数组或期刊引用文本，请检查题录格式")
    # Run the same merge without touching the saved project, including user review history.
    trial = {**p, "warnings": [], "review_originals": deepcopy(p.get("review_originals", {}))}
    added = records.merge(trial, refs) if refs else 0
    items = content["records"]
    return {
        "plan_id": request.plan_id,
        "source": "import",
        "format": content["format"],
        "request_sha256": sha256(encode([request.source, request.format, request.text])).hexdigest(),
        "total": content["total"],
        "accepted": len(items),
        "exportable": sum(not item["metadata_incomplete"] for item in items),
        "skipped": content["skipped"],
        "added": added,
        "warnings": list(
            dict.fromkeys([*content["warnings"], *getattr(refs, "warnings", ()), *trial["warnings"]])
        ),
        "items": records.journal_items(content)
        if content["format"] == "gb-journal"
        else [
            {k: item[k] for k in ("title", "journal", "year", "authors", "doi")} for item in items[:5]
        ],
    }


def preview_import(p, request):
    if request.review_items:
        view, _ = import_review.prepare(p, same_plan(p, request), request)
        return view
    content, _, refs = _parse_bibliography(p, request)
    return _import_view(p, request, content, refs)


def import_bibliography(store, p, request, previews=None):
    if request.review_items:
        if not previews or not request.preview_id:
            raise Forbidden("请先逐条预览并确认本次所选题录")
        try:
            if not request.consent or not request.selected_indices:
                raise Forbidden("请先核对所选条号并单独确认本次导入")
            view, trial = import_review.prepare(p, same_plan(p, request), request)
            previews.consume("import-items", p, view, request.preview_id)
            if view["blocked"] or not trial:
                raise Conflict(view["blocked"] or "没有可合并的题录")
        finally:
            previews.discard(request.preview_id)
        hit = trial["search_history"][-1]
        event(
            trial,
            "search",
            plan_id=request.plan_id,
            online=False,
            sources=hit["sources"],
            added=hit["added"],
        )
        store.save(trial)
        return trial
    try:
        content, source, refs = _parse_bibliography(p, request)
    except (ValueError, Conflict, Forbidden):
        if previews and request.preview_id:
            previews.discard(request.preview_id)
        raise
    if label := _PREVIEW_IMPORTS.get(content["format"]):
        if not previews or not request.consent or not request.preview_id:
            raise Forbidden(f"请先在本机预览{label}，并单独确认本次导入")
        previews.consume("bibliography", p, _import_view(p, request, content, refs), request.preview_id)
        if not refs:
            raise ValueError("没有可合并的题录，请逐条核对预览中的跳过原因")
    elif request.model_fields_set.intersection({"preview_id", "consent"}):
        if previews and request.preview_id:
            previews.discard(request.preview_id)
        raise Conflict("题录格式已变化，请重新选择导入方式")
    result = records.add_search(
        p,
        refs,
        {"sources": [source], "terms": [], "queries": [], "format": content["format"]},
        imported=len(content["records"]),
        warnings=content["warnings"],
    )
    if content["format"] in _PREVIEW_IMPORTS:
        result.update(received=content["total"], skipped=content["skipped"])
    event(p, "search", plan_id=request.plan_id, online=False, sources=[source], added=result["added"])
    store.save(p)
    return p


def doi_preview(p, request):
    same_plan(p, request)
    view = literature.preview_dois(request.dois, source=request.source)
    return retrieval.preview(view, request.use_openalex_key)


def lookup_dois(store, p, request, previews):
    if not request.consent:
        raise Forbidden("DOI 补录需要单独授权本次向所选来源查询")
    view = doi_preview(p, request)
    key = retrieval.credential(request, view)
    previews.consume("doi", p, view, request.preview_id)
    refs = retrieval.fetch(
        literature.lookup_dois, p, selected(p), key, dois=view["dois"], source=request.source
    )
    result = records.add_search(p, refs, {**view, "terms": []})
    event(
        p,
        "search",
        plan_id=request.plan_id,
        online=True,
        kind="doi",
        sources=result["sources"],
        added=result["added"],
    )
    store.save(p)
    return p


def select_bibliography(store, p, request):
    plan = same_plan(p, request)
    if request.updated_at is not None and request.updated_at != p["updated_at"]:
        raise Conflict("项目已变更，未覆盖普通书目。请保留所需草稿，刷新后重新核对选集。")
    # Validate against this request’s day without persisting the projection or its sort order.
    current = reference_state(p)
    current["selected_bibliography_ids"] = request.ids
    rows = records.selected_bibliography(current)
    p["selected_bibliography_ids"] = request.ids
    event(p, "bibliography", plan_id=plan["id"], count=len(rows))
    store.save(p)
    return p


def assistant_preview(p, request, *, store=None):
    plan = same_plan(p, request)
    # Recheck the rolling time window and rankings even when reopening an older project.
    current = {**p, "literature": literature.apply_rankings(p["literature"], p["rankings"])}
    if request.run_id is None:
        return assistant.preview(current, plan, include_system=request.include_system)
    if plan["id"] == NEUTRAL:
        raise Conflict("双中性片段反平衡请核对本机五点记录与报告，不开放 AI 结果解读。")
    if plan["id"] in lithium.PLANS:
        raise Conflict("单锂簇计算尚未开放 AI 结果解读，请核对本机原始记录与报告")
    results = [r for r in p["results"] if r.get("run_id") == request.run_id]
    if len(results) != 1:
        raise Conflict("请重新选择本项目中可核对的单次计算记录")
    result = results[0]
    if (
        result.get("plan_id") != plan["id"]
        or result.get("status") != "success"
        or result.get("source")
        not in {"xtb-alpb", "xtb", "xtb-batch", "xtb-relax", "xtb-frequencies", "pyscf"}
        or result.get("source") != result.get("engine")
        or result.get("comparison")
        or (result.get("engine") == "xtb-batch" and result.get("complete") is not True)
    ):
        raise Conflict("只可解读当前方案内已完成的 xTB 或 PySCF 计算")
    if "density_difference" in result:
        if store is None:
            raise Conflict(difference.MISMATCH)
        difference.verify(store, p, run_id=request.run_id, full=True)
    if result["source"] == "xtb-alpb" or plan["id"] == "xtb-alpb":
        from .solvation import verified

        if request.include_system or store is None or result.get("complete") is not True:
            raise Conflict("溶剂对照仅允许解读两项均完成且通过核对的数值摘要")
        verified(store, p, result)
    if result["source"] == "xtb-batch":
        from .batches import replay

        if store is None:
            raise Conflict("缺少批次来源记录")
        if replay(store, p, result) is not None and request.include_system:
            raise Conflict("距离序列和轨迹选帧仅允许解读核对后的数值摘要")
    if result["source"] == "xtb-relax":
        from .relaxation import verified_xyz

        if request.include_system or store is None:
            raise Conflict("松弛结果仅允许解读核对后的数值摘要")
        verified_xyz(store, p, request)
    if result["source"] == "xtb-frequencies":
        from .frequencies import verified

        if request.include_system or store is None:
            raise Conflict("频率结果仅允许解读核对后的数值摘要")
        verified(store, p, request)
    view = assistant.preview(
        current, plan, include_system=request.include_system, run_id=request.run_id
    )
    return {**view, "run_id": request.run_id}


# Result terms are shown to the user and can be copied into a later search. Keep
# names such as "free energy", "reference state" or "GFN2-xTB" usable, while
# rejecting declarations disguised as a keyword. Never filter the user's own query.
_RESULT_TERM_CLAIM = re.compile(
    r"(?:自由能|结合能|能量|势垒|速率|布居|稳定性)\s*(?:已经?|显著|明显|大幅)?"
    r"(?:降低|升高|上升|下降|增大|减小|提高|增加|减少|为[正负零]|最[高低])"
    r"|(?:构型|构象|结构|体系)(?:已经?|最|更|较|非常)?(?:稳定(?!性|度|化|剂)|达到平衡|优化完成)"
    r"|(?:[零〇一二两三四五六七八九十百千万]+|\d+)\s*(?:千焦|千卡|电子伏|哈特里|原子单位)"
    r"|\b(?:is|was|are|were)\s+(?:(?:more|most|less|fully)\s+)?"
    r"(?:stable|unstable|optimi[sz]ed|negative|positive|lower|higher)\b"
    r"|\b(?:energy|population|rate|barrier)\s+(?:increases|decreases|drops|rises)\b",
    re.IGNORECASE,
)


def check_result_terms(terms):
    if any(_RESULT_TERM_CLAIM.search(term) for term in terms):
        raise RuntimeError("AI 检索建议含无法核实的数值或结论，已拦截。请核对本机记录。")


def explain(p, request, previews, *, store=None):
    if not request.consent:
        raise Forbidden("AI 解读需要本次单独授权")
    view = assistant_preview(p, request, store=store)
    previews.consume("assistant", p, view, request.preview_id)
    # Only the local ticket uses the record ID. Hand the model client the redacted view.
    view.pop("run_id", None)
    key = request.api_key.get_secret_value() if request.api_key else None
    try:
        result = assistant.advise(view, api_key=key, timeout=45)
        if request.run_id:
            check_result_terms(result.get("terms", []))
    except (RuntimeError, ValueError) as exc:
        if key and key in str(exc):
            raise RuntimeError("解释服务未返回有效结果，请核对配置后重新预览") from None
        raise
    if not set(result.get("evidence_ids", [])).issubset(view.get("evidence_ids", [])):
        raise ValueError("解释包含预览以外的证据，已拒绝")
    answer = {k: result[k] for k in ("explanation", "terms", "warnings", "evidence_ids") if k in result}
    if key and key in str(answer):
        raise ValueError("响应含有敏感信息，已拒绝")
    return answer


def table_rows(request):
    scheme = request.scheme
    rows = literature.import_rankings(request.text, scheme=scheme) if request.text.strip() else []
    if scheme == "cas" and any(int(row["year"]) > 2025 for row in rows):
        raise ValueError("中科院分区表自 2026 年起停更，仅支持不晚于 2025 年的历史版本")
    return rows


def with_table(p, scheme, rows, *, as_of=None):
    """Apply exactly the same classification to a prospective replacement and a legacy import."""
    tables = {**p["rankings"], scheme: rows}
    options = {} if as_of is None else {"as_of": as_of}
    refs = literature.apply_rankings(p["literature"], tables, **options)
    return {
        **p,
        "rankings": tables,
        "literature": refs,
        "selected_literature_ids": [],
        "events": list(p["events"]),
    }


def import_table(store, p, request):
    selected(p)
    if not request.trusted:
        raise Forbidden("请确认授权来源、版本及表格内容可信")
    rows = table_rows(request)
    updated = with_table(p, request.scheme, rows)
    event(updated, "rankings", scheme=request.scheme, count=len(rows))
    store.save(updated)
    return updated


def replace_reference(store, p, ref, action):
    updated = [ref if r["id"] == ref["id"] else r for r in p["literature"]]
    assessed = literature.apply_rankings(updated, p["rankings"])
    # Only the reviewed row changes. Unrelated dated evidence remains as recorded.
    p["literature"] = updated
    p["selected_literature_ids"] = [rid for rid in p["selected_literature_ids"] if rid != ref["id"]]
    event(p, action, assessed=assessed, plan_id=p["selected_plan_id"], reference_id=ref["id"])
    store.save(p)
    return p


def review(store, p, request):
    plan = selected(p)
    if request.plan_id != plan["id"]:
        raise Conflict("已切换研究方案，请刷新再核对")
    if not request.confirmed:
        raise Forbidden("请在逐项核对原文和题录后明确确认")
    original = find(p["literature"], request.reference_id)
    if original.get("user_review") or original.get("method_verified"):
        raise Conflict("此条已有核对依据。内置证据不能替换，手工证据可先撤回。")
    if original.get("doi") != request.doi or original.get("plan_id") != plan["id"]:
        raise Conflict("文献与方案或 DOI 不符，请重新核查")
    reviewed = literature.review_reference(deepcopy(original), plan, request.model_dump())
    reviewed["user_review"]["recorded_at"] = timestamp()
    p.setdefault("review_originals", {})[request.reference_id] = original
    return replace_reference(store, p, reviewed, "review")


def unreview(store, p, request):
    if request.plan_id != selected(p)["id"]:
        raise Conflict("当前方案已变更，请刷新页面")
    original = p.get("review_originals", {}).pop(request.reference_id, None)
    if original is None:
        raise Conflict("此条没有可撤回的手工核对记录")
    return replace_reference(store, p, original, "unreview")


def reference_state(p, *, as_of=None):
    """Use the same current plan, evidence and rolling window for live downloads and new ZIPs."""
    plan = selected(p)
    current = [r for r in literature.reference_view(p) if r.get("plan_id") == plan["id"]]
    options = {} if as_of is None else {"as_of": as_of}
    return {**p, "literature": literature.apply_rankings(current, p["rankings"], **options)}


def current_csl(p, kind):
    select_rows = {
        "references": matching_references,
        "bibliography": records.selected_bibliography,
        "candidates": records.unverified,
    }
    if kind not in select_rows:
        raise Missing("无此 CSL-JSON 文库")
    rows = select_rows[kind](reference_state(p))
    return literature.export_csl(rows, kind=kind)


def matching_references(p, selection=None):
    """Recheck on both save and export, including scheme, provenance and selected rank."""
    selected(p)
    if selection is None:
        selection = References(ids=p["selected_literature_ids"], **p["reference_filter"])
    scheme = selection.scheme
    chosen = []
    for rid in selection.ids:
        ref = find(p["literature"], rid)
        matches = [
            row
            for row in ref["rankings"][scheme]
            if str(row["rank"]) in selection.ranks
            and row.get("category")
            and row.get("source")
            and row.get("year")
            and (scheme != "cas" or int(row["year"]) <= 2025)
        ]
        if (
            ref.get("plan_id") != p["selected_plan_id"]
            or (
                p["selected_plan_id"] == lithium.PLAN
                and (
                    (ref.get("user_review") or {}).get("li_gas_single_point") is not True
                    or ref.get("cited_method", "").upper() != "RKS PBE0"
                    or ref.get("cited_basis", "").lower() != "def2-svp"
                    or "builtin" in ref.get("sources", [])
                )
            )
            or (p["selected_plan_id"] == lithium.CP and not confirms_li_cp(ref))
            or ref.get("verified") is not True
            or ref["eligible"][scheme] is not True
            or not matches
        ):
            raise ValueError("文献未核实或不符合当前分区条件，请重新筛选")
        chosen.append(ref)
    return chosen


def references(store, p, request):
    current = reference_state(p)
    chosen = matching_references(current, request)
    p.update(
        selected_literature_ids=[r["id"] for r in chosen],
        reference_filter={"scheme": request.scheme, "ranks": request.ranks},
    )
    event(p, "references", assessed=current["literature"], **p["reference_filter"], count=len(chosen))
    store.save(p)
    return p


def record_results(p, plan, bundle, results, run_id, source):
    for result in results:
        result.update(source=source, run_id=run_id, plan_id=plan["id"], recorded_at=timestamp())
        if source == "import":
            result.setdefault("warnings", []).append(
                "外部日志由用户关联，程序终止状态不能证明体系、几何、方法或基组与所选方案一致。"
            )
        p["results"].append(result)
    if source == "import" and results[0].get("comparison"):
        bundle.collect(
            f"results/{run_id}/comparison",
            "result",
            lambda out: rendering.comparison_plots(p, results[0], out),
            run_id=run_id,
            comparison=True,
        )
    elif results and source not in {
        "xtb-alpb",
        "rdkit",
        "trajectory",
        "xtb-batch",
        "xtb-relax",
        "xtb-frequencies",
    }:
        bundle.collect(
            f"results/{run_id}/figures",
            "result",
            lambda out: rendering.result_plots(p, plan, results, out),
            run_id=run_id,
        )
    origin = {}
    if source in {"xtb", "cp2k"}:
        from .force_records import binding

        origin["force_bindings"] = {
            r["system_id"]: binding(p, plan, r)
            for r in results
            if r["status"] == "success" and r.get("force_vectors_au")
        }
    if source == "trajectory":
        from .trajectory_source import binding

        origin["trajectory_binding"] = binding(p, results[0])
        if "sdf_group_sha256" in results[0]:
            origin["sdf_result_sha256"] = sdf_group.fingerprint(results[0])
    if source in {"xtb", "pyscf"} and "frame_origin" in p and len(results) == 1:
        from .frame_energies import point_binding

        if plan["id"] in ("xtb-gfn2", "pbe0-svp", "li-pbe0-svp"):
            origin["point_binding"] = point_binding(p, plan, results[0])
    if source == "pyscf" and plan["id"] == "pbe0-svp" and "model_origin" in p and len(results) == 1:
        from .complete_model import binding
        from .frame_energies import point_receipt

        origin["model_point_sha256"] = point_receipt(p, plan, results[0], binding(p))
    if source in {"rdkit", "xtb-relax", "xtb-frequencies"} and len(results) == 1:
        from .geometry_source import source_digest

        origin["source_digest"] = source_digest(p, results[0])
    event(
        p, source, plan_id=plan["id"], run_id=run_id, statuses=[r["status"] for r in results], **origin
    )


def assess_import(p, plan, result):
    """Retain the parser verdict separately from compatibility with this project's inputs."""
    sid = result["system_id"]
    st = next((s for s in p["structures"] if s["id"] == sid), None)
    source = find(p["systems"], sid)
    issues = []
    if st:
        if result.get("atom_count") and result["atom_count"] != len(st["atoms"]):
            issues.append("原子数")
        elif result.get("xyz"):
            elements = [line.split()[0] for line in result["xyz"].splitlines()[2:] if line.strip()]
            if elements != [a["element"] for a in st["atoms"]]:
                issues.append("元素或排列顺序")
    for key, label in (("charge", "电荷"), ("multiplicity", "多重度")):
        if source[key] is not None and result.get(key) is not None and source[key] != result[key]:
            issues.append(label)
    if result["engine"] == "gaussian":
        for key, label in (("method", "方法"), ("basis", "基组")):
            obtained = (result.get(key) or "").lower().replace("pbe1pbe", "pbe0")
            expected = plan[key].lower().replace("pbe1pbe", "pbe0")
            allowed = {expected, "r" + expected, "u" + expected} if key == "method" else {expected}
            if obtained not in {"", "unknown"} and obtained not in allowed:
                issues.append(label + "标记")
    elif result["engine"] == "cp2k" and plan["id"] in {"cp2k-pbe", "cp2k-pbe-d3"}:
        method = (result.get("method") or "").upper()
        if ("DFT-D3" in method) != (plan["id"] == "cp2k-pbe-d3"):
            issues.append("D3 色散标记")
        if "日志列出" in method and "PBE" not in method:
            issues.append("泛函标记")
    result["parser_status"] = result["status"]
    result["association"] = "mismatch" if issues else "user_assigned"
    if issues:
        warning = (
            "日志与当前体系或方案的" + "、".join(issues) + "不符。保留原始记录，不能作为本方案的验证。"
        )
        result.setdefault("warnings", []).append(warning)
        p["warnings"].append(warning)
        if result["status"] == "success":
            result["status"] = "partial"
            result["summary"] += " 关联不一致，仅保留记录。"


def validate_comparison(p, plan, result):
    if result["engine"] != "gaussian":
        raise ValueError("独立外部对照仅适用于 Gaussian 日志")
    if result["status"] != "success" or not result.get("normal_termination"):
        raise ValueError("日志未正常终止、未收敛或数据不完整，不能作为外部对照")
    sid = result["system_id"]
    st = next((s for s in p["structures"] if s["id"] == sid), None)
    if (
        not st
        or st.get("cell")
        or st.get("periodic")
        or plan["id"].startswith("macro-")
        or st["role"] in {"surface", "macromolecule", "bulk"}
    ):
        raise ValueError("外部对照需项目中已解析的非周期分子结构")
    source = find(p["systems"], sid)
    for key, label in (("charge", "电荷"), ("multiplicity", "多重度")):
        if source[key] is None or source[key] != result.get(key):
            raise ValueError("外部对照须有一致且已知的" + label)
    if not result.get("xyz") or result.get("atom_count") != len(st["atoms"]):
        raise ValueError("外部对照缺少完整坐标或原子数与项目不符")
    symbols = [line.split()[0] for line in result["xyz"].splitlines()[2:] if line.strip()]
    if symbols != [a["element"] for a in st["atoms"]]:
        raise ValueError("外部对照的元素或原子顺序与项目不符")
    if any((result.get(k) or "").lower() in {"", "unknown", "未识别"} for k in ("method", "basis")):
        raise ValueError("外部对照须从日志识别实际方法与基组")
    if not result.get("values"):
        raise ValueError("缺少可核实的计算数据，不生成对照图")
    result.update(
        parser_status=result["status"],
        status="partial",
        association="comparison",
        comparison=True,
        summary=rendering.COMPARISON + "。" + result["summary"],
    )
    result["warnings"].append(
        rendering.COMPARISON + "。图仅依据该日志，未验证同种原子的映射或研究条件，文献仅对应所选方案。"
    )


def _import_plan(p):
    plan = selected(p)
    if plan["id"] == NEUTRAL:
        raise Conflict("双中性片段只接受专用五点计算，请在其他方案下导入外部文件。")
    if plan["id"] in lithium.PLANS:
        raise Conflict("单锂簇方案仅接受本机 PySCF 作业，请在其他方案导入外部文件")
    if plan["id"] == "xtb-alpb":
        raise Conflict("溶剂对照只接受本方案的配对单点，请在其他方案下导入外部文件")
    return plan


def import_log(store, p, request):
    plan = _import_plan(p)
    sid = find(p["systems"], request.system_id)["id"]
    if len(request.text.encode()) > 10 * 1024**2:
        raise ValueError("日志上限为 10 MiB")
    if request.engine == "cp2k":
        result = solid.parse_cp2k_log(request.text, system_id=sid)
    else:
        result = compute.parse_gaussian_log(request.text, system_id=sid)
    if request.comparison:
        validate_comparison(p, plan, result)
    else:
        assess_import(p, plan, result)
    filename = request.engine + ".log"
    run_id = uid()[:12]

    def write(out):
        (out / filename).write_bytes(request.text.encode())
        label = rendering.COMPARISON + " · 日志原文" if request.comparison else "外部日志原文"
        return {
            "files": [
                {
                    "path": filename,
                    "kind": "log",
                    "system_id": sid,
                    "label": label,
                    "comparison": request.comparison,
                }
            ]
        }

    with store.transaction(p) as bundle:
        bundle.collect(f"results/{run_id}/source", "result", write, run_id=run_id)
        record_results(p, plan, bundle, [result], run_id, "import")
    return p


def import_cube(store, p, request):
    plan = _import_plan(p)
    sid = find(p["systems"], request.system_id)["id"]
    raw = request.text.encode()
    if len(raw) > 16 * 1024**2:
        raise ValueError("Cube 文件上限为 16 MiB")
    rid = uid()[:12]

    def write(out):
        info = visual.render_cube(
            request.text, out, system_id=sid, quantity=request.quantity, slice_index=request.slice_index
        )
        filename = f"{sid}.cube"
        (out / filename).write_bytes(raw)
        info["files"].append(
            {"path": filename, "kind": "cube", "label": "导入的 Cube 原文", "system_id": sid}
        )
        info["warnings"].append("外部 Cube 由用户关联，请核对原子顺序、坐标、标量场含义和单位。")
        return info

    with store.transaction(p) as bundle:
        bundle.collect(f"results/{rid}/cube", "result", write, run_id=rid)
        event(
            p,
            "import_cube",
            plan_id=plan["id"],
            run_id=rid,
            system_id=sid,
            quantity=request.quantity,
            slice_index=request.slice_index,
        )
    return p


def trajectory(store, p, request, *, from_sdf=False):
    plan = _import_plan(p)
    if request.plan_id is not None:
        same_plan(p, request)
    sid = request.system_id
    st = find(p["structures"], sid)
    if st.get("cell") or st.get("periodic") or st["role"] in {"surface", "macromolecule", "bulk"}:
        raise ValueError("多帧统计仅支持已展开的非周期普通分子及聚合物结构")
    count = len(st["atoms"])
    for i, item in enumerate(request.measurements, 1):
        if max(item.atoms) > count:
            raise ValueError(f"第 {i} 项测量的原子编号超出当前体系的范围（1–{count}）")
    if not hasattr(ensemble, "analyze_trajectory"):
        raise RuntimeError("多帧结构统计未安装")
    raw = request.text.encode()
    if len(raw) > 16 * 1024**2:
        raise ValueError("多帧 XYZ 文件上限为 16 MiB")
    rid = uid()[:12]

    def analyze(out):
        options = {}
        if request.measurements:
            options["measurements"] = [item.model_dump() for item in request.measurements]
        info = ensemble.analyze_trajectory(p, plan, out, system_id=sid, text=request.text, **options)
        if request.measurements:
            measurements.bind(info, request, raw)
        with (out / "trajectory.xyz").open("xb") as file:
            file.write(raw)
        info["files"].append(
            {"path": "trajectory.xyz", "kind": "xyz", "label": "多帧 XYZ 原文", "system_id": sid}
        )
        info["warnings"].append("多帧 XYZ 来自导入。请核对是否已展开周期边界，不根据几何序列推断速率。")
        if from_sdf:
            group = p["sdf_group"]
            (result,) = info["results"]
            result.update(
                sdf_positions=[f["position"] for f in group["frames"]],
                sdf_group_sha256=group["group_sha256"],
            )
            result["warnings"].append("SDF 构型由用户按原条号选入，不代表时间顺序。")
        if "Illustrative geometry 1 - manual displacement, not MD" in request.text:
            warning = "这是手工位移演示，未进行分子动力学模拟。"
            if request.measurements:
                info["results"][0]["warnings"].append(warning)
                warning = f"多帧记录 {rid} 含手工位移演示帧，未进行分子动力学模拟。"
            info["warnings"].append(warning)
        if plan["id"] == "xtb-gfn2" and sid == "s1":
            if "manually displaced Li24" in request.text:
                warning = "本次轨迹含手工移动 Li24 的初猜，未优化，也未进行动力学模拟。"
                info["results"][0]["warnings"].append(warning)
                info["warnings"].append(warning)
            trajectory_batch.stamp(p, rid, raw, info, out)
        return info

    with store.transaction(p) as bundle:
        data = bundle.collect(f"results/{rid}/trajectory", "result", analyze, run_id=rid)
        record_results(p, plan, bundle, data["results"], rid, "trajectory")
    return p


def authorize(p, request):
    plan = selected(p)
    engine = request.engine
    if not request.consent:
        raise Forbidden("每次启动本地计算或渲染都需要单独授权")
    if request.plan_id is not None and request.plan_id != plan["id"]:
        raise Conflict("当前方案已变更，请刷新并重新确认")
    if plan["id"] == NEUTRAL and engine not in {"vmd", "pymol"}:
        raise Conflict("请先单独预览双中性片段并分别确认两份参照，仅接受专用五点任务。")
    if not plan["ready"] or (
        engine not in {"vmd", "pymol"}
        and (plan["id"] in {"xtb-alpb", *lithium.PLANS} or engine not in plan["engines"])
    ):
        raise Conflict("计划条件尚未满足，或此引擎与所选方案不匹配")
    if not capabilities()[engine]["available"]:
        raise Conflict("当前环境尚未配置所需程序，请检查本地引擎设置")
    if not p["structures"]:
        raise Conflict("缺少必要的三维结构")
    return plan


def local_grids(p, bundle, rid, results):
    successful = {r["system_id"] for r in results if r["status"] == "success"}
    for f in list(p["files"]):
        if f.get("run_id") != rid or f["kind"] != "cube" or f["system_id"] not in successful:
            continue
        sid, quantity = f["system_id"], f["quantity"]
        if quantity not in {"orbital", "density"}:
            continue
        label = "总电子密度" if quantity == "density" else "闭壳层 HOMO 振幅"
        text = safe_path(bundle.root, f["path"]).read_text(encoding="utf-8")

        def draw(out, sid=sid, quantity=quantity, label=label, text=text):
            try:
                info = visual.render_cube(text, out, system_id=sid, quantity=quantity)
            except ValueError as err:
                return {"warnings": [f"{sid} 的{label}截面无法绘制，已保留网格文件。{err}"]}
            for fig in info["figures"]:
                fig["title"] = f"{sid} · {label}截面"
                fig["caption"] = (
                    "本机 PySCF 输出的预览网格。取绝对值峰值所在的首个 xy 截面，线性色标。不能用于精确积分。"
                )
            return info

        bundle.collect(f"results/{rid}/fields/{sid}-{quantity}", "result", draw, run_id=rid)


def run(store, p, request):
    plan = authorize(p, request)
    engine, rid = request.engine, uid()[:12]
    if engine == "pyscf":
        difference.preflight(store, p, plan)
    with store.transaction(p) as bundle:
        if engine in {"vmd", "pymol"}:
            if plan["id"] == NEUTRAL:
                from . import neutral_cp

                neutral_cp.verify_project(store, p)
            rendering.render(store, p, engine, bundle, rid)
            event(p, engine, plan_id=plan["id"], run_id=rid, geometry_source="input")
            return True
        periodic = engine == "cp2k"
        runner = {"cp2k": solid, "rdkit": ensemble}.get(engine, compute)
        suffix = ".inp" if periodic else ".gjf"
        inputs = [
            store.file(p, f)
            for f in p["files"]
            if f["scope"] == "plan" and f["kind"] == suffix[1:] and f["path"].lower().endswith(suffix)
        ]
        if engine in {"rdkit", "xtb"}:
            inputs = []
        if engine in {"gaussian", "cp2k"} and not inputs:
            raise Conflict(f"缺少本方案生成的 {suffix} 输入文件")
        data = bundle.collect(
            f"results/{rid}/output",
            "result",
            lambda out: runner.run_calculation(p, plan, out, engine=engine, inputs=inputs, timeout=300),
            run_id=rid,
        )
        results = data["results"]
        if engine == "pyscf":
            local_grids(p, bundle, rid, results)
        record_results(p, plan, bundle, results, rid, engine)
        if engine == "pyscf":
            difference.save(store, p, bundle, rid)
    return bool(results) and all(r["status"] == "success" for r in results)
