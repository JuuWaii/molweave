"""Same-origin loopback workbench. No CORS, proxy headers, arbitrary paths or commands."""

from __future__ import annotations

import asyncio
import ipaddress
import re
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from zipfile import ZipFile

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect

from . import (
    __version__,
    assembly,
    assistant,
    batches,
    bib_files,
    bib_return,
    checklist,
    chemistry,
    citing_works,
    cnjournals,
    complete_model,
    conformer_pbe0,
    conformer_records,
    difference,
    doi_finder,
    end_replay,
    evidence_compare,
    forces,
    frame_energies,
    frame_project,
    frequencies,
    frontier,
    g09_combined,
    g09_input,
    g09_optimization,
    g09_pair,
    g09_thermo,
    g09_vibrations,
    gaussian_exchange,
    gaussian_records,
    geometry,
    geometry_views,
    grid,
    infrared,
    isotopes,
    journal_lookup,
    journal_retry,
    lammps_msd,
    li_basis_receive,
    li_comparison,
    library,
    lithium,
    media,
    merged_library,
    metal_pair_api,
    metal_spin_api,
    method_reader,
    molfile_import,
    mrc_handoff,
    neighbors,
    neutral_cp,
    path_curvature,
    path_descent,
    path_g09,
    path_match,
    path_minima,
    path_neb,
    path_pbe0,
    path_replay,
    path_seed,
    periodic_neighbors,
    periodic_rdf,
    pubchem,
    questions,
    ranking_impact,
    reading,
    records,
    reference_day,
    reference_trace,
    reference_updates,
    relaxation,
    report_check,
    research_doc,
    screening,
    screening_library,
    screening_receive,
    sdf_origin,
    search_returns,
    search_summary,
    sibling_energy,
    site_energy,
    site_grid,
    site_grid_compare,
    site_grid_local,
    site_receive,
    solvation,
    term_helper,
    torsion,
    torsion_followup,
    torsion_records,
    workflow,
    xrd,
    xtb_pair,
    xtb_pbe0_api,
    xtb_thermo,
)
from .attribution import ATTRIBUTION, DOWNLOADS, notices, software_citation, software_files
from .consent import Previews
from .examples import CSL_EXAMPLE, EXAMPLES, JOURNAL_EXAMPLE, TRAJECTORY, glyme_trajectory
from .instance import data_home
from .jobs import Jobs
from .models import (
    Advice,
    AlpbPreview,
    AlpbRun,
    ArticleReview,
    AssistantPreview,
    BatchPreview,
    BatchRun,
    BibliographyChoice,
    DoiLookup,
    DoiPreview,
    DoiRevoke,
    ImportBibliography,
    ImportCube,
    ImportLog,
    ImportPreview,
    ImportTable,
    LithiumCPRun,
    LithiumRun,
    Lookup,
    NewProject,
    Payload,
    PlanChoice,
    References,
    RelaxPreview,
    RelaxRun,
    RelaxStructure,
    RestoreSearch,
    ReviewKey,
    SearchPreview,
    Selection,
    StartJob,
    Trajectory,
)
from .storage import Conflict, Forbidden, Missing, Store, check_id, public_project, safe_path

WEB = Path(__file__).resolve().parent.parent / "web"
TASK_FINDER = Path(__file__).resolve().parent / "task_finder.mjs"
STUDY_ROUTES = Path(__file__).resolve().parent / "study_routes.mjs"
HOST = re.compile(r"(?:127\.0\.0\.1|localhost|\[::1\])(?::[0-9]{1,5})?", re.IGNORECASE)
MAX_REQUEST = 24 * 1024**2
IMPORT_ROUTES = ("/literature/import", "/literature/import/preview")
SEARCH_ROUTES = ("/literature/restore", "/literature/doi/revoke", "/curation/compare/revoke") + tuple(
    action + suffix
    for action in ("/literature", "/literature/doi", "/curation/compare")
    for suffix in ("", "/preview")
)
POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; worker-src 'self' blob:; "
    "object-src 'none'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
)


def error(code, message):
    return JSONResponse({"error": message}, status_code=code)


def csl_response(kind, data):
    if not data:
        raise Missing("没有可下载的 CSL-JSON 题录，请核对选集及题录完整性")
    return Response(
        data,
        media_type="application/vnd.citationstyles.csl+json",
        headers={"Content-Disposition": f'attachment; filename="{kind}.csl.json"'},
    )


_PATH_DELIVERIES = {
    route: module.DELIVERY for module in (path_g09, path_match) for route in module.UPLOADS
}


def guard(req, token):
    headers = req.headers
    host = headers.get("host", "")
    try:
        local = req.client and ipaddress.ip_address(req.client.host).is_loopback
    except ValueError:
        local = False
    if not local or not HOST.fullmatch(host) or len(headers.getlist("host")) != 1:
        return error(403, "仅允许从本机回环地址访问")
    if headers.get("origin", "http://" + host) != "http://" + host:
        return error(403, "拒绝跨来源请求")
    if headers.get("sec-fetch-site", "none") not in {"none", "same-origin"}:
        return error(403, "请直接打开本地工作台")
    if req.method not in {"GET", "HEAD", "POST"}:
        return error(405, "不支持该请求方法")
    local_terms = req.url.path in {"/api/terms", "/api/terms/suggest"}
    if local_terms and (
        req.scope["query_string"]
        or "authorization" in headers
        or "x-api-key" in headers
        or (
            req.method == "GET"
            and (headers.get("content-length", "0") != "0" or "transfer-encoding" in headers)
        )
    ):
        return error(422, term_helper.INVALID)
    if req.method == "POST":
        if not secrets.compare_digest(headers.get("x-molweave-token", "").encode(), token.encode()):
            return error(403, "会话已变更，请刷新工作台")
        trace = req.url.path.endswith(reference_trace.ACTIONS)
        if trace and (
            req.scope["query_string"]
            or "authorization" in headers
            or "x-api-key" in headers
            or len(headers.getlist("content-type")) > 1
            or len(headers.getlist("x-molweave-token")) != 1
        ):
            return error(422, reference_trace.INVALID)
        if req.url.path.endswith(IMPORT_ROUTES) and (
            req.scope["query_string"]
            or "authorization" in headers
            or "x-api-key" in headers
            or len(headers.getlist("content-type")) != 1
            or len(headers.getlist("x-molweave-token")) != 1
        ):
            return error(422, "本地题录导入只接受 JSON 正文，请勿提交密钥或网址参数。")
        if req.url.path.endswith(SEARCH_ROUTES) and (
            req.scope["query_string"] or "authorization" in headers or "x-api-key" in headers
        ):
            return error(422, "检索设置仅接受 JSON 正文。请仅在确认时填写本次 OpenAlex 密钥。")
        grid_upload = req.url.path.endswith(grid.UPLOAD_ROUTES)
        if delivery := _PATH_DELIVERIES.get(req.url.path):
            if problem := delivery.headers(req, error):
                return problem
        elif req.url.path == path_pbe0.PREPARE:
            if problem := path_pbe0.headers(req, error):
                return problem
        elif req.url.path in end_replay.ROUTES:
            if problem := end_replay.headers(req, error):
                return problem
        elif req.url.path == path_replay.ROUTE:
            if problem := path_replay.headers(req, error):
                return problem
        elif req.url.path == report_check.ROUTE:
            if problem := report_check.headers(req, error):
                return problem
        elif req.url.path in site_receive.ROUTES:
            if problem := site_receive.headers(req, error):
                return problem
        elif req.url.path == screening_receive.ROUTE:
            if problem := screening_receive.headers(req, error):
                return problem
        elif req.url.path in li_basis_receive.ROUTES:
            if problem := li_basis_receive.headers(req, error):
                return problem
        elif grid_upload:
            if headers.getlist("content-type") != ["application/zip"]:
                return error(415, "请选择 MolWeave 导出的原始 CP2K 实验结果 ZIP。")
        elif headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
            return error(415, "仅接受 JSON 请求")
        if "transfer-encoding" in headers or "content-encoding" in headers:
            return error(400, "请提交未压缩的完整内容")
        length = headers.get("content-length", "")
        if not re.fullmatch(r"[0-9]{1,10}", length) or len(headers.getlist("content-length")) != 1:
            return error(411, "请求缺少有效的内容长度")
        if delivery:
            return delivery.check_size(req, int(length), error)
        if req.url.path in end_replay.ROUTES or req.url.path == path_pbe0.PREPARE:
            if int(length) > end_replay.MAX_UPLOAD:
                return error(413, end_replay.LIMIT)
            return None
        if req.url.path == path_replay.ROUTE:
            if int(length) > path_replay.MAX_UPLOAD:
                return error(413, "请选择不超过 32 MiB 的原始两侧松弛 ZIP。")
            return None
        if req.url.path == report_check.ROUTE:
            if int(length) > report_check.MAX_UPLOAD:
                return error(413, "请选择不超过 256 MiB 的原始完整报告 ZIP。")
            return None
        if req.url.path in site_receive.ROUTES:
            return site_receive.check_size(req.url.path, int(length), error)
        if req.url.path == screening_receive.ROUTE:
            if int(length) > screening_receive.MAX_UPLOAD:
                return error(413, "请选择不超过 32 MiB 的原始汇总或筛读 ZIP。")
            return None
        if req.url.path in li_basis_receive.ROUTES:
            return li_basis_receive.check_size(req.url.path, int(length), error, headers)
        if req.url.path in assembly.ROUTES:
            if (
                req.scope["query_string"]
                or "authorization" in headers
                or "x-api-key" in headers
                or len(headers.getlist("content-type")) != 1
                or len(headers.getlist("x-molweave-token")) != 1
                or any(k.startswith("x-molweave-") and k != "x-molweave-token" for k in headers)
            ):
                return error(422, "搭建双片段仅接受本机 JSON，不需要查询参数或密钥。")
            if int(length) > assembly.MAX_REQUEST:
                return error(413, "双片段请求过大，请核对两份小文件。")
            return None
        if req.url.path in pubchem.ROUTES:
            if (
                req.scope["query_string"]
                or "authorization" in headers
                or "x-api-key" in headers
                or len(headers.getlist("content-type")) != 1
                or len(headers.getlist("x-molweave-token")) != 1
                or any(k.startswith("x-molweave-") and k != "x-molweave-token" for k in headers)
            ):
                return error(422, "PubChem 只接受本机单次核对的 JSON，不需要密钥或额外参数。")
            if int(length) > pubchem.MAX_REQUEST:
                return error(413, "PubChem 请求过长。请只填写单个名称或 CID。")
        if req.url.path in molfile_import.ROUTES or req.url.path.endswith("/trajectory/sdf"):
            if (
                req.scope["query_string"]
                or "authorization" in headers
                or "x-api-key" in headers
                or len(headers.getlist("content-type")) != 1
                or len(headers.getlist("x-molweave-token")) != 1
            ):
                return error(422, molfile_import.INVALID)
            if int(length) > molfile_import.MAX_REQUEST:
                return error(413, molfile_import.LIMIT)
        if req.url.path.endswith((search_returns.ROUTE, journal_retry.ROUTE)):
            history = journal_retry if req.url.path.endswith(journal_retry.ROUTE) else search_returns
            if (
                req.scope["query_string"]
                or "authorization" in headers
                or "x-api-key" in headers
                or len(headers.getlist("content-type")) != 1
                or len(headers.getlist("x-molweave-token")) != 1
            ):
                return error(422, history.INVALID)
            if int(length) > history.MAX_REQUEST:
                return error(413, history.INVALID)
        if local_terms and int(length) > term_helper.MAX_BYTES:
            return error(413, term_helper.INVALID)
        if req.url.path.endswith(citing_works.ACTIONS):
            restore = req.url.path.endswith(citing_works.RESTORE)
            msg = citing_works.BAD_FILE if restore else citing_works.INVALID
            if (
                req.scope["query_string"]
                or "authorization" in headers
                or "x-api-key" in headers
                or len(headers.getlist("content-type")) != 1
                or len(headers.getlist("x-molweave-token")) != 1
            ):
                return error(422, msg)
            if int(length) > (citing_works.RESTORE_BYTES if restore else citing_works.MAX_BYTES):
                return error(413, msg)
        if trace and int(length) > reference_trace.MAX_BYTES:
            return error(413, reference_trace.INVALID)
        if req.url.path.endswith(lithium.CP_ROUTES + neutral_cp.ROUTES):
            if (
                req.scope["query_string"]
                or "authorization" in headers
                or "x-api-key" in headers
                or len(headers.getlist("content-type")) != 1
                or len(headers.getlist("x-molweave-token")) != 1
            ):
                return error(422, lithium.BAD_REQUEST)
            if int(length) > 4096:
                return error(413, lithium.BAD_REQUEST)
        if req.url.path.endswith((difference.ACTION, difference.LINE_ACTION)):
            msg = (
                difference.LINE_INVALID
                if req.url.path.endswith(difference.LINE_ACTION)
                else difference.INVALID
            )
            if (
                req.scope["query_string"]
                or "authorization" in headers
                or "x-api-key" in headers
                or len(headers.getlist("content-type")) != 1
                or len(headers.getlist("x-molweave-token")) != 1
            ):
                return error(422, msg)
            if int(length) > 4096:
                return error(413, msg)
        if req.url.path.endswith(
            (
                *bib_files.ACTIONS,
                *bib_return.ACTIONS,
                *questions.ACTIONS,
                *geometry.ACTIONS,
                *frame_energies.ACTIONS,
                *sibling_energy.ACTIONS,
                *metal_spin_api.ACTIONS,
                *metal_pair_api.ACTIONS,
                *frame_project.ACTIONS,
                *complete_model.ACTIONS,
                *periodic_neighbors.ACTIONS,
                *lammps_msd.ACTIONS,
                *periodic_rdf.ACTIONS,
                *xrd.ACTIONS,
                *forces.ACTIONS,
                *site_energy.ACTIONS,
                *site_grid.ACTIONS,
                *site_grid_compare.ACTIONS,
                *site_grid_local.ACTIONS,
                *reading.ACTIONS,
                *method_reader.ACTIONS,
                *conformer_pbe0.ACTIONS,
                *isotopes.ACTIONS,
                *infrared.ACTIONS,
                *xtb_pair.ACTIONS,
                *path_curvature.ACTIONS,
                *path_descent.ACTIONS,
                *path_minima.ACTIONS,
                *path_g09.ACTIONS,
                *path_match.ACTIONS,
                *path_pbe0.ACTIONS,
                *path_neb.ACTIONS,
                *path_seed.ACTIONS,
                *xtb_pbe0_api.ACTIONS,
                *xtb_thermo.ACTIONS,
                *media.ACTIONS,
                *frontier.ACTIONS,
                *merged_library.ACTIONS,
                *search_summary.ACTIONS,
                *screening.ACTIONS,
                *screening_library.ACTIONS,
                *evidence_compare.ACTIONS,
                *ranking_impact.ACTIONS,
                *research_doc.ACTIONS,
                *torsion.ACTIONS,
                *g09_combined.ACTIONS,
                *g09_input.ACTIONS,
                *mrc_handoff.ACTIONS,
                *g09_optimization.ACTIONS,
                *g09_pair.ACTIONS,
                *g09_thermo.ACTIONS,
                *g09_vibrations.ACTIONS,
                *gaussian_exchange.ACTIONS,
                *journal_lookup.ACTIONS,
                *doi_finder.ACTIONS,
                *reference_updates.ACTIONS,
            )
        ):
            endpoint = next(
                module
                for module in (
                    bib_files,
                    bib_return,
                    geometry,
                    frame_energies,
                    sibling_energy,
                    metal_spin_api,
                    metal_pair_api,
                    frame_project,
                    complete_model,
                    periodic_neighbors,
                    lammps_msd,
                    periodic_rdf,
                    xrd,
                    forces,
                    site_energy,
                    site_grid,
                    site_grid_compare,
                    site_grid_local,
                    questions,
                    reading,
                    method_reader,
                    conformer_pbe0,
                    isotopes,
                    infrared,
                    xtb_pair,
                    path_curvature,
                    path_descent,
                    path_minima,
                    path_g09,
                    path_match,
                    path_pbe0,
                    path_neb,
                    path_seed,
                    xtb_pbe0_api,
                    xtb_thermo,
                    media,
                    frontier,
                    merged_library,
                    search_summary,
                    screening,
                    screening_library,
                    evidence_compare,
                    ranking_impact,
                    research_doc,
                    torsion,
                    g09_combined,
                    g09_input,
                    mrc_handoff,
                    g09_optimization,
                    g09_pair,
                    g09_thermo,
                    g09_vibrations,
                    gaussian_exchange,
                    journal_lookup,
                    doi_finder,
                    reference_updates,
                )
                if req.url.path.endswith(module.ACTIONS)
            )
            if (
                req.scope["query_string"]
                or "authorization" in headers
                or "x-api-key" in headers
                or len(headers.getlist("content-type")) != 1
                or len(headers.getlist("x-molweave-token")) != 1
            ):
                return error(422, endpoint.INVALID)
            if (
                req.url.path.endswith(reading.FOCUS)
                or endpoint
                in (
                    bib_files,
                    bib_return,
                    complete_model,
                    sibling_energy,
                    metal_spin_api,
                    metal_pair_api,
                    site_grid,
                    site_grid_compare,
                    site_grid_local,
                    xtb_pair,
                    path_curvature,
                    path_descent,
                    path_minima,
                    path_g09,
                    path_match,
                    path_pbe0,
                    path_neb,
                    path_seed,
                    xtb_pbe0_api,
                    xtb_thermo,
                    doi_finder,
                    reference_updates,
                )
            ) and (
                "content-disposition" in headers
                or any(k.startswith("x-molweave-") and k != "x-molweave-token" for k in headers)
            ):
                return error(422, endpoint.INVALID)
            if req.url.path.endswith(site_grid.UPLOADS):
                if int(length) > site_grid.UPLOAD_LIMIT:
                    return error(413, site_grid.INVALID)
            elif req.url.path.endswith(gaussian_exchange.UPLOADS):
                if int(length) > gaussian_exchange.UPLOAD_LIMIT:
                    return error(413, gaussian_exchange.INVALID)
            elif req.url.path.endswith(doi_finder.FILE_PREVIEW):
                if int(length) > doi_finder.FILE_LIMIT:
                    return error(413, doi_finder.FILE_ERROR)
            elif int(length) > endpoint.MAX_BYTES:
                return error(413, endpoint.INVALID)
        if req.url.path.endswith(checklist.ACTIONS):
            if req.scope["query_string"] or "authorization" in headers or "x-api-key" in headers:
                return error(422, checklist.INVALID)
            if int(length) > checklist.MAX_BYTES:
                return error(413, checklist.INVALID)
        if any(f"/cp2k/{scope}/" in req.url.path for scope in grid.SCOPES):
            if req.scope["query_string"] or "authorization" in headers or "x-api-key" in headers:
                return error(422, grid.INVALID)
            if grid_upload:
                limit = grid.upload_limit(req.url.path)
                if int(length) > limit:
                    return error(413, f"本实验结果 ZIP 上限为 {limit // 1024**2} MiB。")
                return None
            if int(length) > 4096:
                return error(413, grid.INVALID)
        if "/neighbors/" in req.url.path:
            if req.scope["query_string"] or "authorization" in headers or "x-api-key" in headers:
                return error(422, "近邻统计只接受当前轨迹的本机 JSON 选项，无需外部密钥。")
            if int(length) > 4096:
                return error(413, "近邻统计请求上限为 4 KiB。请只选择已保存轨迹与统计参数。")
        if int(length) > MAX_REQUEST:
            return error(413, "请求上限为 24 MiB")
    return None


_DISCARD_SECONDS = 0.5


async def _discard_rejected_minima(req):
    """After loopback and token checks only. Keep a pending send from resetting the error response."""
    h = req.headers
    length = h.get("content-length", "")
    delivery = _PATH_DELIVERIES.get(req.url.path)
    maximum = delivery.maximum if delivery else end_replay.MAX_UPLOAD
    if (
        req.scope["query_string"]
        or len(h.getlist("x-molweave-token")) != 1
        or len(h.getlist("content-length")) != 1
        or any(
            k in h
            for k in ("transfer-encoding", "content-encoding", "expect", "authorization", "x-api-key")
        )
        or not re.fullmatch(r"[0-9]{1,10}", length)
        or not 0 < int(length) <= maximum
        or (delivery and delivery.discard_size(h) != int(length))
    ):
        return
    remaining = int(length)
    loop = asyncio.get_running_loop()
    deadline = loop.time() + _DISCARD_SECONDS
    try:
        async with asyncio.timeout_at(deadline):
            async for chunk in req.stream():
                remaining -= len(chunk)
                if remaining <= 0 or loop.time() >= deadline:
                    break
    except (ClientDisconnect, OSError):
        # Includes TimeoutError. The original rejection and status stand.
        return


def create_app(home=None):
    store = Store(data_home(home))
    jobs = Jobs(store)
    token = secrets.token_urlsafe(32)
    bibliography_secret = secrets.token_bytes(32)
    previews = Previews()

    @asynccontextmanager
    async def lifespan(_):
        try:
            yield
        finally:
            close_pubchem()
            points.close()
            jobs.close()
            minima.close()
            descents.close()
            peaks.close()
            paths.close()

    app = FastAPI(
        title="MolWeave",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        redirect_slashes=False,
        lifespan=lifespan,
    )

    @app.middleware("http")
    async def local_only(req: Request, call_next):
        response = guard(req, token)
        if (
            response is not None
            and response.status_code in (415, 422)
            and req.method == "POST"
            and req.url.path in (*end_replay.ROUTES, path_pbe0.PREPARE, *_PATH_DELIVERIES)
        ):
            await _discard_rejected_minima(req)
        if response is None:
            try:
                with reference_day.operation() as day:
                    expected = req.headers.getlist(reference_day.HEADER)
                    if expected and expected != [day.isoformat()]:
                        response = error(409, reference_day.STALE)
                    else:
                        response = await call_next(req)
            except Exception:  # noqa: BLE001
                # No traceback, file locations, request content or environment in browser responses.
                response = error(500, "本地处理失败，请检查输入、依赖和数据目录权限")
        if (
            req.url.path == site_receive.CHECK
            and response.status_code >= 400
            and response.status_code != 403
        ):
            retire_site(req)
        if req.url.path in li_basis_receive.EXPORTS and response.status_code >= 400:
            retire_li_export(req, response.status_code)
        response.headers.update(
            {
                "Content-Security-Policy": POLICY,
                "X-Content-Type-Options": "nosniff",
                "X-Frame-Options": "DENY",
                "Referrer-Policy": "no-referrer",
                "Cache-Control": "no-store",
                "Cross-Origin-Resource-Policy": "same-origin",
                "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
            }
        )
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(req, exc):
        if "/neighbors/" in req.url.path:
            return error(
                422,
                "请核对当前轨迹、中心编号、实际元素和 1–3 个递增正截断距离（≤ 1000000 Å），以及明细页码。",
            )
        if req.url.path.endswith("/assistant"):
            return error(422, "请检查解释请求、密钥格式和预览编号")
        if req.url.path.endswith(IMPORT_ROUTES):
            if isinstance(exc.body, dict) and (
                exc.body.get("review_items") is True or "selected_indices" in exc.body
            ):
                if req.url.path.endswith("/literature/import/preview"):
                    previews.discard_scope(("import-items", req.path_params.get("pid")))
                ticket = exc.body.get("preview_id")
                if isinstance(ticket, str):
                    previews.discard(ticket)
            return error(
                422,
                "请检查题录格式、预览编号、所选条号和文本长度（最多 200 万字符）。请勿提交额外字段。",
            )
        if req.url.path.endswith(SEARCH_ROUTES):
            # Validation locations can contain client-provided field names.
            if req.url.path.endswith("/literature") and isinstance(exc.body, dict):
                ticket = exc.body.get("preview_id")
                if isinstance(ticket, str):
                    previews.discard(ticket)
            return error(422, "请检查检索参数、预览编号和密钥格式。预览时请勿提交密钥。")
        first = exc.errors()[0]
        reason = first["msg"] if first["type"] == "value_error" else "请检查字段、类型及长度"
        fields = ".".join(str(k) for k in first["loc"][1:])[:80]
        return error(422, f"输入格式错误（{fields or 'JSON'}） {reason}"[:220])

    @app.exception_handler(HTTPException)
    async def http_error(_, exc):
        return error(exc.status_code, "请检查请求方式或资源是否存在")

    def handle(code):
        async def respond(_, exc):
            return error(code, str(exc)[:500])

        return respond

    for exc, code in [
        (Forbidden, 403),
        (Missing, 404),
        (Conflict, 409),
        (ValueError, 422),
        (RuntimeError, 503),
    ]:
        app.add_exception_handler(exc, handle(code))

    @app.get("/")
    def index():
        return FileResponse(WEB / "index.html", media_type="text/html")

    @app.get("/license")
    def license_text():
        return Response(notices()["LICENSE"], media_type="text/plain")

    @app.get("/notice")
    def notice_text():
        return Response(notices()["NOTICE"], media_type="text/plain")

    @app.get("/api/software/{ext}")
    def citation_download(ext: str):
        if ext not in DOWNLOADS:
            raise Missing("不支持的软件引文格式")
        name = DOWNLOADS[ext]
        media = {
            "ris": "application/x-research-info-systems",
            "enw": "application/x-endnote-refer",
            "bib": "application/x-bibtex",
            "cff": "application/yaml",
        }
        return Response(
            software_files()[name],
            media_type=media[ext],
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

    route = "/api/projects/{pid}"
    method_reader.register(app, route, jobs)

    @app.get("/assets/ir-compare.mjs")
    def infrared_module():
        return FileResponse(infrared.CURVE_MODULE, media_type="text/javascript")

    @app.get("/assets/task-finder.mjs")
    def task_finder():
        return FileResponse(TASK_FINDER, media_type="text/javascript")

    @app.get("/assets/study-routes.mjs")
    def study_routes():
        return FileResponse(STUDY_ROUTES, media_type="text/javascript")

    app.mount("/assets", StaticFiles(directory=WEB / "assets"), name="assets")

    report_check.register(app, error)
    retire_site = site_receive.register(app, error)
    screening_receive.register(app, error)
    path_replay.register(app, error)
    slot = end_replay.register(app, error)
    path_g09.register(app, previews, error, slot)
    path_match.register(app, previews, error, slot)
    points = path_pbe0.register(app, jobs, previews, error, slot)
    retire_li_export = li_basis_receive.register(app, error)
    molfile_import.register(app, error, store)
    assembly.register(app, error)
    path_seed.register(app, store, jobs, previews, error)
    paths = path_neb.register(app, store, jobs, previews, error)
    peaks = path_curvature.register(app, paths, previews, error)
    descents = path_descent.register(app, peaks, previews, error)
    minima = path_minima.register(app, descents, previews, error)
    close_pubchem = pubchem.register(app, error)

    @app.get("/api/terms")
    def public_vocabulary():
        return term_helper.catalog()

    @app.post("/api/terms/suggest")
    async def suggest_terms(req: Request):
        return await run_in_threadpool(term_helper.suggest, await req.body())

    @app.get("/api/reference-day")
    def reference_window():
        return reference_day.window(reference_day.current())

    @app.get("/api/bootstrap")
    def bootstrap():
        batch_example = chemistry.xtb_batch_example()
        return {
            "version": __version__,
            "attribution": ATTRIBUTION,
            "software_citation": software_citation(),
            "token": token,
            "examples": EXAMPLES,
            "csl_example": CSL_EXAMPLE,
            "journal_example": JOURNAL_EXAMPLE,
            "alpb_solvents": chemistry.alpb_solvents(),
            "xtb_batch_example": batch_example,
            "xtb_trajectory_example": glyme_trajectory(batch_example),
            "trajectory_example": TRAJECTORY,
            "projects": store.summaries(),
            "capabilities": workflow.capabilities(),
            "assistant": assistant.capabilities(),
            "cnjournals": cnjournals.catalog(),
        }

    @app.post("/api/projects")
    def create(request: NewProject):
        return public_project(workflow.create(store, request))

    geometry.register(app, route, store, jobs, previews)
    frame_energies.register(app, route, store, jobs, previews)
    sibling_energy.register(app, route, store, jobs, previews)
    metal_spin_api.register(app, route, store, jobs, previews)
    metal_pair_api.register(app, route, store, jobs, previews)
    frame_project.register(app, route, store, jobs, previews)
    complete_model.register(app, route, store, jobs, previews)
    periodic_neighbors.register(app, route, store, jobs, previews)
    xrd.register(app, route, store, jobs, previews)
    forces.register(app, route, store, jobs, previews)
    site_energy.register(app, route, store, jobs, previews)
    site_grid.register(app, route, store, jobs, previews)
    site_grid_local.register(app, route, store, jobs, previews)
    site_grid_compare.register(app, route, store, jobs, previews)
    conformer_pbe0.register(app, route, store, jobs, previews)
    isotopes.register(app, route, store, jobs, previews)
    infrared.register(app, route, store, jobs, previews)
    xtb_pair.register(app, route, store, jobs, previews)
    xtb_pbe0_api.register(app, route, store, jobs, previews)
    xtb_thermo.register(app, route, store, jobs, previews)
    media.register(app, route, store, jobs, previews)
    frontier.register(app, route, store, jobs, previews)
    torsion.register(app, route, store, jobs, previews)
    g09_combined.register(app, previews)
    g09_input.register(app, previews)
    mrc_handoff.register(app, store, jobs, previews)
    g09_optimization.register(app, previews)
    g09_pair.register(app, previews)
    g09_thermo.register(app, previews)
    g09_vibrations.register(app, previews)
    lammps_msd.register(app, previews)
    periodic_rdf.register(app, previews)
    gaussian_exchange.register(app, route, store, jobs, previews)
    questions.register(app, route, store, jobs, previews)
    library.register(app, route, store, jobs, previews)
    doi_finder.register(app, route, store, jobs, previews)
    reference_updates.register(app, route, store, previews)
    merged_library.register(app, route, store, jobs, previews)
    search_summary.register(app, route, store, jobs, previews)
    screening.register(app, route, store, jobs, previews)
    evidence_compare.register(app, route, store, jobs, previews)
    ranking_impact.register(app, route, store, jobs, previews)
    research_doc.register(app, route, store, jobs, previews)
    reading.register(app, route, store, jobs, previews)
    frequencies.register(app, route, store, jobs, previews)
    li_comparison.register(app, route, store, jobs, previews)
    neighbors.register(app, route, store, jobs)
    checklist.register(app, route, store, jobs)
    reference_trace.register(app, route, store, jobs, previews)
    citing_works.register(app, route, store, jobs, previews)
    journal_lookup.register(app, route, store, jobs, previews)
    difference.register(app, route, store, jobs)
    grid.register(app, route, store, jobs, previews)
    neutral_cp.register(app, route, store, jobs, previews)

    @app.get(route)
    def project(pid: str):
        p = store.load(pid)
        sdf_origin.verify(store, p)
        lithium.verify_project(store, p)
        neutral_cp.verify_project(store, p)
        difference.verify(store, p)
        geometry_views.verify(store, p)
        conformer_records.verified(store, p)
        torsion_records.verified(store, p)
        torsion_followup.verify_project(store, p)
        gaussian_records.verified(store, p)
        return public_project(p)

    def change(pid, op, data):
        with jobs.writing(pid) as p:
            lithium.verify_project(store, p)
            neutral_cp.verify_project(store, p)
            return public_project(op(store, p, data))

    @app.post(route + "/select/preview")
    def select_preview(pid: str, request: PlanChoice):
        p = store.load(pid)
        return previews.issue("select", p, workflow.selection_preview(p, request))

    @app.post(route + "/fork")
    def fork(pid: str, request: PlanChoice):
        return workflow.fork_draft(store.load(pid), request)

    @app.post(route + "/select")
    def select(pid: str, request: Selection):
        with jobs.writing(pid) as p:
            neutral_cp.verify_project(store, p)
            if p["selected_plan_id"] == request.plan_id and request.plan_id in lithium.PLANS:
                lithium.verify_project(store, p)
            return public_project(workflow.select(store, p, request, previews=previews))

    @app.post(route + "/rankings")
    def rankings(pid: str, request: ImportTable):
        return change(pid, workflow.import_table, request)

    @app.post(route + "/review")
    def review(pid: str, request: ArticleReview):
        return change(pid, workflow.review, request)

    @app.post(route + "/unreview")
    def unreview(pid: str, request: ReviewKey):
        return change(pid, workflow.unreview, request)

    @app.post(route + "/references")
    def references(pid: str, request: References):
        return change(pid, workflow.references, request)

    @app.post(route + "/literature/preview")
    def search_preview(pid: str, request: SearchPreview):
        with jobs.writing(pid) as project:
            view = workflow.search_preview(project, request)
            scope = ("literature", pid)
            previews.discard_scope(scope)
            return previews.issue("literature", project, view, scope=scope)

    @app.post(route + "/literature/restore")
    def restore_search(pid: str, request: RestoreSearch):
        with jobs.writing(pid) as project:
            form = workflow.restore_search(project, request)
            if "return_id" in project["search_history"][request.index]:
                search_returns.verified(project, request.index)
            previews.discard_scope(("literature", pid))
            return form

    @app.post(route + journal_retry.ROUTE)
    async def retry_journal(pid: str, request: Request):
        query = journal_retry.parse(await request.body())

        def read():
            with jobs.writing(pid) as project:
                view = journal_retry.review(project, query)
                if store.load(pid) != project:
                    raise Conflict("项目已变更，请刷新后重新核对。")
                if query.apply:
                    previews.discard_scope(("literature", pid))
                return view

        return await run_in_threadpool(read)

    @app.post(route + search_returns.ROUTE)
    async def returns(pid: str, request: Request):
        query = search_returns.parse(await request.body())

        def read():
            with jobs.writing(pid) as project:
                return search_returns.view(project, query)

        return await run_in_threadpool(read)

    @app.post(route + "/literature")
    def lookup(pid: str, request: Lookup):
        with jobs.searching(pid):
            return public_project(workflow.lookup(jobs, pid, request, previews))

    @app.post(route + "/literature/doi/preview")
    def doi_preview(pid: str, request: DoiPreview):
        project = store.load(pid)
        return previews.issue(
            "doi", project, workflow.doi_preview(project, request), scope=("doi", pid, request.plan_id)
        )

    @app.post(route + "/literature/doi/revoke")
    def revoke_doi(pid: str, request: DoiRevoke):
        previews.revoke(request.preview_id, scope=("doi", pid, request.plan_id))
        return {"revoked": True}

    @app.post(route + "/literature/doi")
    def lookup_dois(pid: str, request: DoiLookup):
        with jobs.writing(pid) as p:
            return public_project(workflow.lookup_dois(store, p, request, previews))

    @app.post(route + "/literature/import/preview")
    def preview_import(pid: str, request: ImportPreview):
        if request.review_items:
            # Serialize replacement with confirmation without saving any preview data.
            with jobs.writing(pid) as project:
                scope = ("import-items", pid)
                previews.discard_scope(scope)
                view = workflow.preview_import(project, request)
                return previews.issue("import-items", project, view, scope=scope)
        project = store.load(pid)
        return previews.issue("bibliography", project, workflow.preview_import(project, request))

    @app.post(route + "/literature/import")
    def import_bibliography(pid: str, request: ImportBibliography):
        with jobs.writing(pid) as p:
            return public_project(workflow.import_bibliography(store, p, request, previews))

    @app.post(route + "/bibliography")
    def select_bibliography(pid: str, request: BibliographyChoice):
        return change(pid, workflow.select_bibliography, request)

    @app.get(bib_files.EXAMPLE)
    def bibliography_exercise(request: Request):
        if (
            request.scope["query_string"]
            or "authorization" in request.headers
            or "x-api-key" in request.headers
            or request.headers.get("content-length", "0") != "0"
            or "transfer-encoding" in request.headers
        ):
            raise ValueError(bib_files.INVALID)
        return bib_files.exercise()

    def bibliography_response(body, action):
        response = JSONResponse(bib_files.process(body, action, bibliography_secret))
        if len(response.body) > bib_files.MAX_RESPONSE:
            return error(413, "对照结果超过 20 MiB，请按较小范围重新核对。")
        return response

    @app.post(bib_files.CHECK)
    @app.post(bib_files.SUMMARY)
    @app.post(bib_files.HTML)
    async def bibliography_files(request: Request):
        return await run_in_threadpool(bibliography_response, await request.body(), request.url.path)

    @app.post(route + bib_return.CHECK)
    @app.post(route + bib_return.SUMMARY)
    async def check_delivery(pid: str, request: Request):
        summary = request.url.path.endswith(bib_return.SUMMARY)
        query = bib_return.parse(await request.body(), summary=summary)
        return await run_in_threadpool(bib_return.check, store, pid, query)

    @app.get(route + "/{kind}.csl.json")
    def csl(pid: str, kind: str):
        return csl_response(kind, workflow.current_csl(store.load(pid), kind))

    @app.get(route + "/bibliography.{ext}")
    def bibliography(pid: str, ext: str):
        project = store.load(pid)
        workflow.selected(project)
        data = records.bibliography_file(project, ext)
        return Response(
            data,
            media_type="application/octet-stream",
            headers={"Content-Disposition": f'attachment; filename="bibliography.{ext}"'},
        )

    @app.get(route + "/candidates.{ext}")
    def candidates(pid: str, ext: str):
        project = store.load(pid)
        workflow.selected(project)
        data = records.candidate_file(project, ext)
        return Response(
            data,
            media_type="text/csv" if ext == "csv" else "application/octet-stream",
            headers={"Content-Disposition": f'attachment; filename="candidates.{ext}"'},
        )

    @app.post(route + "/assistant/preview")
    def assistant_preview(pid: str, request: AssistantPreview):
        project = store.load(pid)
        view = workflow.assistant_preview(project, request, store=store)
        return previews.issue("assistant", project, view)

    @app.post(route + "/assistant")
    def advice(pid: str, request: Advice):
        return workflow.explain(store.load(pid), request, previews, store=store)

    @app.post(route + "/import")
    def import_log(pid: str, request: ImportLog):
        return change(pid, workflow.import_log, request)

    @app.post(route + "/cube")
    def import_cube(pid: str, request: ImportCube):
        return change(pid, workflow.import_cube, request)

    @app.post(route + "/trajectory")
    def trajectory(pid: str, request: Trajectory):
        return change(pid, workflow.trajectory, request)

    @app.post(route + "/trajectory/sdf")
    async def sdf_trajectory(pid: str, request: Request):
        data = sdf_origin.parse_request(await request.body())
        return await run_in_threadpool(change, pid, sdf_origin.analyze, data)

    @app.post(route + "/pyscf/li/preview")
    def lithium_preview(pid: str, request: PlanChoice):
        p = store.load(pid)
        return previews.issue(lithium.PLAN, p, lithium.prepare(store, p, request).view)

    @app.post(route + "/pyscf/li/run")
    def lithium_run(pid: str, request: LithiumRun):
        return jobs.submit(pid, request, previews=previews)

    def issue_cp(pid, request):
        p = store.load(pid)
        single = lithium.prepare(store, p, request, expected=lithium.CP)
        return previews.issue(lithium.CP, p, single.view)

    @app.post(route + lithium.CP_ROUTES[0])
    async def lithium_cp_preview(pid: str, request: Request):
        query = lithium.cp_request(await request.body(), PlanChoice)
        return await run_in_threadpool(issue_cp, pid, query)

    @app.post(route + lithium.CP_ROUTES[1])
    async def lithium_cp_run(pid: str, request: Request):
        query = lithium.cp_request(await request.body(), LithiumCPRun)
        return await run_in_threadpool(jobs.submit, pid, query, previews=previews)

    @app.post(route + "/xtb/alpb/preview")
    def alpb_preview(pid: str, request: AlpbPreview):
        p = store.load(pid)
        return previews.issue(solvation.ENGINE, p, solvation.prepare(store, p, request).view)

    @app.post(route + "/xtb/alpb/run")
    def alpb_run(pid: str, request: AlpbRun):
        return jobs.submit(pid, request, previews=previews)

    @app.post(route + "/xtb/preview")
    def batch_preview(pid: str, request: BatchPreview):
        project = store.load(pid)
        return previews.issue("xtb-batch", project, batches.prepare(store, project, request).view)

    @app.post(route + "/xtb/run")
    def start_batch(pid: str, request: BatchRun):
        return jobs.submit(pid, request, previews=previews)

    @app.post(route + "/xtb/relax/preview")
    def relax_preview(pid: str, request: RelaxPreview):
        p = store.load(pid)
        return previews.issue("xtb-relax", p, relaxation.prepare(store, p, request).view)

    @app.post(route + "/xtb/relax/run")
    def relax_run(pid: str, request: RelaxRun):
        return jobs.submit(pid, request, previews=previews)

    @app.post(route + "/xtb/relax/structure")
    def relax_structure(pid: str, request: RelaxStructure):
        return relaxation.draft(store, store.load(pid), request)

    @app.post(route + "/run")
    def start(pid: str, request: StartJob):
        return jobs.submit(pid, request)

    @app.get("/api/jobs/{jid}")
    def status(jid: str):
        return jobs.get(check_id(jid))

    @app.get(route + "/files/{fid}")
    def artifact(pid: str, fid: str):
        p = store.load(pid)
        torsion_followup.verify_project(store, p)
        item = workflow.find(p["files"], check_id(fid))
        # Verify the whole mapping for direct data downloads, even if one tag went missing.
        if item["path"].endswith((".xyz", ".json", ".csv")):
            sdf_origin.verify(store, p)
        if (
            item["path"].startswith("torsion/")
            or item["scope"] == "torsion"
            or "torsion_batch_id" in item
        ):
            torsion_records.verified(store, p, item.get("torsion_batch_id"))
        if (
            item["path"].startswith("conformer-g09/")
            or item["scope"] == "gaussian"
            or "gaussian_batch_id" in item
        ):
            gaussian_records.verified(store, p, item.get("gaussian_batch_id"))
        if (
            item["path"].startswith("conformer-pbe0/")
            or item["scope"] == "conformer"
            or "conformer_batch_id" in item
        ):
            conformer_records.verified(store, p, item.get("conformer_batch_id"))
        neutral_cp.verify_project(store, p)
        if p["selected_plan_id"] == lithium.CP:
            lithium.verify_project(store, p)
        if match := re.match(r"results/([a-f0-9]{12})/", item["path"]):
            # Look up by the immutable scope of the artifact, even if its run tag was removed.
            geometry_views.verify(store, p, run_id=match[1])
            difference.verify(store, p, run_id=match[1])
        path = store.file(p, item)
        if path.suffix.lower() == ".png":
            return FileResponse(path, media_type="image/png")
        return FileResponse(path, media_type="application/octet-stream", filename=path.name)

    @app.post(route + "/export")
    def export(pid: str, request: Payload):
        from .report import make_archive

        with jobs.writing(pid) as p:
            key = make_archive(store, p)
        url = f"/api/projects/{pid}/exports/{key}"
        files = []
        if p["selected_literature_ids"]:
            files = [
                {
                    "url": f"{url}/{ext}",
                    "label": f"EndNote · {ext.upper()}",
                    "path": f"references.{ext}",
                }
                for ext in ("ris", "enw")
            ]
        with ZipFile(archive_path(pid, key)) as z:
            available = {f.filename for f in z.infolist() if 0 < f.file_size <= 16 * 1024**2}
            csl_files = [
                {
                    "url": f"{url}/{kind}.csl.json",
                    "label": label + " · CSL-JSON",
                    "kind": kind,
                    "path": records.csl_path(kind),
                }
                for kind, label in records.CSL_LIBRARIES.items()
                if records.csl_path(kind) in available
            ]
        return {"url": url, "filename": archive_name(pid, key), "files": files, "csl_files": csl_files}

    def archive_name(pid, key):
        return f"MolWeave-{pid[:8]}-{key[:8]}.zip"

    def archive_path(pid, key):
        try:
            return safe_path(store.exports(pid), check_id(key) + ".zip")
        except FileNotFoundError as exc:
            raise Missing("报告不存在，请重新导出") from exc

    @app.get(route + "/exports/{key}")
    def download(pid: str, key: str):
        return FileResponse(
            archive_path(pid, key), media_type="application/zip", filename=archive_name(pid, key)
        )

    @app.get(route + "/exports/{key}/{ext}")
    def snapshot_citation(pid: str, key: str, ext: str):
        if ext.endswith(".csl.json"):
            kind = ext.removesuffix(".csl.json")
            member = records.csl_path(kind)
            with ZipFile(archive_path(pid, key)) as z:
                entries = [entry for entry in z.infolist() if entry.filename == member]
                if len(entries) == 1 and 0 < entries[0].file_size <= 16 * 1024**2:
                    return csl_response(kind, z.read(entries[0]))
            raise Missing("此报告未包含相应的 CSL-JSON，请核对选集或下载完整报告")
        if ext not in {"ris", "enw"}:
            raise Missing("无此格式")
        with ZipFile(archive_path(pid, key)) as z:
            for entry in z.infolist():
                if (
                    entry.filename.startswith("references/")
                    and entry.filename.lower().endswith("." + ext)
                    and entry.file_size <= 16 * 1024**2
                ):
                    return Response(
                        z.read(entry),
                        media_type="application/octet-stream",
                        headers={"Content-Disposition": f'attachment; filename="references.{ext}"'},
                    )
        raise Missing("此快照未包含可导出的文献")

    return app
