# 机理谱 MolWeave

**写下体系和研究方向，先比较方法、基组和计算代价。** 有结构时可以准备输入、运行本机计算和出图。选定方案后可以查中英文论文，核对方法依据，把选中的书目交给 EndNote。

**越过单键转动的能量峰，两侧会回到原来的构象吗？** 从“文件工具 → [准备构型路径](MANUAL.md#准备构型路径)”选甲酸，或用正丁烷练习[按原子数选帧](MANUAL.md#路径计算预算)。配置本机 xTB 后，分别授权[能量路径](MANUAL.md#本机能量路径)和[峰顶曲率](MANUAL.md#核对峰顶曲率)。通过初筛后可[独立松弛两侧](MANUAL.md#核对两侧落点)，核对落点与 A、B 的相似性。两侧均收敛后，用[末态频率](MANUAL.md#核对两侧末态频率)检查各自是否接近局部极小值。没有求解器也能导出通过检查的几何初值。

**换个程序，三个构型的相对高低还一样吗？** 在“体系与机理 → 文件工具 → 核对两侧松弛 ZIP / 末态频率”[核对原包](MANUAL.md#离线核对两侧末态频率)。已有 PySCF 或 Gaussian 09 的三点结果 ZIP，可直接[重看一份或对照两份](MANUAL.md#重看三点结果)，查实际落点 A、峰帧与落点 B 的电子能差，保存离线图表。无需安装引擎。还没有结果时可[准备 Gaussian 09 / VMD 输入](MANUAL.md#导出路径三点给-gaussian-09--vmd)、[核对三份日志](MANUAL.md#核对-gaussian-09-三点日志)或另行授权[本机 PySCF 计算](MANUAL.md#用本机-pyscf-对照三点电子能)。固定几何的单点对照不能确认过渡态或真实势垒。

[下载便携版](https://github.com/JuuWaii/molweave/releases/latest) · [用户手册](MANUAL.md) · [AI 助手指南](README_AI.md) · [引用本软件](MANUAL.md#在论文或演示中引用)

仅用于普通非生物分子与材料。**本机运行，默认离线**。从名称和问题开始无需坐标、计算引擎、登录或 AI。下载、使用和再分发请保留来源与署名，遵守[非商业许可](LICENSE)和[版权说明](NOTICE)。

## [下载最新发行版](https://github.com/JuuWaii/molweave/releases/latest)

在发行页 **Assets** 选对应平台的 ZIP，完整解压到可写目录。便携版含 Python 与工作台依赖。打开终端后保持它运行，浏览器没有自动打开时访问终端显示的本机地址。

| 平台 | 文件名结尾 | 启动 |
| --- | --- | --- |
| Windows x64 | `-windows-x64.zip` | 双击 `Start-MolWeave.cmd` |
| macOS Apple 芯片 | `-macos-arm64.zip` | 打开 `Start-MolWeave.command` 或运行 `sh start.sh` |
| Linux x86_64 | `-linux-x86_64.zip` | `sh start.sh` |
| Linux ARM64 | `-linux-arm64.zip` | `sh start.sh` |
| 自备 Python 3.11 或 3.12 | `-source.zip` | 按[源码包说明](MANUAL.md#打开工作台)安装依赖 |

Windows 需要 [Microsoft Visual C++ v14 x64 运行库](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist?view=msvc-170)。Linux 需要 glibc 2.28 或更高版本。先[比对 ZIP 的 SHA-256](MANUAL.md#打开工作台) 与发行页校验值。本文对应 **0.130.0** 代码，预览构建与公开发行版可能不同，请以发行页实际版本和包内 `BUILD.json` 为准。

## 只有名称和问题

1. 在“体系与机理”点 **从文字开始**。已有编辑时先核对替换范围，取消可继续原稿，切换后可在编辑前撤销。直接改示例名称会沿用原结构。
2. 在“分子或材料体系”填 `水与乙醇`，在“研究方向”填 `气相分子间相互作用与氢键如何分析`。其他项先留空。也可试 `聚醚材料` 和 `比较链构象和溶剂对结构的影响`。
3. 点 **生成分析方案**，工作台会在本机保存项目。点“并列阅读方案”比较方法、基组和缺项。点“查看该方案”后手动 **选择规划方案**，再进入“文献与导出”。未知电荷与多重度留空。
4. 后来拿到坐标，重开原项目，在“方案对比”点 **[补充结构](MANUAL.md#给文字项目补充结构)**。核对新模型与缺项后另建项目。原问题保留，原项目的方案、题录和结果不变。
5. 从同一问题补过多份 XYZ 并跑完气相 PBE0 单点，可在原项目点 **[同源单点对照](MANUAL.md#同源单点对照)**，换参照，按手选顺序或[原子间距、夹角、二面角和有向高度](MANUAL.md#同源模型的几何横轴)比较电子能并下载图表。

![体系与机理首屏，显示水二聚体示例、从文字开始、体系名称、研究方向和生成分析方案](docs/first-project.png)

## 从示例开始

| 手里的材料或目标 | 操作和读数 |
| --- | --- |
| 想先做一次本机计算 | “示例库”选丁烷，生成方案后选 ETKDGv3 + MMFF94s。在“计算与导入”核对并授权本次内置 RDKit 筛查，再到“结果图谱”[选代表构象出图](MANUAL.md#从计算结果出图)。力场势能差不能代替自由能差。 |
| 有结构，想准备计算输入 | “导入文件”选 XYZ、CIF 或 POSCAR，或用 [MOL / SDF](MANUAL.md#从-mol-或-sdf-挑选三维结构)。核对原子、坐标单位、电子态或晶胞。选择条件已齐的方案后检查生成的输入。只有公开名称或 CID 时可另行确认 [PubChem 查询](MANUAL.md#从名称或-cid-找-pubchem-结构)。 |
| 同一分子的两份构象 | 从两份同序 XYZ 或本机双构型对照[准备构型路径](MANUAL.md#准备构型路径)。先查映射，再逐帧检查近接。 |
| 已有精细松弛后的 xTB 频率 | 在“结果图谱”点[气相热化学](MANUAL.md#气相热化学)，核对温压和转动对称数。点[比较另一份](MANUAL.md#两份气相热化学对照)可直接读 B−A。另可授权[用 PBE0 复核两个单点](MANUAL.md#用-pbe0-复核两个单点)。 |
| 想比较单中心配合物的两种自旋 | 用“示例库 → 六水合铁(II)”生成方案，选“比较交换比例与自旋分裂”。在[配位与自旋准备单](MANUAL.md#配位与自旋准备单)核对 Fe1、六个氧和 M=1、5。另行授权[试算两态](MANUAL.md#六水合铁的两态垂直试算)，已有记录可[比较 PBE 与 PBE0 并交付](MANUAL.md#复核与交付垂直自旋差)。 |
| 想比较晶面上的吸附位点 | 填“铂 (111) 表面的 CO”和“比较不同位点的吸附能和红外频移”，核对[三份参照](MANUAL.md#晶面吸附的三份参照)，再选方案查论文。 |
| 想算水与乙醇的相互作用 | “搭建双片段”填入水与乙醇示例，核对两片段，预览后带入新草稿，选择[双中性片段反平衡](MANUAL.md#双中性片段反平衡)。生成输入与运行分开。五次单点另需本机 PySCF 和本次授权。 |
| 已有输出或同事发来的 ZIP | 展开“文件工具”，可[读 Gaussian 连算](MANUAL.md#读取-gaussian-连算)、[看 CUBE](MANUAL.md#在本机读三维体数据)、[测周期轨迹](MANUAL.md#周期轨迹径向分布)或[核对报告 ZIP](MANUAL.md#核对报告-zip)。核对包内一致性不能证明来源和科学结论。 |

在编辑框外按 **Ctrl+K** 或 **⌘K** 搜工具名或后缀，回车定位。想分步操作可用[研究路线](MANUAL.md#研究路线)。定位不会代替你选文件、运行或授权。

已有 PBE 和 PBE-D3 两批本机八点结果，可[同档比较 B−A](MANUAL.md#同档比较两种方法)，无需重算。

**刷新后想继续？** [重新核对位点结果或 DOI](MANUAL.md#离开预览和重新核对)。关闭预览不会取消已经启动的本机八点计算。

## 文献与 EndNote

在“文献与导出”选择[本机导入](MANUAL.md#逐条导入题录)，或[按方案选公开词](MANUAL.md#按方案选词)，核对文章来源、日期和实际请求后再确认联网。[按刊名找 ISSN](MANUAL.md#按刊名找-issn)只核对期刊，查文章需另行确认。国内单刊查不到时，先[同刊换词](MANUAL.md#同刊换词)核对已有中英文结果。国内入口不提供付费数据库全库访问。用“本次返回”[核对命中词](MANUAL.md#核对题名和摘要命中)，分清 `CO` 与 `Co`。

- **引用前想知道原文有没有撤稿或更正？** 点[复查文献更新](MANUAL.md#复查文献更新)，带入已保存普通书目或粘贴公开 DOI。先预览，再同意向 Crossref 查询。可下载通知清单，原勾选不变。未见记录仍要查原刊。

- **昨天能选的文献，今天变了？** 展开[核对日](MANUAL.md#文献核对日)，对照当时的检索范围，再点“按今天核对”。只读本机记录。

- **同一个词搜出几种意思？** 在[题名初筛](MANUAL.md#题名初筛)选一轮检索，把研究对象和过程分两组，干扰词另列。逐篇核对后再加入普通书目草稿。
- **整理普通书目**可不限近两年或分区。缺 DOI 时，先[对照本机题录，也可用题名或单刊卷页查找](MANUAL.md#查找缺失的-doi)。已有 DOI 时可[用 Crossref 与 Europe PMC 逐项对照](MANUAL.md#同-doi-双源对照)。已有作者仍显示不完整时，按原刊[核对署名和文章号](MANUAL.md#核对署名和文章号)，再勾选并保存普通书目。下载 ENW 或 RIS，在 EndNote 选 EndNote Import 或 Reference Manager (RIS)，同一组选一种导入，复查中文与条数。
- **收到整理后的副本？** 有最初交付的文件就[核对两份书目](MANUAL.md#核对两份书目)。以现在保存的勾选为准时，在原项目[核对交付书目](MANUAL.md#核对交付书目)。两种方式都支持 ENW、RIS、CSL-JSON。

- **支持方法选择**要回到论文原文核对哪一步用了哪些方法、基组和参数。严格引用另查时间、SCIE 和所选分区。JCR JIF 与中科院大类分开核验。普通书目和待核候选单列，详见[三种用途](MANUAL.md#三种用途分开保存)。

## 手册与使用边界

[多问题规划](MANUAL.md#多问题规划) · [构型与能量](MANUAL.md#按几何量看能量) · [周期材料](MANUAL.md#晶体的周期近邻) · [文献核对清单](MANUAL.md#文献核对清单) · [中文研究方案](MANUAL.md#中文研究方案) · [数据与备份](MANUAL.md#本地数据与回滚)

计算、外部程序与联网检索各有条件。输入文件不能证明运行成功，固定构型电子能不代表溶液结合自由能。不要把私有代号、坐标、日志或密钥填进公开检索词。使用[可选 AI](MANUAL.md#可选-ai-解读)前先核对接收方和发送内容，分享报告前检查其中的结构与题录。

<details>
<summary>完整章节索引（保留旧版书签，点击标题读手册）</summary>

| 主题 | 章节 |
| --- | --- |
| 入门与收件 | <a name="下载使用与再分发"></a>[下载、使用与再分发](MANUAL.md#下载使用与再分发) · <a name="在论文或演示中引用"></a>[在论文或演示中引用](MANUAL.md#在论文或演示中引用) · <a name="打开工作台"></a>[打开工作台](MANUAL.md#打开工作台) · <a name="核对检索与筛读"></a>[核对检索与筛读](MANUAL.md#核对检索与筛读) · <a name="核对报告-zip"></a>[核对报告 ZIP](MANUAL.md#核对报告-zip) · <a name="研究路线"></a>[研究路线](MANUAL.md#研究路线) |
| 计算与轨迹 | <a name="无需另装计算软件的两条路线"></a>[无需另装计算软件的两条路线](MANUAL.md#无需另装计算软件的两条路线) · <a name="从计算结果出图"></a>[从计算结果出图](MANUAL.md#从计算结果出图) · <a name="lammps-均方位移"></a>[LAMMPS 均方位移](MANUAL.md#lammps-均方位移) · <a name="从-lammps-轨迹开始"></a>[从 LAMMPS 轨迹开始](MANUAL.md#从-lammps-轨迹开始) · <a name="周期轨迹径向分布"></a>[周期轨迹径向分布](MANUAL.md#周期轨迹径向分布) · <a name="从壳层回到原子"></a>[从壳层回到原子](MANUAL.md#从壳层回到原子) |
| 测量与规划 | <a name="多帧-xyz-几何测量"></a>[多帧 XYZ 几何测量](MANUAL.md#多帧-xyz-几何测量) · <a name="按距离统计近邻"></a>[按距离统计近邻](MANUAL.md#按距离统计近邻) · <a name="查看原帧位置并出图"></a>[查看原帧位置并出图](MANUAL.md#查看原帧位置并出图) · <a name="多问题规划"></a>[多问题规划](MANUAL.md#多问题规划) · <a name="按方案选词"></a>[按方案选词](MANUAL.md#按方案选词) |
| 构型与单点 | <a name="刚性扭转扫描"></a>[刚性扭转扫描](MANUAL.md#刚性扭转扫描) · <a name="从扫描点做无约束松弛"></a>[从扫描点做无约束松弛](MANUAL.md#从扫描点做无约束松弛) · <a name="gaussian-09-与-vmd-构象交接"></a>[Gaussian 09 与 VMD 构象交接](MANUAL.md#gaussian-09-与-vmd-构象交接) · <a name="单点设置和回读条件"></a>[单点设置和回读条件](MANUAL.md#单点设置和回读条件) · <a name="用代表构象比较单点能"></a>[用代表构象比较单点能](MANUAL.md#用代表构象比较单点能) |
| 分子与基组 | <a name="分子表面静电势"></a>[分子表面静电势](MANUAL.md#分子表面静电势) · <a name="前线轨道对照"></a>[前线轨道对照](MANUAL.md#前线轨道对照) · <a name="水二聚体的量化路线"></a>[水二聚体的量化路线](MANUAL.md#水二聚体的量化路线) · <a name="计算单锂簇相互作用能"></a>[计算单锂簇相互作用能](MANUAL.md#计算单锂簇相互作用能) · <a name="单锂换基组复算"></a>[单锂换基组复算](MANUAL.md#单锂换基组复算) · <a name="复核换基组结果"></a>[复核换基组结果](MANUAL.md#复核换基组结果) · <a name="对照两份换基组结果"></a>[对照两份换基组结果](MANUAL.md#对照两份换基组结果) |
| 体数据 | <a name="在本机读三维体数据"></a>[在本机读三维体数据](MANUAL.md#在本机读三维体数据) · <a name="pymol-体数据交接"></a>[PyMOL 体数据交接](MANUAL.md#pymol-体数据交接) · <a name="查看水簇差分电子密度"></a>[查看水簇差分电子密度](MANUAL.md#查看水簇差分电子密度) · <a name="沿原子连线读取差分密度"></a>[沿原子连线读取差分密度](MANUAL.md#沿原子连线读取差分密度) |
| 结构输入 | <a name="可输入什么"></a>[可输入什么](MANUAL.md#可输入什么) · <a name="读取-gaussian-输入"></a>[读取 Gaussian 输入](MANUAL.md#读取-gaussian-输入) · <a name="搭建双片段"></a>[搭建双片段](MANUAL.md#搭建双片段) · <a name="双中性片段反平衡"></a>[双中性片段反平衡](MANUAL.md#双中性片段反平衡) · <a name="从名称或-cid-找-pubchem-结构"></a>[从名称或 CID 找 PubChem 结构](MANUAL.md#从名称或-cid-找-pubchem-结构) · <a name="从-mol-或-sdf-挑选三维结构"></a>[从 MOL 或 SDF 挑选三维结构](MANUAL.md#从-mol-或-sdf-挑选三维结构) |
| 原帧与配位 | <a name="从-sdf-构型组测量并选帧"></a>[从 SDF 构型组测量并选帧](MANUAL.md#从-sdf-构型组测量并选帧) · <a name="从原始帧另建项目"></a>[从原始帧另建项目](MANUAL.md#从原始帧另建项目) · <a name="核对原帧单点能"></a>[核对原帧单点能](MANUAL.md#核对原帧单点能) · <a name="按几何量看能量"></a>[按几何量看能量](MANUAL.md#按几何量看能量) · <a name="聚醚锂配位簇的固定几何初筛"></a>[聚醚锂配位簇的固定几何初筛](MANUAL.md#聚醚锂配位簇的固定几何初筛) · <a name="单锂含氧簇的气相单点复算"></a>[单锂含氧簇的气相单点复算](MANUAL.md#单锂含氧簇的气相单点复算) · <a name="从轨迹选原帧比较单点能"></a>[从轨迹选原帧比较单点能](MANUAL.md#从轨迹选原帧比较单点能) · <a name="核对原帧与-pbe0-结果"></a>[核对原帧与 PBE0 结果](MANUAL.md#核对原帧与-pbe0-结果) |
| 溶剂与几何 | <a name="可选的-xtb-安装助手"></a>[可选的 xTB 安装助手](MANUAL.md#可选的-xtb-安装助手) · <a name="同一构型的气相和隐式溶剂对照"></a>[同一构型的气相和隐式溶剂对照](MANUAL.md#同一构型的气相和隐式溶剂对照) · <a name="多介质对照"></a>[多介质对照](MANUAL.md#多介质对照) · <a name="用一个复合物生成片段距离序列"></a>[用一个复合物生成片段距离序列](MANUAL.md#用一个复合物生成片段距离序列) · <a name="比较同一体系的多份几何"></a>[比较同一体系的多份几何](MANUAL.md#比较同一体系的多份几何) · <a name="实验性气相几何松弛"></a>[实验性气相几何松弛](MANUAL.md#实验性气相几何松弛) · <a name="从力收敛的结构核验谐振频率"></a>[从力收敛的结构核验谐振频率](MANUAL.md#从力收敛的结构核验谐振频率) |
| 光谱与日志 | <a name="对照红外曲线"></a>[对照红外曲线](MANUAL.md#对照红外曲线) · <a name="读取-gaussian-连算"></a>[读取 Gaussian 连算](MANUAL.md#读取-gaussian-连算) · <a name="核对-gaussian-热化学"></a>[核对 Gaussian 热化学](MANUAL.md#核对-gaussian-热化学) · <a name="核对-gaussian-优化与频率"></a>[核对 Gaussian 优化与频率](MANUAL.md#核对-gaussian-优化与频率) · <a name="读取-gaussian-优化"></a>[读取 Gaussian 优化](MANUAL.md#读取-gaussian-优化) · <a name="读取-gaussian-振动"></a>[读取 Gaussian 振动](MANUAL.md#读取-gaussian-振动) · <a name="红外棒谱"></a>[红外棒谱](MANUAL.md#红外棒谱) · <a name="同位素重算"></a>[同位素重算](MANUAL.md#同位素重算) |
| 晶体与受力 | [固定晶胞的位点能量对照](MANUAL.md#固定晶胞的位点能量对照) · [核对位点网格敏感性](MANUAL.md#核对位点网格敏感性) · [本机计算八点](MANUAL.md#本机计算八点) · [同档比较两种方法](MANUAL.md#同档比较两种方法) · [复核收到的位点对照](MANUAL.md#复核收到的位点对照) · [比较两种方法](MANUAL.md#比较两种方法) · <a name="查看单点受力方向"></a>[查看单点受力方向](MANUAL.md#查看单点受力方向) · <a name="粉末衍射"></a>[粉末衍射](MANUAL.md#粉末衍射) · <a name="晶体的周期近邻"></a>[晶体的周期近邻](MANUAL.md#晶体的周期近邻) · <a name="cp2k-体积扫描"></a>[CP2K 体积扫描](MANUAL.md#cp2k-体积扫描) · <a name="cp2k-k-点采样敏感性"></a>[CP2K k 点采样敏感性](MANUAL.md#cp2k-k-点采样敏感性) · <a name="cp2k-网格敏感性"></a>[CP2K 网格敏感性](MANUAL.md#cp2k-网格敏感性) · <a name="换机复核四点结果"></a>[换机复核四点结果](MANUAL.md#换机复核四点结果) · <a name="外部程序与日志"></a>[外部程序与日志](MANUAL.md#外部程序与日志) |
| 检索与交付 | <a name="题录和-endnote"></a>[题录和 EndNote](MANUAL.md#题录和-endnote) · <a name="中文研究方案"></a>[中文研究方案](MANUAL.md#中文研究方案) · <a name="跨项目合并书目"></a>[跨项目合并书目](MANUAL.md#跨项目合并书目) · <a name="多轮汇总"></a>[多轮汇总](MANUAL.md#多轮汇总) · <a name="本机筛读"></a>[本机筛读](MANUAL.md#本机筛读) · <a name="从拟保留到普通书目"></a>[从拟保留到普通书目](MANUAL.md#从拟保留到普通书目) · <a name="核对两次检索"></a>[核对两次检索](MANUAL.md#核对两次检索) · <a name="只补查一个来源"></a>[只补查一个来源](MANUAL.md#只补查一个来源) |
| 方法证据 | <a name="读方法段"></a>[读方法段](MANUAL.md#读方法段) · <a name="题名初筛"></a>[题名初筛](MANUAL.md#题名初筛) · <a name="预览分区表的影响"></a>[预览分区表的影响](MANUAL.md#预览分区表的影响) · <a name="跨项目证据对照"></a>[跨项目证据对照](MANUAL.md#跨项目证据对照) · <a name="文献核对清单"></a>[文献核对清单](MANUAL.md#文献核对清单) · <a name="谁引用了它"></a>[谁引用了它](MANUAL.md#谁引用了它) · <a name="追溯参考文献"></a>[追溯参考文献](MANUAL.md#追溯参考文献) · <a name="离线比对参考文献"></a>[离线比对参考文献](MANUAL.md#离线比对参考文献) |
| 期刊与导入 | <a name="按刊名找-issn"></a>[按刊名找 ISSN](MANUAL.md#按刊名找-issn) · <a name="检索与中文导入"></a>[检索与中文导入](MANUAL.md#检索与中文导入) · <a name="中英检索词助手"></a>[中英检索词助手](MANUAL.md#中英检索词助手) · <a name="国内期刊的日期边界"></a>[国内期刊的日期边界](MANUAL.md#国内期刊的日期边界) · <a name="openalex-访问方式"></a>[OpenAlex 访问方式](MANUAL.md#openalex-访问方式) · <a name="逐条导入题录"></a>[逐条导入题录](MANUAL.md#逐条导入题录) · <a name="导入-web-of-science-纯文本"></a>[导入 Web of Science 纯文本](MANUAL.md#导入-web-of-science-纯文本) · <a name="导入期刊引用文本"></a>[导入期刊引用文本](MANUAL.md#导入期刊引用文本) |
| 写作与设置 | <a name="校补与本机复用"></a>[校补与本机复用](MANUAL.md#校补与本机复用) · <a name="用-csl-json-离线写作"></a>[用 CSL-JSON 离线写作](MANUAL.md#用-csl-json-离线写作) · <a name="三种用途分开保存"></a>[三种用途分开保存](MANUAL.md#三种用途分开保存) · <a name="严格核验"></a>[严格核验](MANUAL.md#严格核验) · <a name="可选-ai-解读"></a>[可选 AI 解读](MANUAL.md#可选-ai-解读) · <a name="本地数据与回滚"></a>[本地数据与回滚](MANUAL.md#本地数据与回滚) · <a name="从-git-工作树开发"></a>[从 Git 工作树开发](MANUAL.md#从-git-工作树开发) |

</details>

## 许可与署名

[MolWeave 机理谱](https://github.com/JuuWaii/molweave) · Copyright (c) 2026 MolWeave contributors

原创部分采用 `LicenseRef-MolWeave-NC-Attribution-1.0`。非商业用途免费，商用须事先另获书面许可。下载、使用、修改和分发均须保留来源、版权、[LICENSE](LICENSE) 与 [NOTICE](NOTICE)，改版说明差异，公开成果请[引用软件](CITATION.cff)。第三方组件遵循各自许可。
