# MolWeave 结构与图像

Python 3.11/3.12。使用项目环境，或在项目根目录运行 `python -m pip install -r molweave/visual/requirements.txt`。只用 RDKit、NumPy、Pillow 和标准库。导入、制图和解析均离线，无需 GUI、外部字体或模拟软件。

## 接口

- `prepare_structure(system)` 依照 contract.md 返回可 JSON 序列化的 Structure。支持 xyz（含四列扩展 XYZ）、smiles、pdb、poscar 和受限 cif。文字体系由上层跳过。电荷或多重度未知时保留 null。校验电子数奇偶性和范围，不预测基态。SMILES 保留 `formal_charge`、`source` 和可用的 `sdf`。其他格式保留 `original` 原文。以 Å 写出规范 XYZ，保留坐标、顺序及已有晶胞。
- `render_structure(structure, out_dir)` 写双角度正交投影（孤立单原子一幅）、300 dpi PNG、SVG、坐标、原件或 SDF、测量 CSV 和 VMD 脚本。图像及分析使用从 1 起的行号，PDB 原序号另存。Figure.rotation 三行分别为屏幕右、上、朝向观察者的单位向量。球径示意，标尺适用于投影。定量值从三维坐标计算。
- `distance(structure, i, j)` 返回 Å，`angle(structure, i, j, k)` 返回以 j 为顶点的度数。`measure_geometry(structure)` 返回 distances、angles、hbond_candidates 和 warnings。氢键候选行依次为 D、H、A 序号，H···A、D···A 距离和 ∠DHA。几何筛选采用 N/O/F、2.5 Å、3.5 Å、120° 阈值，未判定受体可用性或成键。
- `render_results(project, plan, results, out_dir)` 结论图要求匹配方案且 status=success。partial 的 CP2K 仅当正常终止、SCF 收敛且历程条数匹配时生成带“记录不完整”标识的诊断图。有数据时提供输出坐标、频率及红外强度、拉曼活性、电子跃迁、Mulliken 电荷、各向同性核屏蔽、Alpha/Beta 前线轨道能级、冻结几何相互作用能、SCF 历程和原子力模。采用 compute 与 solid 的公开结果字段和单位，导出逐项 CSV。无强度时仅标频率位置，未展宽或缩放。外部日志的体系与方法仍需核对。
- Gaussian 外部对照默认关闭。按 v1.7 由导入层验证后，`rendering.comparison_plots` 传入独立副本，保留日志的实际方法与基组。绘图层复核正常终止、原子数和元素顺序、电荷、多重度及实测记录。原记录仍为 partial。PNG 与 SVG 顶栏印有英文对照标识和方法/基组，PNG 的 Title 与 SVG 的 title 写入“外部对照·非所选方案”。中文图题和图注由上层统一添加。同元素原子之间的映射、构象及研究条件仍需人工核对。
- 可选 Python 接口 `render_cube(text, out_dir, *, system_id="s1", quantity, slice_index=None)`。调用者必须显式指定 quantity 为 orbital 或 density，分别代表轨道振幅或总电子密度。单标量、bohr、正向轴对齐网格，最多 200 万体素且 XY ≤ 240×240。z 层号从 1 起，省略时取绝对值峰值所在首层。按原始网格绘制截面并导出 CSV，不猜测轨道编号或单位。v1.3 已接入 POST …/cube，Web 原文上限 16 MiB，由 Lead 保存原件，不计作本机实算。
- 所有出图函数接收已存在的独立目录，文件以独占方式创建，返回 `{files, figures, warnings}`。调用方汇总 Structure.warnings。校验错误抛 ValueError，不可用能力抛 RuntimeError。

## 从结果选择构型

`render_geometry(xyz, out_dir, *, geometry, renderer="local", executable=None, timeout=120)` 只接收工作台核验过的一帧。服务层按原运行编号回放归档，核实所属项目、方案、体系、收敛状态和所选坐标，逐次预览并授权。绘图层再检查单帧格式、注释、原子数、方法、能量单位、力阈值和 XYZ 的 SHA-256。该函数不读取项目输入几何，也不接受网格、外部脚本或文件引用。返回 `files`、`figures`、`warnings` 和 `analysis`。

- RDKit 按代表序号选取，编号从 1 开始。图中 MMFF94s 相对势能以同轮最低代表为零，单位为 kcal/mol。部分成功的筛查只展示核验通过的代表，图中标明 PARTIAL。不能据此认定全局最低、平衡布居或自由能。
- GFN2-xTB 使用已收敛的标准或精细松弛末帧。图中给出实际末步序号和气相总能（Eh），图注列出最大原子力和阈值（Eh/bohr）。即使松弛始于 RDKit 代表，出图仍需选择松弛运行号。达到力阈值不能单独确认极小值。
- 选择内置出图即可保存 `geometry.xyz`、`view.tcl`、`measurements.csv` 和两张带投影标尺的 300 dpi PNG。每张图标出来源、原运行编号和三维测量，PNG 元数据保留图题、解读及坐标摘要。CSV 中 i、j、k、l 对应 XYZ 的原子行号，从 1 开始。距离用 Å，夹角和二面角用度。第一组可定义二面角的四个相邻重原子按编号选取，正负号对应表内顺序。近邻连线只用于几何观察，不表明键级或可自由旋转。
- 将同一次导出的 `geometry.xyz` 和 `view.tcl` 保存在同一目录，在新的 VMD 会话中执行 `source view.tcl`。脚本按字节核对配套 XYZ，文件换行或坐标精度改变也会拒绝载入。VMD 的 index 从 0 开始。
- 每次明确选择并授权本机 PyMOL 或 VMD 后，分别增加两张光线追踪图或一张 TachyonInternal 图。外部图没有投影标尺，读数请用三维测量表。程序缺失、超时或返回无效图时，该次任务报错。可另选内置出图，重新预览并确认。原有输入构型和 PySCF 网格入口独立保留。

`python -m pytest tests/visual/test_selected.py` 用丁烷实算核对代表构象与二面角，并回放标准和精细 xTB 归档。仅在明确设置 `MOLWEAVE_TEST_PYMOL=1` 并配置本机 PyMOL 解释器时执行外部光线追踪测试。VMD 使用 Tcl 解释器和替代命令测试配套检查，渲染测试用模拟进程，未实测 VMD 引擎。

## CUBE 转 MRC

`molweave.visual.mrc.convert(data, quantity)` 只在内存中把一个正计数、正向轴对齐的单场 CUBE 转为小端 MRC2014，输出含数值原样的去注释 CUBE、同坐标系 XYZ 及读数。`quantity` 限 `density`、`orbital`、`difference`。单元长度按 N 个步长写入，样点从 ORIGIN 开始，按 X 最快排列。超过单轴位置误差上限、转 float32 后上溢、下溢或整场的数值变化丢失时拒绝。MRC 统计值按写入的数据计算。

`molweave.mrc_handoff` 负责项目证据、重新预览、单次下载和固定文本命令。首行 `set normalize_ccp4_maps, 0` 应先于 `load field.mrc, mw_map`。这里统一用橙正、蓝负，和下方原有渲染器的轨道配色有别。以数值符号为准。手工导入的场只交付文件，应用不将其交给外部进程。使用 `python -m pytest tests/visual/test_mrc.py tests/core/test_mrc_handoff.py` 可离线检查，无需安装 PyMOL。

### 工作台直接读图

`/api/mrc/view` 和 `/api/mrc/download` 从同一份经核对的源网格重建同一小端场及 XYZ。两端顺序用 `tests/core/test_mrc_view.py` 的非立方手算场交叉验证。MRC 从字节 1024 开始，零基索引为 `x + nx × (y + ny × z)`。格点位置取实际写入的首点加该轴索引乘 `CELLA / M`，不加半格。选层 CSV 使用原样点的单精度读数。三维图按每格六个四面体线性求交，正负分别绘制，面的位置受网格和阈值限制。表面与原子球的投影不证明成键。保存本层或双图不调用外部查看器。完整交接包仍需独立确认。

## 选配 PyMOL

管理员可将 `MOLWEAVE_PYMOL_PYTHON` 指向装有开源 PyMOL 和 NumPy 的本地 Python 绝对路径。应用不安装、不自动试跑。Lead 在每次授权后校验当前项目、方案、最近成功的同体系 PySCF 记录及文件哈希，调用 `run_pymol(structure, out_dir, *, executable, timeout=120, fields=None)`。fields 可含 density、orbital 对应的 Path，来源限同一轮的 `s1-pyscf-density.cube` 和 `s1-pyscf-homo.cube` 等。手工导入的场不可转交外部渲染。

模块核对 49³ 网格、边距、物理量、原子序号和坐标。固定 worker 以 `-I -B` 在临时目录执行，只接收重建数据。通过 Brick 明确指定首采样点和步长，读回核对坐标范围及数值。每个对象输出两个 300 dpi PNG 视角，孤立单原子结构一个。无场时仅画输入结构或 SMILES 初猜。JSON 附版本、视角、网格摘要和 SHA-256。需要可信本机解释器，隔离进程不等同于操作系统沙箱。

HOMO 默认 ±0.04 bohr^(-3/2)，密度默认 0.004 e/bohr³。若最大绝对值不及阈值，改用峰值的一半。仅绘制场跨越的阈值，每图注明实际取值。颜色代表相位或密度，不可用预览网格作精密积分。实测同轮水二聚体场的密度边界最大值为 0.00271756 e/bohr³，初版 0.002 等值面有截断。调整到 0.004 后边界样点均低于阈值。其他样品仍须独立检查边界。已在 macOS Apple silicon 以开源 PyMOL 3.2.0a 实测双场、仅 HOMO 及无场光线追踪。

## VMD

解压后保留同目录的 `s1.xyz` 与 `s1-view.tcl`，可在全新 VMD 会话中执行 `source s1-view.tcl`。编号为 VMD index + 1。内建图始终先行。管理员可配置 MOLWEAVE_VMD_EXE 为本机有许可的程序绝对路径。仅在上层逐次授权后调用 `run_vmd(structure, out_dir, *, executable, timeout=120)`。使用临时目录、精简环境、固定 Tcl 和 TachyonInternal，拒绝空白或异常 TGA。要求可信的本地程序，不提供操作系统沙箱。入口不会自动安装或启动 VMD。

## 适用边界

- 单帧、400 万字符、最多 2 万原子。SMILES 仅限可嵌入的普通元素、加氢后最多 160 原子。ETKDGv3 种子 1729，参数齐全时 UFF 松弛。O.O 为两组 OHH 手工初猜。多组分、配位及未覆盖元素请提供明确几何。初猜均未作量化优化。
- 80 个原子以内输出全部原子对，以上仅列候选连接。超过 400 原子不穷举角度或氢键候选，角度表最多 5000 项。超过 5000 原子以全部原子位置和晶胞概览。几何连线来自输入拓扑或距离启发式，不能确定化学键级。PDB 仅单模型定宽坐标，需先消解替代位置，不补氢或生物装配。
- POSCAR 支持 VASP 5+、Direct/Cartesian、选择动力学和比例，保留原件中的约束，不读速度。CIF 限单块、显式 P1、单行数据、完整占位分数坐标。其他空间群须先展开。cell 是 Å 行向量，pbc 逐轴保存。仅具备三轴周期且没有待展开对称操作时设置 periodic=true，以匹配当前 CP2K 三维模板。部分周期及非明确 P1 的 CRYST1 保留晶胞预览，仅供规划。输入结构图中的连接和常规测量不含跨胞镜像。
- “周期近邻”单独核对三维 POSCAR、显式 P1 CIF 和全周期扩展 XYZ 的输入晶胞。它按原编号、晶格平移和距离列出镜像，不能将镜像数量当作成键判断。详见[晶体的周期近邻](../../MANUAL.md#晶体的周期近邻)。
- 核对格式可参考 [RDKit](https://www.rdkit.org/docs/GettingStartedInPython.html)、[POSCAR](https://vasp.at/wiki/POSCAR)、[wwPDB](https://files.wwpdb.org/pub/pdb/doc/format_descriptions/Format_v33_A4.pdf)、[扩展 XYZ](https://docs.ase-lib.org/howtos_generated/howto_io/howto_opls.html)、[VMD](https://www.ks.uiuc.edu/Research/vmd/current/ug/node140.html) 和 [CUBE 格式说明](https://h5cube-spec.readthedocs.io/en/latest/cubeformat.html)。

## 验证

`python -m pytest tests/visual`。已在 macOS Apple silicon、Python 3.11 验证输入输出、图表数值、错误路径及 2 万原子合成网格。VMD 仅验证脚本和模拟进程链路，未启动真实 VMD。Windows 与 Linux 由集成环境复核。

另以自备 9 份 Gaussian 09 日志回放工作台导入。默认路径均未产生错配方案图，独立对照接受 8 份，拒绝 1 份未收敛记录。核对 43 组 PNG/SVG、文件摘要和光谱 CSV。原始日志不随模块分发。设定 `MOLWEAVE_TEST_G09_LOGS` 后可运行 `python -m pytest tests/core/test_workbench.py::test_public_log_as_independent_reference` 复核导入。

已离线回放周期岗 Linux CP2K 2025.1 两组晶体硅日志（首组缺力表，仅迭代诊断。复测组有力表）及计算岗 PySCF HF/STO-3G、PBE0/def2-SVP 的水与水二聚体结果。另核对公开 [Gaussian 16 数值样例](https://github.com/cclib/cclib/tree/master/data/Gaussian/basicGaussian16) 的 dvb_ir.out、dvb_raman.out、dvb_td.out。tests/visual/spectra.json 仅含后两者的制图数值，其原文件 SHA-256 依次为 fc97b8c179dbad721262be6077be893b13b785b36f8ae3493a1dd4b3d4bf18b9、c9255c92b829a4d2072ffca262be4dd9212f35a9c75d84c1fe8eb5969c166eef。另用 [Psi4 水分子参考网格](https://github.com/psi4/psi4/tree/master/tests/cubeprop) 的 Psi_a_5_1-B1.cube.ref、Dt.cube.ref 核对截面。单元测试中构造的示例数组只用于验证图形与算术。
