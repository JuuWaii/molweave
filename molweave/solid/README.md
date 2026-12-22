# MW-001 周期单点与日志

按共享契约从 `molweave.solid` 导入三个入口。Python 3.11 以上，不新增 Python 依赖。复核输入使用 `molweave.chemistry.write_periodic_inputs`。

- `capabilities()` 只检查本机配置和文件，返回 `{"cp2k":{"available":bool,"detail":str}}`，不会启动探测。管理员将 `MOLWEAVE_CP2K_EXE` 设为受信任的本机 CP2K 命令行程序绝对路径，Windows 要求原生 `.exe`。留空时仍可导入日志和生成输入。
- 可将 `MOLWEAVE_CP2K_DATA` 设为本机数据目录绝对路径。配置后检查 `BASIS_MOLOPT`、`GTH_POTENTIALS`，D3 另查 `dftd3.dat`，通过子进程的 `CP2K_DATA_DIR` 传递。省略时使用程序自身数据目录，实际可用性在运行时验证。
- `run_calculation(project, plan, out_dir, *, engine="cp2k", inputs, timeout=300)` 仅由工作台逐次核验同意和当前方案后调用。传入项目存储已核验的整套 `kind="inp"` 绝对 Path 列表及独立空目录。仅接受就绪的 `cp2k-pbe` 或 `cp2k-pbe-d3`。全批重新生成并核对文件名和每个字节，执行副本只取自新生成内容。拒绝链接、自定义脚本、参数和外部输入。返回 `results`、`files`、`warnings`。文件含有界程序输出、可选诊断与结果 JSON。原始日志可能含主机、用户和路径，分享 ZIP 前请检查。
- `parse_cp2k_log(text, *, system_id="s1")` 只读单次 Quickstep `ENERGY` 或 `ENERGY_FORCE` 日志，最多 10 MiB。Result 的 `normal_termination` 和 `scf_converged` 分开标记，后者可为 null。总能 `energy_eh` 只取 FORCE_EVAL 的 energy 行。可选 `scf_history_eh` 按连续迭代步记录总能（最多 10000 项），`force_vectors_au` 按输出编号 1 至 N 记录笛卡尔力（最多 20000 个原子），`max_force_au` 是单原子力模的最大值，单位 Eh/bohr。图表和 CSV 由 `visual.render_results` 生成。导入日志独立读取方法线索、基组和赝势，未核实其与所选方案或几何的一致性。

## 使用边界

缺少 SCF 收敛或结束标记、出现多段或截断时不认定成功。明确未收敛、异常退出和超限均按失败处理。ENERGY_FORCE 缺失完整力表时保留已核实的总能，标记 partial，不填零。只识别 Hartree 和原子单位形式的能量，以及 Eh/bohr 和原子单位形式的力。单点收敛不能验证晶体稳定性、吸附能或参数收敛性。

程序以固定参数 `-i input.inp` 在独立临时目录执行，不使用 shell、MPI 启动器或浏览器参数。每个服务进程限一个批次，1–8 个体系逐个执行，遵循科学岗的中性非磁性、每体系最多 512 原子等限制。默认整批 300 秒。常用 OpenMP 与 BLAS 线程设为 1，监测标准输出 10 MiB、诊断 1 MiB、工作目录顶层 512 MiB 和 256 项。Linux 另对主进程设 8 GiB 地址空间及 512 MiB 单文件软上限。临时文件自动清理。轮询不能保证瞬时硬配额，Windows 和 macOS 未设置内存硬限制。仅使用管理员信任、可独立启动的本机安装，未提供系统级沙箱。

## 验证

项目根目录执行 `python -m pytest tests/solid`。测试不启动真实 CP2K，使用 Python 子进程检验参数、隔离、超时、失败、输入篡改、工作台授权与 ZIP 回放。四份 `tests/solid/crystal-*.txt` 为项目验收环境 Linux CP2K 2025.1 八原子晶体硅实测输出摘行，已去掉主机、用户和目录。a 组没有打印力，b 组经显式打印后各含 8 组力，两组各有 12 步 SCF。两种输入的 PBE 总能均为 −31.491228455435234 Eh，PBE-D3 均为 −31.534391729534459 Eh。仅用于回归核对。本岗位在 macOS 复验了原日志、绘图、CSV 和子进程回放，尚未在本机或 Windows 上启动真实 CP2K。

可参照 [CP2K 2025.1 的力输出说明](https://manual.cp2k.org/cp2k-2025_1-branch/CP2K_INPUT/FORCE_EVAL/PRINT/FORCES.html)、[2025.1 的力表实现](https://github.com/cp2k/cp2k/blob/v2025.1/src/force_env_utils.F) 和 [旧版硅晶胞日志](https://github.com/cp2k/cp2k-output-tools/blob/develop/tests/outputs/Si_bulk8.out)。
