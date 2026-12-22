"""Emit deterministic local decks from canonical recipes. No shell or external engines."""

from pathlib import Path
from textwrap import wrap

from .context import context, members, position
from .molecular import fragment_states
from .periodic import cp2k_text
from .planning import plans


def selected(project, plan, engine):
    if (
        not isinstance(plan, dict)
        or not plan.get("id")
        or project.get("selected_plan_id") != plan["id"]
    ):
        raise ValueError("请先选择要导出的方案")
    c = context(project)
    current = next((p for p in plans(c) if p["id"] == plan["id"]), None)
    if not current or any(plan.get(k) != v for k, v in current.items()):
        raise ValueError("方案与当前体系或方法设置不一致，请重新生成并选择")
    if not current["ready"] or engine not in current["engines"]:
        raise ValueError("此方案无法生成该引擎输入。" + " ".join(current["blockers"]))
    return c, current


def save(out_dir: Path, items, plan):
    if not isinstance(out_dir, Path) or out_dir.is_symlink() or not out_dir.is_dir():
        raise ValueError("需使用独立、已创建且非符号链接的输出目录")
    files = []
    created = []
    instructions = [
        plan["title"],
        plan["method"] + " / " + plan["basis"],
        "",
        "仅生成输入，未执行计算。坐标单位为 Å。以下文件均从所给结构出发。",
        "各独立任务可分别执行。复用检查点的后续任务需先人工复核。",
        "",
    ]
    for i, (sid, path, label, kind, _) in enumerate(items, 1):
        files.append({"path": path, "label": label, "kind": kind, "system_id": sid})
        instructions.append(f"{i}. {path}  {label}")
    instructions += ["", *plan["steps"], "", *plan["tradeoffs"], *plan["warnings"], ""]
    if any(f["kind"] == "gjf" for f in files):
        instructions += [
            "Gaussian 09 的 .gjf 需在授权环境中运行。每份分别核查终止、SCF 和目标步骤，保存日志及对应 .chk。",
            "程序正常终止不等同于验证了机理。不要用其他方案或不同自旋、溶剂、几何的结果替代本次目标。",
        ]
    items.append((None, "instructions.txt", "", "txt", "\n".join(instructions) + "\n"))
    files.append({"path": "instructions.txt", "label": "文件顺序与判读说明", "kind": "txt"})
    try:
        for _, name, _, _, data in items:
            path = out_dir / name
            with path.open("xb") as stream:
                created.append(path)
                stream.write(data.encode("utf-8"))
    except OSError as exc:
        for path in created:
            path.unlink(missing_ok=True)
        raise ValueError("写入失败，请使用无同名文件的独立可写目录") from exc
    return {"files": files, "warnings": plan["warnings"][:]}


def molecule(s, title, states=(), *, ghosts=()):
    indices = {}
    if states:
        indices = {atom: frag for frag, g in enumerate(s["fragments"], 1) for atom in g}
    charges = [(s["charge"], s["multiplicity"]), *states]
    lines = ["MolWeave " + title, "", " ".join(f"{q} {m}" for q, m in charges)]
    for i, a in enumerate(s["atoms"], 1):
        symbol = a["element"] + (f"(Fragment={indices[i]})" if states else "")
        if i in ghosts:
            symbol += "-Bq"
        lines.append(symbol + " " + " ".join(f"{x:.10f}" for x in position(a)))
    return "\n".join(lines) + "\n\n"


def header(plan, s, stem, job, *, gas=False):
    method = plan["method"]
    if s["multiplicity"] > 1:
        method = "U" + method
    route = ["#p", method + "/" + plan["basis"], job, "SCF=(Tight,XQC)", "NoSymm"]
    if plan["method"] not in ("MP2", "HF"):
        route.append("Integral=UltraFine")
    if not gas and plan["solvent_model"]:
        route.append(f"SCRF=({plan.get('continuum', 'IEFPCM')},Solvent={plan['solvent_model']})")
    lines = wrap(" ".join(route), width=76, break_long_words=False, break_on_hyphens=False)
    return "\n".join([f"%chk={stem}.chk", "%mem=512MB", "%nprocshared=1", *lines, "", ""])


def write_gaussian_inputs(project: dict, plan: dict, out_dir: Path) -> dict:
    c, p = selected(project, plan, "gaussian")
    items = []
    task = p["task"]

    def deck(s, tag, keyword, label, *, second=None, states=(), gas=False):
        stem = s["id"] + "-" + tag
        data = header(p, s, stem, keyword, gas=gas) + molecule(s, stem, states)
        if second:
            data += molecule(second, second["id"] + "-product")
        items.append((s["id"], stem + ".gjf", label, "gjf", data))
        if tag in ("ts", "qst2"):
            for direction in ("Forward", "Reverse"):
                name = s["id"] + "-irc-" + direction.lower()
                job = f"IRC=(RCFC,{direction},MaxPoints=30) Geom=AllCheck Guess=Read"
                note = (
                    f"核验唯一目标虚频后，复制 {stem}.chk 为 {name}.chk，在同目录独立运行 {direction}。"
                )
                items.append((s["id"], name + ".gjf", note, "gjf_manual", header(p, s, name, job)))

    if task == "cp":
        s = next(s for s in c.systems if s["role"] != "fragment")
        states, issue = fragment_states(c)
        if issue:
            raise ValueError(issue)
        deck(s, "complex", "SP", "复合物总能")
        for n, (group, (q, m)) in enumerate(zip(s["fragments"], states), 1):
            fragment = dict(s, atoms=members(s, group), charge=q, multiplicity=m)
            deck(fragment, f"fragment-{n}", "SP", f"冻结片段 {n} 自身基组能")
        deck(s, "cp", f"Counterpoise={len(states)}", "复合物与虚基函数的反平衡校正", states=states)
        if p.get("three_body_manual") and len(states) == 3:
            # Seven subsystem energies in one basis: use the main trimer SP
            # plus these six optional ghost calculations at frozen positions.
            for active in ("A", "B", "C", "AB", "AC", "BC"):
                included = ["ABC".index(label) for label in active]
                ghosts = {
                    atom
                    for i, group in enumerate(s["fragments"])
                    if i not in included
                    for atom in group
                }
                subsystem = dict(s, charge=sum(states[i][0] for i in included), multiplicity=1)
                stem = s["id"] + "-three-body-" + active.lower()
                data = header(p, subsystem, stem, "SP") + molecule(subsystem, stem, ghosts=ghosts)
                label = f"三体项手动复核 · {active} 为实片段，其余为虚基中心"
                items.append((s["id"], stem + ".gjf", label, "gjf_manual", data))
    elif task == "solvation":
        for s in c.systems:
            deck(s, "gas", "SP", "气相单点", gas=True)
            deck(s, "solution", "SP", p["continuum"] + " 溶液单点")
    elif task in ("ts", "qst2"):
        for s in c.systems:
            if s["role"] != "ts":
                deck(s, "minimum", "Opt=Tight Freq", "端点优化与极小值验证")
        if task == "ts":
            s = next(s for s in c.systems if s["role"] == "ts")
            deck(s, "ts", "Opt=(TS,CalcFC,Tight) Freq", "过渡态定位与频率")
        else:
            r = next(s for s in c.systems if s["role"] == "reactant")
            product = next(s for s in c.systems if s["role"] == "product")
            deck(
                r,
                "qst2",
                "Opt=(QST2,Tight) Freq",
                "以原始两端几何插值，核验原子映射后使用",
                second=product,
            )
    else:
        keyword, label = {
            "opt": ("Opt=Tight Freq", "几何优化及同级频率"),
            "raman": ("Opt=Tight Freq=Raman", "几何优化、红外和拉曼"),
            "td": ("TD=(Singlets,NStates=10)", "垂直激发与振子强度"),
            "nmr": ("NMR=GIAO", "核磁屏蔽张量"),
            "population": ("Pop=Full", "单点与轨道布居"),
            "nbo": ("Pop=NBO", "内置 NBO 3 自然键轨道分析"),
            "polar": ("Polar", "静态极化率与偶极矩"),
            "sp": ("SP", "固定几何单点"),
        }[task]
        for s in c.systems:
            deck(s, task, keyword, label)
    return save(out_dir, items, p)


def write_periodic_inputs(project: dict, plan: dict, out_dir: Path) -> dict:
    c, p = selected(project, plan, "cp2k")
    items = [
        (
            s["id"],
            s["id"] + "-" + p["id"] + ".inp",
            "CP2K 晶胞能量与力",
            "inp",
            cp2k_text(s, p["id"] == "cp2k-pbe-d3"),
        )
        for s in c.systems
    ]
    return save(out_dir, items, p)
