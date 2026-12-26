# MW-001 科学方案与输入

按项目契约实现科学方案。依赖主环境 Python 3.11/3.12、NumPy 和 Ensemble 的 RDKit。运行 `python -m pytest tests/chemistry`。此模块不启动引擎、不联网，也不生成文献或模拟结论。

- `propose_plans(project)` 返回 2–3 个候选。按体系、角色、双语目标与电子态分流。仅文字、条件不足或超出模板时可选择规划，`ready=false`、`engines=[]`、`blockers` 说明缺口。无法归类时先提示补充观测量和参照。关键词为受控检索词，合格文献由独立证据决定。
- `write_gaussian_inputs(project, plan, out_dir)` 和 `write_periodic_inputs(...)` 要求已选 ID 及方案与当前输入一致。独立空目录内写主输入（`gjf` 或 `inp`）、说明及适用时的手动续算输入。仅把主输入交给计算岗。用户名称、描述和路径不进入引擎指令。
- `engines` 表明可完成方案中的计算步骤。配置、逐次授权、执行、原始日志和图像由对应模块处理。只按所选方法、基组、介质、几何与电子态核对结果，替代计算不能充当选定路线的实测值。

## GFN2-xTB 与复杂体系

- `xtb_ready(project) -> bool` 从当前项目重算准入条件，不接受历史就绪标记。它表示存在可选的 `xtb-gfn2` 方案，软件安装和单次授权仍须单独检查。新方案含 `recipe_version=2`。已保存的 v0.1 项目沿用原方案，保留既有输入文件和计算顺序。
- 方向可填“GFN2-xTB 固定几何初筛”。限单个已准备的 XYZ、PDB 或单组分 SMILES，气相或显式有限簇，2–256 原子、总电荷 −6 至 +6、闭壳层基态单重态。支持 H、Li、Be、B、C、N、O、F、Na、Mg、Al、Si、P、S、Cl、K、Ca、Ga、Ge、As、Se、Br、I。此清单仅适用于本地模板。核对电子奇偶、轨道容量、分片、近接触与边界，但不能自动证实真实基态、质子化或配体完整性。
- 计算岗在独立环境安装 [xTB 依赖](../compute/requirements-xtb.txt)，管理员将 `MOLWEAVE_XTB_PYTHON` 指向该 Python 解释器。选定后由 `compute.write_xtb_inputs` 离线导出。授权后由 `compute.run_calculation(..., engine="xtb", inputs=[])` 运行，只有整体单点能、梯度、力与部分电荷。片段仅汇总部分电荷。原子力为梯度的负值。
- 聚醚锂离子可对比紧束缚初筛、同构型含色散 DFT 和显式介质的配位分布。邻近核距按输入计算，不能直接指认配位数。有限链需复核链长与端基。多核过渡金属的交换耦合、自旋面和多参考态留作专门规划。周期晶胞另给初始和复核网格，迁移路径、覆盖度与带电缺陷需单独建模。
- 满足 MP2 反平衡条件的三片段体系另附 6 个 `gjf_manual` 文件。核查 A、B、C 分组与相应电荷后手动运行，余下中心用 `-Bq` 保留基函数。用相同冻结几何的主输入 `s1-complex.gjf`（编号随体系而变）及这六个子集的总能计算三体非加和项。不能用片段自身基组能、反平衡校正后的总能或其他层级的能量替换。

## 单锂含氧簇的独立气相复算

可直接选内置“二甘醇二甲醚与锂离子”的原始构型，或将收敛的 GFN2-xTB 松弛结构带入新项目，核对几何、总电荷和自旋。选择“单锂含氧簇 · PySCF 气相单点复算”，预览后单独授权。旧项目的结果与授权不会随坐标继承。计算环境见[计算模块说明](../compute/README.md)。

`li_pbe0_plan(project)` 独立复核原始 XYZ 与准备结构，满足条件时返回 `li-pbe0-svp`，否则抛出中文 `ValueError`。工作台在原候选末尾追加这一项。`propose_plans` 的排序、原有 `pbe0-svp`、HF 和 MP2 的适用范围均保持不变。

- 仅接受一个主体系或复合物 s1，普通非周期 XYZ，2–24 个原子，仅 Li、H、C、O，恰有 1 个 Li 和至少 1 个 O。总电荷显式 +1，多重度显式 1，2–80 个偶数电子。须人工核实闭壳层基态和配体完整性。无隐式介质、无分片，原有分片的四水合锂示例不适用。
- 最近 Li–O 距离限 1.50–3.00 Å。按元素对筛除过近接触，再用 Li–O 和配体内部的短程邻近关系检查整簇连通性。每个 O 须邻近 H 或 C。距离阈值见 [lithium.py](lithium.py)。这会排除脱离第一壳层的独立水分子及裸氧模型，不能据此判定成键、配位数或氧化态。中英文目标识别采用有限词表，仍须核对模型与所问性质。
- [PySCF RKS](https://pyscf.org/user/dft.html) 计算固定坐标的整簇总能，积分网格 level 3，SCF `conv_tol=1e-10`，最多 80 轮，单线程，工作台限时 300 秒。[PBE0](https://doi.org/10.1063/1.478522) 在 PBE 交换中引入 25% 精确交换，保留 PBE 相关，可与紧束缚近似交叉核对。[def2-SVP](https://doi.org/10.1039/B508541A) 采用带极化函数的双 ζ 价层，兼顾离子诱导的密度形变与成本。参见 [PySCF 分子和基组设置](https://pyscf.org/user/gto.html)。以上只说明方法来源，不提供近期分区证据。
- 未加额外色散或弥散函数。小能差应另以更密网格、更大含弥散函数的基组和含色散方法逐项检查。在相同组成、电子态、环境下，每种方法用同一组几何和同一参考构型计算相对能，再对照排序。禁止跨方法相减总能。未做几何优化、验频、独立片段参照或采样，不能由此确定稳定性、结合自由能或动力学。复算不输出原子力或偶极矩。

`tests/chemistry/test_li_pbe0.py` 覆盖内置构型、松弛草稿的坐标头、边界与历史方案。可用该文件的四原子水合锂教学初猜复验。本机 PySCF 2.15.0 在上述设置下得到 −83.6004764148653 Eh，密度矩阵与重叠矩阵乘积的迹约为 12。该数值仅供核对此输入及设置。

## 气相与 ALPB 隐式溶剂对照

在方向中明确“ALPB 配对单点”或“GFN2-xTB 溶剂效应”，在溶剂栏单独指定一种介质。示例 `xtb_alpb_example()` 使用相同的聚醚锂配位初猜、总电荷 +1、单重态，介质为乙腈。独立计划 `xtb-alpb` 只接受已准备的一个 s1、气相和隐式介质共用的非周期有限模型、2–256 个支持元素的原子、整数总电荷 −6 至 +6、闭壳层基态单重态。XYZ、PDB 要有可靠的相对几何，SMILES 限单组分且需检查补氢与构象。

`alpb_solvents()` 按下表顺序返回代码到中文名的映射。可用中文名、完整英文代码或表中别名，忽略首尾空白及英文大小写。未指定、混合、未知、与方向明确冲突的介质均须更正。方向识别依赖有限词表，仍需人工核实溶质和溶剂角色。

| 代码 | 介质 | 其他可用名称 |
| --- | --- | --- |
| water | 水 | H2O、水溶液 |
| acetonitrile | 乙腈 | MeCN、CH3CN |
| methanol | 甲醇 | MeOH |
| ethanol | 乙醇 | EtOH |
| acetone | 丙酮 | — |
| dmso | 二甲基亚砜 | dimethylsulfoxide、dimethyl sulfoxide |
| thf | 四氢呋喃 | tetrahydrofuran |
| toluene | 甲苯 | — |

`alpb_xtb_plan(project)` 重新校验已选方案、原始结构与已保存参数，返回与 `propose_plans` 相同的就绪方案，不执行计算。另经预览授权，`compute.run_xtb_alpb` 串行执行 2 次固定几何单点，共用 600 秒。两侧均用 GFN2-xTB、内置参数化轨道及自洽 D4，保持输入取向、坐标、电荷和多重度相同。电子自洽 accuracy=0.1，最多 250 轮，300 K 只用于电子占据。气相不添加溶剂项，第二侧按 [tblite 0.8.0 的 Python 接口](https://github.com/tblite/tblite/blob/v0.8.0/python/tblite/interface.py) 加入 `Calculator.add("alpb-solvation", solvent, "gsolv")`。旧气相单点、批次、松弛及频率入口不执行本配对。

[Ehlert 等的 ALPB 原始方法论文](https://doi.org/10.1021/acs.jctc.1c00471) 介绍了用于半经验方法的隐式溶剂参数化。[tblite 命名溶剂的构造](https://github.com/tblite/tblite/blob/v0.8.0/src/tblite/api/solvation.f90#L246-L276) 同时组装 ALPB、非静电 CDS 和位移项。[标准态源码](https://github.com/tblite/tblite/blob/v0.8.0/src/tblite/solvation/shift.f90) 定义 gsolv 为 1 L 理想气体到 1 L 液体溶液。该选项的额外标准态位移为零，保留参数化经验位移，不重复加溶剂项，也不自动转换为 1 bar 至 1 mol/L 或 reference 约定。这些资料用于核对方法与实现，不作为近两年期刊分区证明。

两次都成功后，`ensemble.compare_alpb` 给出 ΔE = E(ALPB) − E(gas)，以及同一原子上的力矢量与部分电荷对照。负号只表示该构型下模型总能降低。未优化两相几何，未做频率、热修正、构象平均或显式溶剂采样。微小差异可能随整体取向改变。不能据此直接判断实验溶剂化自由能、溶解度、配位稳定性或反应机理。带电体系需说明电势零点、反离子和壳层选择，阴离子另核验气相电子束缚。可用相同几何的含色散 DFT 分别对照 IEFPCM 和 SMD，逐级检查极化、弥散函数和基组收敛，在各方法内取两相差值。

本机隔离 tblite 0.8.0 对上述聚醚锂初猜实算了表中 8 种介质的独立配对。乙腈例的气相和 ALPB 总能约为 −32.121550、−32.197279 Eh，差值约 −198.8 kJ/mol。均为特定输入的数值复验，无实验或跨平台误差界。

## 多帧固定几何比较

- `batch_xtb_plan(project)` 复核已选的 `xtb-gfn2` 或 `rdkit-conformers`、单一体系 s1、原始坐标或 SMILES 键表和电子态，返回独立的 `xtb-gfn2` 子计划及预览所需的 `purpose`、`assumptions`。不改变原来选择、历史结果或文献。缺少前提时抛出中文 `ValueError`。计划就绪只表示科学模板适用，不代表已有代表构象、已安装引擎或已授权。
- 由工作流核对项目与来源记录，Ensemble 复核每帧的元素、顺序、单位和原子间距。普通 XYZ 与 RDKit 代表构象均限 2–8 帧、每帧 2–256 原子、合计最多 1024 个原子位置。请人工核实同元素原子编号、构型和质子化。即使通过限额与距离筛查也不保证成键正确。
- `xtb_batch_example()` 生成可复现的三帧 XYZ。第一帧完整保留二甘醇二甲醚与锂离子示例，第二、三帧分别从第一帧出发，将 Li24 沿 x 正向移动 0.25 Å、沿 z 正向移动 0.35 Å。其余坐标不动。三帧均为人工构建、未优化的非平衡初猜，不是实验数据或动力学轨迹。
- 逐次预览并授权后由计算模块复核、运行。每批全部通过时才可比较相对能。保留帧序号和原代表号。MMFF94s 与 GFN2-xTB 只能分别计算各自的相对能。二者的绝对数值不能直接相减，最低的输入结构也不能证明自由能最低。

### 两片段刚性距离序列

`distance_xtb_plan(project)` 只生成离线方案。选择 `xtb-gfn2` 后，复核批量单点条件和同一份气相、非周期、闭壳层基态单重态普通 XYZ。要求从 1 编号的两个非空片段互斥且恰好覆盖所有原子。只指定复合物总电荷，不推断或固定各片段电子态。缺失分组、疑似切共价键、开壳层或要求断键、反应路径、自由能时应重新定义研究模型。

1. 在片段 1 选锚 A、片段 2 选锚 B。令 **u** 为原 A→B 单位向量，初始锚距为 R₀。目标距 R 时，固定片段 1，片段 2 每个原子从初始坐标平移 (R−R₀)**u**。保持取向和片内几何。锚距与最近接触距离可以不同。
2. `ensemble.prepare_distance_frames(project, scan=...)` 按 `anchor_a, anchor_b, start_angstrom, stop_angstrom, count` 建帧。距离在 1.0–20.0 Å 内等间距递增，含两端，步长至少 0.01 Å。每批 3–8 帧，各帧 2–256 原子，合计最多 1024 个原子位置。逐帧核对、预览、授权后由 `compute.run_xtb_batch` 逐点求能与梯度，总限时 600 秒。
3. 原结构与各采样点按实际核距筛查。以 [RDKit 共价半径](https://www.rdkit.org/docs/source/rdkit.Chem.rdchem.html#rdkit.Chem.rdchem.PeriodicTable.GetRcovalent) 之和 S 为尺度。任意一对小于 max(0.50 Å, 0.55 S) 时拒绝。跨片段小于等于 max(0.80 Å, 1.16 S) 时拒绝。若一片段仅含 Li、Na、K、Mg、Ca 中的单个原子，且另一原子为 N、O、F、S、Cl、Br、I 之一，跨片系数改用 0.85，避免把常见配位接触当作切键。这些系数是本地初筛规则，可能漏掉拉长键或排除短接触。需人工核对成键、配位、质子化及电子态。

[GFN2-xTB 原始方法](https://doi.org/10.1021/acs.jctc.8b01176) 使用参数化紧凑价层轨道、多极静电和自洽 D4。按 [tblite 接口](https://tblite.readthedocs.io/en/latest/api/python.html) 读取整个复合物总能（Eh）和梯度（Eh/Bohr）。原子力为负梯度。沿平移坐标的力为片段 2 所有原子力之和在 **u** 上的投影，不能用最大原子力模长替代。全部成功后比较 E(R)−min E(Rᵢ)。最远点仍可能有显著作用，最低采样帧不能确定平衡距离、过渡态、最低能路径、势垒、结合能、键解离能或自由能。另取单帧松弛会解除刚性约束。

同几何对照可用 ωB97X-D/6-31++G(d,p) 单点。Gaussian 输入仅对应当前结构，需将各待核对帧分别建项，按同一个参考帧在各方法内取能差，再用更大含弥散和极化函数的基组检验收敛。冻结相互作用能需要独立的片段参照与电荷、自旋核对。[反平衡处理](https://psicode.org/psi4manual/master/nbody.html) 还要按复合物全基组计算片段。本序列每帧只做一次整体单点，不调用五步反平衡，不给出 BSSE 校正。

| 教学初猜 | 分片及锚 | 本机隔离 tblite 0.8.0 的 7 点检查 |
| --- | --- | --- |
| `xtb_distance_example()` 水二聚体 | 1–3 与 4–6，O1→O4，2.6–3.8 Å | 最低采样点在 3.0 Å，最大原子力仍约 0.00888 Eh/bohr。互换两组及锚点后另测 3 帧，总能与各原子力在测试容差内一致。 |
| 复制二甘醇二甲醚与锂离子，保留 +1 单重态 | 1–23 与 24，O2→Li24，2.0–2.6 Å | 最低采样点在区间下端。O8–Li24 同时从约 2.15 缩至 1.91 Å，整簇能量变化不能归属单一 Li–O 接触。 |

## 实验性气相局部几何松弛

- `relax_xtb_plan(project, *, precision="standard")` 在已选主方案下产生独立的 `xtb-relax` 子计划。复核原始结构、电荷、单重态与单点资格，限单个非周期气相分子或显式有限簇。缺省仍返回原标准计划，`precision="tight"` 才生成精细计划，未知档位抛出 `ValueError`。仍使用同一个隔离 tblite 环境。既有 0.1–0.3 方案按原规则读取，发起新的松弛须另过当前目标与组成核查。筛查只能发现部分矛盾，无法从元素表证实成键与真实电子态。
- 选 `xtb-gfn2` 时可从原结构或完整成功的本项目批次取一帧。选 `rdkit-conformers` 时先进行代表构象的 xTB 批量单点，再按帧号取回原代表。工作流核对来源与校验值，经 `ensemble.prepare_relaxation` 预览后单独授权，`compute.run_xtb_relaxation` 计算，`ensemble.summarize_relaxation` 汇总。禁止用未完成批次或未核对的新坐标替代起点。
- `xtb_relax_example()` 返回四水合锂离子示例。Li⁺ 在原点，四个水分子的 O 沿四面体方向放在距 Li⁺ 1.99、2.06、1.97、2.03 Å 处，O–H 约 0.9572 Å，H–O–H 约 104.52°。人为设置各水的取向，初猜尚未优化。全簇 13 原子、总电荷 +1、单重态，无隐式介质。分片标识不约束几何和电荷重分配。
- 本地实现按 [tblite API](https://tblite.readthedocs.io/en/latest/api/python.html) 逐点评估总能与梯度，用笛卡尔 L-BFGS 和回溯线搜索更新坐标。每次试探需完成电子自洽。另以最大原子力向量模长判断几何收敛。两档至多评估 2×步数预算+1 次，含起点和实际评估的试探点，限时 600 秒。这里使用工作台自定阈值，原生 [xtb 优化器](https://xtb-docs.readthedocs.io/en/latest/optimization.html) 有自己的算法和收敛标准。
- 仅成功且双收敛才能接续 `relaxed.xyz`，失败时末次接受点仅供排查。松弛步骤本身未做 [Hessian 和频率检验](https://xtb-docs.readthedocs.io/en/latest/hessian.html)，不能认定极小值。比较多个起点并检查解离、质子转移和配位重排。另用支持对应元素的含色散 DFT 同级优化与验频，检查弥散函数和基组敏感性。气相能量变化不能直接推出溶液自由能或构象布居。原单点方案的文献不能直接充当优化证据。

### 标准与精细

| 工作台档位 | 原子数 | 默认步数 | 可选步数 | tblite accuracy | 最大原子力上限（Eh/bohr） |
| --- | ---: | ---: | ---: | ---: | ---: |
| standard | 2–96 | 80 | 1–120 | 0.1 | 0.0005 |
| tight | 2–32 | 200 | 1–240 | 0.0001 | 0.00001 |

精细档复用频率核验的元素、质量和模型适用性检查。两档都能从合格的原结构或批次帧起步。仅精细档还可选择本项目同一方案一次成功的标准末态继续，旧项目无档位字段的标准记录需经工作流复核。不得接续失败点或已有精细末态。每次独立预览并授权，原记录保留。

[输入参数 accuracy](https://tblite.readthedocs.io/en/latest/api/python.html) 控制电子自洽数值阈值，具体缩放见 [tblite 0.8.0 实现](https://github.com/tblite/tblite/blob/v0.8.0/src/tblite/xtb/singlepoint.f90#L124-L125)。精细档可减少梯度噪声，将几何力阈值降到标准档的 1/50。每次电子求解和几何迭代数均可能增加，仍使用同一 GFN2-xTB 参数化模型。不能据此给出实验准确率。若比较能量差，先按同一精度重算各候选。频率中心重算与精细松弛均用 accuracy=0.0001，但中心检查有独立的 0.0005 Eh/bohr 上限，未通过精细松弛的结构不能据此接回。

从标准末态精修，本机线性 CO₂ 用 2 步达到力阈值，二甘醇二甲醚与 Li⁺ 用 112 步。四水合锂标准末态精修 200 步后最大力约 4.68×10⁻⁵ Eh/bohr，240 步仍未通过。另取原标准末态的第一个虚频振型，向两侧各作最大位移 0.10 Å 的独立初猜，使用 240 步预算。一侧在第 209 步通过，核验得到 33 个模式、5 个低频、0 个负波数，另一侧耗尽预算。振型符号任意，结果依赖起点和数值环境。不能据此比较两侧稳定性、认定全局最低能或指定反应方向。

## 松弛后谐振频率核验

- `frequency_xtb_plan(project)` 复用松弛准入，返回独立 `xtb-frequencies` 子计划，附 `purpose`、`assumptions` 和 `limitations`。限 2–32 个已支持元素的原子、非周期气相、闭壳层基态单重态。质量采用计算模块的 [CIAAW 简表](https://ciaaw.org/abridged-atomic-weights.htm)，不支持同位素替换和自定义质量。当前词表能识别部分不适用情形，仍需核对输入标签。周期声子、体相聚合物振动和非谐修正需单独建模。有限链段的局部模式需核实端基与链长效应。
- 在 `xtb-gfn2` 或 `rdkit-conformers` 主方案下选择本项目一次成功的松弛记录。工作流核对原始记录、收敛状态与末态 XYZ，单独预览并授权后运行 `compute.run_xtb_frequencies`。科学计划本身不选择结果、不启动引擎。0.4 原有方案及成功松弛仍可用，不用重新定义原体系。原单点及松弛文献不会成为频率方法的实证。
- 沿用 GFN2-xTB 的能量模型与内置价层轨道，避免换势能面引入额外残余力。计算模块将电子自洽 accuracy 设为 0.0001，先复核中心最大原子力模长 ≤ 0.0005 Eh/bohr。再对每个坐标分别作 ±0.005 Å 和 ±0.010 Å 解析梯度中心差分，含中心共 12N+1 次评估，最多 385 次，限时 600 秒。电子自洽、力阈值及 Hessian 数值检查各自独立，未完整通过时不报告部分模式。
- 投影整体平移和转动后，在质量加权振动子空间求解。末态质量加权转动矩阵的最小与最大奇异值比 ≤ 10⁻⁷ 时取线性 3N−5 个模式，≥ 10⁻³ 时取非线性 3N−6 个模式，中间区域拒绝强行分型。负曲率用负波数表示虚频。主波数 f 和对照 g 按有符号升序逐项对照，单位均为 cm⁻¹。任一绝对值 < 100、f×g ≤ 0 或 |f−g| > max(5, 0.01×|f|) 均标记待复核。主频 f < 0 与 |f| < 100 会重叠。步长差用于筛查数值敏感性，简并或换序时应看整个相关子空间。
- 检查可疑振型时可分别取最大原子位移 0.1 Å 的正负两侧作为新初猜，核对间距和成键后独立松弛。振型相位任意，位移不能替代反应路径。过渡态须另做鞍点优化、目标虚频与双向 IRC 验证。未检出负波数仍应核对残余力、其他构象和更高层次方法。建议选支持相应元素的含色散 DFT 同级优化与验频，检查极化、弥散函数和基组收敛。核验不提供红外或拉曼强度、实验谱、热化学校正或自由能。

### 本机复验

选内置示例后选 GFN2-xTB，从原结构以 80 步预算松弛，再选成功末态单独核验频率。下表为本机隔离 tblite 0.8.0 的实际结果，只用于复核流程和判据。

| 气相初猜 | 原子数 | 评估次数 | 振动模式 | 负波数 | 低频 | 待复核 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 线性二氧化碳 | 3 | 37 | 4 | 0 | 0 | 0 |
| 四水合锂离子 | 13 | 157 | 33 | 4 | 5 | 5 |
| 二甘醇二甲醚与锂离子 | 24 | 289 | 66 | 0 | 3 | 3 |

`xtb_frequency_example()` 返回线性 CO₂ 手工初猜，两侧 C–O 各 1.20 Å。主步长的两个弯曲模式均约为 601.10 cm⁻¹，可结合[线性 CO₂ 的振动自由度与简并](https://www.eng.buffalo.edu/~ajs42/pchem/co2/co2.html)理解四个模式与实验峰数的区别。四水合锂的第 4 个排序位置约为 −15.95 与 −31.90 cm⁻¹，需检查步长与水分子取向，不能据此指定过渡态。这组初猜的四个负波数中有三个落入低频区。聚醚锂需另检查扭转、配位与构象依赖。不同起点与数值环境可能给出不同的低频排序。

## 材料目标的适用边界

- 掺杂氧化物薄膜的电子结构与载流子变化优先比较周期 HSE06 缺陷超胞、CP2K 基线和电荷中性统计。首尾两项均需外部数据与工具。Zn 超出本地 CP2K 元素清单。参见 [ZnO 本征点缺陷](https://www.sciencedirect.com/science/article/pii/S0022024805011656) 与 [带电薄膜静电修正](https://journals.aps.org/prb/abstract/10.1103/PhysRevB.97.205425)。
- 发光共轭聚合物优先比较封端寡聚体序列的 TD-wB97XD 与 TD-B3LYP。仅对合格的有限链坐标生成垂直吸收输入。发射态优化、态跟踪和周期薄膜 GW/BSE 另行规划。可参照 [寡聚噻吩链长与激发态研究](https://pubmed.ncbi.nlm.nih.gov/26627433/)。
- 双核配合物需先确认至少两个局域磁中心。若仅 Cu(II) 含未成对电子，Zn(II) 与配体闭壳层，不能按双自旋模型拟合交换常数。参见 [破缺对称与交换耦合](https://orca-manual.mpi-muelheim.mpg.de/contents/spectroscopyproperties/magnx.html)。

## 边界与接入

- Gaussian 09 常规模板限 H/B/C/N/O/F/Si/P/S/Cl、每体系 80 原子内，MP2 限 32 原子。只在新增的 wB97XD/6-31++G(d,p) 单点复核中额外覆盖 Li、Na、K、Mg、Ca。未填溶剂时按气相处理，溶液按受控名称使用 IEFPCM 或 SMD。多重度大于 1 用非限制解，阴离子使用弥散基组。TS 需明确角色与猜测几何，QST2 需逐原子映射的两端 XYZ，无法自动确认同元素原子的映射。IRC 的 `gjf_manual` 文件须检查唯一目标虚频后，按说明从本地保存的 .chk 副本继续。NCI/QTAIM 只提供波函数来源，荧光路线从垂直吸收起步。优化、单点及后续分析不可相互替代。
- 水二聚体可选含色散的结构频率、PySCF 专用 `pbe0-svp`（最多 24 原子）或 `hf-sto3g` 教学单点（最多 12 原子）。冻结片段按 1 起算分组，PySCF 仅用核实过的中性单重态水片段。Gaussian CP 同时给复合物、冻结片段及反平衡输入。若目标明确为 MP2，提供 MP2/aug-cc-pVDZ。一般非水片段需按分组顺序另附 `fragment` 体系以核实组成及电荷，限单重态。CP 使用复合物截取坐标。未提供片段的单点只给整体能量。
- CP2K 的 `cp2k-pbe`、`cp2k-pbe-d3` 输出固定晶胞 ENERGY_FORCE，配置后可授权运行。仅限右手晶胞、非磁性整数占据、中性单重态、512 原子内，元素表见 periodic.py。起始 k 网格、基组与密度截断须收敛测试。周期吸附还需参照与多构型比较。能带、NEB、MD、金属自旋面和多参考方法等明确列出外部步骤。
- 丁烷等符合 `ensemble.rdkit_ready` 的单一中性有机 SMILES 构象请求优先给 `rdkit-conformers`。只比较力场势能。已有非周期结构可导入同原子序、已展开周期边界的多帧 XYZ。它只能做几何统计。生物大分子限既有数据的非操作性物化描述。
- 文字分类依赖关键词，无法自动判定真实价态、过渡态、溶剂环境、磁序或危险用途。研究前需由专业人员检查输入与假设。

## 验证记录

- 本机隔离 tblite 0.8.0 的四水合锂初猜在 13 步、15 次评估后达到力阈值，最大原子力模长从 0.00791609 降至 0.00034570 Eh/bohr。限 1 步时电子自洽成功、几何未收敛，仅留诊断用 `last.xyz`。同环境下二甘醇二甲醚与 Li⁺ 原结构、三帧示例第 2 帧和丁烷代表序号 2 分别在 60、64、4 步通过判据。步数依赖起点和数值环境，不能据此评价不同物种稳定性。
- 三帧锂配位示例与按代表序号 2、1 取出的丁烷构象均经本机隔离 tblite 0.8.0 批量单点实算。三帧锂配位输入的总能依次约为 −32.12154978、−32.11953819、−32.11499923 Eh。第一帧与原单帧能量一致。本次只核对固定几何结果和原子力，不由三点推断稳定配位构型。
- 本机在隔离 tblite 0.8.0 环境通过工作流实算二甘醇二甲醚与 Li⁺ 示例（24 原子、总电荷 +1、单重态），固定几何总能约 −32.1215497792 Eh，最大原子力模长约 0.017904 Eh/Bohr。另测 7 原子水合锂簇与 93 原子封端聚醚。后者默认 SMILES 嵌入失败，改用 RDKit 随机坐标初始化和 MMFF94s 松弛生成的 XYZ。均按输入坐标计算，不代表优化极小值。独立复测时可按计算模块说明启用受控实算测试，包括有限差分与故意不收敛的案例。
- 启用独立 tblite 实算后，298 项化学测试覆盖路由、资格、片段、自旋、反应守恒、溶剂、过渡态、写入安全、周期晶胞、多帧导入、松弛和谐振核验边界。项目示例中 20 份 Gaussian 输入经 ASE 3.30 读回元素与坐标（含 QST2 双端几何，片段标记及 IRC 另做文本检查），2 份硅晶胞输入经 cp2k-input-tools 0.9.3 解析。未实跑商业 Gaussian 09。独立解析器不验证量化程序的所有选项。
- 通过计算岗在项目示例水二聚体上实跑 PySCF 2.15.0 的 PBE0/def2-SVP，五个单点收敛。冻结几何的相互作用能 −28.704 kJ/mol，BSSE 校正量 +8.959 kJ/mol，校正后 −19.745 kJ/mol。该示例不含色散校正、结构松弛或热力学修正。
- 核对总负责人 Linux CP2K 2025.1 硅晶胞复跑日志。PBE 与 PBE-D3 均有 8 组原子力，显式打印力前后对应总能相同。未在此岗位独立安装或运行 CP2K。

## 技术资料

[GFN2-xTB 原始论文](https://pubs.acs.org/doi/full/10.1021/acs.jctc.8b01176) 说明多极静电、自洽 D4 与解析梯度。占据和梯度接口见 [tblite Python API](https://tblite.readthedocs.io/en/latest/api/python.html)，电子态限制见 [标准与自旋极化方法的差异](https://xtb-docs.readthedocs.io/en/latest/spgfn.html)。三体手动复核参见 [Gaussian 09 虚原子定义](https://www.umsyar.com/g09/m_molspec.htm) 和 [多体能量定义](https://ampere.physics.udel.edu/~szalewic/ccpol23/def_MB-terms.pdf)。这些是方法资料，不能据此判定近期文献的分区资格。

Gaussian 09 手册的 [DFT](https://thiele.ruc.dk/~spanget/help/g09/k_dft.htm)、[基组](https://thiele.ruc.dk/~spanget/help/g09/m_basis_sets.htm)、[Counterpoise](https://thiele.ruc.dk/~spanget/help/g09/k_counterpoise.htm)、[优化](https://thiele.ruc.dk/~spanget/help/g09/k_opt.htm)、[频率](https://thiele.ruc.dk/~spanget/help/g09/k_freq.htm)、[IRC](https://www.cenapad.unicamp.br/parque-computacional/software/ambiente-dell-lovelace/g09ur/k_irc.htm)、[SCRF](https://thiele.ruc.dk/~spanget/help/g09/k_scrf.htm)、[TD](https://thiele.ruc.dk/~spanget/help/g09/k_td.htm) 与 [Pop](https://thiele.ruc.dk/~spanget/help/g09/k_population.htm) 对应分子模板。CP2K 使用官方 [BASIS_MOLOPT](https://github.com/cp2k/cp2k/blob/master/data/BASIS_MOLOPT) 和 [GTH_POTENTIALS](https://github.com/cp2k/cp2k/blob/master/data/GTH_POTENTIALS)，参见 [k 点](https://manual.cp2k.org/trunk/methods/dft/k-points.html) 与 [原子力输出](https://manual.cp2k.org/trunk/CP2K_INPUT/FORCE_EVAL/PRINT/FORCES.html)。构象筛查参考 [RDKit 多构象接口](https://rdkit.org/docs/GettingStartedInPython.html)。
