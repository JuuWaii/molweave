# 构象筛查、多帧 XYZ 统计、单点对照、局部松弛与振型分析

复用项目的 Python 3.11/3.12、RDKit、NumPy、Pillow 和 visual 画布及文件输出器。构象筛查、结构统计、批次与松弛预览、已存振型的回读和导出可在便携版离线使用。单独安装依赖用 `python -m pip install -r molweave/ensemble/requirements.txt`。本模块不联网，不探测或启动外部模拟器。气相与 ALPB 配对、批量单点、局部松弛和谐振频率实算由[计算模块](../compute/README.md)在用户逐次授权后调用已配置的 tblite。

## 接入

- `rdkit_ready(system) -> bool` 仅检查单个原始体系，不嵌入、不优化、不启动进程。科学岗另核对单体系、已准备几何和无溶剂条件。
- `run_calculation(project, plan, out_dir, *, engine="rdkit", inputs=[], timeout=300)` 调用时须显式传空列表。仅接受已选且可运行的 `rdkit-conformers` 和 `s1`，核对方法、基组标注、键表、原子、电子态与立体化学。Lead 逐次核对用户授权。仅在执行时以当前 Python 隔离运行包内 `_sample.py`，标准输入传 SMILES，超时限 1–300 秒。请将此文件随包分发。
- `analyze_trajectory(project, plan, out_dir, *, system_id="s1", text=..., measurements=None)` 需要已选方案和对应结构，允许仅规划方案。统计不启动进程。工作台在同一目录另存原文 `trajectory.xyz`。
- 上述计算与统计入口均返回 `{files, figures, results, warnings}`，适合直接交给 `Bundle.collect`。使用已创建的独立目录，文件独占创建。图已含 PNG、SVG 和定量解读，无需再调用 `visual.render_results`。上层记录来源及运行编号。

## 筛查口径

限 512 字符、单一连通有机 SMILES，电荷 0、多重度 1，不含带形式电荷的原子、自由基、同位素、原子映射或片段分组。支持含 C 的 H/C/N/O/F/P/S/Cl/Br/I 组合，须有 MMFF94s 参数。上限 40 个重原子、加氢后 96 原子、10 个 RDKit 可旋转键。检查 [RDKit 可识别的四面体和双键立体化学](https://www.rdkit.org/docs/RDKit_Book.html#stereochemistry)，排除碳累积双键。轴手性等其他类型不能保证被识别。

[ETKDGv3](https://www.rdkit.org/docs/source/rdkit.Chem.rdDistGeom.html) 单线程、种子 1729，目标 24 个，每个最多 30 次嵌入尝试。从 SMILES 重新加氢采样。每个最多 500 步 [MMFF94s 最小化](https://www.rdkit.org/docs/source/rdkit.Chem.rdForceFieldHelpers.html)，仅接受收敛码 0、坐标和势能有限、从三维反推的立体化学一致的项。无有效构象抛出错误，未全部通过标为 partial。按势能升序与已有代表依次比对，固定重原子编号，等权对齐 RMSD ≤ 0.35 Å 且相差 ≤ 0.10 kcal/mol 时归并。可能合并仅氢取向不同的构象或保留对称等价项。势能只供初筛，不能判定全局最低、自由能、布居或速率。

输出代表构象 SDF、多帧 XYZ、最低势能 XYZ、代表表和逐项审计 CSV。代表序号从 1 开始，原始 RDKit ID 从 0 开始。可用时取首个两侧有重原子邻居、两端非 sp 的非环单键，各取编号最小的重原子邻居定义二面角。图中至多显示 5 个代表的二面角示意。

## 气相与 ALPB 配对单点

`compare_alpb(project, plan, out_dir, *, results)` 只接收已选 `xtb-alpb` 方案和本次依次生成的气相、ALPB 两条记录。限一个已准备的 2–256 原子非周期闭壳层单重态体系，须明确指定一种支持的介质。工作台核验输入、日志和原始数值。本模块再核对坐标、原子顺序、电荷、电子态、单位、数值设置与两侧收敛记录。两次独立计算共享同一几何和取向、同一总时限。ALPB 使用 `gsolv` 约定，300 K 只用于电子占据。

- `s1-xtb-alpb-comparison.csv` 逐行列出气相、ALPB 的状态、总能（Eh）、最大原子力（Eh/bohr）和序号。仅完整配对时，在 ALPB 行给出**ALPB 减气相**的总能差（Eh、kJ/mol）。负值表示该构型的 ALPB 模型总能较低。
- `s1-xtb-alpb-atoms.csv` 按输入顺序从 1 编号，给出两侧部分电荷（e）、三维力及模长（Eh/bohr）。力等于能量的负梯度。变化量同样取 ALPB 减气相，`norm_delta_force_eh_bohr` 先逐分量相减再取模，能反映等模长力的方向变化。
- 完整成功时另出两组同名 PNG、SVG。能量图以零差值为中心。逐原子图分别按电荷变化绝对值、力矢量变化模长各列最多 8 个原子，左右两列的原子顺序可能不同。任一侧失败则只出两份 CSV，失败侧数值及全部差值留空。来源或单位矛盾时拒绝导出。

两侧均未重新优化。模型对整体取向可能有小幅数值依赖，避免过度解读末位变化。该差值不能直接给出实验溶剂化自由能、溶解度、结合能或反应机理。部分电荷依赖模型，不能据此指定氧化态。

## 批量 GFN2-xTB 单点

1. 在已就绪的 `xtb-gfn2` 方案提供同一体系的 2–8 帧四列 XYZ，或在 `rdkit-conformers` 方案选一轮筛查已有的代表构象。可用内置聚醚锂示例的三帧人工初猜试用第一种方式。每帧 2–256 原子，合计不超过 1024 个，限单体系、明确总电荷、闭壳层单重态、气相或给定的非周期有限簇。
2. `prepare_xtb_frames(project, *, text, source="xyz", indices=None)` 调用 `chemistry.batch_xtb_plan` 复核准入，返回 `frames, indices, frame_count, available_count, atom_count, warnings`。XYZ 限 100 万字符，每帧须含原子数和注释行。坐标为 Å，绝对值小于 100000，任意两原子距离至少 0.50 Å。检查元素和顺序，拒绝明确的电子态冲突、非 Å 单位或周期注释，重新生成固定标题。坐标按双精度浮点往返，不对齐、不重排。同元素互换、未声明的边界、电子态与成键变化仍须人工核实。
3. `source="rdkit"` 时，服务端按项目、方案、运行编号和文件摘要读取该轮的 `s1-conformers.xyz`。新记录用 `representative_count`，旧记录可读 `values` 中“代表构象数”。仅使用校验通过的代表，原采样部分完成时保留提示。最多读取 24 个代表。`indices` 从 1 开始且互异，按指定顺序取 2–8 个，省略时提示并默认取前 8 个或全部可用代表。普通 XYZ 不传 `indices`。例如 `[3, 1, 2]` 的批次第 2 帧对应原代表 1。仅复用几何，MMFF94s 势能不参与 xTB 能量差。
4. 授权后由 `compute.run_xtb_batch` 串行实算。`compare_xtb(project, plan, out_dir, *, frames, results, indices, source)` 使用同一子计划和独立空目录，核对本批帧号、坐标和摘要、方法、电荷、自旋、温度、收敛、力和梯度。返回 `{files, figures, results, warnings}`，仅一条 `engine="xtb-batch"` 汇总。逐帧原始记录另由上层留存。

`s1-xtb-batch.csv` 按输入顺序保留来源序号、规范帧 SHA-256、状态、总能、最大原子力及原子编号、全部 3N 个力分量的均方根。力按负梯度取值，最大力为各原子力矢量模长的最大值。任何缺帧、失败、重复或核对不通过时，只有状态与诊断表，成功帧保留原始数值，整批相对能和名次空缺。

全批通过时按 `(Eᵢ − min E) × 2625.49964` 换算相对能（kJ/mol），内部采用 [NIST CODATA 2022](https://physics.nist.gov/cuu/Constants/Table/allascii.txt) 的 Hartree 焦耳值乘阿伏伽德罗常数再除以 1000。表中 `energy_rank` 仅按数值排序。`closest_gap_kj_mol` 给出与其他帧最小能差，`close_pair_le_1_kj_mol=1` 提醒复核相差不超过 1 kJ/mol 的帧。此阈值仅用于提示，无法估算方法误差或判定稳定性。另导出相对能与力的 PNG/SVG 图、`s1-xtb-batch-lowest.xyz`、正交双视图及几何测量表。精确并列时导出首个同能帧。最低帧仅限所选固定输入几何，未经 xTB 优化或频率验证，不能据此推断全局最低点、自由能、布居或速率。

## 两片段刚性距离序列

在工作台选择“水二聚体距离序列”和 `xtb-gfn2`。保留示例分组 `[[1,2,3],[4,5,6]]`，用 O1 和 O4 为锚，2.6–3.8 Å 取 7 点。预览时核对每帧相对取向、锚距和近接触，再单独确认本批实算。

模块调用 `prepare_distance_frames(project, *, scan)` 只读取当下项目，不运行计算。水例参数如下。

```json
{"anchor_a":1,"anchor_b":4,"start_angstrom":2.6,"stop_angstrom":3.8,"count":7}
```

- 先由 `chemistry.distance_xtb_plan` 复核。只接受已准备的一份普通、非周期、气相总单重态 XYZ。显式两组须非空、互斥且完整覆盖全部原子。锚按全体系从 1 编号，A 属于片段 1，B 属于片段 2。要求 1.0 ≤ 起点 < 终点 ≤ 20.0 Å，含端点等距取 3–8 帧，步长至少 0.01 Å。沿用每帧 2–256 个原子、总计至多 1024 个原子位置、工作台 600 秒时限。
- 保持片段 1 不动。令原始 A→B 单位向量为 **u**，原锚距为 d₀。目标锚距 d 的帧中，将片段 2 的每个原子从原始坐标平移 (d − d₀)**u**。不旋转、不重排、不累积前一帧位移。逐帧检查碰撞、疑似跨片段切键与实测锚距。筛查仅依据距离与元素，须自行确认非共价分组及各点电子态合理。锚距不一定等于最近接触距离。
- 返回常规批次字段及 `initial_distance_angstrom` 和 `distances_angstrom`。服务端用 `source="distance"`，将同一 `scan` 传入 `compute.run_xtb_batch` 和 `compare_xtb`。不接受替换 XYZ、代表序号或另一批次的来源编号。轨迹为归档的 `input/frames.xyz`，原始结构为 `input/original.xyz`。结果记录包含 `scan`、原文 SHA-256、原锚距和逐帧实测距离。CSV 增加 `anchor_a`、`anchor_b`、`distance_angstrom`。旧批次字段保持不变。
- 图上横轴为从实际 XYZ 坐标测量的锚距（Å），数值标签显示四位小数，虚线仅连接相邻采样点。相对能以本轮最低复合物总电子能为零，最大原子力取各原子三维力矢量模长的最大值。沿锚轴的片段合力另需投影求和。任一帧失败时保留各点实测距离和可核验的单点数据，不出排名、相对能、整批图或最低帧。
- 离散点仅用于比较固定取向下的复合物总能。未推断各片段电荷，未计算孤立片段、结合能、反平衡校正或自由能。不可将最远点当作无限远参考，不能据此确定平衡距离、极小值、反应路径或势垒。完整成功批次可另选一帧松弛，回读时从原几何重建全批并核对坐标摘要和实测锚距。松弛将解除刚性条件，允许所有原子移动。

## GFN2-xTB 气相局部松弛

`prepare_relaxation(project, *, source, batch=None, text=None, frame_index=None, relaxed=None)` 复核当前方案、原子顺序、坐标与电子态，限单个非周期的有限单重态体系。返回 `xyz`、`atom_count`、`source_index` 和 `warnings`，不执行计算。上层按所选级别预览、核对预算并取得本次授权。

| 松弛级别 | 原子数 | 接受移动上限（默认） | tblite accuracy | 最大原子力上限（Eh/bohr） |
| --- | --- | --- | --- | --- |
| 标准 `standard` | 2–96 | 1–120（80） | 0.1 | 0.0005 |
| 精细 `tight` | 2–32 | 1–240（200） | 0.0001 | 0.00001 |

电子评估预算为所选移动上限的两倍加一，包含起点和回溯试探。工作台每次限时 600 秒。0.4 和 0.5 记录若同时缺少 `precision`、`accuracy`，只按标准参数复核。不能据步数、力值或标签单独认定级别。

- `source="structure"` 从已选择 `xtb-gfn2` 的原结构取坐标，不接收其他起点参数。
- `source="batch"` 由上层核验项目、批次和来源文件归属及摘要，传入完整成功的批次结果 `batch`、归档 `input/frames.xyz` 的原样 UTF-8 文本，以及从 1 开始的批次帧号 `frame_index`。本模块再验证整批及每帧摘要、结构、顺序与能量一致性。原代表 3、1、2 按此顺序计算时，选批次第 1 帧会返回 `source_index=3`。只复用几何，起点能量与力重新计算。
- `source="relaxed"` 仅用于从已收敛的标准末态精修。传入同一项目与主方案的标准结果行 `relaxed`，并将上层验真的 `analysis/relaxed.xyz` 原文作为 `text`。本模块核对来源、电子态、历史、起止摘要与末态坐标。无需再传批次或帧号，返回 `source_index=None`。精细结果、未收敛点和嵌套续算均不可作为该入口的来源。

`summarize_relaxation(project, plan, out_dir, *, xyz, result)` 接收 `chemistry.relax_xtb_plan` 子计划、独立空目录、授权起点和计算模块的单条原始记录。返回 `{files, figures, results, warnings}`，上层另存逐原子力和完整记录。步 0 是实际初始评估，之后只计 L-BFGS 已接受的移动，评估总数另含回溯试探。步号没有物理时间含义。

- `trajectory.csv` 逐点给出总能（Eh）、相对本轮起点能差（kJ/mol）、最大原子力及其序号、3N 个力分量的均方根（Eh/bohr）、对齐 RMSD、示踪距离及变化（Å）和对应 XYZ 的 SHA-256。原子从 1 编号。表末追加 `precision`、`accuracy`、`max_steps`、`max_evaluations` 和本轮总评估次数 `evaluations`。精修时重新计算步 0 的能量与力，避免混用两轮不同精度的能量基准。
- `initial.xyz`、`trajectory.xyz` 和末点均保留原坐标。只有电子与几何均收敛、最大逐原子力矢量模长不超过所选阈值时才生成 `relaxed.xyz`。未收敛时 `last.xyz` 和结果中的末次数值仅供诊断。仅有起点时保留单点，初始评估失败时仅有输入、空表头和状态说明，数值缺项为 null。多点时可在 VMD 手动加载同目录的 `s1-relaxation.tcl`，仅查看原子。
- `s1-relaxation` 的 PNG/SVG 显示所有已接受点，横轴含步 0。橙色虚线为该级别最大原子力阈值。多点且所有力值均为正、最大力超过最小力与阈值中较小者的 20 倍时，力轴采用标明 log10 的对数刻度，其余采用线性刻度。
- `s1-relaxation-geometry` 的 PNG/SVG 用同一标尺对照首尾几何。全原子等权 Kabsch 刚体对齐至起点，排除镜像。示踪距离优先在起点 3.5 Å 内涉及 Li、Na、K、Mg、Ca 的非氢对中选首尾变化最大者，再依次考虑其他非氢近邻、任意近邻和最近对。变化小于 10⁻¹⁰ Å 时选该组最近对。固定该对贯穿整段，不能据此判定成键。未经频率核验，不能确认极小值、全局稳定性或自由能。

## GFN2-xTB 频率与振型

从已收敛的标准或精细气相松弛记录进入。限 2–32 个原子的非周期单重态体系。频率计算独立核对中心最大原子力，上限始终为 0.0005 Eh/bohr。来源的松弛阈值另行记录。三个入口的 `plan` 均为 `chemistry.frequency_xtb_plan(project)`，`xyz` 是该轮松弛末点的精确原文，`result` 是计算模块的单条完整原始记录。服务端负责来源归属、文件摘要与计算回放。本模块复核中心几何、力阈值、评估次数、原子质量、线性判定、平移和转动投影、质量加权正交性、振型归一化与波数排序。模式和原子均从 1 编号。

- `summarize_frequencies(project, plan, out_dir, *, xyz, result)` 返回 `{files, figures, warnings, results}`。主项目保存 `modes.csv`、`mode-vectors.csv`、`s1-frequencies.png/.svg` 与 `s1-frequencies-status.txt`。方向表包含每个模式的全部原子、质量（u）、中心坐标（Å）和最大原子模长归一到 1 的无量纲笛卡尔向量。摘要去掉向量。失败仅出诊断，模式计数为 null。
- `render_frequency_mode(project, plan, out_dir, *, xyz, result, mode_index)` 只为所选模式生成 `mode.xyz`、`mode.vmd`、`s1-mode.csv`、`s1-mode.png/.svg` 与 `s1-mode-info.txt`。在独立 VMD 会话中手动 `source mode.vmd`，以中心帧打开，按播放往返查看。21 帧按同一方向等距插值，VMD 帧号 0、10、20 分别对应负端、中心、正端。箭头是正相位的正交投影，另行缩放。完整方向及两端位移以 CSV 的输入坐标轴为准。
- `displace_frequency_mode(project, plan, *, xyz, result, mode_index, sign)` 返回规范单帧 XYZ。整数符号 `-1` 或 `+1` 分别得到中心坐标减去或加上 0.10 Å 乘以原振型方向，与所选模式两个端点逐字节相同。位移不改变质心和原子序号，检查间距不低于 0.50 Å。相位可整体翻转，负波数不改变正负方向。示意幅度独立于差分步长，不代表温度、时间或反应方向。下游计算需另行核对草稿并授权。

主步长 0.005 Å，对照步长 0.010 Å。负波数表示虚频。主波数绝对值小于 100 cm⁻¹ 记为低频，计数可与负频重叠。两组各自按有符号波数升序对照，简并与换序时不保证振型一一对应。任一组低频、含零或两组异号，或绝对差大于 `max(5 cm⁻¹, 0.01 × |主波数|)` 时标记复核。步长差不能作为统计置信区间。没有红外与拉曼强度。需结合振型、残余力和其他独立证据判断驻点性质。

## 导入统计

普通分子、非周期聚合物或材料。输入为 UTF-8 四列 XYZ，坐标单位 Å，帧间原子数、顺序和元素须与准备结构一致。每帧保留一行注释，可空。上限 16 MiB、2–2000 帧、每帧 2–20000 原子、累计 25 万行坐标。请先展开周期边界并核实编号。同元素互换、隐含周期条件和实际时间间隔无法从普通 XYZ 确认。

全原子等权 Kabsch 对齐到第一帧，排除镜像。按几何中心计算回转半径，按对齐后各原子的平均位置计算 RMSF，所有帧等权。低于 10⁻¹⁰ Å 的偏差按数值噪声处理。输出逐帧及逐原子 CSV、对齐轨迹和最接近平均构型的实有帧。未执行 MD 或平衡检验。

两个入口均生成可手工 `source` 的 VMD Tcl 脚本，解压后保持与 XYZ 同目录。[VMD XYZ](https://www.ks.uiuc.edu/Research/vmd/plugins/molfile/xyzplugin.html) 读取标准原文，带 BOM、非 ASCII 注释、D 指数等情况改读对齐坐标。轨迹仅显示原子，不猜键。VMD 帧号和 index 从 0 开始。

### 可选的逐帧原子测量

省略 `measurements` 或传入 `[]` 保留原统计和文件。最多选择 6 项，原子按每帧 XYZ 坐标行**从 1 编号**。同一项内的编号互异，完全反序视为同一项。各项可共用原子。以下选择适用于内置水二聚体四帧手工位移示例。

```json
[{"atoms":[1,4]},{"atoms":[2,1,3]},{"atoms":[3,1,4,5]}]
```

| 选择 | 几何量 | 示例读数 |
| --- | --- | --- |
| O1–O4 | 两点距离 | 2.90、2.98、3.10、3.22 Å，均值 3.05 Å |
| H2–O1–H3 | 以中间的 O1 为顶点，范围 0° 至 180° | 四帧均约 104.46° |
| H3–O1–O4–H5 | 沿 O1→O4 正轴的有符号二面角 | 四帧均为 0°，两端共面同侧 |

各量直接取自对齐前的原始帧，不按元素或键表推断连接。夹角两边方向明确时，0° 和 180° 均有效。二面角 ABCD 以 B→C 为单位正轴 **u**，将 BA、CD 投影到垂直于该轴的平面得到 **v**、**w**，按右手规则取 `atan2(u·(v×w), v·w)` 并转换为度。恰为 −180° 时记作等价的 +180°。相邻读数从 +179° 到 −179° 只跨过角度边界，无法从这两帧断定实际旋转路径。

角边或二面角相邻边长不超过 10⁻⁸ Å 时，其方向按未定义处理。二面角任一端的投影长度不超过 10⁻⁸ Å，或投影与原边长度比不超过 10⁻⁸ 时，同样记为未定义。例如水例选 `[1,2,4,5]`，前三点共线，四帧二面角全部未定义。原有 XYZ 完全重合原子检查仍然适用。

- 非空测量在结果中增加 `frame_count` 和按请求顺序排列的 `measurements`。每项 `series` 与帧号逐一对应，未定义写 `null`。距离和夹角仅对有效帧取最小值、最大值及等权均值。全未定义项及所有二面角的三项统计均为 `null`。
- `{sid}-trajectory-measurements.csv` 按帧号、测量序号排列，均从 1 开始。未定义时 `value` 留空、`defined` 为 0。PNG 和 SVG 每张最多 3 项，第 2 张追加 `-2`。横轴是输入帧号，纵轴各自标度。橙色短线标出未定义帧。缺口和相邻二面角读数相差超过 180° 处断线。密集点的精确值请查 CSV。
- `measure_trajectory(project, plan, *, system_id, text, measurements)` 用同一套校验和算法复核原文，只返回测量行列表，不对齐、不绘图、不写文件。以上均为几何统计，不能判定成键、氢键占据、速率或自由能。

## 验证

运行 `python -m pytest tests/ensemble tests/core/test_workbench.py::test_rdkit_then_multiframe_analysis`。macOS arm64、Python 3.11、RDKit 2026.09.3 下通过丁烷实算和 SDF 复算、手性与双键回读、刚体运动及镜像、手工位移水二聚体、失败与上限、API 授权及 ZIP 集成测试。未在该岗位实测原生 Windows、Linux 或真实 VMD。

逐帧测量测试见 `tests/ensemble/test_measurements.py`。用 RDKit 独立几何函数核对 64 组四点坐标，另测镜像、刚体运动、退化阈值、正负角跨界、空值、CSV 顺序、图中断线、2000 帧和旧调用兼容。测试坐标只用于几何核对。

批次测试见 `tests/ensemble/test_batch.py`。数值故障测试使用合成数据。安装并配置独立 tblite 环境后，明确设置 `MOLWEAVE_TEST_XTB=1` 才运行两项真实批次测试，覆盖聚醚锂三帧与正丁烷原代表 3、1、2。两项均已在本机 macOS arm64 的 tblite 0.8.0 环境通过。

配对测试见 `tests/ensemble/test_alpb.py`。同一开关下实算聚醚锂与乙腈、水二聚体与水，逐原子核对导出电荷、负梯度和力矢量差，检查交换输入、日志或原始结果时拒绝回读。合成记录另测正负及零能差、单位缺失、失败和等模长力的方向变化。

松弛测试见 `tests/ensemble/test_relaxation.py`。同一实算开关下，已用四水合锂验证标准收敛及限制为 1 步时的未收敛输出，用线性二氧化碳验证精修续算。另在本机工作台核对聚醚锂 XYZ 批次和乱序丁烷代表批次的指定帧、续算、ZIP 及旧项目回读。四水合锂从原结构直接精修至 240 步时仍未收敛，导出 241 点供诊断。合成记录只用于检查字段、数值边界、状态和绘图。

距离序列测试见 `tests/ensemble/test_distance.py`。同一开关下实算水二聚体和聚醚锂并回放日志。另在工作台用普通 XYZ 独立复算水例 7 帧，核实能量与最大原子力一致。水例最低采样帧经标准松弛、精细续算和频率核验后仍有一个虚频。此结果只适用于本次初猜和计算条件。另在测试中将单帧电子迭代限制为一次，核实真实未收敛时禁止整批排名和松弛复用。

频率测试见 `tests/ensemble/test_frequencies.py`。同一开关下实算线性二氧化碳与四水合锂。另在本机工作台核对聚醚锂、单模 ZIP、正负草稿、重启后无引擎回读。Tcl 仅用本地模拟命令检查加载参数、元素和帧序，未实测 VMD 渲染。
