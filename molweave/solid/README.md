# MW-001 周期单点、网格敏感性与日志

按共享契约从 `molweave.solid` 导入以下入口。Python 3.11 以上，不新增 Python 依赖。网格输入在内存中复用 `write_periodic_inputs` 的方案校验和 `cp2k_text` 模板。

- `capabilities()` 只检查本机配置和文件，返回 `{"cp2k":{"available":bool,"detail":str}}`，不会启动探测。管理员将 `MOLWEAVE_CP2K_EXE` 设为受信任的本机 CP2K 命令行程序绝对路径，Windows 要求原生 `.exe`。留空时仍可导入日志和生成输入。
- 可将 `MOLWEAVE_CP2K_DATA` 设为本机数据目录绝对路径。配置后检查 `BASIS_MOLOPT`、`GTH_POTENTIALS`，D3 另查 `dftd3.dat`，通过子进程的 `CP2K_DATA_DIR` 传递。省略时使用程序自身数据目录，实际可用性在运行时验证。
- `run_calculation(project, plan, out_dir, *, engine="cp2k", inputs, timeout=300)` 仅由工作台逐次核验同意和当前方案后调用。传入项目存储已核验的整套 `kind="inp"` 绝对 Path 列表及独立空目录。仅接受就绪的 `cp2k-pbe` 或 `cp2k-pbe-d3`。全批重新生成并核对文件名和每个字节，执行副本只取自新生成内容。拒绝链接、自定义脚本、参数和外部输入。返回 `results`、`files`、`warnings`。文件含有界程序输出、可选诊断与结果 JSON。原始日志可能含主机、用户和路径，分享 ZIP 前请检查。
- `parse_cp2k_log(text, *, system_id="s1")` 只读单次 Quickstep `ENERGY` 或 `ENERGY_FORCE` 日志，最多 10 MiB。Result 的 `normal_termination` 和 `scf_converged` 分开标记，后者可为 null。总能 `energy_eh` 只取 FORCE_EVAL 的 energy 行。可选 `scf_history_eh` 按连续迭代步记录总能（最多 10000 项），`force_vectors_au` 按输出编号 1 至 N 记录笛卡尔力（最多 20000 个原子），`max_force_au` 是单原子力模的最大值，单位 Eh/bohr。图表和 CSV 由 `visual.render_results` 生成。导入日志独立读取方法线索、基组和赝势，未核实其与所选方案或几何的一致性。

## CP2K 网格敏感性

用“晶体硅”示例选定 PBE 或 PBE-D3 周期方案即可预览四组输入。无需安装 CP2K 即可下载。工作台只接受就绪的单个三维体相晶胞，1–32 个原子，体积不超过 1000 Å³，原 k 网格乘积不超过 512。要求中性单重态，假设非磁性、非金属和整数占据。计算固定原子和晶胞，沿用单点的轨道基组、赝势、色散开关、k 点取样和自洽设置。

| 点 | CUTOFF / Ry | REL_CUTOFF / Ry |
| --- | ---: | ---: |
| a | 500 | 60 |
| b | 650 | 60 |
| c | 500 | 80 |
| d | 650 | 80 |

CUTOFF 控制最细密度网格，REL_CUTOFF 影响高斯函数乘积在多级网格上的分配。a→b、c→d 分别在两种 REL_CUTOFF 下只增加 CUTOFF。a→c、b→d 分别在两种 CUTOFF 下只增加 REL_CUTOFF。这样能识别一个设置的影响是否随另一个设置而改变。更细的网格通常占用更多内存和时间。可参照 [CP2K 官方网格教程](https://manual.cp2k.org/trunk/methods/dft/cutoff.html)。

每个箭头的能量差为 (后点总能 − 前点总能) × 27211.386245981 / 原子数，单位 meV/原子，负号表示本晶胞后点电子总能较低。力按输入编号逐原子将后点的三分量减去前点，再求各自的欧氏范数，取最大值，并列时取最小原子号。1 Eh/bohr 按 27.211386245981 / 0.529177210544 eV/Å 换算（CODATA 2022）。计算先按日志十进制有效位相减，再转换展示数值。高对称晶胞中原子力可能接近零，仍需核对能量及目标性质，必要时对非等价构型进一步加密。四组数值只描述这些设置下的变化。轨道基组完备性和 k 点收敛需独立测试，不能跨方案、跨材料或跨批次相减，也不能据此判定相稳定性或机理。

### 本地执行与回放

- `grid_inputs(project, plan)` 离线重建标准单点，返回以 a–d 为键的完整输入字节。每份只改项目名和两行截断值。手工复算时，在每个点各自的目录使用同一版本和数据执行 `cp2k -i input.inp -o output.out`。手工输出不能替换工作台批次。
- `grid_capability(d3=...)` 不启动程序。批次须显式设置 `MOLWEAVE_CP2K_EXE` 和 `MOLWEAVE_CP2K_DATA`，核对可执行文件和所需数据文件的 SHA-256。程序文件上限 1 GiB，单份数据文件上限 64 MiB。单点仍可使用程序默认数据目录。
- `run_grid(project, plan, out_dir, *, timeout=1200, cancelled=event.is_set, fingerprint=...)` 只由工作台在预览、单次授权和当前方案验证后调用。使用独立空目录及四个隔离的临时工作目录，串行执行，每点最多 300 秒，整批最多 1200 秒。与单点共用本机并发限制，时间与文件限额见下文。程序或数据变化、取消、超时或任一点未通过时停止后续点，保留可用诊断和四份输入，整批无差值。
- `verify_grid(project, plan, out_dir)` 无需引擎。重建输入，逐点重读原始日志、诊断和退出记录，重算并比对全部科学表格和 JSON。发现缺失、非预期文件、链接、内容或数值不符时抛出 `ValueError`。工作台另行校验项目来源与文件摘要。文件摘要用于发现内容变化，不能证明外部二进制、动态库或原始研究假设可信。
- 复核以 CP2K 2025.1 的完整常规输出为基准。日志中两项截断的原子单位数值乘二得到 Ry。查验任务名、版本一致性、GPW/PBE、D3、基组和赝势、晶胞与坐标（按打印精度）、元素与原子序号、k 网格、电荷和自旋、SCF 迭代与终止、总能、现代 `FORCES|` 表及汇总。缺少必需字段、报告警告、单位异常或旧格式无法可靠核对时不给对照。普通单点与导入仍沿用原规则。
- `grid.json` 保存方法、元素顺序、单位、程序与数据摘要、各点状态、可用的原始数值与日志行号。`points.csv` 为四行能量和 SCF 步数。各点的 `input.inp`、实际捕获的非空 `output.out` / `stderr.txt` 及成功点的 `forces.csv` 位于对应子目录。整批成功才生成 `comparisons.csv` 四条对照和 `force-deltas.csv` 逐原子分量与范数。原始输出可能含本机路径、用户及主机信息，分享前请检查。

### 跨机复核四点结果

在接收机使用相同晶胞、原子顺序和方案，选择执行机导出的 0.19.0、0.20.0、0.21.0、0.22.0、0.23.0、0.24.0 或 0.25.0 原生成功 ZIP。工作台检查包格式、来源和附件。核对预览并明确同意后，外部记录才能单独保存。原结构文件的标题或换行可不同，四份 CP2K 输入须逐字节相同。外部复核包保留出处，不能再次作为原生结果导入。

`replay_grid(project, plan, files)` 只接收工作台拆分出的科学文件字典，键为规范相对名，值为 bytes。每点标准输出上限 10 MiB，诊断 1 MiB，其他单文件 256 KiB。无文件写入，不读取引擎配置。仅接受四点全部正常结束且收敛、整批限时 1200 秒、单点限时 300 秒的原生记录。检查 UTF-8 文本、日志时间顺序、跨点程序和参数回显、程序与数据摘要的内部一致性，重新解析能量和逐原子力，重建 JSON 和 CSV 逐字节核对。返回原生摘要和重建的科学文件，保留经过复核的输出及诊断原文。失败抛出 `ValueError`，不返回局部结果。异常时钟、文本编码、截断或无法核实的输出格式可能导致拒绝。复核只检查现有输入、文本和派生值的一致性，无法认证发送者、外部程序或实际执行过程。

0.20.0 从唯一的 `&SUBSYS / &CELL` 区块核对晶格 A、B、C。含硼、碳的 `&COORD` 原子行与晶格分别读取。0.19.0 因此中止的旧记录保留失败状态，仍可查看原件。要获得完整四点对照，需在修复版重新确认执行。

## 使用边界

缺少 SCF 收敛或结束标记、出现多段或截断时不认定成功。明确未收敛、异常退出和超限均按失败处理。ENERGY_FORCE 缺失完整力表时保留已核实的总能，标记 partial，不填零。只识别 Hartree 和原子单位形式的能量，以及 Eh/bohr 和原子单位形式的力。单点收敛不能验证晶体稳定性、吸附能或参数收敛性。

程序以固定参数 `-i input.inp` 在独立临时目录执行，不使用 shell、MPI 启动器或浏览器参数。每个服务进程限一个批次，1–8 个体系逐个执行，遵循科学岗的中性非磁性、每体系最多 512 原子等限制。默认整批 300 秒。常用 OpenMP 与 BLAS 线程设为 1，监测标准输出 10 MiB、诊断 1 MiB、工作目录顶层 512 MiB 和 256 项。Linux 另对主进程设 8 GiB 地址空间及 512 MiB 单文件软上限。临时文件自动清理。轮询不能保证瞬时硬配额，Windows 和 macOS 未设置内存硬限制。仅使用管理员信任、可独立启动的本机安装，未提供系统级沙箱。

## 验证

`python -m pytest -q tests/solid tests/core/test_grid.py tests/core/test_grid_import.py` 覆盖网格输入、运行、取消、失败、跨机复核与回放。网格用例使用本地合成日志及 Python 替身子进程，包括反向等模力、含硼碳的多元素晶胞、近等能量、跨点错配、重新计算摘要后仍有矛盾的数据和文件损坏。`tests/solid/grid_fixture.py` 只供测试，不代表真实计算。

项目根目录执行 `python -m pytest tests/solid`。测试不启动真实 CP2K，使用 Python 子进程检验参数、隔离、超时、失败、输入篡改、工作台授权与 ZIP 回放。四份 `tests/solid/crystal-*.txt` 为项目验收环境 Linux CP2K 2025.1 八原子晶体硅实测输出摘行，已去掉主机、用户和目录。a 组没有打印力，b 组经显式打印后各含 8 组力，两组各有 12 步 SCF。两种输入的 PBE 总能均为 −31.491228455435234 Eh，PBE-D3 均为 −31.534391729534459 Eh。仅用于回归核对。本岗位在 macOS 复验了原日志、绘图、CSV 和子进程回放，尚未在本机或 Windows 上启动真实 CP2K。

可参照 [CP2K 2025.1 的力输出说明](https://manual.cp2k.org/cp2k-2025_1-branch/CP2K_INPUT/FORCE_EVAL/PRINT/FORCES.html)、[2025.1 的力表实现](https://github.com/cp2k/cp2k/blob/v2025.1/src/force_env_utils.F) 和 [旧版硅晶胞日志](https://github.com/cp2k/cp2k-output-tools/blob/develop/tests/outputs/Si_bulk8.out)。
