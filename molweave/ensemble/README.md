# 构象筛查与多帧 XYZ 统计

适用 MW-001 共享契约 v1.4。复用项目的 Python 3.11/3.12、RDKit、NumPy、Pillow 和 visual 画布及文件输出器。已有便携版依赖即可运行。单独安装依赖用 `python -m pip install -r molweave/ensemble/requirements.txt`。模块不联网，不探测或启动外部模拟器。

## 接入

- `rdkit_ready(system) -> bool` 仅检查单个原始体系，不嵌入、不优化、不启动进程。科学岗另核对单体系、已准备几何和无溶剂条件。
- `run_calculation(project, plan, out_dir, *, engine="rdkit", inputs=[], timeout=300)` 调用时须显式传空列表。仅接受已选且可运行的 `rdkit-conformers` 和 `s1`，核对方法、基组标注、键表、原子、电子态与立体化学。Lead 逐次核对用户授权。仅在执行时以当前 Python 隔离运行包内 `_sample.py`，标准输入传 SMILES，超时限 1–300 秒。请将此文件随包分发。
- `analyze_trajectory(project, plan, out_dir, *, system_id="s1", text=...)` 需要已选方案和对应结构，允许仅规划方案。统计不启动进程。Lead 在同一目录另存原文 `trajectory.xyz`。
- 两入口均返回 `{files, figures, results, warnings}`，适合直接交给 `Bundle.collect`。使用已创建的独立目录，文件独占创建。图已含 PNG、SVG 和定量解读，无需再调用 `visual.render_results`。上层记录来源及运行编号。

## 筛查口径

限 512 字符、单一连通有机 SMILES，电荷 0、多重度 1，不含带形式电荷的原子、自由基、同位素、原子映射或片段分组。支持含 C 的 H/C/N/O/F/P/S/Cl/Br/I 组合，须有 MMFF94s 参数。上限 40 个重原子、加氢后 96 原子、10 个 RDKit 可旋转键。检查 [RDKit 可识别的四面体和双键立体化学](https://www.rdkit.org/docs/RDKit_Book.html#stereochemistry)，排除碳累积双键。轴手性等其他类型不能保证被识别。

[ETKDGv3](https://www.rdkit.org/docs/source/rdkit.Chem.rdDistGeom.html) 单线程、种子 1729，目标 24 个，每个最多 30 次嵌入尝试。从 SMILES 重新加氢采样。每个最多 500 步 [MMFF94s 最小化](https://www.rdkit.org/docs/source/rdkit.Chem.rdForceFieldHelpers.html)，仅接受收敛码 0、坐标和势能有限、从三维反推的立体化学一致的项。无有效构象抛出错误，未全部通过标为 partial。按势能升序与已有代表依次比对，固定重原子编号，等权对齐 RMSD ≤ 0.35 Å 且相差 ≤ 0.10 kcal/mol 时归并。可能合并仅氢取向不同的构象或保留对称等价项。势能只供初筛，不能判定全局最低、自由能、布居或速率。

输出代表构象 SDF、多帧 XYZ、最低势能 XYZ、代表表和逐项审计 CSV。代表序号从 1 开始，原始 RDKit ID 从 0 开始。可用时取首个两侧有重原子邻居、两端非 sp 的非环单键，各取编号最小的重原子邻居定义二面角。图中至多显示 5 个代表的二面角示意。

## 导入统计

普通分子、非周期聚合物或材料。输入为 UTF-8 四列 XYZ，坐标单位 Å，帧间原子数、顺序和元素须与准备结构一致。每帧保留一行注释，可空。上限 16 MiB、2–2000 帧、每帧 2–20000 原子、累计 25 万行坐标。请先展开周期边界并核实编号。同元素互换、隐含周期条件和实际时间间隔无法从普通 XYZ 确认。

全原子等权 Kabsch 对齐到第一帧，排除镜像。按几何中心计算回转半径，按对齐后各原子的平均位置计算 RMSF，所有帧等权。低于 10⁻¹⁰ Å 的偏差按数值噪声处理。输出逐帧及逐原子 CSV、对齐轨迹和最接近平均构型的实有帧。未执行 MD 或平衡检验。

两个入口均生成可手工 `source` 的 VMD Tcl 脚本，解压后保持与 XYZ 同目录。[VMD XYZ](https://www.ks.uiuc.edu/Research/vmd/plugins/molfile/xyzplugin.html) 读取标准原文，带 BOM、非 ASCII 注释、D 指数等情况改读对齐坐标。轨迹仅显示原子，不猜键。VMD 帧号和 index 从 0 开始。

## 验证

运行 `python -m pytest tests/ensemble tests/core/test_workbench.py::test_rdkit_then_multiframe_analysis`。macOS arm64、Python 3.11、RDKit 2026.09.3 下通过丁烷实算和 SDF 复算、手性与双键回读、刚体运动及镜像、手工位移水二聚体、失败与上限、API 授权及 ZIP 集成测试。未在该岗位实测原生 Windows、Linux 或真实 VMD。
