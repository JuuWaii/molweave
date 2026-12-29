"""Inert, reproducible readout of one checked Opt Freq job, with no source text."""

from fastapi import Response

from . import __version__
from . import g09_opt_export as optimization
from . import g09_vibration_export as vibrations
from .compute import _g09_alignment as alignment
from .compute._common import EH_KJ
from .review_archive import build_commit, review_zip
from .storage import encode

_SOURCES = {
    "opt": "https://wild.life.nctu.edu.tw/~jsyu/compchem/g09/g09ur/k_opt.htm",
    "freq": "https://wild.life.nctu.edu.tw/~jsyu/compchem/g09/g09ur/k_freq.htm",
    "thermo": "https://gaussian.com/wp-content/uploads/dl/thermo.pdf",
}


def _notes(v, mode):
    first, second, checks, t = v["opt"], v["freq"], v["checks"], v["thermo"]
    step = first["steps"][-1]
    summary = (
        f"第 {t['temperature_line']} 行的 {t['temperature_k']} K、{t['pressure_atm']} atm 下，"
        f"零点能校正 {t['zpe_eh']} Eh（行 {t['zpe_line']}），"
        f"含校正的 G 总量 {t['gibbs_eh']} Eh（行 {t['gibbs_line']}）。切勿重复加校正。"
        if t
        else "不提供热化学数值。"
    )
    return f"""Gaussian 09 自动连算核对  ·  MolWeave 机理谱 {__version__}
{optimization._origin(first)}。{first["revision"]}  {first["scf_method"]} / {first["basis"]}  电荷 {first["charge"]}  多重度 1
整份原件 SHA-256  {v["source_sha256"]}
本包含全部优化步、频率段标准取向、全部振型位移及数值。分享前确认权限。无日志原件，请自行保留。
序号和行号从 1 起。先打开两幅 SVG，再用 combined.json 对应原文件，按 SHA256SUMS 验证包内文件。

1. 第 {first["start_line"]}–{first["end_line"]} 行，优化 {first["step_count"]} 步，程序报告完成。
   optimization.svg 标出末步。steps.csv 逐步列出 SCF（Eh）、相对首步和前一步的变化（kJ/mol），
   1 Eh = {EH_KJ} kJ/mol。力和位移为原判据的原子单位。ratio 为打印值除以阈值，裁决看 YES / NO。
   在 VMD 用 File → New Molecule 打开 optimization.xyz（格式 XYZ）。第 n 步对应从 0 起的第 n−1 帧。
   标准取向可能变化，优化步不表示时间。末步标准取向行 {step["orientation_line"]}，SCF 行 {step["scf_line"]}。

2. 第 {second["start_line"]}–{second["end_line"]} 行，自动接续 Freq。检查点读取行 {second["checkpoint_line"]}，
   标准取向行 {second["orientation_line"]}，SCF 行 {second["scf_line"]}。频率段的驻点复查不另计优化步。
   同编号作等权平移、正旋转叠合，不交换原子、不反射。RMSD {checks["rmsd_a"]:.6g} Å，
   最大残差 {checks["max_residual_a"]:.6g} Å，最大原子对距离差 {checks["max_distance_delta_a"]:.6g} Å。
   仅按六位小数坐标的打印精度检查，近共线不保证朝向唯一，图和位移始终用各自原取向。
   SCF 差（Freq 减末步）{checks["energy_delta_eh"]} Eh，允许绝对差 ≤ {checks["energy_tolerance_eh"]} Eh。

3. spectrum.svg 只画正波数。modes.csv 列出全部 {second["mode_count"]} 个模式，含 {second["negative_count"]} 个负波数。
   波数 cm⁻¹，IR 强度 km/mol，约化质量 u，力常数 mDyne/Å。Raman 活性 Å⁴/u，空栏表示未打印，不是散射强度。
   正波数相距 ≤ 5 cm⁻¹ 仅提示邻峰。简并时振型可混合，正负相位任意。请回看低频及负波数。
   所选 #{mode["index"]}，{mode["frequency_cm1"]:.4f} cm⁻¹，波数行 {mode["line"]}，位移行 {mode["first_atom_line"]}–{mode["last_atom_line"]}。
   standard.xyz 对应频率段标准取向。displacements.csv 给出原打印的归一化位移分量，精度两位小数。
   VMD 手动打开 mode.xyz。帧 k=0…{vibrations.FRAMES - 1}，r(k)=r₀+{vibrations.AMPLITUDE} Å × sin(2πk/{vibrations.FRAMES}) × v / maxᵢ‖vᵢ‖。
   振幅仅为示意，不能解作轨迹或实验振幅。XYZ 无显式键，查看器示意连线请核对。

4. {summary}
{chr(10).join(v["warnings"])}

方法说明
{chr(10).join(_SOURCES.values())}
软件引用与许可见 software/、LICENSE、NOTICE。此包不认证商业程序的实际运行。
""".encode()


def download(view, index):
    first, second = view["opt"], view["freq"]
    mode = second["modes"][index - 1]
    illustration = {
        "mode_index": index,
        "frames": vibrations.FRAMES,
        "max_displacement_angstrom": vibrations.AMPLITUDE,
    }
    doc = dict(
        view,
        **illustration,
        sources=_SOURCES,
        eh_to_kj_mol=EH_KJ,
        rmsd_limit_a=alignment.RMSD_LIMIT,
        residual_limit_a=alignment.RESIDUAL_LIMIT,
        distance_limit_a=alignment.PAIR_LIMIT,
        units={
            "xyz": "angstrom",
            "energy": "Eh",
            "deltas": "kJ/mol",
            "criteria": "Gaussian atomic units",
            "frequency": "cm^-1",
            "ir": "km/mol",
            "raman": "angstrom^4/u",
            "displacements": "printed normalized components",
        },
    )
    # A teaching file supplied via the picker must retain its provenance on each figure.
    marked = dict(second, example=view["synthetic"])
    files = {
        "combined.json": encode(doc),
        "steps.csv": optimization._table(first),
        "optimization.xyz": "".join(step["xyz"] for step in first["steps"]).encode("ascii"),
        "optimization.svg": optimization._figure(first, first["step_count"]),
        **vibrations._tables(second),
        "standard.xyz": second["xyz"].encode("ascii"),
        "mode.xyz": vibrations._trajectory(marked, mode),
        "spectrum.svg": vibrations._figure(marked, mode),
        "README.txt": _notes(view, mode),
    }
    payload = review_zip(
        files,
        "gaussian09-combined",
        commit=build_commit(),
        source_sha256=view["source_sha256"],
        link_line=view["link_line"],
        opt_steps=first["step_count"],
        example=view["example"],
        synthetic=view["synthetic"],
        **illustration,
    )
    return Response(
        payload,
        media_type="application/zip",
        headers={"Content-Disposition": 'attachment; filename="MolWeave-G09-combined.zip"'},
    )
