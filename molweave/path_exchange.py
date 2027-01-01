"""Three discrete, re-audited positions for external SP inputs and a VMD frame set."""

from . import __version__, path_geometry
from ._report_zip import MIB, digest, require
from .compute import _g09_exchange as gaussian
from .compute._common import ELEMENTS
from .path_neb_report import _table
from .review_archive import build_commit, review_zip
from .storage import encode

_INVALID = "路径峰帧、松弛末步或末态频率的对应不一致，请重新选择未修改的原包。"
_ROLES = ("A", "peak", "B")


def _problems(result):
    reasons = []
    if not result["matched"] or result["assignment"] not in ("AB", "BA"):
        reasons.append("两侧落点未能唯一对应到 A、B，请在“两侧落点”查看两种配对。")
    for label, side in zip(("负侧", "正侧"), result["sides"], strict=True):
        if side["status"] != "positive":
            # Keep the first affected group visible. The spectrum shows every mode.
            first = side["reasons"][0]
            reasons.append(f"{label}未通过双步长正曲率筛查。{first}")
    return reasons


def _positions(report):
    """Resolve direction by the audited assignment, never by energy or file order."""
    result, upstream = report["result"], report["descent"]
    descent, neb, peak = upstream["result"], upstream["neb"], upstream["peak"]
    order = result["assignment"]
    image = peak["config"]["peak_index"]
    require(
        result["both_positive"] is True
        and descent["matched"] is True
        and order == descent["assignment"] == result["config"]["assignment"]
        and image == neb["peak_index"] == descent["config"]["peak_index"]
        and peak["candidate"] is True
        and peak["atoms"] == neb["frames"][image - 1]["atoms"]
        and peak["energy_eh"] == descent["peak_energy_eh"],
        _INVALID,
    )
    elements = [a["element"] for a in peak["atoms"]]
    require(
        4 <= len(elements) <= 32
        and set(elements) <= {"H", "C", "N", "O", "F"}
        and result["config"]["charge"] == 0
        and result["config"]["multiplicity"] == 1,
        _INVALID,
    )
    for frame, role in enumerate(_ROLES):
        if role == "peak":
            row = {
                "frame": frame,
                "role": role,
                "sign": 0,
                "step": None,
                "image": image,
                "energy_eh": peak["energy_eh"],
            }
            yield row, peak["atoms"]
            continue
        i = order.index(role)
        side, run = result["sides"][i], descent["sides"][i]
        last = run["trajectory"][-1]
        require(
            side["reference"] == role
            and side["sign"] == run["sign"] == (-1, 1)[i]
            and side["step"] == last["step"] == run["steps"] > 0
            and side["source_energy_eh"] == last["energy_eh"]
            and side["atoms"] == last["atoms"]
            and [a["element"] for a in last["atoms"]] == elements,
            _INVALID,
        )
        yield (
            {
                "frame": frame,
                "role": role,
                "sign": side["sign"],
                "step": last["step"],
                "image": None,
                "energy_eh": last["energy_eh"],
            },
            last["atoms"],
        )


def preview(report):
    """This additional summary grants no rights and contains no client-supplied text."""
    reasons = _problems(report["result"])
    frames = [] if reasons else [row for row, _ in _positions(report)]
    return {"available": not reasons, "reasons": reasons, "frames": frames}


def _evidence(report, row):
    """Name the exact run records, distinct from the three new single-point inputs."""
    upstream = report["descent"]
    if row["role"] == "peak":
        peak = upstream["peak"]
        mode = peak["modes"][0]
        return {
            "source": "curvature/job.json",
            "trajectory_step": None,
            "neb_energy_eh": peak["neb_energy_eh"],
            "true_max_ev_angstrom": peak["true_max_ev_angstrom"],
            "negative_mode_cm1": [mode["frequency_cm1"], mode["coarse_cm1"]],
            "candidate": peak["candidate"],
            "dihedral_deg": peak["dihedral_deg"],
        }
    i = 0 if row["sign"] == -1 else 1
    folder = ("negative", "positive")[i]
    side = report["result"]["sides"][i]
    run = upstream["result"]["sides"][i]
    last = run["trajectory"][-1]
    comparison = next(item for item in run["comparisons"] if item["endpoint"] == row["role"])
    return {
        "source": f"{folder}/end.xyz",
        "trajectory_step": last["step"],
        "trajectory": f"{folder}/trajectory.xyz",
        "evaluation": last["evaluation"],
        "dihedral_deg": last["dihedral_deg"],
        "comparison": comparison,
        "center_energy_eh": side["energy_eh"],
        "max_force_eh_bohr": side["max_force_eh_bohr"],
        "lowest_cm1": side["lowest_cm1"],
        "status": side["status"],
        "frequency_input_sha256": side["input_sha256"],
        "frequency_log_sha256": side["log_sha256"],
        "descent_input_sha256": run["input_sha256"],
        "descent_log_sha256": run["log_sha256"],
    }


def source_evidence(report):
    """Stable binding to original inputs and logs, shared by export and return."""
    cfg = report["result"]["config"]
    return {
        "package_version": report["package_version"],
        "minima_zip_sha256": report["sha256"],
        "descent_zip_sha256": report["descent"]["sha256"],
        "assignment": report["result"]["assignment"],
        "dihedral_atoms": report["descent"]["result"]["config"]["dihedral_atoms"],
        **{
            key: cfg[key]
            for key in (
                "method",
                "engine",
                "medium",
                "electronic_temperature_k",
                "steps_angstrom",
                "images",
                "peak_index",
                "neb_input_sha256",
                "neb_log_sha256",
                "curvature_input_sha256",
                "curvature_log_sha256",
                "probe_input_sha256",
                "probe_log_sha256",
            )
        },
    }


def _record(report, frames, elements):
    numbers = [ELEMENTS.index(e) for e in elements]
    electrons = sum(numbers)
    return {
        "schema": "molweave.path-exchange/1",
        "version": __version__,
        "source": source_evidence(report),
        "atom_index_base": 1,
        "image_index_base": 1,
        "frame_index_base": 0,
        "coordinate_unit": "Angstrom",
        "energy_unit": "Eh",
        "elements": elements,
        "gaussian": {
            "route": gaussian.ROUTE,
            "charge": 0,
            "multiplicity": 1,
            "atomic_numbers": numbers,
            "alpha": electrons // 2,
            "beta": electrons // 2,
            "orientation": "Input",
            "basis_functions": sum(5 if n == 1 else 14 for n in numbers),
        },
        "frames": frames,
    }


def _readme(record):
    a, peak, b = record["frames"]
    src = record["source"]

    def endpoint(row):
        direction = "负侧" if row["sign"] == -1 else "正侧"
        return f"{row['frame']}  {row['role']} 落点   {direction}最后接受步 {row['step']}   {row['energy_eh']} Eh"

    return f"""机理谱 MolWeave {__version__}  |  路径三点给 Gaussian 09 / VMD

先认清三帧
{endpoint(a)}
1  峰帧     CI-NEB 第 {peak["image"]} / {src["images"]} 帧的曲率复算中心   {peak["energy_eh"]} Eh
{endpoint(b)}

原子从 1 编号，坐标单位 Å，保留各帧原坐标、原子序和全部氢。没有再次对齐或沿振型放大。
负侧和正侧由峰顶负模方向定义，向量整体反号会交换侧别。两侧分别松弛，
与原 A、B 几何一一对应，末态均通过 0.005 / 0.010 Å 双步长正曲率筛查。
A、B 文件取落点，峰帧取被两侧共同使用的中心。只支持当前模型下的局部判断。

上表与 frames.csv 中的能量均来自气相 GFN2-xTB（tblite 0.8.0）。
端点沿用最后接受步电子能，峰帧用中心复算电子能。300 K 仅用于电子占据。
这三点是离散构型，未跟踪 IRC，未确认过渡态、实际势垒或唯一机理。
不含零点能、热修正、溶剂、自由能、速率或任何 Gaussian 输出。

交给有 Gaussian 09 使用许可的同事
分别检查 A.gjf、peak.gjf、B.gjf，每个文件是独立的气相中性单重态单点，电荷/多重度 0 1。
{gaussian.ROUTE}
PBE1PBE（PBE0）用于检查改变电子结构模型时相对能量的变化。6-31G(d,p)
为重原子与氢提供极化函数，适合先以有限成本对照。统一紧收敛、细积分网格、
5D 和 NoSymm 便于核查同一取向与设置。未加弥散函数或显式色散校正。
本包不会启动程序。若另行决定运行，请保持题行、路线和坐标不变，在同一版本中
分别运行，保存三份完整标准输出。先检查原子序、Input orientation、SCF 收敛
和正常结束，再在同一方法内相减。不要将两个模型的绝对能量混算。
重要结论还需检查更大基组和方法敏感性，并在目标水平另做优化、频率及连接核实。
本版未提供这三份日志的自动回读。

用 VMD 看结构
将文件放入单独空目录。用 File → New Molecule 选 path.xyz，指定 XYZ 并 Load。
按 0、1、2 切换帧，不将播放顺序当作时间。显示连线可能来自距离猜测，不能据此判键。
也可核查来源和 view.tcl 后自行在 VMD 中载入该脚本。它仅读取相邻的 path.xyz。
单帧 A.xyz、peak.xyz、B.xyz 顺序拼接即 path.xyz。

复查来源
原末态频率包 {src["package_version"]}   SHA-256 {src["minima_zip_sha256"]}
其中 source/path-descent.zip   SHA-256 {src["descent_zip_sha256"]}
请另存原 ZIP。frames.json 的 source 为原包与上游指纹，每帧 evidence.source 中
两端指向外包末态 XYZ，峰帧指向内包曲率输入。trajectory 指内包接受轨迹，起点为 0。
题行包含 VMD 帧号、角色、原包及单帧 XYZ 的摘要前缀。完整摘要见 frames.json。
用 SHA256SUMS 核对交接文件。内部一致性不认证原件真伪、作者或真实执行。
分享前确认坐标、能量与来源摘要的使用权限。请保留 LICENSE、NOTICE 和 software/ 的署名。
""".encode()


def inputs(report):
    """One definition of the three MW126 positions, titles and exact GJF bytes."""
    reasons = _problems(report["result"])
    require(not reasons, "暂不能交接。" + "".join(reasons))
    jobs = []
    for row, atoms in _positions(report):
        role = row["role"]
        xyz = path_geometry.coordinates(atoms).encode("ascii")
        title = f"MW126-{row['frame']}-{role}-{report['sha256'][:24]}-{digest(xyz)[:20]}"
        gjf = gaussian.single_point(xyz, title)
        jobs.append((row, xyz, title, gjf))
    require(len({digest(xyz) for _, xyz, _, _ in jobs}) == 3, _INVALID)
    return jobs


def archive(report):
    """Called only with a fresh server-side replay of the entire frequency archive."""
    files, frames, rows = {}, [], []
    for row, xyz, title, gjf in inputs(report):
        role = row["role"]
        files[role + ".xyz"] = xyz
        files[role + ".gjf"] = gjf
        evidence = _evidence(report, row)
        rows.append(dict(row, dihedral_deg=evidence["dihedral_deg"], title=title))
        frames.append(
            dict(row, title=title, xyz_sha256=digest(xyz), gjf_sha256=digest(gjf), evidence=evidence)
        )
    files["path.xyz"] = b"".join(files[role + ".xyz"] for role in _ROLES)
    files["view.tcl"] = gaussian.PATH_VIEW
    files["frames.csv"] = _table(rows)
    elements = [a["element"] for a in report["descent"]["peak"]["atoms"]]
    record = _record(report, frames, elements)
    files["frames.json"] = encode(record)
    files["README.txt"] = _readme(record)
    require(sum(map(len, files.values())) < MIB, _INVALID)
    output = review_zip(
        files,
        "path-exchange",
        commit=build_commit(),
        minima_zip_sha256=report["sha256"],
        descent_zip_sha256=report["descent"]["sha256"],
        assignment=record["source"]["assignment"],
    )
    require(len(output) <= MIB, _INVALID)
    return output
