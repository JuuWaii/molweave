# 单点与局部几何松弛实算记录

## GFN2-xTB

使用内置的二甘醇二甲醚与锂离子初猜，在 macOS ARM64、Python 3.11.17、NumPy 2.4.6、tblite 0.8.0 上完成气相单点。24 个原子，电荷 +1，单重态，56 个价电子。三处输入 Li–O 距离约为 2.10 Å。配体先以距离约束松弛，随后放置 Li⁺，整个簇未经几何优化。

[复算参数与坐标](xtb-gfn2/s1-xtb-job.json) · [自洽迭代表](xtb-gfn2/s1-xtb.out) · [原始数值](xtb-gfn2/s1-xtb-raw.json)

SCC 在第 12 轮收敛，总能 −32.12154977917656 Eh，最大原子力为第 2 个原子 O 上的 0.0179036763 Eh/bohr。第 24 个原子 Li 的模型部分电荷为 +0.67666581 e，全部原子的部分电荷之和为 +1.000000 e。沿 Li 的 x 轴分别平移 ±0.001 bohr 并固定其他原子，中心差分梯度为 +0.00212986254 Eh/bohr，解析梯度为 +0.00212986230 Eh/bohr。对应原子力分量取负号。

按[计算模块说明](../../../molweave/compute/README.md)运行 `python -m pytest tests/compute/test_xtb.py`。默认只回放归档和验证异常分支。另开真实计算后会重算中心及位移几何、三片段 Li(H₂O)₂⁺、86 原子封端聚醚，并强制一轮迭代验证未收敛处理。聚醚的初始 UFF 松弛在本机 300 步内未收敛，测试仅核对固定几何下的电子自洽、数据维数及守恒。任何一项都不证明构型稳定或给出结合自由能。

### 三帧 GFN2-xTB 复算

在上述隔离环境中固定同一配体，独立计算三组人工几何。相对电子能按 (Eᵢ − Eₘᵢₙ) × 2625.49963948 得到。仅比较本批输入几何，不能据此确定平衡配位或反应路径。

| Li24 位移 / Å | 总能 / Eh | 相对能 / kJ mol⁻¹ | 最大力 / Eh bohr⁻¹ | 逐帧证据 |
| --- | ---: | ---: | ---: | --- |
| 原位 | −32.12154977918 | 0 | 0.017904 | [输入](xtb-gfn2/batch/s1-xtb-f01-job.json) · [日志](xtb-gfn2/batch/s1-xtb-f01.out) · [数值](xtb-gfn2/batch/s1-xtb-f01-raw.json) |
| x +0.25 | −32.11953819213 | 5.28142 | 0.015707 | [输入](xtb-gfn2/batch/s1-xtb-f02-job.json) · [日志](xtb-gfn2/batch/s1-xtb-f02.out) · [数值](xtb-gfn2/batch/s1-xtb-f02-raw.json) |
| z +0.35 | −32.11499923092 | 17.19846 | 0.016962 | [输入](xtb-gfn2/batch/s1-xtb-f03-job.json) · [日志](xtb-gfn2/batch/s1-xtb-f03.out) · [数值](xtb-gfn2/batch/s1-xtb-f03-raw.json) |

`python -m pytest tests/compute/test_xtb_batch.py` 默认离线回放三帧及异常分支。配置解释器并设置 `MOLWEAVE_TEST_XTB=1` 后会重新计算三帧、RDKit 丁烷代表构象及重复坐标分片样例，还将仅在测试中限制第二帧自洽迭代至一轮，验证该帧不收敛时仍保存其他两帧的真实数值。

### 四水合锂离子局部松弛

内置 [Li(H₂O)₄]⁺ 初猜共 13 个原子，气相，电荷 +1，单重态。使用上述独立环境中的 tblite 0.8.0 解析梯度和笛卡尔 L-BFGS。电子占据温度 300 K，SCC 精度参数 0.1，每次最多 250 轮。预算为 80 个接受步、161 次电子评估、600 秒。

[复算输入](xtb-relax/s1-xtb-relax-job.json) · [逐行原始记录](xtb-relax/s1-xtb-relax.out)

本次评估 15 次，接受 13 步。总能从 −20.31486300621 降至 −20.31885535862 Eh，末点减起点为 −10.48192 kJ/mol。最大原子力向量范数从 0.00791609 降至 0.00034570 Eh/bohr，达到 0.0005 Eh/bohr 阈值。该能量变化不能作为水合自由能或结合能，未用频率验证极小值。

`python -m pytest tests/compute/test_relaxation.py` 默认回放上述输入与记录，并测试损坏日志、异常几何、无下降步和超时。按[计算模块说明](../../../molweave/compute/README.md)开启真实计算后，另测本例、24 原子锂配位簇、RDKit 丁烷批次选帧、步数耗尽与电子不收敛。两种含锂体系用独立单点脚本复核末点能量和逐原子力。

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
