# MolWeave · 分子计算与日志

从 `molweave.compute` 导入以下接口。模块加载、能力查询和日志解析均不启动程序或联网。由工作台在**每次执行前**核对用户同意和选定方案。

[配位与自旋准备单](../../MANUAL.md#配位与自旋准备单)仅复核几何与两个候选态。`molweave.metal_spin.inspect(store, project)` 复读原件，`prepare(structure, selection)` 核对电子分配和夹角。仅满足[六水合铁两态试算](../../MANUAL.md#六水合铁的两态垂直试算)的金属 DFT 规划可另行确认执行，不接受用户程序、外部结果或准备包作为执行凭据。

- `capabilities()` 只检查管理员配置的可执行文件。available 不保证许可、动态库和 Python 包可用。
- `write_xtb_inputs(project, plan, out_dir)` 在选择就绪的 `xtb-gfn2` 后导出 XYZ、复算参数 JSON 和说明，返回 files、warnings。此操作无需安装引擎。
- `write_alpb_inputs(project, plan, out_dir)` 为已选的 `xtb-alpb` 方案导出两个独立输入，返回 files、warnings，不启动或探测计算程序。
- `run_xtb_alpb(project, plan, out_dir, *, timeout=600)` 在单独预览和授权后运行配对，返回 files、results、warnings。results 固定按气相、ALPB 排列。各自的 status 反映成功或失败。
- `verify_xtb_alpb(project, plan, *, results, jobs, logs, raw_outputs)` 仅离线复核完整成功配对。通过时返回 None，不通过时抛出 ValueError。
- `run_xtb_batch(project, plan, out_dir, *, frames, timeout=600, scan=None)` 对已预览并获本批授权的几何逐帧执行 GFN2-xTB。返回 files、results、warnings。每个结果的 frame_index 从 1 开始，按本批输入次序排列。仅刚性两片段距离序列传入 scan。
- `torsion_options(project, plan, source)` 列出单个已核验 RDKit 代表的候选重原子序列、原始角度、固定侧和转动侧。无候选时返回空列表。
- `torsion_frames(project, plan, source, atoms)` 生成全部 12 个刚性扭转点。每点含位置、目标角、实测角、XYZ 原文与摘要、固定输入 JSON 文本。两项预览接口均不需要安装 tblite。
- `run_torsion_point(project, plan, source, atoms, position, *, timeout=60, cancelled=None)` 对本批授权的一个角度做隔离单点。成功返回 `result.json` 和 `output.log` 两项 bytes，失败、超时或取消抛 RuntimeError。
- `verify_torsion_point(project, plan, source, atoms, position, files)` 从原代表重建输入并对照原始单点结果和日志。离线返回 status、energy_eh、xtb_version、message。输入或证据不符抛 ValueError。
- `verify_xtb_distance(project, plan, *, frames, scan, results, jobs, logs, raw_outputs)` 离线重建距离序列，逐帧复核成功批次，不启动计算。通过时返回 None，缺失、不完整或记录不一致时抛出 ValueError。
- `run_xtb_relaxation(project, plan, out_dir, *, xyz, max_steps=80, max_evaluations=161, timeout=600, precision="standard")` 对另行确认的一个起点做气相局部松弛。返回 files、warnings 和仅含一条完整轨迹记录的 results。
- `run_xtb_frequencies(project, plan, out_dir, *, xyz, max_evaluations, timeout=600)` 对已核验的松弛末态做双步长数值谐振分析，返回 files、warnings 和含一条完整记录的 results。需单独预览与授权。
- `verify_xtb_relaxation(project, plan, *, xyz, result, job, log)` 和 `verify_xtb_frequencies(project, plan, *, xyz, result, job, log, hessian)` 仅离线复核成功记录。前者的 xyz 是松弛起点，后者是松弛末点。传当前子方案、完整原始结果字典及保留原换行的 UTF-8 文件原文，成功返回 None，复核失败抛 ValueError。工作台另查原文件归属、摘要、授权与运行编号。
- `run_calculation(project, plan, out_dir, *, engine, inputs, timeout=300)` 只接受当前体系重新核对过的就绪方案。输出到新建空目录，返回 results、files、warnings。程序失败也保留可用日志和失败原因。
- `conformer_pbe0_input(project, plan, frame)` 从已核对的 RDKit 代表重建单帧固定输入，返回 JSON 的 UTF-8 bytes。预览无需 PySCF。
- `run_conformer_pbe0(project, plan, frame, *, timeout=300, cancelled=None)` 每次只算一帧。成功返回 `result.json` 和 `output.log` 两项 bytes，执行异常、未收敛、取消或超时抛 RuntimeError，无可采纳的能量。
- `verify_conformer_pbe0(project, plan, frame, files)` 用同一帧的两项原始 bytes 离线复核，返回 status、energy_eh、cycles、pyscf_version、message。输入或记录不符抛 ValueError。该步骤不启动引擎。
- `gaussian_conformer_inputs(project, plan, frames, *, batch_id)` 为经工作台核对的同批代表生成固定 Gaussian 09 单点与 VMD 多帧文件，返回 route、titles、files。仅生成内存中的文件名与 bytes 映射。
- `check_gaussian_conformers(project, plan, frames, logs, *, batch_id)` 读取同批全部原始日志 bytes 列表，按题行匹配并按所选代表次序返回每帧能量、轮数、文件序号、摘要、修订版、最大坐标分量误差与 evidence。任一不符即抛 ValueError。
- `verify_gaussian_conformers(project, plan, frames, evidence, *, batch_id)` 以原顺序的一组结构化节选重建并核对上述结果。三个接口都不启动 Gaussian、VMD、PySCF 或 Tcl。
- `verify_density_difference(project, plan, *, system_id, files, line=None)` 用同次水簇或 Li⁺ 两片段作业的文件名至原始 bytes 映射离线复核，返回 `values`（NumPy float64，X/Y/Z）、`origin_bohr`、`step_bohr`、`bohr_angstrom`。传入原子对 `line=(a, b)` 时额外返回 `line_values`（NumPy float64，形状 `(201,)`，单位 e/bohr³）。不导入或启动 PySCF。资料缺失、错配或数值不符时抛 ValueError。主程序另核对项目、授权、运行记录和文件归属。
- `li_cp_input(project, plan)` 为单独选定的 `li-cp-pbe0-svp` 重建含两个参考态、原子编号和网格规格的输入 bytes。预览不启动引擎。
- `li_pbe0_input(project, plan)` 仅为已选的 `li-pbe0-svp` 重建一份规范输入，返回 bytes。预览和归档无需启动 PySCF。
- `verify_li_pbe0(project, plan, *, job, raw, log)` 用三个原始文件的 bytes 离线复核，返回规范成功记录。主程序另核对项目归属、运行编号、授权与 Cube 字节。复核失败抛 ValueError。
- `parse_gaussian_log(text, *, system_id="s1")` 只读日志文本。工作台上限 10 MiB，模块上限 16 MiB、64 步。多步日志以 steps 分开记录，顶层仅汇总末步。evidence_lines 从 1 起算。success 表示已识别记录通过检查，外部导入仍需核对体系、方法、基组和物理意义。

## 六水合铁的两态垂直试算

`metal_pair` 从旧准备单的已核坐标和选态重建一次性请求。`_metal_worker` 由指定 Python 以 `-I -B -u` 在临时目录运行，先 RKS 后 UKS，禁止检查点重启。每态检查 PySCF 2.15.0 下的球谐基与辅助基壳层、按元素的收缩系数和指数（九位有效数字指纹）、坐标顺序、实际电子数和收敛。单一 `job.json` 记录全精度坐标与全部受控设置。`done.json` 记录依赖版本、网格点数、SCF 回调、最终数值和占据。`output.log` 保留受控的原生打印行、输入与逐态摘要及允许的诊断类别，不收录路径或完整标准错误流。

`_metal_pair.verify` 无需引擎。读回小端 float64 占据轨道系数与 AO 重叠 S，逐自旋核对 CᵀSC、占据和密度迹。单行列式的 ⟨S²⟩ 由目标 S(S+1) 加 Nβ 减去 α、β 占据轨道交叉重叠矩阵元素的模平方和复算。核对核排斥、单电子、库仑和泛函分量之和以及原生收敛输出，区分回调与额外对角化。用 Eh 终值计算五重态减单重态。与登记或原始 XYZ 冲突时不返回差值。此检查不能证明日志作者，也不判断波函数稳定性。

`metal_compare.review` 使用上述同一重放器重读同一项目的一份或两份成功记录。双份固定按 PBE、PBE0 排列，核对同一原件与逐态网格、依赖版本及 AO 重叠后再求 Δ(PBE0) − Δ(PBE)。单独授权的[离线复核包](../../MANUAL.md#复核与交付垂直自旋差)附计算坐标、SCF 轨迹、占据和标量诊断。原始日志、矩阵和运行身份留在本机。

## 同一文字问题的气相单点

`sibling_energy` 先按 `model_origin` 区分来源，再复用 `frame_energies.replay_point` 复核选定的本机单点。仅限单体系补出的中性单重态 XYZ，RKS PBE0/def2-SVP、网格 3，固定几何。按每次归档的作业、结果、日志和 49³ 体数据几何核验，同版本组合才比较。不启动计算。手选参照，按电子能原值求差，1 Eh 按 2625.49964 kJ/mol 换算。选项及本机标识不写入普通报告。

`sibling_geometry.measure` 读取上述同一批原件坐标，复用 `ensemble._measurements` 的距离、夹角和二面角。新增 `height` 用 X 到有序三角形 ABC 的有向距离。以各 XYZ 数值的往返十进制表示计算标量三重积和两倍面积。用最长边和次长边同时检查最短高和最小角正弦。原件无效时拒绝，方向退化时保留行号与原因。仅按有效几何量绘制独立散点。`sibling_energy_files.archive` 重用原表格和摘要合同，详见[几何横轴](../../MANUAL.md#同源模型的几何横轴)。

## 本地配置

### GFN2-xTB 初筛

在兼容的 Linux x86-64 或 macOS 上，按 [tblite 0.8.0 安装包](https://pypi.org/project/tblite/0.8.0/#files) 选择独立的 Python 3.11 环境。

```sh
python3.11 -m venv .local/compute/.venv-tblite
.local/compute/.venv-tblite/bin/python -m pip install --only-binary=:all: -r molweave/compute/requirements-xtb.txt
export MOLWEAVE_XTB_PYTHON="$PWD/.local/compute/.venv-tblite/bin/python"
```

Windows x64 可用 [conda-forge 的 tblite-python](https://anaconda.org/conda-forge/tblite-python)。在支持 conda 的 PowerShell 中执行以下命令。保留整个环境及其 Library 目录。

```powershell
conda create -n mw-xtb -c conda-forge python=3.11 tblite-python=0.8.0
conda activate mw-xtb
$env:MOLWEAVE_XTB_PYTHON = (Get-Command python.exe).Source
conda deactivate
```

从继承该变量的终端启动工作台。管理员须指定可信的本地解释器绝对路径。默认不运行探测。打包时须保留 `_xtb_worker.py`、`_alpb_worker.py`、`_opt_worker.py` 和 `_freq_worker.py` 四份独立脚本。用户每次授权后，工作台调用对应的计算接口，单点为 `run_calculation(project, plan, out_dir, engine="xtb", inputs=[], timeout=300)`。所有计算在单独目录用固定脚本、隔离 Python 和单线程设置执行。不能传入外部文件、命令或可执行路径。请为选择方案和运行结果分别创建空目录。

### 单文件 Opt Freq

`_g09_combined.parse` 直接按完整 G09 原文的物理行划界，核对唯一的程序版本、两条可识别的路由、两次正常终止，以及中间唯一的内建 Link1 第 2 步。全件最多 4 MiB、100,000 个换行符，单行去首尾空白后至多 8,192 个字符。保留全件摘要和绝对行号，检查两段重复打印的结构及可见归档。不会给第二段补写版本行，也不改变独立入口的任务边界。

1. 首段须同时声明 [Opt](https://wild.life.nctu.edu.tw/~jsyu/compchem/g09/g09ur/k_opt.htm) 与 [Freq](https://wild.life.nctu.edu.tw/~jsyu/compchem/g09/g09ur/k_freq.htm)。复用常规优化的逐步核对，限无约束、气相闭壳层基态、受限 HF 或受支持的 DFT 与标准基组。首段可带 GFInput 和限定的 Pop 输出选项。须有明确的优化完成与驻点信息，排除末步重复取向。
2. 第二段须有检查点读取依据和 `Geom=AllCheck Guess=TCheck SCRF=Check GenChk`。仅这里允许此自动检查标记，明确溶剂或特殊路径仍拒绝。两段的理论级别、打印基组与角动量、显式 SCF 与积分设置、电荷、多重度和逐号元素须一致。按频率段的标准取向和默认质量核对所有 3N−5 或 3N−6 个振型及位移。若打印尾部驻点复查，仅核对其表和结束，不重计为优化。
3. 六位小数 Å 坐标每原子舍入界为 √3 × 0.5 × 10⁻⁶ Å。只作等权平移和正旋转，RMSD 上限 √3 × 10⁻⁶ Å，最大单原子残差和最大原子对距离差上限各 2√3 × 10⁻⁶ Å，另各留 10⁻¹⁰ Å 数值余量。SCF 以打印十进制比较，各至少六位小数，允许绝对差 10⁻⁸ Eh 加两处打印末位各一半。此界限只用于筛查同一几何的重复读数，不是计算误差估计。
4. 复用热化学打印值及未缩放气相 RRHO 对账。缺项、虚频或不自洽时不展示热化学数值。全程仅复核文本可见部分，不能证明来源、所有未打印设置或极小值。

### 核对 Gaussian 09 热化学

`_g09_thermo.parse(raw)` 复用 `_g09_pair` 的完整频率作业核查，包括频率表、标准取向、电子态、SCF 和出现的作业归档。仅接收原有受限 HF、DFT 气相单重态子集。`_g09_thermo_table` 识别单一热化学表，区分后续配分函数同名行，并只保留允许公开的字段。`_g09_thermo_balance` 用十进制原数与末位半单位核对四次 SCF 加法、校正与总量的热力学关系、热能与四分项和，不按表观接近程度放行。检查数值相容性，无法证明作业真实运行。

`_g09_rrho` 独立按[Gaussian 热化学说明](https://gaussian.com/wp-content/uploads/dl/thermo.pdf)和[理想气体热量计算公式](https://pyscf.org/_modules/pyscf/hessian/thermo.html)核对，运行时不调用两者。原子质量之和与打印的温压决定平动熵。转动用去质心后的惯量主值、原文转动对称数和线性判定，按经典刚性转子近似核对转动温度及熵，不从几何猜点群。平动能为 3RT/2，转动能线性为 RT、非线性为 3RT/2。闭壳层单重态的电子热分项为零，SCF 电子能仍加入总量。

逐模式令 θ = hcν̃/k，x = θ/T，n = 1/(exp(x)−1)。每摩尔零点能为 Rθ/2，振动热内能为 Rθ(1/2+n)，Cv 为 Rx²n(1+n)，熵为 R[xn − ln(1−exp(−x))]。按所有模式求和，平动、转动、振动各自复算，再核总计。温压、质量、波数按原打印界传播，旧常数的换算按相对 3 ppm 留量，估计量另加 10⁻¹¹ × max(1, |值|) 的双精度保护。转动项按每个坐标半末位 0.0000005 Å 及质量半末位 0.000005 u 估计惯量界。极近共线、打印精度不足以复核时停止。低频只做查证提示，不改变任何波数或热量。复核不含非谐、受阻转子、溶剂、浓度或经验修正。

### 优化末步与独立频率

`_g09_pair.inspect(opt_bytes, freq_bytes=None)` 先分别调用原优化和频率解析器，再查修订、闭壳层、原子序、标准基组的 d/f、SCF、网格、重复几何和归档记录。按打印小数相减。`_g09_alignment` 用原子等权的 SVD 和正行列式约束，距离比较覆盖全部无序原子对。跨文件只比较 Opt 的最后一个已计算步，较早步命中只提示回查。单独重建受限 `.gjf` 和配对 ZIP 都需回传原始字节重新解析，不能接收客户端路由或坐标。边界与手工复核见[主说明](../../MANUAL.md#核对-gaussian-优化与频率)。

### 离线检查 Gaussian 09 优化

`_g09_optimization.parse(data)` 核查受限的 G09 常规 Opt 字节，沿用标准取向表读取与元素检查，按原行将取向、标准基组、SCF、步号和四项判据作为一组。保留打印能量、原标记和收敛或耗尽依据。只在重印取向与末步相同时略去该无新 SCF 的重印。输出仅供内存诊断或用户确认后的独立交接，见[读取 Gaussian 优化](../../MANUAL.md#读取-gaussian-优化)。不进入计算调度或原有项目结果。

### PySCF 和 Gaussian

从仓库根目录在独立环境安装 [PySCF](https://pyscf.org/user/install.html)。服务进程须继承配置，保持 Python 虚拟环境入口，不要解引用为基础解释器。主程序仅需标准库即可导入本模块。

```sh
python3.11 -m venv .local/compute/.venv
.local/compute/.venv/bin/python -m pip install --only-binary=:all: -r molweave/compute/requirements.txt
export MOLWEAVE_PYSCF_PYTHON="$PWD/.local/compute/.venv/bin/python"
```

```powershell
py -3.11 -m venv .local/compute/.venv
& .local/compute/.venv/Scripts/python.exe -m pip install --only-binary=:all: -r molweave/compute/requirements.txt
$env:MOLWEAVE_PYSCF_PYTHON = (Resolve-Path .local/compute/.venv/Scripts/python.exe).Path
```

Gaussian 需自行取得许可。管理员设置 `MOLWEAVE_GAUSSIAN_EXE` 为命令行程序的本机绝对路径。Linux 先配置厂商运行环境，再以 [g09 标准输入输出方式](https://computing.ch.cam.ac.uk/software/gaussian-09)启动。Windows 命令行版按 `g09.exe input.gjf output.log` 接入。仅有 G09W 图形界面时，导出 .gjf 在授权环境运行，再导入 .log 或 .out。

通过 `run_calculation` 调用 Gaussian 时，仅允许科学模块生成的全套 `kind=gjf` 文件，按绝对路径传入，与重建内容逐字节比对。人工 IRC 模板不自动执行。独立工作目录、无 shell、环境变量白名单、每批共用时限、每份日志上限 16 MiB。符合条件的 TS 检查点保留至 64 MiB。PySCF 单线程，512 MB 算法内存目标，非系统级硬限额。程序与安装目录必须可信，独立工作目录不提供操作系统沙箱。原始日志有可能含安装路径，分享前需检查。下面的代表构象交换只生成文件并在本机核对用户提供的文本，无需配置解释器或商业程序。

## GFN2-xTB 计算范围和产物

本地模板接受单个非周期分子、封端有限链或已组装的簇。使用 XYZ、PDB 或已生成三维初猜的单组分 SMILES。总电荷 −6 至 +6，闭壳层单重态，2–256 个原子，允许 H、Li、Be、B、C、N、O、F、Na、Mg、Al、Si、P、S、Cl、K、Ca、Ga、Ge、As、Se、Br、I。SMILES 建模另有规模和元素限制。电荷与电子数检查无法确认真实基态，请核对质子化、反离子、端基和几何。

采用 [tblite Python 接口](https://tblite.readthedocs.io/en/latest/api/python.html)，使用 GFN2-xTB 内置参数化轨道。坐标从 Å 转为 bohr，SCC 最多 250 轮，电子占据温度 300 K。单点、批次和标准松弛的精度参数为 0.1，精细松弛和独立频率核验为 0.0001。普通单点和批次保持气相几何固定，可保留输入中显式给出的溶剂分子。只有独立的 `xtb-alpb` 配对方案启用隐式介质。比较构型时保持组成、电荷、自旋与方法相同。单个簇的总能不能给出结合能、溶剂化自由能或输运性质。

- `-job.json` 与导出的复算输入一致。`.out` 保存引擎版本和迭代表。超时或未收敛时保留已有日志，结果标为失败，不采纳最后一轮能量。
- `-raw.json` 保存能量、梯度、部分电荷和轨道占据。`-result.json` 记录校验值、能量 `energy_eh`（Eh）、梯度 `gradient_eh_bohr` 与力 `force_vectors_au`（均为 N×3，Eh/bohr，F = −∇E）、`atomic_charges_e`（e）和最大受力原子。收敛表可核对时附 `scf_history_eh`。
- `-atoms.csv` 按从 1 起算的输入顺序列坐标、片段、梯度、力和部分电荷。分组必须完整且无重叠。`fragment_charges_e` 是完整簇中各组的电荷和。部分电荷依赖模型，不代表氧化态。

### 同一固定几何的气相与 ALPB 对照

在项目中明确指定一种介质，再选择 `xtb-alpb`。可用介质为水、乙腈、甲醇、乙醇、丙酮、二甲基亚砜、四氢呋喃和甲苯。配对只使用已准备好的同一份 s1 几何、原子顺序、取向、电荷和单重态，原子间距至少 0.50 Å。不旋转、不重新建模、不做溶液相优化。介质缺失、冲突或超出支持范围时需重新选择。

1. 用 `chemistry.alpb_xtb_plan(project)` 核对方案。工作台每次授权两个单线程子进程，串行使用同一总时限 600 秒。气相不添加相互作用，第二次从全新的计算器开始，调用 `Calculator.add("alpb-solvation", solvent, "gsolv")`，使用 tblite 0.8.0 的命名溶剂参数。两边均最多 250 轮电子自洽，不共享初始电子解。
2. 文件前缀依次为 `s1-xtb-gas` 和 `s1-xtb-alpb`。复算时把各自的 `-job.json` 复制为不同空目录的 `job.json`，配置单线程，分别在对应目录用可信独立解释器加 `-I -B -u` 运行可信源码中 `molweave/compute/_alpb_worker.py` 的绝对路径。核对正常退出、标准输出和各自的 `done.json`。气相输入中的 `pair_solvent` 只用于标识配对对象。
3. `-raw.json` 中的 `settings.interaction` 是实际添加的相互作用参数，气相为空列表。日志记录程序版本、输入摘要、参数、自洽过程、总能和原始数值摘要。复核时把 `records/points.json` 读取为 results，按气相、ALPB 顺序将 `-job.json`、`.out`、`-raw.json` 分别读成 jobs、logs、raw_outputs 三个 UTF-8 文本列表，保留原换行。离线复核可发现记录间不一致，独立复算才能再次求得数值。
4. `ensemble.compare_alpb` 对完整成功配对按 ALPB 减气相计算有符号总能差。部分电荷、原子力和对照 CSV 由该模块汇总。气相失败会停止后续计算，任一项失败均无差值。隐式介质数值可能随整体取向略变，避免解读末位差异。该固定几何模型对照不能直接给出实验溶剂化自由能、溶解度或结合能。

### 同一气相与多种命名介质

`xtb-media` 只从上述已就绪的配对方案建立。`_media.inputs` 复核原始气相设置，生成一次气相与用户所选 2–8 个介质的有序输入。每个 `job.json` 都含同一批号、选择顺序、点号、原件及几何摘要。各编号目录可按上文的独立解释器命令复算。整个批次共用 600 秒，所有点各从新计算器开始，首错停止。

`_media.verified` 逐点核对 `output.log` 的 SCC 表、输入与 `done.json`、计算环境和电荷守恒。`media_records.verified` 从当前方案与同批原件重建数值，只有全部通过才作差。保留原双点的记录格式，未完成的多介质批次不可用原配对或别批的值填补。

### 多帧复算

原项目选中 GFN2-xTB 时可提交多帧 XYZ。选中 RDKit 构象方案时，可复用该项目已校验的代表构象。由工作台核对运行记录、文件归属和摘要，原方案及力场结果保留。请人工确认同元素原子的身份、片段、质子化与立体化学一致。固定几何单点不代表轨迹动力学。

1. 使用 `chemistry.batch_xtb_plan(project)` 获取子计划，使用 `ensemble.prepare_xtb_frames(...)` 获取规范 XYZ 列表和来源序号。每批 2–8 帧，合计至多 1024 个原子位置。
2. 明确授权后将原项目、子计划和规范 `frames` 传给 `run_xtb_batch`。执行前重新核对全批电子态、元素顺序、非周期边界与接触距离。各帧串行启动独立进程，使用不同临时目录，重复坐标也逐一计算。整批共用 1–600 秒时限。
3. 每帧文件前缀为 `s1-xtb-f01` 至 `s1-xtb-f08`。按帧保存 XYZ、上述单点产物和可用诊断。输入 `-job.json` 包含帧序号与规范 XYZ 的 SHA-256，日志和原始数值均记录该 JSON 的 SHA-256。单独复算时将该帧的输入复制为新空目录内的 `job.json`，按单点配置在该目录运行独立解释器 `-I -B -u` 加可信 `_xtb_worker.py` 的绝对路径，核对标准输出及 `done.json`。
4. 将整批 results 和来源序号传给 `ensemble.compare_xtb`。超时、启动失败、未收敛或摘要不符的帧标为 failed，未启动的帧保留输入及原因。任何一帧失败都不产生全批最低帧、排序或相对能。

### 从一个 RDKit 代表做刚性扭转扫描

在现有 `rdkit-conformers` 项目选择同一次已完成筛查的一个代表。工作台核对原始 XYZ、SDF、图、采样结果、审计和代表编号。传给四个接口的 `source` 与下文固定几何复算的单帧字典相同，`position=1`，保留原 `rank` 和 `rdkit_id`。独立参数 `position` 表示扫描点号 1–12。沿用气相中性单重态有机单分子界限，须有 C 和 H，仅另允许 N、O、F，完整显氢，至多 24 个原子、12 个重原子和 80 个电子。

1. 在原键图中选有方向的 A–B–C–D 四个不同重原子，编号从 1 起。B < C，中心为非环、非芳香、非共轭的明确单键。两端限 sp² 或 sp³，至少一端为 sp³。切断该边须恰好分为两个互不相交的连通组。枚举 B 和 C 另一侧的全部重原子端点，排除任一端夹角正弦不大于 0.1 的近共线组合。候选按 B、C、A、D 排序，不重复反向。
2. 固定 B 侧，保持 B、C 坐标不动。以 B→C 为正轴，根据工作台的有符号二面角计算角差，用 Rodrigues 公式转动 C 侧所有其余原子（含氢）。每点独立从同一代表出发。目标角为 −180° 至 +150°，步长 30°，+180° 与 −180° 等价。换端点会改变角度的参照方向。
3. 用十位小数 Å 的输出坐标复量。按 360° 周期比较，容差为 10⁻⁷°，接缝统一显示 −180°。检查立体化学、每侧片内及至轴端的距离（误差上限 2×10⁻¹⁰ Å）。跨侧非键合原子间距须至少为 1.00 Å 和两原子共价半径之和的 1.15 倍中的较大者。该保守预检只排除明显冲突。任一点不合格即报告点号、角度和原因，整批无法开始。
4. 用户另行确认后，工作台按顺序逐点调用现有 tblite 0.8.0 引擎。单线程，每点最多 60 秒，整批最多 300 秒。独立的 `torsion_position` 仅用于这 12 个固定点，原多帧 `frame_index` 上限仍为 8。每点 `input.json` 绑定原代表、轴、分组、目标和实际角度、位置及 XYZ 摘要。需要在授权环境中单独复算时，把该输入原文复制为新空目录内的 `job.json`，按上节方法调用可信的 `_xtb_worker.py`。核对标准输出、`done.json` 及其 SHA-256。

各点为 GFN2-xTB 气相固定几何单点，未调用 xTB 约束松弛扫描。离线复核对照原始能量、梯度、部分电荷、占据数、逐轮 SCC 日志和摘要。失败、超时或取消即停止，已完成点可核对。仅完整成功时，以选集中未舍入最低总能归零，Eh 差值乘 2625.49964 得到 kJ/mol。折线仅连接采样点。近接触会抬高刚性单点能量，不能据此给出转动势垒、过渡态、平衡结构、自由能或机理结论。

### 刚性两片段距离序列

选择 `xtb-gfn2`，在单份非周期 XYZ 中声明两组互斥、覆盖全部原子的非共价片段。水二聚体示例用 `scan={"anchor_a": 1, "anchor_b": 4, "start_angstrom": 2.6, "stop_angstrom": 3.8, "count": 7}`。锚原子按全体系从 1 编号。固定第一片段，沿原 A→B 方向整体平移第二片段。锚距 1–20 Å，等间隔递增，步长至少 0.01 Å，含端点共 3–8 帧。仍适用 2–256 原子、全批至多 1024 个原子位置与 600 秒总时限。

使用 `chemistry.distance_xtb_plan(project)` 和 `ensemble.prepare_distance_frames(project, scan=scan)` 预览。另行授权后，将同一 scan、方案及规范帧列表交给 `run_xtb_batch`。计算前重建全部帧，逐个核对实际坐标、顺序及锚距。每帧的 `-job.json` 在原有字段上增加来源、原始 XYZ 摘要、采样参数与实际距离。用 `ensemble.compare_xtb(..., source="distance", scan=scan)` 比较同一气相、电荷和电子态下的固定几何总能。最低采样点不代表平衡距离或结合能，最大原子力也不等于整片段沿扫描方向的合力。选帧后另行松弛会解除距离限制。

重用成功批次时，`verify_xtb_distance` 的 results 取自 `records/frames.json`。jobs、logs、raw_outputs 依次为各帧 `-job.json`、`.out`、`-raw.json` 的 UTF-8 文本列表，按帧号排列并保留原换行。它会核对输入摘要、电子自洽迭代、原始能量和梯度、部分电荷、力与逐帧记录。此检查用于发现来源和文件不一致，不替代独立复算。

### 实验性局部几何松弛

使用 `chemistry.relax_xtb_plan(project, precision=precision)` 和 `ensemble.prepare_relaxation(...)` 生成子方案和规范单帧 XYZ。起点可选原 GFN2-xTB 结构，或完整成功批次中的一帧，包括 RDKit 代表构象。精细档还可从同项目、同方案、已核准的标准松弛末点开始，重新求力并重建 L-BFGS 历史。工作台核对来源、预览和本次授权，计算端复核档位、预算、方法、原子顺序、几何与电子态。仅限非周期气相闭壳层单重态。

| precision | 支持原子数 | 接受步数上限范围 | 工作台默认步数 / 评估次数 | tblite accuracy | 最大原子力阈值 (Eh/bohr) |
| --- | ---: | ---: | ---: | ---: | ---: |
| standard 标准 | 2–96 | 1–120 | 80 / 161 | 0.1 | 0.0005 |
| tight 精细 | 2–32 | 1–240 | 200 / 401 | 0.0001 | 0.00001 |

调用计算接口时传入已确认的档位和两个预算，例如精细档传 `precision="tight", max_steps=200, max_evaluations=401`。评估次数上限固定为 `2 * max_steps + 1`，包括初始点和实际送交引擎的回溯试探。总时限 1–600 秒。起点满足对应力阈值时可零步结束。达到步数上限但力仍超标时，保留未收敛诊断。

独立进程在每次评估时重新调用 tblite 0.8.0，计算能量与解析梯度。使用笛卡尔 L-BFGS，保留至多 16 对正曲率更新，单原子每步位移至多 0.20 Å，原子间距不得低于 0.50 Å。Armijo 回溯最多折半 10 次，只接受能量下降且满足充分下降条件的点。1 bohr 按 0.529177210544 Å 换算。力等于负梯度，单位为 Eh/bohr。**电子计算成功且最大原子力向量范数不超过所选档位阈值**才报告收敛。精细档收紧数值判据，仍使用同一半经验模型。力收敛不能确认极小值，须独立核验频率。

- `s1-xtb-relax-job.json` 含起点坐标、起点摘要、电子参数、优化器和预算。`s1-xtb-relax-readme.txt` 提供复算方法。手工复算时在空目录将输入原样复制为 `job.json`，使用单线程独立解释器加 `-I -B -u` 和可信 `_opt_worker.py` 的绝对路径，另行执行输入中的总时限。
- `s1-xtb-relax.out` 为逐行 JSON 原始记录。`start` 包含程序版本和输入摘要，`evaluate` 计数，`step` 保存初始点和每个接受点的坐标、能量、梯度、电荷和占据，`end` 给出终止原因。进程退出异常、日志缺失或数值校验失败均不能报告收敛。
- 精细日志的 `start` 另含电子精度、力阈值和预算。每个接受步保存 `move_bohr`，回溯丢弃的试探单列为 `reject`，含坐标和总能，计入电子评估次数。离线复核用接受点梯度重建搜索方向，逐次核对试探与接受条件。标准档保持 0.4 和 0.5 的原始输入格式。旧结果须同时缺少 precision 和 accuracy，且实际输入和轨迹符合标准档，才按旧格式回放。
- 工作台保存完整的 `records/relaxation.json`，并将其交给 `ensemble.summarize_relaxation`。只有成功才生成 `analysis/relaxed.xyz`。超时、电子失败、超限或无法下降时仅保留可核对的已接受轨迹供诊断，详情见 `termination` 和 `stop_reason`。

### 双步长谐振频率核验

从成功的 `xtb-relax` 记录取核准的末点 XYZ，使用 `chemistry.frequency_xtb_plan(project)`。仅限 2–32 个原子。每次在新空目录运行，预算固定为 `12 * atom_count + 1`，最多 385 次，限时 1–600 秒。中心重新求力一次，最大原子力模长超过 0.0005 Eh/bohr 即停止。每个笛卡尔分量分别位移 ±0.005 Å 和 ±0.010 Å，独立求解电子结构。任何位移原子间距小于 0.50 Å、电子失败、超时、日志损坏或数值检查异常均不提供残缺的模式表。

1. 参考 [xTB 谐振计算说明](https://xtb-docs.readthedocs.io/en/latest/hessian.html)，用两侧解析梯度之差除以两倍步长（bohr）构造完整 Hessian 列，单位 Eh/bohr²。两组分别检验。项目采用的拒绝阈值为 `max|H−Hᵀ| > 0.001` Eh/bohr² 或 `‖H−Hᵀ‖F/‖H‖F > 0.005`，通过后取对称平均。
2. `XTB_MASSES_AMU` 采用 [CIAAW 2024 标准原子量简表](https://ciaaw.org/abridged-atomic-weights.htm)，不作同位素替换。由质心及质量加权平移、转动向量构造正交补。转动矩阵最小与最大奇异值之比 ≤10⁻⁷ 按线性处理，保留 3N−5 个模式，≥10⁻³ 按非线性处理，保留 3N−6 个。中间区域停止并提示复核几何。内部零模和负曲率保留。
3. 在振动子空间对角化质量加权 Hessian。按 [NIST CODATA 2022](https://physics.nist.gov/cuu/Constants/Table/allascii.txt) 换算，若 λ 的单位为 Eh/(bohr²·u)，带符号波数为 `sign(λ) × √|λ| × 5140.48714361` cm⁻¹。负数表示虚频。质量反加权后将最大单原子位移模长归一为 1。相位可翻转，简并子空间的向量可旋转。
4. 主波数 f 和对照 g 各自按有符号升序排列，同名次作比较。任一绝对值小于 100 cm⁻¹、f×g ≤ 0 或差值超过 `max(5, 0.01 × |f|)` cm⁻¹ 时标记待复核。简并或交叉时名次未必对应同一振型，差值不能当作置信区间。局部曲率初筛不能确证极小值或过渡态，未计算拉曼强度及热力学修正。

计算输出前缀为 `s1-xtb-frequencies`。`-job.json` 含完整参数和质量，`.out` 按行保存每次电子计算的坐标、能量、解析梯度、电荷及占据，`-hessian.json` 保存两组原始及对称化矩阵、刚体基底、物理常数、本征值和质量归一振型。`-readme.txt` 给出隔离复算方法。工作台将完整结果存为 `records/frequencies.json`。离线复核会重建两组矩阵，核对归档振型的质量正交、刚体分量和本征方程。

### 精细松弛后的气相 RRHO

在 `xtb_thermo` 中用 `frequencies.verified_evidence` 复核同项目的精细松弛、原始输入、中心与全部正负位移梯度、双步长 Hessian 和归档波数，再用 `_frequency_data.check` 复核顺序与振型。无需 tblite。仅向 `_rrho.calculate` 传经复核的末态 Å 坐标、原质量、线性判据与有符号的两列波数，以及本次手填条件。任一档有虚频、零频或 `_harmonic.uncertain` 时仅返回诊断。禁止软模平移、按绝对值改符号或删模。

质心转动矩阵的三个奇异值平方即主惯量（u Å²），使用原投影的线性阈值。原子质量用 CIAAW 2024 简表，u 用原 Hessian 的 CODATA 2022 换算，h、k、Nₐ、c 采用 SI 定义值，R=Nₐk。T 用 K，分压由 kPa 乘 1000 得 Pa。qₜ=(2πmkT/h²)^(3/2) kT/p。转动温度 θ=h²/(8π²kI)，线性用两横轴平均惯量，qᵣ=T/(σθ)，非线性 qᵣ=√(πT³/(θ₁θ₂θ₃))/σ。用高温转子近似，T≤最大转动温度或任一平动、转动配分函数≤1 即不报校正。此保护线不保证模型适用。

只用 0.005 Å 档未缩放波数求振动项。`oscillator` 与 G09 对账复用同一稳定公式，保留各自常数及适用范围。用 exp(−x)、expm1 和 log1p 避免低温溢出或相减损失。平动和转动分别贡献 3RT/2 和 aRT 内能，熵为 R(ln qₜ+5/2) 和 R(ln qᵣ+a)，线性 a=1，非线性 a=3/2。电子闭壳层基态简并度取 1。液相、非谐与构象平均不在此模型内。公式背景见 [PySCF hessian.thermo](https://pyscf.org/_modules/pyscf/hessian/thermo.html) 和 [tblite API](https://tblite.readthedocs.io/en/latest/api/python.html)。详见[使用步骤](../../MANUAL.md#气相热化学)。

### 两份气相热化学对照

`xtb_pair.review` 以稳定顺序占用的项目和明确选择为输入，调用两次 `xtb_thermo.review`，返回两侧视图及原件登记，供交付前复核。`_rrho_pair.compare` 只在后端接收这些视图。检查同一气相 GFN2-xTB、参数、tblite、占据展宽、SCF 限制、松弛力阈值、步长、原质量表、常数、电荷与多重度，以及逐元素和原质量计数。原始坐标点集相同会提示，按元素分组的成对距离谱在 10⁻⁸ Å 内一致时也提醒核查取向或镜像，均不用于建立原子映射。

先以归档数值的十进制表示求 ΔE = E(B)−E(A)，再乘 2625.49964 从 Eh 转 kJ/mol。各项 U、H、S、ZPE 分别按平动、转动、振动、电子四项做差，再合计。气体温度及分压相同、计量相同、质量相同，平动熵贡献抵消。ΔG 校正 = ΔH 校正 − TΔS/1000，ΔS 单位 J/(mol·K)。原对照仅列本层级的模型能量与热校正。另行授权的 PBE0 两点复核见下。见[操作与边界](../../MANUAL.md#两份气相热化学对照)。

### 在 xTB 频率中心做 PBE0 单点

`xtb_pbe0` 复用 `xtb_pair.review`，以原质量双步长核查的频率中心坐标（Å）按各自的原序建立两个输入。仅中性单重态、2–12 个 H/C/N/O/F 原子、≤60 电子、最近距离 ≥0.5 Å。def2-SVP 的 H/重原子为 5/14 个球基函数，def2-TZVP 为 6/31 个，总数 ≤240。固定 `_conformer_worker` 的独立参数入口和校验文法，保留 RDKit 原文法及精度。PySCF 2.15.0，串行 RKS PBE0，grid 3，SCF 1e−10，80 轮，每点 300 秒，单线程，512 MB 软预算。先校验实际分子、占据和密度矩阵，再在主进程按原始输入回读轨迹、能量与版本。任一点不通过都不发布能差。

A 项目的 `xtb-pbe0-local` 按批次一次落盘，每批预留 2 MiB 和 7 件，失败仅登记。两边的项目清单与 xTB 文件均不变。重核时按保存的 A、B 运行与温压、σ 读取两边原件，验证登记摘要并重新生成两个输入。每个单点的 `pair_sha256` 由 A 的本机标识、原始有序选择和两侧来源摘要共同生成，整批绑定运行、温压与对称数。逐点复核受限日志和数值记录。`_rrho_pair.terms_by_side` 返回十进制 A、B 与分项差，`_xtb_pbe0.rows` 只替换电子能项。ΔG 校正已含 ZPE。见[两点复核](../../MANUAL.md#用-pbe0-复核两个单点)。

### 从总偶极读红外棒谱

0.61 起用 [tblite 原生 Python Result](https://tblite.readthedocs.io/en/latest/_modules/tblite/interface.html) 的 `get("dipole")`，和梯度同次读取总分子偶极 μ（e·bohr）。轴和原点固定，不用部分电荷重构。改变固定原点会使带电簇的 μ 增减同一常矢量，差分消去该项。电偶极近似下的[谐振红外强度与偶极导数](https://ethz.ch/content/dam/ethz/special-interest/chab/imps/reiher-dam/documents/Publications_PDF/144_Reiher_Chimia_2009_63_270.pdf#page=3)只作方法依据。

对两组各自使用 `h = step_angstrom / 0.529177210544`（bohr）。D 的 3N 行按原子逐个 x、y、z，列为总偶极三分量。每行 `Dᵢ = [μ(+hᵢ) − μ(−hᵢ)] / (2h)`。在去平动转动的子空间求解后，取质量反加权、仍满足 `C M Cᵀ = I` 的行向量矩阵 C，M 为各原子质量（u）按 xyz 重复的对角阵。沿每个简正坐标的导数为 `C D` 对应行（e/√u），S 为该行模长平方（e²/u）。用于演示的最大位移归一方向不能代替 C。归档复核允许简并子空间的正交变换，实际读数使用通过本征方程与质量正交检查的归档方向。

各步长对正波数升序分组，与本组首项差 ≤5 cm⁻¹ 才纳入。横坐标取算术平均，强度取 ΣS，同一子空间的正交旋转保持总量。阈值只是阅读约定，近简并组不一定完整。组和 ≤10⁻⁸ e²/u 时不画高棒。若有组高于此限但仅一套有信号，或在有信号时 `‖C₁(D₂−D₁)‖F > min(‖C₁D₁‖F, ‖C₁D₂‖F)/2`，两套均停止归一，只显示原值。此处固定主步长振动基来比较导数矩阵，未将两个步长的振型按序配对。这些是防止放大噪声的显示规则，不代表仪器检出限或置信区间。

### 用同一对力常数复核同位素

[同位素重算](../../MANUAL.md#同位素重算)从完整任务调用 `_frequencies.replay`。先用原电子计算梯度重建两组笛卡尔矩阵并核对归档模式。默认质量仍取原件。指定替换后，`_harmonic.solve` 以新质心与质量重新构造前述正交补 Q，取质量对角阵 M 每原子重复三次，分别求解 `(M^(-1/2) Q)ᵀ H (M^(-1/2) Q)`。保留零模及虚频，线性判别不稳定时拒绝求解。各组独立排序，展示的波数差仅检验步长敏感性。

## 气相双中性片段反平衡

`neutral-cp-pbe0-svp` 为独立方案。`compute/_neutral.py` 从复合物及两份原位 XYZ 重建输入，`_neutral_worker.py` 在隔离进程逐点调用已有 RKS 求解器，仅取电子能和收敛证据。限水或饱和无环醇、醚和烷烃的两种分子式，显式全氢，至少一片含氧，合计 ≤24 原子。三份均显式 0/1，用户另确认两片及五点授权。PySCF 2.15.0、PBE0/def2-SVP、网格 3、单线程，SCF 阈值 10⁻¹⁰，最多 80 轮，整批 600 秒。无密度拟合或体数据输出。

按 AB、A、A 加 B 虚中心、B、B 加 A 虚中心的顺序核对每点实原子、虚中心、电子数、基组壳层、Tr(DS)、版本、SCF 轨迹及最终能量。`replay` 从同一批未舍入 Eh 得到两种相互作用能，校正量取 CP 减未校正。复核前不得混用其他批次、弛豫后的单体或水簇专用产物。阅读 [CP 原文](https://doi.org/10.1080/00268977000101561)和 [PySCF 虚中心](https://pyscf.org/user/gto.html)了解方法。

## PySCF 和 Gaussian 计算范围和产物

通用 PySCF 单点仅支持单个气相非周期体系，固定输入坐标，SCF 阈值 10⁻¹⁰，最多 80 轮。原有 `hf-sto3g` 和 `pbe0-svp` 仅覆盖 H、B、C、N、O、F、Si、P、S、Cl。缺几何、电荷、自旋、占用不合理或超规模时阻断。

| 方案 | 约束 | 解释 |
| --- | --- | --- |
| hf-sto3g | 中性单重态，≤12 原子，分片时限水二聚体 | HF/STO-3G 教学对照，缺电子相关和极化自由度 |
| pbe0-svp | 非阴离子，≤24 原子，RKS 或 UKS，3 级积分网格 | PBE0/def2-SVP，无额外色散校正和弥散函数，需复核网格与基组 |
| li-pbe0-svp | 单锂含氧簇，+1，单重态，2–24 原子，2–80 个偶数电子 | 独立 RKS PBE0/def2-SVP，3 级积分网格，限整簇单点 |
| li-cp-pbe0-svp | 一个 Li⁺ 与中性水或饱和醚组，+1，单重态，4–24 原子，≤80 个偶数电子 | 独立两片段 RKS PBE0/def2-SVP，3 级积分网格，5 次 SCF，含 CP 与同基组差分密度 |

`hf-sto3g` 与 `pbe0-svp` 仅对完整、不重叠、按组成和 O–H 距离核对的中性单重态水分子做 CP，PBE0 支持 2 至 8 组。总能和每步能量为 Eh。`interaction_kj_mol`、`interaction_cp_kj_mol`、`bsse_kj_mol` 分别为未校正、CP 校正相互作用能和两者之差，均为 kJ/mol。不含形变、零点、热力学和溶剂贡献。

上表方案的 PySCF 计算输出复算 JSON、原始 .out、带校验值的结果 JSON 及全体系预览 Cube。总密度（quantity=density）和闭壳层 HOMO 振幅（quantity=orbital）均为 49³ 网格，边距 3 bohr，可在截面入口或 VMD 中读取，不用于精确积分。绘图还可读取 `scf_history_eh`、`values` 中的前线轨道和相互作用能。

### 独立前线轨道对照

`_frontier_worker.py` 在独立 Python 中执行原方案的限制性气相 SCF。只用一次收敛后的能级、占据与球谐系数矩阵，在同一 49³ 笛卡尔盒内分块求 `GTOval_sph @ C[:,i-1]`。保留所有能级和至多四条轨道的有符号 CUBE，含 HOMO 和 LUMO，边距 4 bohr。固定几何下，水簇只算整体，单锂须通过原有专项准入。详见[用户操作](../../MANUAL.md#前线轨道对照)。

`_frontier.py` 复核原始输入、轨道编号、占据数与迭代截取记录。独立按规范化球谐函数构造 S，核对 CᵀSC、Tr(DS) 与最后一次实际对角化的 FC = SCε，在每一个格点重建同序振幅（绝对误差小于 10⁻⁹ bohr⁻³ᐟ²）。不二次求解 SCF，不根据图像反推波函数。相邻能级间距不超过 0.01 eV、盒面振幅峰值超过盒内 1% 时提醒复核，阈值只用于提示。方法和基组也会改变结果。

`tests/compute/evidence/frontier-water.json` 保存内置水分子 PySCF 2.15.0 RHF/STO-3G 的几何、自洽数据和无路径日志行。默认回归用独立 s/p 展开式产生测试场。另行配置 `MOLWEAVE_PYSCF_PYTHON` 并明确设 `MOLWEAVE_TEST_PYSCF=1` 后，可用 `python -m pytest tests/compute/test_frontier.py tests/core/test_frontier.py` 实测。

### RDKit 代表构象的固定几何复算

在已选择 `rdkit-conformers` 的项目里，从同一轮有 `source_digest` 的历史筛查选择 1–4 个不同的代表序号。工作台核对同次 XYZ、SDF、势能表和审计记录，再按用户选择次序逐帧调用上述专用接口。原筛查为 partial 时只允许通过校验的代表。缺少来源证据的旧项目仍可使用原功能，另行授权一次 RDKit 筛查后可选新来源。

每个 `frame` 由工作台提供，仅含批内位置 `position`、原代表序号 `rank`（两者均从 1 起）、`rdkit_id`、`source_run_id`、`xyz` 和 `xyz_sha256`。保留原 XYZ 的元素顺序、十位小数 Å 坐标与行尾换行。计算层重算项目来源摘要，检查原采样参数、立体化学、显氢连通图、整数键价和原子间距，不重新采样。限单一气相非周期分子，显式电荷 0、多重度 1，含 C 和 H，可另含 N、O、F。2–24 原子，至多 12 个重原子、80 个偶数电子，无分片、同位素、形式电荷或自由基。异常距离可能导致保守拒绝。

另行授权后，工作台以每帧最多 300 秒、N 帧合计最多 300×N 秒串行调用。取消检测为无参布尔回调。独立进程单线程运行 PySCF 2.15.0 的 RKS PBE0/def2-SVP，三级格点，SCF 阈值 10⁻¹⁰，最多 80 轮。核对坐标、基函数数目、双占据、Tr(DS) 和 DSD ≈ 2D。JSON 记录能量（Eh）、迭代历史、版本、来源和设置。日志仅保留引擎原始设置与 SCF 数值行，附身份、摘要与结果校验值，离线复核逐轮能量及收敛记录。此路径不生成 Cube。

PBE0 含 25% 精确交换，搭配含极化函数的双 ζ 基组，适用于在有限预算下对照 MMFF94s。无额外色散修正或弥散函数，折叠构象和近简并次序需复核基组、网格及构型。仅全批成功且至少两帧时，工作台对每种方法分别减去本次选集内的最低值。MMFF94s 的 kcal/mol 差值乘 4.184，PBE0 的 Eh 差值乘 2625.49964，得到各自的 kJ/mol 差值。禁止跨方法相减。单点未优化几何，无热修正，不能据此判定全局最低、热布居、自由能或能垒。

### 浏览器内的两列红外曲线

`ir_compare.mjs` 只取本次曲线和已核对的 G09 振型或 xTB 某一套步长的峰组。按[对照红外曲线](../../MANUAL.md#对照红外曲线)核对第一列与第二列，保留原始行号、数字写法和未改动文件的 SHA-256。采用 UTF-8，可带 BOM，换行 LF 或 CRLF。最多 256 字符/行、48 字符/数、17 位有效数字，非零数绝对值至少 10⁻³⁰⁰。拒绝非有限数、双精度下重复的波数、与全透射无法区分的近界读数，以及转换后 A 超过 100 的极低透射比。不能处理任意仪器头、元数据段、多通道、波长、十进逗号或反射率。

按整列核对范围。采样点在文件中的顺序与数据来源保留。计算棒须在闭区间内、波数与可用 IR 信号均为正。xTB 的组内算术平均和相对强度沿用该步长的完整棒谱，缩小窗口或选择曲线不重定标。只记手选差值，多个标记可以指向同一根棒。SVG 逐点连接，CSV 保留表中数字，均不生成插值采样。核对两类纵量时见 IUPAC [Absorbance](https://goldbook.iupac.org/terms/view/A00028) 与 [Transmittance](https://goldbook.iupac.org/terms/view/T06484)。

### 单作业 Gaussian 输入几何

`_g09_input.parse(data)` 只处理内存里的单份输入。工作台入口和手册依据见[读取 Gaussian 输入](../../MANUAL.md#读取-gaussian-输入)。这里检查能否安全提取显式笛卡尔几何，不能验证整项计算的合法性。

- ASCII 或 UTF-8，允许 UTF-8 BOM、LF 和 CRLF。上限 256 KiB、4096 个换行、每行 4096 字符。只跳过普通 `%Chk`、`%Mem`、`%NProcShared` 或 `%NProc`，文件名作为不透明文本丢弃。路由限 16 行，在关键词间折行。标题 1–5 行，丢弃原文，保留 `MOLWEAVE SYNTHETIC EXAMPLE` 标记对应的布尔值。
- 仅识别受控的常用 HF、MP2、部分 DFT 与半经验层级及常规路由选项。可读机理谱常规 SP、Opt、Freq 及同一路由的 Opt Freq。缺省 Å、`Units=Angstrom` 或 `Units=Ang`，不换算其他单位。拒绝 Link1、外部引用、检查点读取、特殊作业、约束、附加段或不明确设置。不解释计算条件，也不从能量、方法名或文件名补结构。
- 一组总电荷与正整数多重度，整数各至多三位，电荷绝对值不大于核电荷总和。电子数 N 必须为正，1 ≤ M ≤ N+1，N−M+1 为偶数。仅做范围、奇偶与几何检查。1–512 个原子，裸元素符号或原子序数 1–118，随后恰好三个数。分列用空白或全行逗号。每值至多 48 字符，有限且绝对值小于 100000 Å，拒绝非零下溢与距离小于 0.35 Å 的原子对。
- `structure.xyz` 保留源数字，`decimal.xyz` 为不接受科学计数法的读取器精确展开非零指数。先判断尾数是否全零，指数形式的零只保留符号并写零，避免极大指数导致无界展开。非零值须先通过坐标范围和下溢检查，再限制指数绝对值不超过 384，按原字符串用 Decimal 定点格式化，不用二进制浮点重写。两者以独立摘要核对。展开后的字段可能超过工作台导入的 48 字符限制，工作台回读应选前者。
- 单帧 XYZ 不含键、计算指令和源标题。输入摘要覆盖所有源字节，其次以单独摘要绑定实际转换后的 XYZ。来源行和原子顺序保存在回执中。编辑之后按新草稿另行核查。解析成功不表示原子齐全、化学态成立或有权运行。独立日志、反平衡和既有复算各自的适用性检查不变。

### Gaussian 09 标准精度振型

`_g09_vibrations.py` 单独核对路由与 SCF、标准基组和默认原子质量。限单步 Freq、Freq=Raman 或 Freq=NoRaman 等常规写法。支持 HF、B3LYP、PBE1PBE 等部分方法与可核对的标准基组，亦识别 AM1、PM3、PM6 的程序内部表示。参考 [Freq 手册](https://gohom.win/ManualHom/Gaussian/g09ur/k_freq.htm)，HPModes 的额外高精度列表不与标准表混合读取。取唯一的 Standard orientation。若同时有 Input orientation，要求元素同序、原子对距离差 ≤0.000004 Å。相对首原子与其最远原子的轴，最大偏离在 0.000003 与 0.001 Å 之间时拒绝判定线性。

`_g09_vibration_table.py` 读取每组至多三列，以原序号关联原子。按[振动分析说明](https://gaussian.com/wp-content/uploads/dl/vib.pdf)核对打印关系。取波数 ν（cm⁻¹）、约化质量 μ（u），力常数约为 `(2πc)² μ |ν| ν × 1.66053906660×10⁻²⁹` mDyne/Å，其中 c 用 cm/s。容许三列各自四位小数的舍入及历史常数 5 ppm 的相对余量。按每个位移分量 ±0.005 的打印范围检查归一性、约化质量、平动和转动投影及质量加权正交性。这些是必要的一致性检查，不能还原未打印的有效位数或证明来源真实。

导出 `mode.xyz` 的第 k+1 帧取 `r + (0.35 Å) sin(2πk/24) v / maxᵢ|vᵢ|`，k 为 0–23，v 是整列打印位移。各原子共用一个倍率，保留相对位移。没有真实时间轴、温度或热运动含义。

### 同批代表与 Gaussian 09、VMD 的离线交换

1. 在已选的 `rdkit-conformers` 中手选同次筛查的 1–4 个不同代表。沿用上节的来源、分子和几何限制。工作台复核原始 XYZ、SDF 和审计记录，生成绑定顺序的 24 位小写十六进制 `batch_id`。复核时须在同一项目、同一次来源中按原顺序重新选择。
2. 下载并解压。每个 `frames/01/` 等子目录含原精度 `geometry.xyz` 和 `single.gjf`。题行 `MW034-批号-两位批内序号-原XYZ摘要前20位` 用 ASCII 写入。保留题行、路由、原子顺序和十位小数 Å 坐标。若有授权，在独立环境中各运行一次，保留每帧完整标准输出。
3. 可在 VMD 中直接以 XYZ 轨迹打开 `representatives.xyz`，或检查同目录 `view.tcl` 后在 VMD 中手动载入脚本。VMD 帧从 0 起，等于批内位置减 1。请对照索引识别原代表序号与 RDKit ID。XYZ 缺少键表，核对推断的连接。相邻帧只反映选择次序，不能解释为动力学过程。
4. 在工作台选择同批全套 `.log` 或 `.out`，文件顺序可以不同。每份最多 2 MiB，支持 LF、CRLF 与可选 UTF-8 BOM。仅接受完整单任务英文标准输出。通过检查后另行确认保存。原日志可能携带用户名和路径，请自行安全保管。工作台只归档原件摘要与白名单内的核验数据。

固定气相、中性单重态的单点路由如下。

```text
#P SP PBE1PBE/6-31G(d,p) SCF=Tight Int=UltraFine NoSymm 5D
```

PBE1PBE 是 Gaussian 的 PBE0 关键词。6-31G(d,p) 给重原子和氢加入极化函数，采用球谐 5D，适合有限预算的同批固定几何比较。无额外色散、弥散函数、溶剂或热修正。与 PySCF 路线的 def2-SVP 基组不同，禁止合并作差。仅当同一修订版的全部日志通过且至少两帧时，工作台以选集中最低电子能为零，按 2625.49964 kJ/mol 每 Eh 换算。小差异需复核，不能证明全局最低、热布居、能垒或自由能。

专用检查要求单一版本横幅、题行、固定路由、0/1、原姿态 Input orientation、对称性关闭、基组与电子数、Tight 阈值、完整 SCF 轮次、RPBE1PBE 能量、末尾 Gaussian 作业归档段和单一正常终止。原子号、元素和序号逐项核对，每个 Å 坐标分量容差为六位小数打印末位的一半，另留浮点舍入余量。记录 `log_index`（选文件次序，从 1 起）、原始 bytes 的 SHA-256 和有符号能量（Eh），保留逐轮数值与归档电子能交叉核对。截断、缺少归档、未知输出方言或状态矛盾时拒绝整批。离线回放核对节选和项目的一致性，不能认证外部运行或还原未保存的日志。

### Li⁺ 与含氧配体的固定几何相互作用

从“二甘醇二甲醚与锂离子”或自备的一份非周期气相 XYZ 开始。明确填写总电荷 +1 和多重度 1，不自行分片。选择 `li-cp-pbe0-svp`，按输入顺序核对从 1 起的编号和电子态。A 仅含 Li⁺（+1，单重态，2 e），B 含其余全部原子（0，单重态）。多个水或醚保留为同一组，组内相互作用仍在。计算前请单独确认这两种参考态并授权本次运行。已有整簇 `li-pbe0-svp` 单点不能直接用于此分析。

只接受 Li/H/C/O 范围内的完整水或饱和醚。各配体至少一个 O 与锂相距 1.50–3.00 Å。工作台核对键长、角度和邻接关系，计算入口从原始输入重建方案、坐标和两组原子。距离筛查无法确定真实价态、键或配位数。缺氢、盐、阴离子、自由基、隐式溶剂、周期结构或化学归属不清时请另选方法。用 PySCF 2.15.0 运行，`engine="pyscf", inputs=[], timeout=600`，全批单线程，5 次单点和网格核验共用时限。任一步失败或超时均不提供可用数值。

| 步骤 | 实原子 | 基组 | 电荷 |
| --- | --- | --- | ---: |
| `system` | AB | AB | +1 |
| `fragment_1` | A | A | +1 |
| `ghost_1` | A | AB | +1 |
| `fragment_2` | B | B | 0 |
| `ghost_2` | B | AB | 0 |

其余中心在 ghost 步只提供基函数。各步均用原始坐标，记录电荷、多重度、电子与基函数数、积分点数、迭代和 Eh 总能。未校正相互作用能为 E(system) − E(fragment_1) − E(fragment_2)，[反平衡校正](https://doi.org/10.1080/00268977000101561)后改减 E(ghost_1) 与 E(ghost_2)。两者分别乘以结果中的 `eh_to_kj_mol`，校正量取 CP 值减未校正值。

`s1-pyscf-difference.json` 采用 `molweave.li-cp-density.v1`。Δρ = ρ(system) − ρ(ghost_1) − ρ(ghost_2)，以全簇原子轨道基组内的双精度密度矩阵计算。网格、矩阵存储与复核方式见下文。三份 CUBE 均需保留，包括 49³ 总密度、49³ HOMO 与 65³ 差分密度。建议先看最近 Li–O 附近的正负分布，再改变截面和等值面阈值。PBE0 未加额外色散，def2-SVP 缺弥散函数，CP 无法消除这些限制。请另行核查局部构型、网格和基组敏感性。结果仅适用于给定参考态与冻结几何，不能确定结合自由能、逐水解离、去溶剂化、迁移势垒、输运、键级或定量电荷转移。

### Li⁺ 反平衡的独立基组对照

入口 `li_basis` 先调用 `li_cp_input` 和原方案验证器，随后从同一原子序列生成 `molweave.li-basis.v1`。源 XYZ 的字节摘要与计算 XYZ、父输入的摘要分列。每次都用独立授权启动本机 PySCF 2.15.0 的受控进程。只走 10 个气相 RKS PBE0 单点，先 def2-SVP 再 def2-TZVP，每档按 AB、A、B、A 借 B 基、B 借 A 基顺序重建分子和 SCF 对象。禁用密度拟合，3 级网格，球谐基，单线程，工作内存设置 1024 MB，整批最多 5400 秒。每点能量阈值 10⁻¹⁰ Eh，最多 80 轮。原五次任务的时限、结果和格点数据不变。

`_li_basis_worker.py` 对各中心检查元素、次序、Å 坐标、核电荷、基函数数、角动量、指数和收缩系数指纹（后两项按 9 位有效数字），并核对占据和密度矩阵。ghost 的核电荷为零，借基后各片段电子数仍与自身参考态一致。保存 PySCF、Libxc、NumPy、SciPy 版本和逐点 SCF 迭代读数。`_li_basis.verify` 无需引擎即可核对每点原件、收敛及所属批次，用 `math.fsum` 在 Eh 上重算三项，最后换算 kJ/mol。BSSE 校正量为两片段各自基组能量与借基能量之差的和。任何一项缺失或冲突就停止，无局部对照。

用 [def2 基组](https://doi.org/10.1039/B508541A)检验双 ζ 到三 ζ 的敏感性，用[反平衡法](https://doi.org/10.1080/00268977000101561)减轻基组重叠误差。两档都未加弥散函数和额外色散修正。不输出密度图、热校正、溶液结合自由能或基组极限。

### 在无引擎环境复核两档独立 ZIP

`molweave.li_basis_receive` 仅读 0.84.0、0.85.0、0.86.0、0.87.0、0.88.0、0.89.0、0.90.0、0.91.0、0.92.0、0.93.0、0.94.0、0.95.0、0.96.0、0.97.0、0.98.0、0.99.0、0.100.0、0.101.0、0.102.0、0.103.0、0.104.0、0.105.0、0.106.0、0.107.0、0.108.0、0.109.0、0.110.0、0.111.0、0.112.0、0.113.0、0.114.0、0.115.0、0.116.0、0.117.0、0.118.0、0.119.0、0.120.0、0.121.0、0.122.0、0.123.0、0.124.0、0.125.0、0.126.0、0.127.0、0.128.0、0.129.0、0.130.0 的独立结果。与项目重开共用 `frontier_records.replay_record` 和 `_li_basis.verify`，从十个单点的作业记录和回执重建输入、核对计算几何及逐点 SCF，按未舍入 Eh 求差再换算。核对原生 PySCF 2.15.0 收敛行打印的 15 位有效数字，重建 `points.csv`、`comparison.csv` 和 `summary.json`。接收不调用 PySCF。包内一致不能替代独立实算，也无法核实未打包的项目原件。

`li_basis_review` 以计算坐标重算 Li 到全部 O 的三维距离。预览和下载都核对同一原包。接收端单独确认坐标分享后才导出图、数值、XYZ 和 VMD 脚本。脚本在空会话并通过同目录 XYZ 字节检查后才加载，禁止自动猜键。

### 分别看构型差和基组差

`li_basis_pair.compare` 只接收两个已复核记录。要求同一元素和原子序、同号非锂配体邻接、分片与逐点基组和电子态相同，固定原方法、收敛参数、网格级别和四项数值库版本。沿用 `_worker.li_ligand_edges` 的 C/H/O 距离规则做保守筛查，排除 Li 接触，允许 Li–O 改变。该规则不证明化学身份，需另行确认同配体与同号对应。原子顺序不变，按氧号报告三维距离 B−A，无最近邻重配。所有同编号原子对的最大距离差 ≤10⁻¹⁰ Å 只作一致性提示，不作为结构认证或手性判据。

各档比较 B−A，各包比较 TZVP−SVP，最后求 (B−A)TZVP − (B−A)SVP。逐个展开 raw、CP 和 BSSE 校正量的有符号 SCF 项，用 `math.fsum` 一次求和后换算 kJ/mol。`li_pair_review` 导出同平面等比例双图和原序坐标，各图独立居中。结果复核不执行求解器，也不复用一次单包确认作为双包导出许可。

### 水簇差分电子密度

从“水二聚体”示例选择 HF/STO-3G 教学对照或 PBE0/def2-SVP。检查原子顺序、质子归属、分片、总电荷 0 和多重度 1，明确同意本次 PySCF 运行。限气相、固定几何、中性闭壳层水片段，HF 仅两水，PBE0 支持 2–8 水且用 3 级积分网格。统一使用 PySCF 2.15.0 单线程，SCF 阈值 10⁻¹⁰，每步最多 80 轮，同批时限 300 秒。没有水分片的普通单点不生成此场。旧结果缺少矩阵时需另行授权重算。

同次运行中，`system` 为全簇，`ghost_i` 保留第 i 份水分子的核与电子，其他原子位置只保留基函数。对这些步骤的自旋求和密度矩阵在共同原子轨道基组内以双精度相减。令 ΔD = D(全簇) − Σ D(ghost_i)，在点 r 上计算 Δρ(r) = χ(r)ᵀ ΔD χ(r)。`fragment_i` 是使用单体自身基组的反平衡能量参照，未参与密度相减。全程不增加 SCF 次数，不相减已有预览文件。HF 缺少电子相关，PBE0 未加额外色散，def2-SVP 缺弥散函数，解释细小特征前请检查结构、方法、基组和网格敏感性。

### 两类差分场的文件和离线核验

- `s1-pyscf-difference.cube` 为带符号的差分电子密度，quantity=difference，单位 e/bohr³。以各轴最小原子坐标减 3 bohr 为原点，最大坐标加 3 bohr 为末点。三轴各 65 点，间距为各轴跨度除以 64，包含两端，X 最慢、Z 最快。界面第 i 点对应原点加 (i−1) 个步长。转换采用本引擎的 1 bohr = 0.52917721092 Å。按 4096 点分块采样并保留 17 位有效数字。
- `s1-pyscf-difference.json` 记录输入摘要、PySCF 及依赖版本、原生 SCF 步骤、全电子数和矩阵。按 `calculation.steps` 顺序读取 `matrices`。每个 `density` 及 `overlap` 均为按行排列的 n×n 小端双精度数组，用 Base64 编码，n 取对应 `basis_functions`。ghost 与全簇逐项核对坐标、AO 顺序、径向基函数和重叠矩阵后共用全簇的 `overlap`。每个 `shells` 条目依次为角动量、指数与已归一化的径向收缩系数。
- 使用重叠矩阵 S 核对 Tr(DS) 与电子数之差以及 Tr(ΔD S)，绝对值须小于 10⁻⁷ e。另查矩阵实对称性、闭壳层 DSD = 2D 和 SCF 收敛。离线按高斯乘积定理和三点 Gauss–Hermite 积分重建 S，再按实球谐函数展开逐点重建整个差分场。有限盒子和网格的数值积分有截断、离散和核区误差，不作守恒判断或强制归一化。

正值表示相对上述参考态局部增加，负值表示局部减少。图像不能确定电子迁移轨迹、成键、强度、能垒或机理。在 VMD 中可加载差分 CUBE，采用同一绝对值和相反符号的 Isosurface，例如 +0.001 和 −0.001 e/bohr³，分别着暖橙色和深蓝色，检查阈值变化。VMD 需要另行安装并由用户主动打开。

### 沿 A→B 查看差分密度

已保留矩阵的水簇和 Li⁺ 两片段作业可在本机直接读取，无需重新求解 SCF 或安装 PySCF。只接受同一次已核对作业的完整原始文件。输入、日志、电子态、基组、密度与重叠矩阵、预览文件摘要及 65³ 差分场仍按上文逐项复核。缺失原始矩阵的旧结果无法还原这条曲线。

`line=(a, b)` 只接受两个不同的 Python 整数，按原作业原子顺序从 1 编号。可以反向选择，也可以选择同一片段内的两原子。以水二聚体的 `line=(2, 4)` 为例，从第 2 个原子 H 到第 4 个原子 O，在原始 XYZ 上等距取 201 点，含两端。第 i 点至起点的距离为 (i−1) × d(A,B) / 200 Å，i 从 1 到 201。坐标转为 bohr 后按原基函数中心、指数、归一化收缩系数及实球谐顺序求 χ(r)，计算 χ(r)ᵀ ΔD χ(r)。全程保持双精度，不插值。未指定 `line` 时只返回原网格及几何信息。

最近 CUBE 格点用于定位截面。它与线上采样点通常有空间偏移，核附近变化很陡，甚至可能出现不同符号。请结合偏移距离与点坐标阅读，放大中段观察较小变化。曲线只描述选定参考态下沿线的局部密度增减，峰谷不能确定键级、转移电子数或能垒。

### 可选的完整单点复算

读取截面或连线无需这一步。若要独立复算，请从已核对的项目取得完整输入。以下代码在已设置可信 `MOLWEAVE_PYSCF_PYTHON` 的工作台源码环境中，用同样的引擎隔离设置实际重算水簇或上述 Li⁺ 两片段作业。只在核对片段并明确授权后执行。将 `cp-output` 换为同次运行原始输出所在目录，复算生成的临时文件退出后清除。密度预览的文件头含日期，跨次应比较数值及几何。

```python
import json
import tempfile
import time
from pathlib import Path
import numpy as np
from molweave.compute import _process, _water, _worker

source = Path("cp-output")
payload = (source / "s1-pyscf-job.json").read_bytes()
job = json.loads(payload)
if job.get("plan_id") == _worker.LI_CP_ID:
    _worker.validate_li_cp(job)
    timeout = 600
else:
    _water.validate_job(job)
    timeout = 300
with tempfile.TemporaryDirectory() as temp:
    work = Path(temp)
    (work / "job.json").write_bytes(payload)
    log, diag, failure = _process.execute(
        "pyscf", _process.executable("pyscf"), work, time.monotonic() + timeout
    )
    if failure:
        raise RuntimeError(failure)

    def field(path):
        return np.fromstring(
            b" ".join(path.read_bytes().splitlines()[6 + len(job["atoms"]) :]), sep=" "
        )

    new = field(work / "difference.cube")
    old = field(source / "s1-pyscf-difference.cube")
    assert new.size == old.size == 65**3
    print("最大绝对差 e/bohr³", np.max(np.abs(new - old)))
```

### 其他计算和日志

**单锂含氧簇复算**。使用一份明确的 XYZ，或将已收敛的 xTB 松弛末态坐标带入新项目，人工复核局部结构、电荷和闭壳层假设，再单独选择并授权 `li-pbe0-svp`。仅允许 Li/H/C/O，恰有一个 Li，至少一个 O。最近 Li–O 距离为 1.50–3.00 Å，每个 O 须邻近 H 或 C，整簇须通过接触距离和连通性筛查。筛查不能确认氧化态、化学键或配位数。拒绝分片、隐式介质和周期结构。运行参数为 `engine="pyscf", inputs=[], timeout=300`，不接收外部输入文件。

[PBE0](https://doi.org/10.1063/1.478522) 引入部分精确交换，配合带极化函数的双ζ [def2-SVP](https://doi.org/10.1039/B508541A) 在小簇上控制成本，提供一个独立的电子结构对照。未加额外色散校正，基组缺少弥散函数。判断微小能差前应另核查积分网格、基组和候选构型。仅报告整簇总能与前线轨道能，不计算 CP、热化学或结合自由能。不可将 xTB 总能与 PBE0 总能相减，也不能凭单点推断稳定性或动力学。

整簇 `li-pbe0-svp` 结果另存 `s1-pyscf-raw.json`。复核时根据原始 XYZ 重建输入，核对 PBE0、RKS、三级格点、原子顺序、全电子数、球谐基函数数、密度矩阵与重叠矩阵的迹 Tr(DS)、每轮能量、最后一次对角化以及文件摘要。日志按本模块固定的 PySCF 2.15.0 格式验证，缺少可核对的收敛或前线轨道记录会拒绝采纳数值。该检查能发现文件错配，不能替代可信的本地运行环境与独立复算。引擎表示不能导出网格时只提示缺图，已声明的网格缺失或摘要不符时整次失败。单锂实算记录见对应版本源码 ZIP 的 `tests/compute/evidence/README.md` 中“单锂含氧簇”一节。

Gaussian 读取末张完整的 Å 坐标表（末表损坏时不回退）、SCF、MP2、部分耦合簇与 CASSCF、CP 汇总、优化、热化学、偶极矩、静态极化率、Mulliken 电荷、原子力、核屏蔽和激发态。附加字段包括 `xyz`、`force_vectors_au`、`frequencies`（cm⁻¹）、`ir_intensities`（km/mol）、`raman_activities`（Å⁴/amu）、`excited_states`（eV、nm、振子强度）。不支持任意输出方言。一个虚频仍须核对振型。单向 IRC 标为部分证据，双向终止也不自动确认端点身份。

### 路径规模与原始记录

仅对[构象路径](../../MANUAL.md#路径计算预算)使用 `_path_budget.py`。普通气相中性闭壳层 CHNOF，N 为含氢原子数，M 为 GFN2-xTB 空间轨道数（氢 1，其他各 4）。图像 I 含端点。4–16 原子允许 I=5/7/9，17–24 允许 5/7，25–32 允许 5。大分子每轮还要检查所有原子对和帧间近接。对超过 12 个原子的重复检查，批量计算各原子对的距离和相邻帧间直线最短距离。只有全程通过更严的两端界限且远离临界值才走快速检查，否则沿用逐对检验。坐标范围和四邻取向始终核对。普通梯度、谐振、松弛与其他引擎的范围不变。

单次求值包含 3N 坐标、3N 梯度、N 电荷、M 占据和 1 个能量。紧凑 JSONL 用 P = 26(7N+M+1) + 4N + 320 字节预留浮点数及分隔符、嵌套括号、索引和字段名。两端只算一次，NEB 上界为 2048 + 256 × 421 + P × [2 + (I−2) × 421] 字节。曲率另计 4096 + (P+512) × (12N+3)，含偶极、各点校验、位移信息和两个进程的首尾。各求值日志均受 16 MiB 硬限，原有求解器超时、任务互斥与单线程不变。保留实际字节数，可按 `review.json` 与日志核对。

正丁烷为团队自建坐标。初始 C–C 1.53 Å、C–C–C 112°、C–H 1.09 Å，B 从 A 沿 C2→C3 将一侧转 +120°。两端分别按精细松弛标准复核，取末态原顺序坐标，保留 Å。生成环境为 Python 3.11.17、NumPy 2.4.6、tblite 0.8.0。源码版在已配置 `MOLWEAVE_XTB_PYTHON` 后可主动运行 `python -B -m tests.compute.path_alkane --relax-butane`，标准输出是 A、B 两帧 XYZ，标准错误给出收敛摘要和输入输出指纹。跨平台末位可能有差异。工作台内置的仅是两组坐标，路径和曲率需在本机独立授权求值。

### 气相 GFN2-xTB 爬山图像路径

沿[本机能量路径](../../MANUAL.md#本机能量路径)单独授权。`path_seed.checked` 重新读入三类来源，`path_neb_runner.build` 只接收内部重建的无风险初值，`_process.execute` 只启动配置好的独立 Python 与 `_neb_worker.py`。共用 `_opt_worker.evaluator`，每帧每次新建 tblite 0.8.0 Calculator，气相中性单重态，精度 0.0001，最多 250 次 SCC。展宽 300 K。两端各求值一次，内点每轮重算。每一步先用 `_path_checks` 筛查近邻图、原子接触、相邻图像线段与四邻取向。首轮不通过就不启动，执行中出现风险立即停止。

`_neb.Band` 以 Å 和 eV 计算。能量保留 Eh，力按 −梯度 × 27.211386245981 / 0.529177210544 换成 eV/Å。差量先减 Eh，再乘 `_common.EH_KJ`。按等权 3N 坐标度量，相邻图像各自对齐当前图像，不移动端点。向前和向后位移均指向 B，长度分别为 d₊、d₋。单调段选上坡侧的位移。极值两侧按较大和较小的能量跳变绝对值加权，较高邻点权重大。相邻能量相等时相加。除去平移和整体转动的真实力记 f，单位切线记 τ。

- 普通带力为 f − (f·τ)τ + 0.28(d₊−d₋)τ。爬山阶段每轮取最高内点，该点用 f − 2(f·τ)τ。最高点改变时清掉 FIRE 速度。最终同时检查内点最大原子带力与爬山点最大原子真实力。力小不能确定 Hessian 的负特征值个数。
- 等虚拟质量 FIRE 初始积分步 0.035，上限 0.12，均为内部步长，不对应分子运动时间。功率为正时按 0.1 起的权重混合速度与力方向，连续超过 5 次后步长乘 1.1、权重乘 0.99。非正时速度清零、步长减半、权重恢复。去刚体运动，逐步限幅。
- 输入为 `job.json`，输出为 `events.jsonl`。先读 start，再读 A、B，之后每轮按 2 到 N−1 排列 point 和一个 step，最后为 end。父进程逐点核对身份、版本、坐标、占据、电荷、力与总计数，重放 FIRE 并重算每步带力，允许不同数值库的位移舍入误差至 10⁻⁹ Å。结束记录绑定输入字节与之前逐行规范 JSON 的 SHA-256。仅此重放不能证明提交者身份或独立重算电子能。没有服务端回传执行入口。
- 维护时可在隔离环境预设 `MOLWEAVE_XTB_PYTHON`，显式启用 `MOLWEAVE_TEST_XTB=1`，运行 `python -B -m pytest -q tests/core/test_path_neb.py::test_live_checked_ci_neb_and_blind_reverse`。常规测试夹具验证控制流与算术，不能替代实际 tblite 计算。

### 仅准备构型路径

[几何初值](../../MANUAL.md#准备构型路径)复用 `_g09_alignment._fit`、`_torsion._side/_angle` 和原质量精细末态的双份归档复核。数值模块在 `molweave/path_geometry.py` 和 `path_arc.py`。它们不访问求解器。输入原序 Å，等权 Kabsch 正旋转，指定桥键的局部 z 轴从 j 指向 k。先逆转 B 消除扭角，在局部系内插值形变并约束近邻距离，分别绕轴恢复参考臂与跟随侧的相位，再用正旋转还原到插值取向。中间帧键长误差超过 10⁻⁸ Å 或角度误差超过 10⁻⁷° 即停止。`frames` 含两端，`ready` 只用于完整的几何交付。

## 验证

从项目根目录运行 `python -m pytest tests/compute`。配置上述解释器并明确授权后，可分别设置 `MOLWEAVE_TEST_XTB=1` 和 `MOLWEAVE_TEST_PYSCF=1` 开启真实复算。回放外部样本时将 `MOLWEAVE_TEST_G09_LOGS` 指向 [cclib-data Gaussian09](https://github.com/cclib/cclib-data/tree/master/Gaussian/Gaussian09) 样本目录，文件名见 test_gaussian.py。缺少配置时跳过对应测试。样本不随模块分发。

已在 macOS ARM64、Python 3.11 上完成锂离子与二甘醇二甲醚、四水合锂离子、86 原子封端聚醚的真实 GFN2-xTB 局部松弛，另用单点脚本核对三者末点能量和逐原子力。既往验证还包括梯度差分核查、五组 PySCF 计算、九份 Gaussian 09 日志回放和 Cube 截面读取。请在对应版本源码 ZIP 中查阅实算记录 `tests/compute/evidence/README.md`。本模块本轮未执行商业 Gaussian，也未在原生 Windows 或 Linux 机器上实测。

## CI-NEB 峰顶曲率和负模

仅同一进程仍能重放的收敛单峰路径可继续。`path_curvature` 复核原件与峰号，`path_curvature_runner` 采用两次依次启动的受控调用，共享 300 秒总时限。第一次用现有 `xtb-frequencies`，第二次仅在可靠负模存在时走 `xtb-peak`，同一个 `_freq_worker.py` 由固定参数选择两侧模式，禁止从普通频率输入选择。原有频率作业、偶极和逐点校验不变。计算和下载授权分开。离线包中有 NEB 和曲率两级输入与求值日志。

中心与 NEB 末轮最高内点比较绝对能量与梯度。使用 `H[:,j]=(g(+h)−g(−h))/(2h)`，h 从 Å 转为 bohr。`_harmonic` 先测未对称化误差，再在质量加权平移转动空间的正交补中求解，两种步长独立投影。两套方向以质量加权绝对内积比较，和切线则取笛卡尔非质量加权绝对余弦。显示向量 d 以最大单原子范数归一，负模两侧 `x±0.05d`（Å）。沿向外幅度的能量导数为 `±(g·d)/a₀`，g 用 Eh/bohr，a₀ 用 Å。限值和复核规则见[峰顶曲率](../../MANUAL.md#核对峰顶曲率)。双步长不能给出统计误差，三点单点不验证 IRC。

有独立 tblite 0.8.0 时，在源码根目录显式设 `MOLWEAVE_TEST_XTB=1` 与已有 `MOLWEAVE_XTB_PYTHON`，运行 `python -B -m pytest -q tests/core/test_path_curvature.py::test_live_peak_stencil_and_real_probes`。不设开关的解析和二次型测试不代表实算。

## 峰顶两侧独立松弛

`path_descent` 只从仍有效的原 NEB 及曲率任务继续。服务端重建端点和设置，重放原始梯度、峰号、候选判据、振型与有向探针。`path_descent_runner.build` 使用原位移坐标，按原编号从负侧、正侧各重新开始一次精细优化。没有指定 A/B 为目标或对键、方向施加约束。沿用气相中性单重态 4–32 原子 H、C、N、O、F 的路径预算。独立进程标识 `xtb-descent`，只调用 `_neb_worker.py` 的固定模式。两侧顺序单线程共限 600 秒，每侧最多 240 接受步、481 次求值，含回溯。日志仍受单份 16 MiB 和按原子、轨道、试算数计算的更小上界约束。

- 原 `_opt_worker.solve` 的笛卡尔 L-BFGS 与 Armijo 回溯保持不变。算法背景见 D. C. Liu 与 J. Nocedal 的 *On the limited memory BFGS method for large scale optimization* 和 L. Armijo 的 *Minimization of functions having Lipschitz continuous first partial derivatives*。本实现用原子单位更新，保留 16 对正曲率历史，单原子步长限 0.20 Å，若非下降方向则清历史并用负梯度。要求严格降能且 `E(x+s) ≤ E(x)+10⁻⁴ s·g`，至多折半 10 次。本阶段没有换用切线投影或 NEB 弹簧。
- tblite 0.8.0 每点重新自洽，accuracy=0.0001，max-iter=250，电子占据 300 K。首点复核能差 ≤10⁻⁹ Eh、梯度分量差 ≤10⁻⁸ Eh/bohr。最大原子力 ≤10⁻⁵ Eh/bohr 才算收敛。每个试算点和从上一接受步到它的线段在求值前都通过原路径几何守门，按峰号对应的参考键长作检查。风险试步直接停止。`_optimize._read` 重新生成方向、回退和接受步，校验电荷、轨道占据、梯度、能量和终止原因。另核对有序输入、每次试算、首点与两侧独立摘要。
- `trajectory.xyz` 按接受步从 0 起记录 Å，`events.jsonl` 包括回退位置、能量与解析梯度。能量先减 Eh，再乘 `_common.EH_KJ`。参照为 NEB 的两个固定端点，B 已作刚体对齐。所有原子同序等权，按正旋转最小化均方偏差并开方。先要求几何逐侧唯一匹配且不重用参照，再核对能差。[筛查阈值和解释限制](../../MANUAL.md#核对两侧落点)。未做 IRC 或末态频率。

显式指定独立 `MOLWEAVE_XTB_PYTHON` 与 `MOLWEAVE_TEST_XTB=1` 后，在源码根目录运行 `python -B -m pytest -q tests/core/test_path_descent.py::test_live_formic_acid_both_orders`。其余合成势面和 HTTP 替身不代表真实执行。

### 双侧松弛原件的离线重放

换机后从[核对两侧松弛 ZIP](../../MANUAL.md#核对两侧松弛-zip)打开原始 `molweave.path-descent/1`。接收端不连接项目、引擎或作业队列。

1. `path_replay` 限定版本、成员及展开预算，核对 ZIP 目录、实际数据流、CRC、清单、署名和逐项 SHA-256。另行取得的整包摘要只用于比对所选字节。
2. `path_replay_audit` 从规范端点复建原子次序、连接检查、转轴和各帧，重放 `neb/events.jsonl`。用同一峰点、原质量和两档位移重建曲率，先核对本机求得的负模，再借包内经核对的方向末位还原探针坐标和输入摘要。逐侧核对探针、L-BFGS 的接受与回退、停止原因、四个末帧比较和两种配对。能量与判据分别核实。没有调用电子结构程序。
3. 配置、原始坐标、能量、摘要、类型、序号和判断要求一致。正旋转叠合、数值对角化等跨平台运算只对指定派生量留绝对容差，例如 RMSD 为 10⁻¹⁰ Å、波数为 10⁻⁷ cm⁻¹、模向量分量为 10⁻⁹。周期角按整圈处理。使用核对过的发送端末位校验原 CSV、HTML 的字节与列序，重建两份接受步 XYZ 并逐一核对。页面和 SVG 采用本机重放结果。
4. 不能核实发行提交或环境的真实性。项目来源仅能从坐标复建规范松弛末态 XYZ 的摘要，未随包提供的项目松弛记录、输出与频率记录只有摘要格式可查。没有独立计算的电子能和梯度，不排除整套自洽记录被替换。

## 两侧末态频率

`path_minima` 每次从有效任务重放能量路径、峰顶、探针和两侧松弛。两侧最后一个接受步必须各自收敛。`path_minima_runner` 按原原子顺序、足精度坐标和各自末步梯度重建输入。重算中心电子能差绝对值 ≤10⁻⁹ Eh，梯度最大分量绝对差 ≤10⁻⁸ Eh/bohr，最大单原子力范数 ≤10⁻⁵ Eh/bohr。按原路径几何和工作量上限逐个检查位移，禁止跳点、替换或删模。沿用单线程隔离的 tblite 0.8.0，每侧最多 12N+1 次求值、300 秒，共至多 770 次、600 秒，同时受最早来源截止约束。

- `_freq_worker` 每侧记录一次中心，再以 0.005、0.010 Å 两档，在原始顺序的 x、y、z 上依次正负位移。每列用 `(g(+) − g(−)) / (2h)`，先把 h 换到 bohr。`_harmonic` 在对称化前核对 `H − Hᵀ`，最大分量 ≤0.001 Eh/bohr² 且相对 Frobenius 范数 ≤0.005。质量取本机原有 CIAAW 2024 简表，保存在 `masses_amu`。
- 质量加权后，投影掉平移和绕质心转动的方向。转动矩阵最小与最大奇异值之比 ≤10⁻⁷ 取线性、≥10⁻³ 取非线性，中间范围拒绝。振动维数为 3N−5 或 3N−6，不能按频率大小直接去掉若干项。校验正交性、刚体分量和本征方程。波数按带符号平方根换算，负值代表虚频。`hessian.json` 含原始与对称化矩阵、刚体基、常数、本征值和质量归一的笛卡尔振型。
- `_minimum_modes` 在两档各自升序排列的谱上比较。每个序号用两次读数围成区间，相邻区间间隙 <5 cm⁻¹ 时合为同组。用每个笛卡尔振型乘各原子质量平方根，作为行组成两档的正交矩阵 U 和 V。重合为 `U Vᵀ` 的最小奇异值，即最大主角的余弦。单模等于绝对点积，多模对组内基的正交变换不敏感。要求 ≥0.95，组内两档同号，按序每对绝对差 ≤max(5 cm⁻¹, 0.01 × |细档波数|)。低于 100 cm⁻¹ 的绝对波数、符号冲突、敏感或低重合按组暂不判定，保留每个读数。任一稳定显著负组即提示存在负曲率，只有全部稳定正组才支持该侧接近局部极小值。

阈值为本程序对软模、离散步长与换序风险的保守筛查。概念参考 [ASE 振动模式](https://docs.ase-lib.org/ase/vibrations/modes.html) 与 [ORCA 6.1 振动频率](https://www.faccts.de/docs/orca/6.1/manual/contents/structurereactivity/frequencies.html)。本实现使用自有投影与数值重核，不调用这两个程序。两侧独立判断，不能凭此证明 IRC、反应机理、活化能或速率。

### 末态频率原包的离线复核

1. `end_replay` 限定外包与嵌套层级。`path_replay.verified_chain` 独立核对松弛包，交回已核实的 NEB 任务、两个末步及完整日志。只从这些记录运行 `path_minima_runner.build`，按同一原子顺序、天然质量与原有预算生成两份输入，精确比对 `job.json`。没有从接收程序启动工作进程的路径。
2. `end_replay_audit` 逐点核实中心、双步长、位移坐标、电子记录、梯度和各级摘要，按上述规则重新生成两套 Hessian 与诊断。归档的刚体基按投影矩阵比较，振型须满足质量正交、去刚体分量、投影本征方程及约化质量关系。每个步长分别将报告的质量加权振型与本机重建的同组振型作交叉重合，最小奇异值须 ≥1−10⁻⁹。允许整体相位变化或简并组内等价的基，但不能用任意旋转混合本征值不同的模式。
3. 同步长跨机器比对时，末态波数容差为 10⁻⁴ cm⁻¹，仍校验本征值与波数的换算。两档差值容差为 2×10⁻⁴ cm⁻¹，组间重合指标容差为 10⁻⁹。配置、负频与软模计数、分组、判据、结论和原件摘要须一致。两种步长之间的科学筛查仍按原 0.95 重合等规则执行。无法复现时拒绝，不能按显示精度放行。
4. 只用已核实的发送端末位复建原 CSV、HTML 和归一向量。0.124.0 无提交号预览包另兼容当时两处固定说明都较短的完整模板，混拼或新增内容拒收。显示与绘图均使用接收端重建值。包内一致不能证明梯度真实或独立还原原项目。见[读图与交接](../../MANUAL.md#离线核对两侧末态频率)。

### 路径三点交接

`end_replay` 复用完整的路径、曲率、双侧松弛与末态频率重放。`path_exchange` 只在两侧唯一配对且全部振动组通过正曲率判据时沿 A → 峰帧 → B 取三份坐标。两端核对最后接受步、侧别、原子顺序和能量，峰中心与收敛路径的唯一内峰图像、曲率输入一致。位移用的探针、归一振型和初始 A/B 均不作交接坐标。

`frames.json` 与 `frames.csv` 的能量单位为 Eh。两端为最后接受步的电子能，另在 `evidence.center_energy_eh` 保留频率中心复算读数。峰帧为曲率中心复算能量，另列 `neb_energy_eh`。末态波数和峰顶负模均按 0.005、0.010 Å 顺序列出，单位 cm⁻¹。二面角使用同一组原子，单位度，未选择或无定义时留空。A、B 的原件路径在外包，末步轨迹、峰顶输入和上游日志在内含的两侧松弛包。

三个独立 GJF 复用构象代表单点的固定路线和写入逻辑。XYZ 的元素和 Å 坐标原样进入输入，无坐标叠合、Link 0 或外部文件。`view.tcl` 仅引用相邻的 `path.xyz`。接收与导出均不调用求解器。详见[交接方法与适用范围](../../MANUAL.md#导出路径三点给-gaussian-09--vmd)。

### 路径三点本机单点

[用户入口](../../MANUAL.md#用本机-pyscf-对照三点电子能)接受 0.124.0、0.125.0、0.126.0、0.127.0、0.128.0、0.129.0 或 0.130.0 的原始末态频率包。`path_pbe0_runner.plan` 仅从完整重放的 `path_exchange._positions` 取原顺序、原始双精度 Å 坐标，不用初始参考构型或已放大的振型。检查同序、同连接与中性单重态。只限普通非生物气相 4–12 个 CHNOF 原子，最多 60 电子和 144 个球基函数。氢 2s1p 计 5，其余 3s2p1d 计 14。上限约束单点资源，不改变原几何、图、松弛或三点交接范围。

`_conformer_worker.py path-pbe0` 使用独立的固定任务格式，不能用普通代表构象、双点复核或上传内容替代输入。PySCF 2.15.0，RKS PBE0/6-31G(d,p)，5D，禁用对称性，网格 3，无密度拟合、显式色散或溶剂，SCF 能量阈值 10⁻¹⁰ Eh，最多 80 轮。启动前、帧间和完成后核对解释器。每帧使用独立临时目录。运行时检查实际元素与顺序、坐标、电荷、自旋、基函数数、电子数、双占据、密度矩阵和 Tr(DS)。结果和保存前重核输入摘要、SCF 数值行、能量、梯度、收敛和版本。SCF 收敛不能保证闭壳层假设合理或得到最低电子解。

`MW-path-PBE0.zip` 的 `frames.json`（`molweave.path-pbe0/1`）保留原外包与内包摘要、版本、设置、指派、排序和警示。`frames.csv` 按 A、peak、B 排列。帧序 `frame` 从 0 开始，峰帧 `image` 为原 NEB 的 1 基编号。`sign` 为负侧 −1、峰帧 0、正侧 +1，`step` 为末态接受步。`energy_eh` 是重放所得 GFN2-xTB 能量，`pbe0_eh` 为新单点。两种方法各以本组 A 为零，先在各自 Eh 上相减再换算 kJ/mol。`shift_kj_mol = pbe0_kj_mol − xtb_kj_mol`。保留小差的符号，1 kJ/mol 只用于提醒。

每帧 `geometry.xyz` 可与三点交接 ZIP 的同名角色 XYZ 逐字节核对。`job.json` 是受控输入，`result.json` 为求解器回执，`output.log` 仅取原生 SCF 数值行和固定前后凭据。`report.html` 可离线读，`manifest.json`、`SHA256SUMS`、署名与许可随包。结果含坐标，请在分享前核实授权并另存配套原件。文件一致性无法证明来源真伪。外部 Gaussian 日志走下一节的独立入口，不承诺跨引擎等价。

### 路径三点高斯回读

[核对 Gaussian 09 三点日志](../../MANUAL.md#核对-gaussian-09-三点日志)只接受原始末态频率 ZIP 与对应三份完整标准输出。重放合格后，`path_exchange.inputs` 按真实指派重建 `A/peak/B` 三帧与交接字节。用 `MW126-帧号-角色-外包摘要前24位-XYZ摘要前20位` 查找唯一任务，另核对完整原包 SHA-256、元素、顺序、三处坐标与计算证据。帧从 0 计，原子、峰帧图像号和原日志行从 1 计。不读路径或脚本，不把 GJF 题行当作原包验证的替代品。

- 输出须为 1 B–2 MiB 的 ASCII 或 UTF-8（可有 UTF-8 BOM），LF 或 CRLF，最多 50,000 个换行，原始单行最多 8192 字节。只支持一个完整 Gaussian 09 单点作业。三份版本标识须一致，修订号限 A.01、A.02、B.01、C.01、D.01、E.01 的既有打印模板。头部须含 `Entering Gaussian System`，分隔线之间有独立完整的固定路由和单行题行。仅接受已支持的内存或处理器 Link 0 声明，拒绝追加作业。尾部须有作业归档和唯一的正常结束行。
- 气相中性单重态 `#P SP PBE1PBE/6-31G(d,p) SCF=Tight Int=UltraFine NoSymm 5D`，核对符号坐标、Input orientation 六位 Å 坐标、尾部归档的同序元素与坐标。逐分量偏差上限分别为 5.00001×10⁻⁶、5.00001×10⁻⁷、5.00001×10⁻⁷ Å。不做旋转配准、重新排序或自动补氢。核对显式关闭对称性、5D/7F、α/β 各半、球基函数数目（H 5，C/N/O/F 14）和笛卡尔计数。
- 沿用 `_g09_print` 与 `_g09_exchange` 的严格回执检查。需要完整 1–128 轮迭代，`E=`、`RMSDP=`、`MaxDP=`、闭壳层 `SCF Done: E(RPBE1PBE)` 及其 Conv 或 Convg 打印。要求 Tight 声明的 RMS、MAX、能量阈值分别为 10⁻⁸、10⁻⁶、10⁻⁶ Eh（只有第三项是能量）。取 SCF Done 的负十进制 A.U. 原量，小数点后 8–16 位。末轮打印能与该值差至多 5.01×10⁻⁹ Eh，归档 HF 差至多 5.1×10⁻⁸ Eh，并检查 RMSD、Conv 与末步密度变化一致性。这些容差用于核对打印精度。缺行、错误终止、证据相互矛盾或其它格式一律不能给出整组三点结果。
- 对 `frames.json` 中每个角色，按 `energy_eh`（GFN2-xTB）或 `energy_printed_eh`（G09 SCF Done 十进制）分别计算 `(左−右) × eh_to_kj_mol`。`differences.csv` 的三行依次为 B−A、peak−A、peak−B。`shift_kj_mol` 仅减相对量。`frames.csv` 中两列各以 A 为零。取原件全摘要、`descent_zip_sha256`、`assignment`、逐帧 `xyz_sha256` 和同角色的原始坐标复核来源。不要据此断言与 PySCF 结果相同。
- `evidence.json` 的 `energy_eh` 是该 G09 日志的单点读数，`iterations` 每行依次为轮次、能量、RMSDP、MaxDP。仅保留允许的字段与日志原字节 SHA-256，原文需另存。不同选择次序不进入文件，日期和成员顺序固定。解析成功不证明真实性，拒绝也不一定代表计算失败。仅合成格式测试，尚无 Gaussian 09 授权环境验收。

### 重看三点结果

[本机复核](../../MANUAL.md#重看三点结果)从末态频率原包重建通过指派的三个位置。`path_match_audit` 复用 PySCF 作业计划、输出核验与 G09 交接输入。`_g09_path.replay` 只读取净化的打印证据，调用与原日志解析相同的约束，无法从摘要找回原始日志。`path_match_report` 根据重建数据比较各列内部的能差。接收不探测或调用计算引擎。
