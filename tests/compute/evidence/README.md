# 单点、局部几何松弛与谐振频率实算记录

## GFN2-xTB

使用内置的二甘醇二甲醚与锂离子初猜，在 macOS ARM64、Python 3.11.17、NumPy 2.4.6、tblite 0.8.0 上完成气相单点。24 个原子，电荷 +1，单重态，56 个价电子。三处输入 Li–O 距离约为 2.10 Å。配体先以距离约束松弛，随后放置 Li⁺，整个簇未经几何优化。

[复算参数与坐标](xtb-gfn2/s1-xtb-job.json) · [自洽迭代表](xtb-gfn2/s1-xtb.out) · [原始数值](xtb-gfn2/s1-xtb-raw.json)

SCC 在第 12 轮收敛，总能 −32.12154977917656 Eh，最大原子力为第 2 个原子 O 上的 0.0179036763 Eh/bohr。第 24 个原子 Li 的模型部分电荷为 +0.67666581 e，全部原子的部分电荷之和为 +1.000000 e。沿 Li 的 x 轴分别平移 ±0.001 bohr 并固定其他原子，中心差分梯度为 +0.00212986254 Eh/bohr，解析梯度为 +0.00212986230 Eh/bohr。对应原子力分量取负号。

按[计算模块说明](../../../molweave/compute/README.md)运行 `python -m pytest tests/compute/test_xtb.py`。默认只回放归档和验证异常分支。另开真实计算后会重算中心及位移几何、三片段 Li(H₂O)₂⁺、86 原子封端聚醚，并强制一轮迭代验证未收敛处理。聚醚的初始 UFF 松弛在本机 300 步内未收敛，测试仅核对固定几何下的电子自洽、数据维数及守恒。任何一项都不证明构型稳定或给出结合自由能。

### 同一聚醚锂几何的气相与 ALPB 乙腈对照

使用内置“聚醚锂与乙腈溶剂对照”示例，在上述环境用两个独立进程各做一次固定几何单点。两个输入保留相同原子顺序、取向、总电荷 +1 和单重态。均使用精度参数 0.1、最多 250 轮电子自洽和 300 K 电子占据。第二项添加 `alpb-solvation`、`acetonitrile`、`gsolv`。

| 介质 | 自洽轮数 | 总能 / Eh | 最大原子力 / Eh bohr⁻¹ | Li24 部分电荷 / e | 证据 |
| --- | ---: | ---: | ---: | ---: | --- |
| 气相 | 12 | −32.12154977918 | 0.01790368 | +0.676666 | [输入](xtb-alpb/s1-xtb-gas-job.json) · [日志](xtb-alpb/s1-xtb-gas.out) · [数值](xtb-alpb/s1-xtb-gas-raw.json) |
| ALPB 乙腈 | 12 | −32.19727949958 | 0.01614389 | +0.672104 | [输入](xtb-alpb/s1-xtb-alpb-job.json) · [日志](xtb-alpb/s1-xtb-alpb.out) · [数值](xtb-alpb/s1-xtb-alpb-raw.json) |

ALPB 减气相的总能差约为 **−198.83 kJ/mol**。两个模型中的最大力均出现在 O2，各自的原子部分电荷之和与 +1 e 之差都小于 10⁻¹² e。沿 Li24 的 x 轴移动 ±0.001 bohr，按负中心差分得到的力分别为 −0.00212986 和 −0.00199348 Eh/bohr，与解析力分量偏差均小于 10⁻⁸ Eh/bohr。差值只描述该固定几何和取向下的模型对照。隐式介质数值可能受整体取向影响，不能把末位差异解释为物理效应，也不能直接推断实验溶剂化自由能、结合能或溶解度。

`python -m pytest tests/compute/test_alpb.py` 默认离线回放上述两项，检查记录缺失、错配、超时和失败处理。按[计算模块说明](../../../molweave/compute/README.md)配置独立解释器并设置 `MOLWEAVE_TEST_XTB=1` 后，可重算聚醚锂的配对与差分，并对内置水分子 PDB 分别做八种介质的配对。配对中一侧失败时不生成差值或对照图。

### 三帧 GFN2-xTB 复算

在上述隔离环境中固定同一配体，独立计算三组人工几何。相对电子能按 (Eᵢ − Eₘᵢₙ) × 2625.49963948 得到。仅比较本批输入几何，不能据此确定平衡配位或反应路径。

| Li24 位移 / Å | 总能 / Eh | 相对能 / kJ mol⁻¹ | 最大力 / Eh bohr⁻¹ | 逐帧证据 |
| --- | ---: | ---: | ---: | --- |
| 原位 | −32.12154977918 | 0 | 0.017904 | [输入](xtb-gfn2/batch/s1-xtb-f01-job.json) · [日志](xtb-gfn2/batch/s1-xtb-f01.out) · [数值](xtb-gfn2/batch/s1-xtb-f01-raw.json) |
| x +0.25 | −32.11953819213 | 5.28142 | 0.015707 | [输入](xtb-gfn2/batch/s1-xtb-f02-job.json) · [日志](xtb-gfn2/batch/s1-xtb-f02.out) · [数值](xtb-gfn2/batch/s1-xtb-f02-raw.json) |
| z +0.35 | −32.11499923092 | 17.19846 | 0.016962 | [输入](xtb-gfn2/batch/s1-xtb-f03-job.json) · [日志](xtb-gfn2/batch/s1-xtb-f03.out) · [数值](xtb-gfn2/batch/s1-xtb-f03-raw.json) |

`python -m pytest tests/compute/test_xtb_batch.py` 默认离线回放三帧及异常分支。配置解释器并设置 `MOLWEAVE_TEST_XTB=1` 后会重新计算三帧、RDKit 丁烷代表构象及重复坐标分片样例，还将仅在测试中限制第二帧自洽迭代至一轮，验证该帧不收敛时仍保存其他两帧的真实数值。

### 刚性两片段距离序列

以下三点来自独立的水二聚体批次。锚为 O1 和 O4，固定第一片段并沿原 O1→O4 方向平移第二片段。tblite 0.8.0，GFN2-xTB，气相闭壳层，总电荷 0，300 K 电子占据，单点精度参数 0.1。原始几何见“水二聚体距离序列”示例。每个输入都保留采样参数和原始 XYZ 摘要。

| 实测锚距 / Å | 总能 / Eh | 本批相对能 / kJ mol⁻¹ | 最大原子力 / Eh bohr⁻¹ | 逐帧证据 |
| ---: | ---: | ---: | ---: | --- |
| 2.6 | −10.14439724971 | 5.61520 | 0.01565962 | [输入](xtb-gfn2/distance/s1-xtb-f01-job.json) · [日志](xtb-gfn2/distance/s1-xtb-f01.out) · [数值](xtb-gfn2/distance/s1-xtb-f01-raw.json) |
| 3.2 | −10.14653596551 | 0 | 0.00834496 | [输入](xtb-gfn2/distance/s1-xtb-f02-job.json) · [日志](xtb-gfn2/distance/s1-xtb-f02.out) · [数值](xtb-gfn2/distance/s1-xtb-f02-raw.json) |
| 3.8 | −10.14436837301 | 5.69101 | 0.00676581 | [输入](xtb-gfn2/distance/s1-xtb-f03-job.json) · [日志](xtb-gfn2/distance/s1-xtb-f03.out) · [数值](xtb-gfn2/distance/s1-xtb-f03-raw.json) |

`python -m pytest tests/compute/test_xtb_distance.py` 默认回放上述三点。配置独立解释器并显式设置 `MOLWEAVE_TEST_XTB=1` 后，另行实算下列两组七点序列。以各自最低采样总能为零，不跨批次比较。

| 体系与锚 | 范围 / Å | 依距离升序的相对电子能 / kJ mol⁻¹ |
| --- | --- | --- |
| 水二聚体 O1→O4 | 2.6–3.8，步长 0.2 | 7.35929，0.32239，0，1.74410，3.84729，5.78747，7.43511 |
| 二甘醇二甲醚与锂离子 O2→Li24，总电荷 +1 | 2.0–2.6，步长 0.1 | 0，0.51753，0.78784，3.52738，7.02420，11.19017，15.99327 |

每组七点测试还在第 4 帧将第二片段整体额外移动 ±0.001 Å，以中心差分核对能量导数。解析值为第二片段合力沿扫描轴投影取负，再除以 0.529177210544 Å/bohr。另有一次测试将末帧电子迭代上限临时压到 1 轮，实际触发不收敛，全批不提供最低帧或相对能。三点与七点水二聚体的最低采样点不同，聚醚锂的最低采样点在左端点。固定几何离散取样不能确定平衡距离、结合能或自由能。

### 四水合锂离子局部松弛

内置 [Li(H₂O)₄]⁺ 初猜共 13 个原子，气相，电荷 +1，单重态。使用上述独立环境中的 tblite 0.8.0 解析梯度和笛卡尔 L-BFGS。电子占据温度 300 K，SCC 精度参数 0.1，每次最多 250 轮。预算为 80 个接受步、161 次电子评估、600 秒。

[复算输入](xtb-relax/s1-xtb-relax-job.json) · [逐行原始记录](xtb-relax/s1-xtb-relax.out)

本次评估 15 次，接受 13 步。总能从 −20.31486300621 降至 −20.31885535862 Eh，末点减起点为 −10.48192 kJ/mol。最大原子力向量范数从 0.00791609 降至 0.00034570 Eh/bohr，达到 0.0005 Eh/bohr 阈值。该能量变化不能作为水合自由能或结合能，未用频率验证极小值。

`python -m pytest tests/compute/test_relaxation.py` 默认回放上述输入与记录，并测试损坏日志、异常几何、无下降步和超时。按[计算模块说明](../../../molweave/compute/README.md)开启真实计算后，另测本例、24 原子锂配位簇、RDKit 丁烷批次选帧、步数耗尽与电子不收敛。两种含锂体系用独立单点脚本复核末点能量和逐原子力。

### 精细松弛与回溯试探

同一独立环境以两个 H 原子相距 1.0 Å 为初猜，气相中性单重态，精细档 accuracy=0.0001，力阈值 0.00001 Eh/bohr，预算 200 步、401 次电子评估。

[精细复算输入](xtb-tight/s1-xtb-relax-job.json) · [含回溯试探的原始日志](xtb-tight/s1-xtb-relax.out)

本例共 7 次电子评估，接受 5 步。第 3 次试探被拒绝，第 4 次评估对应第 2 个接受步。末点总能为 −0.98268617459 Eh，最大原子力模长为 6.5290 × 10⁻⁷ Eh/bohr。回放会重建实际搜索方向并检查步长和能量下降，拒绝点不计入接受轨迹。

运行 `python -m pytest tests/compute/test_tight.py` 可离线验证上述数据、预算与日志异常，以及旧标准记录。开启真实引擎后，另测线性 CO₂ 和二甘醇二甲醚与锂离子由标准末点精修、重新核验频率以及精修步数不足时的终止。工作台默认预算不保证收敛。内置四水合锂在本机从原初猜直接精修和从标准末点精修均在 240 步仍未达到精细力阈值。

### 线性 CO₂ 双步长谐振核验

内置线性 CO₂ 的两个 C–O 初始距离均为 1.20 Å。气相中性单重态按上述松弛标准收敛后，用 tblite 0.8.0 重算中心与正负位移的 37 组解析梯度，SCC 精度参数 0.0001，最多 250 轮，电子占据温度 300 K。中心最大原子力模长 0.000340572 Eh/bohr。按 O、C、O 的天然元素标准原子量 15.999、12.011、15.999 u 做质量加权，投影 3 个平移和 2 个转动自由度。

[松弛末态](xtb-frequencies/geometry.xyz) · [复算输入](xtb-frequencies/s1-xtb-frequencies-job.json) · [中心及全部位移梯度](xtb-frequencies/s1-xtb-frequencies.out)

| 位移步长 (Å) | 有符号波数 (cm⁻¹) | 原始 Hessian 最大不对称度 (Eh/bohr²) |
| ---: | --- | ---: |
| 0.005 | 601.1028、601.1028、1424.1539、2592.0301 | 0.000008342 |
| 0.010 | 601.2290、601.2290、1424.5195、2592.7142 | 0.000033370 |

前两项为简并弯曲模式。表中为模型下的谐振波数，未算强度。复验原子重排、平移及旋转后的同一线性分子得到一致结果。四水合锂的另一组本机实算含一个从 −15.95 变为 −31.90 cm⁻¹ 的小负频，须核查残余力、数值误差和局部构型，不能据此判定过渡态。

运行 `python -m pytest tests/compute/test_frequencies.py` 可离线从原始梯度重建两组 Hessian、检查单位和模式、分别测试错误归档与步长敏感性。按[计算模块说明](../../../molweave/compute/README.md)启用真实引擎后，另算 H₂、水、两种排列的 CO₂、四水合锂和聚醚锂，验证残余力超限和电子不收敛时停止。

## PySCF

以下五次任务在 macOS ARM64、Python 3.11.17、PySCF 2.15.0、NumPy 2.4.6、SciPy 1.17.1 上完成，PBE0 采用 LibXC 7.1.2。每一目录的 s1 表示该次计算的首个体系。-job.json 记录输入坐标（Å）、电子态和数值选项。.out 为实际标准输出。-result.json 含逐项收敛结果、输入和输出的 SHA-256。网格由复算生成，不在测试目录内重复保存。

| 方法 | 水总能 / Eh | 水二聚体总能 / Eh | 未校正相互作用能 / kJ mol⁻¹ | BSSE 校正量 / kJ mol⁻¹ | CP 校正后 / kJ mol⁻¹ |
| --- | ---: | ---: | ---: | ---: | ---: |
| [HF/STO-3G](hf-sto3g/dimer/s1-pyscf.out) | −74.9629558769 | −149.9338465376 | −20.856980 | +14.880581 | −5.976399 |
| [PBE0/def2-SVP](pbe0-svp/dimer/s1-pyscf.out) | −76.2762559593 | −152.5634431278 | −28.704011 | +8.959188 | −19.744823 |

[水阳离子 PBE0/def2-SVP](pbe0-cation/s1-pyscf.out) 使用同一水单体坐标、电荷 +1、多重度 2 和 UKS，能量为 −75.8242209744 Eh，⟨S²⟩ 为 0.752533 ℏ²。此项用于验证开壳层路径。

二聚体 O···O 距离为 2.900 Å。两组冻结单体几何略有差异，故分别计算。记全体系能量为 E，单体自身基组能量和为 A，保留其余片段基函数、去除其电子和核电荷后的单体能量和为 B。未校正值为 E − A，[反平衡校正](https://psi4.github.io/psi4docs/master/nbody.html)后为 E − B，校正量为 A − B。[CODATA 2022 Hartree](https://physics.nist.gov/cgi-bin/cuu/Value?Ahr%7Csearch_for=atomnuc) 结合阿伏伽德罗常数得到 1 Eh ≈ 2625.49963948 kJ/mol。

HF 最小基组对 BSSE 高度敏感。PBE0 未加色散，def2-SVP 缺少弥散函数。此例不含几何优化、零点、熵、溶剂及标准态校正。两条路线均不能据此给出结合自由能或验证真实稳定构型。

按[计算模块说明](../../../molweave/compute/README.md)配置独立解释器，在明确授权后开启真实复算测试。运行 `python -m pytest tests/compute/test_run.py -k "real or archived"` 会用相同几何重新选择方案，并比较归档能量和 CP 差值。不同硬件与库版本的最后几位可能有差异。

### 水簇差分电子密度

在同一 PySCF 2.15.0 环境，以内置水二聚体及合成的三水、八水几何验证全簇和每个带 ghost 基函数的中性单重态水片段。表中极值来自真实 65³ 网格。每份差分文件使用相同的原子坐标与基函数排列，Δρ 为全簇电子密度减去所有水片段在全簇基组中的电子密度之和。正负只表示所选参考态下局部增加与减少。

| 体系、方法 | SCF 作业数 | 最小值 / e bohr⁻³ | 最大值 / e bohr⁻³ | Tr(ΔDS) / e | 记录 |
| --- | ---: | ---: | ---: | ---: | --- |
| 两水 HF/STO-3G | 5 | −0.01798804 | +0.03129917 | −1.83×10⁻¹⁵ | [输入](water-difference/hf-sto3g-2/s1-pyscf-job.json) · [日志](water-difference/hf-sto3g-2/s1-pyscf.out) · [矩阵](water-difference/hf-sto3g-2/s1-pyscf-difference.json) · [结果](water-difference/hf-sto3g-2/s1-pyscf-result.json) |
| 两水 PBE0/def2-SVP | 5 | −0.06775689 | +0.03019557 | −2.58×10⁻¹⁵ | [输入](water-difference/pbe0-svp-2/s1-pyscf-job.json) · [日志](water-difference/pbe0-svp-2/s1-pyscf.out) · [矩阵](water-difference/pbe0-svp-2/s1-pyscf-difference.json) · [结果](water-difference/pbe0-svp-2/s1-pyscf-result.json) |
| 三水 PBE0/def2-SVP | 7 | −0.01390461 | +0.01236894 | −2.28×10⁻¹⁵ | [输入](water-difference/pbe0-svp-3/s1-pyscf-job.json) · [日志](water-difference/pbe0-svp-3/s1-pyscf.out) · [矩阵](water-difference/pbe0-svp-3/s1-pyscf-difference.json) · [结果](water-difference/pbe0-svp-3/s1-pyscf-result.json) |
| 八水 PBE0/def2-SVP | 17 | −0.01435327 | +0.01177024 | +3.28×10⁻¹⁵ | [复算用例](../test_difference.py) |

三水和八水使用测试函数 `case` 的合成簇，氧原子排列在边长 3 Å 的立方体部分或全部顶点，未经优化。三水还用交错原子顺序重算并比较全部节点。各步 Tr(DS) 与预期电子数绝对差均低于 1.5×10⁻¹³ e。独立 NumPy 实球谐展开与 CUBE 全网格最大绝对差低于 2.8×10⁻¹⁷ e/bohr³。每个体系另选 4,101 个节点，以 PySCF `numint.eval_rho` 分别计算各态电子密度后再相减，最大绝对差低于 9.3×10⁻¹⁴ e/bohr³。上述数值反映同一组密度矩阵的数值一致性，无法推断实验误差、成键或作用强弱。

运行 `python -m pytest tests/compute/test_difference.py` 默认不启动引擎。测试从小样本矩阵重建整场，比对实算极值与节点值，检查错配、改写、截断、超时和未收敛等情形。为控制分发体积，测试目录不保存完整网格或八水大矩阵。按[计算模块说明](../../../molweave/compute/README.md)配置并授权 `MOLWEAVE_TEST_PYSCF=1` 可实算验收二聚体和三水，另设 `MOLWEAVE_TEST_PYSCF_LARGE=1` 才会运行八水测试。本机八水用例约 169 秒，其他机器可能达到 300 秒时限。

### 单锂含氧簇

在上述单线程环境对合成的 Li(H₂O)⁺ 做整簇单点。XYZ 的前两行为 `4`、`synthetic`，后四行依次为 `O 0 0 0`、`H 0.757 0.586 0`、`H -0.757 0.586 0` 和 `Li 0 -1.95 0`。使用 UTF-8、LF 换行，末行保留换行符。距离单位 Å，总电荷 +1，多重度 1，无分片或隐式介质。

[复算输入](li-pbe0-svp/s1-pyscf-job.json) · [原始日志](li-pbe0-svp/s1-pyscf.out) · [原始数值](li-pbe0-svp/s1-pyscf-raw.json) · [结果](li-pbe0-svp/s1-pyscf-result.json)

RKS PBE0/def2-SVP，三级积分格点 47,424 个，33 个球谐基函数，12 个电子。SCF 在第 7 轮达到阈值，另有 PySCF 的末次对角化检查。总能 −83.6004764148653 Eh，HOMO −0.5667210680497927 Eh，LUMO −0.2028967640761845 Eh，Tr(DS) 为 12.000000000000005。相同环境下独立调用 PySCF 的脚本复算，三项能量均与上述数值一致。该例验证计算与记录的一致性，不说明结构稳定性或实验精度。

`python -m pytest tests/compute/test_li_pbe0.py` 默认离线回放，另核查内置 24 原子聚醚锂输入、四水合锂的松弛末态传递及异常处理。配置独立引擎并明确设置 `MOLWEAVE_TEST_PYSCF=1` 后，才会重算上述四原子样例并检查本次两份 Cube 的摘要与网格尺寸。Cube 文件头含生成时间，不跨次比较其摘要。

### Li⁺ 与中性配体组的固定几何相互作用

[四原子输入](li-cp-pbe0-svp/s1-pyscf-job.json) · [原始日志](li-cp-pbe0-svp/s1-pyscf.out) · [矩阵及来源](li-cp-pbe0-svp/s1-pyscf-difference.json) · [结果](li-cp-pbe0-svp/s1-pyscf-result.json) · [坐标与测试](../test_li_cp.py)

在 macOS ARM64、Python 3.11.17、PySCF 2.15.0、NumPy 2.4.6、SciPy 1.17.1、Libxc 7.1.2 上单线程实算。原子编号从 1 起。合成坐标取测试中的 `AQUA` 和 `WATERS`，内置示例使用原始坐标。每例用 RKS PBE0/def2-SVP、三级格点在气相做 5 次单点。A 是 Li⁺，B 是其余所有原子，AB、A、B 的电荷为 +1、+1、0，均为单重态。

| 体系 | Li 序号 | AB 电子数 | 未校正 / kJ mol⁻¹ | CP / kJ mol⁻¹ | CP − 未校正 / kJ mol⁻¹ | Tr(ΔDS) / e | 本机耗时 / s |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Li⁺ 与一水 | 2 | 12 | −173.239469 | −156.029641 | +17.209827 | −2.65×10⁻¹⁵ | 1.67 |
| Li⁺ 与两水整体 | 1 | 22 | −336.215030 | −300.926405 | +35.288625 | +2.29×10⁻¹⁵ | 2.89 |
| Li⁺ 与二甘醇二甲醚 | 24 | 76 | −349.001418 | −329.007653 | +19.993765 | +7.09×10⁻¹⁵ | 163.17 |

四原子另用独立 PySCF 脚本直接构建 5 个分子对象，核对各步 Eh 能量，绝对差低于 10⁻¹⁰ Eh。三例各步 Tr(DS) 与预期电子数差均低于 3×10⁻¹⁴ e。离线用 NumPy 重建全簇基组的重叠矩阵和差分场，全部 65³ 节点与 CUBE 的最大绝对差低于 1.4×10⁻¹⁶ e/bohr³。另以 PySCF `numint.eval_ao` 和 `numint.eval_rho` 对同一坐标分别采样 AB、A[AB]、B[AB] 的归档密度矩阵并逐点相减，各例最大绝对差均低于 2×10⁻¹³ e/bohr³。以上为数值一致性检查。能量只适用于给定构型和参考片段，不能据此推断结合自由能或解离次序。

默认 `python -m pytest tests/compute/test_li_cp.py` 只回放四原子记录和测试异常分支，分发包省略三个大网格。按[计算模块说明](../../../molweave/compute/README.md)配置可信引擎后，单独授权 `MOLWEAVE_TEST_PYSCF=1` 可重算两个小样本。另设 `MOLWEAVE_TEST_PYSCF_LARGE=1` 才会运行 24 原子算例，每例总时限 600 秒。耗时依设备而异。
