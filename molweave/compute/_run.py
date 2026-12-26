"""Run only selected local jobs. No input decks or paths from the request body."""

import json
import math
import re
import subprocess
import sys
import time
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from . import _worker, _xtb
from ._common import EH_KJ, ELEMENTS, valid_id, value
from ._gaussian import parse_gaussian_log
from ._process import executable, execute


def _json(data):
    return (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode()


def _safe_path(path):
    if (
        not isinstance(path, Path)
        or not path.is_absolute()
        or ".." in path.parts
        or str(path).startswith(("//", "\\\\"))
    ):
        return False
    # macOS returns /var/folders/... from tempfile; /var itself is a system alias.
    for p in (path, *path.parents):
        if (
            sys.platform == "darwin"
            and p in (Path("/var"), Path("/tmp"))
            and p.resolve() == Path("/private") / p.name
        ):
            continue
        if p.is_symlink() or (p.exists() and getattr(p.lstat(), "st_file_attributes", 0) & 0x400):
            return False
    return True


def _structures(project, plan, engine):
    if (
        engine not in ("gaussian", "pyscf", "xtb")
        or not isinstance(plan.get("engines"), list)
        or engine not in plan["engines"]
    ):
        raise ValueError("当前方案未启用此计算引擎。")
    if (
        plan.get("ready") is not True
        or not plan.get("id")
        or project.get("selected_plan_id") != plan["id"]
    ):
        raise ValueError("请先选择已就绪的计算方案。")
    structures = project.get("structures", [])
    systems = project.get("systems", [])
    if any(
        not isinstance(seq, list) or not all(isinstance(s, dict) for s in seq)
        for seq in (structures, systems)
    ):
        raise ValueError("体系或三维结构列表无效。")
    ids = plan.get("system_ids")
    if not isinstance(ids, list) or not 1 <= len(ids) <= 8:
        raise ValueError("须指定 1 至 8 个计算体系。")
    if len({valid_id(sid) for sid in ids}) != len(ids):
        raise ValueError("计算体系编号重复。")
    found = {}
    for sid in ids:
        matches = [s for s in structures if s.get("id") == sid]
        sources = [s for s in systems if s.get("id") == sid]
        if len(matches) != 1 or len(sources) != 1:
            raise ValueError(f"{sid} 需有唯一对应的体系和三维结构。")
        st, src = matches[0], sources[0]
        if (
            st.get("periodic")
            or st.get("cell")
            or src.get("format") in ("poscar", "cif", "description")
            or st.get("role") in ("bulk", "surface", "macromolecule")
        ):
            raise ValueError(f"{sid} 需要单独的周期、大分子或结构建模方案。")
        q, m = st.get("charge"), st.get("multiplicity")
        if type(q) is not int or type(m) is not int or not 1 <= m <= 100 or abs(q) > 100:
            raise ValueError(f"{sid} 需提供合理的整数电荷和多重度。")
        if any(src[k] != st.get(k, []) for k in ("charge", "multiplicity", "fragments") if k in src):
            raise ValueError(f"{sid} 体系与结构的电荷、多重度或片段不一致。")
        atoms = st.get("atoms")
        limit = {"pyscf": 12 if plan["id"] == "hf-sto3g" else 24, "xtb": 256, "gaussian": 80}[engine]
        minimum = 2 if engine == "xtb" else 1
        if not isinstance(atoms, list) or not minimum <= len(atoms) <= limit:
            raise ValueError(f"{sid} 此本地计算仅接受 {minimum} 至 {limit} 个原子的明确坐标。")
        sites = []
        for atom in atoms:
            if not isinstance(atom, dict):
                raise ValueError(f"{sid} 原子记录格式不正确。")  # noqa: TRY004 - shared API
            el = atom.get("element")
            xyz = [atom.get(k) for k in "xyz"]
            allowed = ELEMENTS[1:19] if engine == "pyscf" else ELEMENTS[1:]
            if el not in allowed or not all(type(x) in (int, float) and -1e5 < x < 1e5 for x in xyz):
                raise ValueError(f"{sid} 元素超出计算范围或坐标不正确。")
            if any(math.dist(xyz, other) < 0.35 for _, other in sites):
                raise ValueError(f"{sid} 原子间距过小，请核对单位。")
            sites.append((el, xyz))
        electrons = sum(ELEMENTS.index(el) for el, _ in sites) - q
        if electrons < 1 or electrons < m - 1 or (electrons - m + 1) % 2:
            raise ValueError(f"{sid} 电子数和多重度不匹配。")
        found[sid] = (sites, q, m, st.get("fragments", []))
    return found


def _open_jobs(project, plan, structures):
    if plan["id"] == _worker.LI_CP_ID:
        from ._li_pbe0 import li_cp_input

        return [("s1", "s1-pyscf", li_cp_input(project, plan))]
    if plan["id"] == "li-pbe0-svp":
        from ._li_pbe0 import li_pbe0_input

        return [("s1", "s1-pyscf", li_pbe0_input(project, plan))]

    from molweave.chemistry import propose_plans

    canonical = next((p for p in propose_plans(project) if p["id"] == plan["id"]), None)
    keys = ("ready", "method", "basis", "system_ids", "engines", "solvent_model", "task")
    if not canonical or any(plan.get(k) != canonical.get(k) for k in keys):
        raise ValueError("当前体系与已选择的 PySCF 方案不匹配，请重新生成并选择。")
    level = (str(plan.get("method")).upper(), str(plan.get("basis")).upper())
    if plan["id"] == "hf-sto3g" and level == ("HF", "STO-3G"):
        method, basis = "HF", "STO-3G"
    elif plan["id"] == "pbe0-svp" and level == ("PBE0", "DEF2-SVP"):
        method, basis = "PBE0", "def2-SVP"
    else:
        raise ValueError("PySCF 仅提供 HF/STO-3G 或 PBE0/def2-SVP 固定几何单点。")
    if (project.get("solvent") or "").strip().lower() not in (
        "",
        "气相",
        "真空",
        "无",
        "无溶剂",
        "gas",
        "vacuum",
        "gas phase",
        "none",
    ) or plan.get("solvent_model"):
        raise ValueError("当前 PySCF 对照只支持气相，不可代替溶剂模型。")
    jobs = []
    for sid, (sites, q, m, groups) in structures.items():
        if any(el not in {"H", "B", "C", "N", "O", "F", "Si", "P", "S", "Cl"} for el, _ in sites):
            raise ValueError("当前方案仅覆盖已核对的轻主族元素。")
        if not isinstance(groups, list):
            raise ValueError("片段必须是原子序号分组。")  # noqa: TRY004 - shared API
        if groups:
            if (
                q
                or m != 1
                or not 2 <= len(groups) <= 8
                or not all(isinstance(g, list) and g and all(type(x) is int for x in g) for g in groups)
                or sorted(i for g in groups for i in g) != list(range(1, len(sites) + 1))
            ):
                raise ValueError("片段计算须为中性单重态，2 至 8 组原子应无重叠且覆盖全体系。")
            for g in groups:
                group = [sites[i - 1] for i in g]
                if sorted(el for el, _ in group) != ["H", "H", "O"]:
                    raise ValueError("片段电子态未指定，仅允许按水分子组成核对中性单重态。")
                center = next(xyz for el, xyz in group if el == "O")
                if any(not 0.75 < math.dist(center, xyz) < 1.2 for el, xyz in group if el == "H"):
                    raise ValueError("水片段 O–H 距离异常，请核对质子和原子分组。")
        job = {
            "atoms": sites,
            "charge": q,
            "multiplicity": m,
            "fragments": groups,
            "unit": "Angstrom",
            "method": method,
            "basis": basis,
            "conv_tol": 1e-10,
            "max_cycle": 80,
            "cube_grid": 49,
        }
        if method == "PBE0":
            job["grid_level"] = 3
        if groups:
            from molweave.visual import prepare_structure

            from . import _water

            source = next(s for s in project["systems"] if s["id"] == sid)
            structure = next(s for s in project["structures"] if s["id"] == sid)
            if (
                type(source.get("charge")) is not int
                or type(source.get("multiplicity")) is not int
                or _water.encode(source.get("fragments")) != _water.encode(groups)
                or not isinstance(source.get("text"), str)
                or not source["text"].strip()
                or structure.get("original", source["text"]) != source["text"]
                or any(
                    s.get("cell")
                    or s.get("periodic")
                    or _water.encode(s.get("pbc", [False] * 3)) != _water.encode([False] * 3)
                    or s.get("solvent_model")
                    for s in (source, structure, project)
                )
            ):
                raise ValueError("水簇原始输入、电子态或片段与准备结构不一致。")
            if source["format"] in ("xyz", "pdb"):
                parsed = prepare_structure(source)
                if (
                    parsed["periodic"]
                    or parsed["cell"]
                    or sites != [(a["element"], [a["x"], a["y"], a["z"]]) for a in parsed["atoms"]]
                ):
                    raise ValueError("水簇原始坐标与差分电子密度输入不一致。")
            job["density_difference"] = _water.settings(
                sid, sha256(source["text"].encode()).hexdigest()
            )
            _water.validate_job(job)
        jobs.append((sid, f"{sid}-pyscf", _json(job)))
    return jobs


def _decks(project, plan, structures, inputs):
    # Use only a trusted fresh rendering. A previously exported file must match it byte for byte.
    from molweave.chemistry import write_gaussian_inputs

    if not isinstance(inputs, list) or not 1 <= len(inputs) <= 64:
        raise ValueError("Gaussian 运行需传入方案生成的完整 .gjf 列表。")
    supplied = {}
    for path in inputs:
        if (
            not _safe_path(path)
            or path.suffix.lower() != ".gjf"
            or not path.is_file()
            or path.stat().st_nlink != 1
            or path.stat().st_size > 262144
        ):
            raise ValueError("输入必须是本地、无链接的 .gjf 常规文件绝对路径。")
        with path.open("rb") as fp:
            data = fp.read(262145)
        if data in supplied or not data:
            raise ValueError("不允许空白或重复的 Gaussian 输入。")
        supplied[data] = path.name
    jobs = []
    with TemporaryDirectory(prefix="mw-decks-") as tmp:
        info = write_gaussian_inputs(project, plan, Path(tmp))
        for item in info["files"]:
            if item["kind"] != "gjf":
                continue
            sid = valid_id(item.get("system_id") or item["path"].split("-")[0])
            if sid not in structures or not re.fullmatch(r"[a-zA-Z0-9_-]{1,120}\.gjf", item["path"]):
                raise ValueError("生成文件未匹配本次结构或文件命名约定。")
            data = (Path(tmp) / item["path"]).read_bytes()
            if data not in supplied:
                raise ValueError("Gaussian 文件内容与当前选定方案不符，请重新生成。")
            del supplied[data]
            _check_deck(data)
            jobs.append((sid, Path(item["path"]).stem, data))
    # CP reference systems and QST2 endpoints may share a generated deck.
    if supplied or not jobs:
        raise ValueError("Gaussian 输入列表与方案不符。")
    return jobs


def _check_deck(data):
    # Defence in depth even if a future renderer introduces new Link 0 directives.
    if not data.isascii() or b"\0" in data or b"@" in data or b"\\" in data:
        raise ValueError("不支持外部引用或特殊控制符。")
    deck = data.decode("ascii").lower()
    if re.search(
        r"\b(?:external|substitute|linda|include|output|oldchk|rwf)\b|--link1--|[!$<>|;&]", deck
    ):
        raise ValueError("不支持外部指令、文件读写或串接作业。")
    for raw in deck.splitlines():
        line = raw.strip()
        if "%" in line and not re.fullmatch(
            r"%(?:chk=[a-z0-9_-]{1,120}\.chk|mem=(?:[1-4]gb|[1-9]\d{1,2}mb|[1-3]\d{3}mb|4096mb)|nproc(?:shared)?=[1-4])",
            line,
        ):
            raise ValueError("不允许该 Gaussian 资源或路径指令。")


def _open_result(sid, job, raw):
    steps = raw["steps"]
    if raw["threads"] != 1 or len(steps) != 1 + 2 * len(job["fragments"]):
        raise ValueError
    if not all(s["converged"] is True and math.isfinite(s["energy_eh"]) for s in steps):
        raise ValueError
    energy = steps[0]["energy_eh"]
    method = job["method"]
    values = [value(f"{method} 总能", energy)]
    if method == "PBE0":
        if raw.get("xc") != method or raw.get("grid_level") != job["grid_level"]:
            raise ValueError
        warnings = [
            "气相固定几何单点。PBE0 未加色散校正，def2-SVP 是无弥散函数的双ζ极化基组。请复核网格与基组收敛。"
        ]
    else:
        warnings = [
            "气相冻结几何单点。HF/STO-3G 忽略电子相关且基组很小，仅作教学对照，不能替代高精度结果。"
        ]
    result = dict(
        engine="pyscf",
        system_id=sid,
        method=method,
        basis=job["basis"],
        status="success",
        summary=f"PySCF {method}/{job['basis']}（{steps[0]['reference']}）单点收敛。",
        values=values,
        warnings=warnings,
        energy_eh=energy,
        **raw,
    )
    if "s2" in steps[0]:
        values.append(value("自旋平方期望值", steps[0]["s2"], "ℏ²"))
        warnings.append("采用非限制参考态，请核对自旋污染和电子态。")
    if "homo_eh" in steps[0]:
        values.extend(
            [value("Alpha HOMO", steps[0]["homo_eh"]), value("Alpha LUMO", steps[0]["lumo_eh"])]
        )
    if job["fragments"]:
        li_cp = job.get("plan_id") == _worker.LI_CP_ID
        plain = math.fsum(s["energy_eh"] for s in steps[1::2])
        ghost = math.fsum(s["energy_eh"] for s in steps[2::2])
        if li_cp:
            interaction = math.fsum([energy, -steps[1]["energy_eh"], -steps[3]["energy_eh"]]) * EH_KJ
            cp = math.fsum([energy, -steps[2]["energy_eh"], -steps[4]["energy_eh"]]) * EH_KJ
            bsse = cp - interaction
            result["cp_fragments"] = job["cp_fragments"]
        else:
            # Preserve the original water arithmetic for byte-for-byte replay.
            interaction = (energy - plain) * EH_KJ
            cp = (energy - ghost) * EH_KJ
            bsse = (plain - ghost) * EH_KJ
        result.update(
            interaction_kj_mol=interaction,
            interaction_cp_kj_mol=cp,
            bsse_kj_mol=bsse,
            eh_to_kj_mol=EH_KJ,
        )
        result["summary"] += f"冻结几何相互作用能 {interaction:.3f}，CP 校正后 {cp:.3f} kJ/mol。"
        values.extend(
            [
                value("片段自身基组能量和", plain),
                value("片段全体系基组能量和", ghost),
                value("未校正相互作用能", interaction, "kJ/mol"),
                value("BSSE 校正量（CP − 未校正）" if li_cp else "BSSE 校正量", bsse, "kJ/mol"),
                value("CP 校正相互作用能", cp, "kJ/mol"),
            ]
        )
        if li_cp:
            warnings.extend(
                [
                    "冻结几何参考为 Li⁺（+1，单重态）与其余全部原子（0，单重态）。保留配体组内相互作用，不代表逐配体解离、结合自由能或去溶剂化能。",
                    "差分场仅表示相对两片段全簇基组参考态的局部密度增减，不能确定键级、转移电荷量、迁移势垒或离子输运。",
                ]
            )
        else:
            warnings.append(
                "片段均按中性单重态处理。差值不含形变、热力学或溶剂贡献，不能解释为结合自由能。"
            )
    return result


def _save(directory, sid, name, data, kind, label):
    try:
        with (directory / name).open("xb") as fp:
            fp.write(data)
    except FileExistsError as exc:
        raise ValueError("输出文件已存在或为链接，请使用新的任务目录。") from exc
    return {
        "path": name,
        "kind": kind,
        "label": label,
        "system_id": sid,
        "sha256": sha256(data).hexdigest(),
    }


def _check_gaussian_run(result, plan, stem, work, out_dir, files):
    """Verify the selected level and preserve TS checkpoints for manual IRC."""
    if result["status"] != "success":
        return
    method = plan["method"].lower()
    actual = result["method"].lower()
    task = plan.get("task")
    evidence = result.get("steps", [result])
    missing = []
    if (
        actual not in (method, "u" + method, "r" + method)
        or result["basis"].lower() != plan["basis"].lower()
    ):
        missing.append("方法或基组")
    if task in ("opt", "raman", "ts", "qst2"):
        if not any(step.get("optimization_converged") for step in evidence):
            missing.append("优化收敛")
        if not result.get("frequencies"):
            missing.append("振动分析")
        expected = 1 if stem.endswith(("-ts", "-qst2")) else 0
        if result.get("imaginary_count") != expected:
            missing.append(f"{expected} 个虚频")
    for key, field in (
        ("raman", "raman_activities"),
        ("td", "excited_states"),
        ("nmr", "nmr"),
        ("polar", "polarizability_bohr3"),
    ):
        if task == key and field not in result:
            missing.append(field)
    if stem.endswith("-cp") and "interaction_cp_kj_mol" not in result:
        missing.append("反平衡校正")
    if missing:
        result.update(status="partial", summary=f"{stem} · 不能确认方案要求的结果。")
        result["warnings"].append("待核对：" + "、".join(missing) + "。")
    if stem.endswith(("-ts", "-qst2")):
        check = work / (stem + ".chk")
        if (
            check.is_file()
            and not check.is_symlink()
            and check.stat().st_nlink == 1
            and 0 < check.stat().st_size <= 64 * 1024 * 1024
        ):
            files.append(
                _save(
                    out_dir,
                    result["system_id"],
                    check.name,
                    check.read_bytes(),
                    "chk",
                    "Gaussian 驻点检查点，须人工核对振型后用于 IRC",
                )
            )
        else:
            result["warnings"].append(
                "未取得 64 MiB 以内的检查点，若要使用 IRC 模板请在授权环境重新运行。"
            )


def _check_output(out_dir):
    if not isinstance(out_dir, Path) or not _safe_path(out_dir.absolute()) or not out_dir.is_dir():
        raise ValueError("输出目录须为已存在且无链接的本地目录。")


def xtb_input(project: dict, plan: dict) -> dict:
    """Rebuild the prepared electronic state and geometry without requiring an engine."""
    return _xtb.job(project, plan, _structures(project, plan, "xtb"))


def write_xtb_inputs(project: dict, plan: dict, out_dir: Path) -> dict:
    """Export the exact input without probing or launching the optional interpreter."""
    _check_output(out_dir)
    job = xtb_input(project, plan)
    files = [
        _save(out_dir, "s1", "s1-xtb-job.json", _json(job), "json", "GFN2-xTB 复算参数与坐标"),
        _save(out_dir, "s1", "s1-xtb.xyz", _xtb.xyz(job).encode(), "xyz", "GFN2-xTB 初始几何（Å）"),
        _save(
            out_dir, "s1", "s1-xtb-readme.txt", _xtb.instructions("s1-xtb"), "txt", "GFN2-xTB 复算说明"
        ),
    ]
    return {"files": files, "warnings": _xtb.NOTES.copy()}


def _worker_output(work):
    path = work / "done.json"
    if not path.is_file() or path.is_symlink() or path.stat().st_nlink != 1:
        raise ValueError("未获得有效计算记录。")
    with path.open("rb") as stream:
        data = stream.read(1024**2 + 1)
    if len(data) > 1024**2:
        raise ValueError("计算记录超出容量限制。")
    return data


def _cube_bytes(cube, limit=4 * 1024**2):
    if cube.is_file() and not cube.is_symlink() and cube.stat().st_nlink == 1:
        with cube.open("rb") as stream:
            content = stream.read(limit + 1)
        if 0 < len(content) <= limit:
            return content
    return None


def _density_output(work, payload, log, data):
    from . import _difference, _water

    cube = _cube_bytes(work / "difference.cube", 8 * 1024**2)
    evidence = _cube_bytes(work / "difference.json", 8 * 1024**2)
    raw = json.loads(data)
    _water.require(
        data.replace(b"\r\n", b"\n") == (json.dumps(raw, indent=2, allow_nan=False) + "\n").encode()
    )
    previews = {
        k: _cube_bytes(work / (k + ".cube")) for k in ("density", "homo") if k in raw["cube_fields"]
    }
    result, _ = _difference.validate(payload, log, evidence, cube, previews)
    expected = json.loads(evidence)["calculation"]
    expected["density_difference"] = result["density_difference"]
    _water.require(_water.encode(expected) == _water.encode(raw))
    return result, previews, cube, evidence


def run_calculation(
    project: dict, plan: dict, out_dir: Path, *, engine: str, inputs: list[Path], timeout: int = 300
) -> dict:
    """Called by the host after per-run consent. The timeout covers the whole batch."""
    if type(timeout) is not int or not 1 <= timeout <= 86400:
        raise ValueError("超时须为 1 至 86400 秒的整数。")
    if plan.get("id") == "li-pbe0-svp" and (engine != "pyscf" or inputs != [] or timeout > 300):
        raise ValueError("单锂簇只接受本机 PySCF 和当前已核对的结构，不接受外来输入，限时 300 秒。")
    if plan.get("id") == _worker.LI_CP_ID and (
        engine != "pyscf" or inputs != [] or timeout > _worker.LI_CP_TIMEOUT
    ):
        raise ValueError("锂离子相互作用仅使用已核对的结构和本机 PySCF，不接受外来输入，限时 600 秒。")
    _check_output(out_dir)
    structures = _structures(project, plan, engine)
    if engine == "xtb":
        if inputs != []:
            raise ValueError("GFN2-xTB 只使用已选体系的坐标，不接受外部文件或命令。")
        jobs = [("s1", "s1-xtb", _json(_xtb.job(project, plan, structures)))]
    elif engine == "pyscf":
        if timeout > 300 and any(item[3] for item in structures.values()):
            raise ValueError("本机水簇单点和差分电子密度的总时限为 300 秒。")
        jobs = _open_jobs(project, plan, structures)
    else:
        jobs = _decks(project, plan, structures, inputs)
    return _run_jobs(plan, out_dir, engine, structures, jobs, time.monotonic() + timeout)


def run_xtb_batch(
    project: dict,
    plan: dict,
    out_dir: Path,
    *,
    frames: list[str],
    timeout: int = 600,
    scan: dict | None = None,
) -> dict:
    """Run an authorized, prevalidated set of fixed geometries against a single deadline."""
    if type(timeout) is not int or not 1 <= timeout <= 600:
        raise ValueError("批量单点总时限须为 1 至 600 秒的整数。")
    deadline = time.monotonic() + timeout
    _check_output(out_dir)
    if (
        not isinstance(project, dict)
        or project.get("selected_plan_id") not in ("xtb-gfn2", "rdkit-conformers")
        or not isinstance(plan, dict)
    ):
        raise ValueError("请先选择已就绪的 GFN2-xTB 或 RDKit 构象方案。")
    if (scan is not None) != (plan.get("batch_source") == "distance"):
        raise ValueError("距离序列需同时提供本次距离方案与采样参数。")
    # The original selection remains intact, including for archived RDKit projects.
    view = dict(project, selected_plan_id="xtb-gfn2")
    structures = _structures(view, plan, "xtb")
    if scan is not None:
        from ._distance import distance_jobs

        prepared = distance_jobs(project, plan, structures, frames, scan)
    else:
        prepared = _xtb.frame_jobs(project, plan, structures, frames)
    jobs = [("s1", f"s1-xtb-f{i:02d}", _json(j)) for i, j in enumerate(prepared, 1)]
    return _run_jobs(plan, out_dir, "xtb", structures, jobs, deadline, batch=True)


def _execute_frame(exe, work, deadline):
    """Keep earlier successes if a child fails. Never refresh the batch deadline."""
    if exe is None:
        return b"", b"", "本地 tblite 环境不可用，未启动本帧。"
    if time.monotonic() >= deadline:
        return b"", b"", "整批运行超时，未启动本帧。"
    try:
        log, diag, failure = execute("xtb", exe, work, deadline)
    except (RuntimeError, OSError, subprocess.SubprocessError):
        return b"", b"", "本帧计算进程异常，请检查本地解释器及运行环境。"
    if not failure and time.monotonic() > deadline:
        failure = "本帧超出整批运行时限，未采纳数值。"
    return log, diag, failure


def verify_xtb_frames(project, plan, *, frames, results, read):
    """Replay an ordered fixed-geometry batch from the recorded worker files. No execution."""
    tasks = _xtb.frame_jobs(project, plan, _structures(project, plan, "xtb"), frames)
    for i, (task, result) in enumerate(zip(tasks, results, strict=True), 1):
        stem = f"s1-xtb-f{i:02d}"
        payload = _json(task)
        if (
            read(stem + "-job.json") != payload.decode()
            or read(stem + ".xyz") != _xtb.xyz(task)
            or read(stem + "-result.json") != _json(result).decode()
        ):
            raise ValueError("逐帧复算输入或输出记录不一致。")
        log = (read(stem + ".out", optional=True) or "").encode()
        raw = read(stem + "-raw.json", optional=True)
        if result["status"] == "success":
            if not log or not raw or len(raw) > 1024**2:
                raise ValueError("已完成的原始帧缺少可核查的输出。")
            expected = _xtb.result(payload, raw.encode(), log)
            if read(stem + "-atoms.csv").encode() != _xtb.atom_table(payload, expected):
                raise ValueError("原子力与逐帧输出表不一致。")
        else:
            failure = result["summary"]
            if raw is not None or not isinstance(failure, str) or not failure:
                raise ValueError("未收敛的原始帧缺少失败原因或混入计算值。")
            expected = {
                "engine": "xtb",
                "system_id": "s1",
                "method": plan["method"],
                "basis": plan["basis"],
                "values": [],
                "warnings": [failure],
                "status": "failed",
                "summary": failure,
            }
        expected.update(_xtb.frame_record(task, payload, log))
        if json.dumps(result, sort_keys=True, allow_nan=False) != json.dumps(
            expected, sort_keys=True, allow_nan=False
        ):
            raise ValueError("原始计算记录与输入或日志不一致。")


def _run_jobs(plan, out_dir, engine, structures, jobs, deadline, *, batch=False):
    lithium = engine == "pyscf" and plan["id"] == "li-pbe0-svp"
    try:
        exe = executable(engine)
    except (OSError, RuntimeError):
        if not batch:
            raise
        exe = None
    results, files, warnings = [], [], []
    for sid, stem, payload in jobs:
        difference_job = engine == "pyscf" and (
            plan["id"] == _worker.LI_CP_ID or bool(structures[sid][3])
        )
        file_start = len(files)
        with TemporaryDirectory(prefix="mw-run-") as scratch:
            work = Path(scratch)
            source = "input.gjf" if engine == "gaussian" else "job.json"
            (work / source).write_bytes(payload)
            if engine != "gaussian":
                title = "PySCF" if engine == "pyscf" else "GFN2-xTB"
                files.append(
                    _save(out_dir, sid, stem + "-job.json", payload, "json", title + " 复算输入")
                )
            if batch:
                params = json.loads(payload)
                frame_index = params["frame_index"]
                xyz = _xtb.xyz(params).encode()
                files.append(_save(out_dir, sid, stem + ".xyz", xyz, "xyz", "GFN2-xTB 固定几何（Å）"))
                log, diag, failure = _execute_frame(exe, work, deadline)
            else:
                log, diag, failure = execute(engine, exe, work, deadline)
                if lithium and not failure and time.monotonic() > deadline:
                    failure = "单锂簇计算超过总时限，未采纳数值。"
                if difference_job and not failure and time.monotonic() > deadline:
                    failure = "片段单点和差分电子密度超过总时限，未采纳数值。"
            if log:
                files.append(_save(out_dir, sid, stem + ".out", log, "log", stem + " 原始输出"))
            if diag:
                files.append(_save(out_dir, sid, stem + "-stderr.txt", diag, "txt", stem + " 诊断"))
            result = None
            try:
                if engine == "gaussian" and log:
                    result = parse_gaussian_log(log.decode("utf-8", "replace"), system_id=sid)
                    result["summary"] = f"{stem} · " + result["summary"]
                elif engine == "pyscf" and not failure:
                    data = _worker_output(work)
                    if lithium:
                        from ._li_pbe0 import _validate

                        verified = _validate(payload, data, log)
                        cubes = {}
                        for name, info in verified["cube_fields"].items():
                            content = _cube_bytes(work / (name + ".cube"))
                            if not content or sha256(content).hexdigest() != info["sha256"]:
                                raise ValueError("单锂簇网格与原始记录不符。")
                            cubes[name] = content
                        result = verified
                    elif difference_job:
                        verified, cubes, difference, evidence = _density_output(
                            work, payload, log, data
                        )
                        if time.monotonic() > deadline:
                            failure = "片段单点和差分电子密度超过总时限，未采纳数值。"
                        else:
                            result = verified
                    else:
                        result = _open_result(sid, json.loads(payload), json.loads(data))
                elif engine == "xtb" and not failure:
                    data = _worker_output(work)
                    result = _xtb.result(payload, data, log)
            except (
                ValueError,
                TypeError,
                OSError,
                KeyError,
                IndexError,
                OverflowError,
                RecursionError,
                StopIteration,
                AttributeError,
                Warning,
            ):
                failure = failure or (
                    "片段单点、全簇基组矩阵或差分电子密度网格未通过核验，未采纳数值。请检查原始输出。"
                    if difference_job
                    else "未取得完整计算记录，请核查原始输出。"
                )
            if result is None:
                failure = failure or "程序未输出可用日志。"
                result = {
                    "engine": engine,
                    "system_id": sid,
                    "method": plan["method"],
                    "basis": plan["basis"],
                    "values": [],
                    "warnings": [],
                }
            if failure:
                result.update(status="failed", summary=failure)
                result["warnings"].append(failure)
            elif engine == "gaussian":
                _check_gaussian_run(result, plan, stem, work, out_dir, files)
            elif engine == "xtb":
                files.append(_save(out_dir, sid, stem + "-raw.json", data, "json", "tblite 原始数值"))
                files.append(
                    _save(
                        out_dir,
                        sid,
                        stem + "-atoms.csv",
                        _xtb.atom_table(payload, result),
                        "csv",
                        "坐标、梯度、力和部分电荷",
                    )
                )
            else:
                if difference_job:
                    grid = _save(
                        out_dir,
                        sid,
                        stem + "-difference.cube",
                        difference,
                        "cube",
                        "差分电子密度 · 全簇基组",
                    )
                    grid["quantity"] = "difference"
                    files.extend(
                        [
                            grid,
                            _save(
                                out_dir,
                                sid,
                                stem + "-difference.json",
                                evidence,
                                "json",
                                "差分电子密度 · 矩阵与计算证据",
                            ),
                        ]
                    )
                if lithium:
                    files.append(
                        _save(out_dir, sid, stem + "-raw.json", data, "json", "单锂簇 PySCF 原始数值")
                    )
                for field, label in (("density", "总电子密度"), ("homo", "闭壳层 HOMO 振幅")):
                    if field == "homo" and structures[sid][2] != 1:
                        continue
                    cube = work / (field + ".cube")
                    content = None
                    if field in result.get("cube_fields", {}):
                        content = cubes.get(field) if lithium or difference_job else _cube_bytes(cube)
                    if content is not None:
                        item = _save(
                            out_dir,
                            sid,
                            stem + "-" + cube.name,
                            content,
                            "cube",
                            label + " · Cube 预览网格",
                        )
                        item["quantity"] = "density" if field == "density" else "orbital"
                        files.append(item)
                    else:
                        (warnings if lithium or difference_job else result["warnings"]).append(
                            f"未能导出{label}网格。"
                        )
            if result["status"] != "success":
                warnings.append(f"{stem} 未通过计算完整性检查。{failure}")
            if batch:
                result.update(_xtb.frame_record(params, payload, log))
            else:
                result.update(
                    input_sha256=sha256(payload).hexdigest(),
                    job_label=stem,
                    output_sha256=sha256(log).hexdigest(),
                )
            files.append(
                _save(out_dir, sid, stem + "-result.json", _json(result), "json", stem + " 计算记录")
            )
            if batch:
                for f in files[file_start:]:
                    f["frame_index"] = frame_index
                    f["label"] = f"第 {frame_index} 帧 · " + f["label"]
            results.append(result)
    if batch and warnings:
        warnings.append("存在失败或未运行的帧，请勿据此确定批次最低能构型或相对能。")
    return {"results": results, "files": files, "warnings": warnings}
