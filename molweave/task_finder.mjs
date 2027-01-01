// A local index of tasks, not a command palette. Targets are focus destinations.
// Neither the query nor a value from the user's project becomes a selector or label.
const start = '起步与输入', files = '光谱与文件', runs = '计算与出图'
const series = '构型与轨迹', solid = '周期材料', books = '文献与证据', write = '写作与交付'

// The order doubles as the unfiltered reading order. Keep alternatives in the
// index rather than putting spelling variants and file extensions in every title.
const catalog = [
  ['plan', start, '先提方案，不用坐标', '体系名称和研究方向', '比较方法、基组和计算成本',
    '无结构 没有结构 没有文件 只有名称 没有坐标 无坐标 无结构先提方案 只有研究问题 只有问题 没有结构文件 提方案 制定方案 先规划 建项目 方法选择 选方法 选基组 研究方向 生成方案 从文字开始 纯文字 文字起步 文字描述 分子式 怎么开始 planning'],
  ['gaussian', files, '读 Gaussian 振动', '单个 G09 常规 Freq 的 log / out，或合成示例', '按峰看振型、位移和原始行',
    'gaussian gaussian09 高斯 g09 freq frequencies log out 日志 振动 振型 频率 虚频 拉曼 raman 红外 高斯振动 振动动画'],
  ['gaussian-opt', files, '读取 Gaussian 优化', '单个 G09 常规 Opt 的 log / out，或合成示例', '逐步查能量、四项判据与几何，导出 VMD 多帧 XYZ',
    'gaussian gaussian09 高斯 g09 opt gopt optimization 优化 结构优化 几何优化 优化诊断 优化过程 优化收敛 不收敛 未收敛 步数耗尽 步数超限 最大力 最大位移 收敛判据 高斯优化 log out 日志'],
  ['gaussian-input', files, '读取 Gaussian 输入', '一份含显式笛卡尔坐标的 gjf / com 文本，或教学示例', '核对原子、坐标和电子态，取 XYZ 或带入新研究',
    'gjf com gaussianinput gaussian输入 读取gaussian输入 导入gaussian输入 高斯输入 高斯输入文件 g09输入 gaussian09输入 笛卡尔 笛卡尔坐标 cartesian 高斯坐标 gjf转xyz com转xyz'],
  ['gaussian-combined', files, '读取 Gaussian 连算', '一份 G09 Opt Freq 自动连算的 log / out，或教学示例', '从优化末步追到同一结构的频率、位移与原始行',
    'gaussian gaussian09 高斯 g09 optfreq gaussianoptfreq link1 连算 高斯连算 优化频率连算 优化与频率连算 一个日志 一份日志 单份日志 单文件 连续作业 同一日志 自动续算'],
  ['gaussian-pair', files, '核对 Gaussian 优化与频率', '一份已完成的 G09 Opt，或 Opt 与独立 Freq 两份输出', '准备频率输入，或核对末步结构、计算层级和虚频',
    'gaussian gaussian09 高斯 g09 opt freq 优化 频率 配对 核对优化与频率 优化与频率 振动 结构一致 末步结构 叠合 频率输入 生成频率输入 频率作业 频率gjf g09rmsd optfreq g09optfreq'],
  ['gaussian-thermo', files, '核对 Gaussian 热化学', '一份完整的 Gaussian 09 气相 Freq 输出', '分清校正与总量，核对吉布斯自由能、熵和零点能',
    'gaussian g09 gaussian09 高斯 热化学 热化学核对 核对热化学 核对gaussian热化学 频率热化学 热校正 零点能 零点校正 自由能 吉布斯自由能 吉布斯 吉布斯能 熵 焓 热容 gibbs entropy enthalpy thermochemistry zpe rrho'],
  ['ir-compare', files, '对照红外曲线', '两列 CSV / TSV 和一份计算棒谱，或合成示例', '手选原采样点与振型，核对波数差',
    '红外曲线 红外 红外对照 红外对比 透射比 透射率 透过率 百分透射 吸光度 吸收光谱 仪器 实测谱 csv tsv txt ftir ir 对峰 指认峰 读峰 波数 峰位 叠图 absorbance transmittance %t'],
  ['path-seed', start, '准备构型路径', '同一普通中性气相分子的两份同序 XYZ，或精细 xTB 双构型末态', '先查映射与近接，再按需授权本机 GFN2-xTB 爬山图像 NEB、峰顶曲率、两侧松弛和末态频率',
    '准备构型路径 构型路径 初始路径 路径准备 路径初值 路径插值 插值 单键转动 旋转单键 直线插值 甲酸路径 甲酸反转 正丁烷 正丁烷路径 路径预算 两侧松弛 核对落点 落点核对 核对两侧末态频率 两侧末态频率 末态频率 落点频率 局部极小值 pathminima minima n-butane NEB CI-NEB 能量路径 弹性带 爬山图像 峰顶曲率 核对峰顶曲率 一阶鞍点 负模 CI-NEB curvature path seed'],
  ['path-replay', start, '核对两侧松弛 ZIP', '两侧松弛或两侧末态频率的原始 ZIP', '本机重放路径与落点，核对末态振动，保存对照图',
    '复核两侧松弛 ZIP 轨迹回放 回放路径 路径回放 松弛报告 松弛轨迹 path-descent.zip 核对两侧末态频率-ZIP 两侧末态频率-ZIP 末态频率-ZIP 频率包重放 路径三点 导出路径三点 路径三点交接 三点电子能 PySCF 三点 路径三点复算 三点日志 核对三点日志 路径三点日志 G09 三点日志 Gaussian 09 三点日志 重看三点结果 重看结果 三点结果 三点同源对照 MW-path-PBE0.zip MW-path-G09.zip path-minima.zip path replay'],
  ['assembly', start, '搭建双片段', '两个已核实的普通中性单重态分子 XYZ，或水二聚体、水与乙醇示例', '固定 A、摆放 B，核对锚距和最近接触，带入新草稿或保存模型',
    '搭建双片段 组装双片段 双片段 两片段 拼接xyz 合并xyz 两个xyz 组装复合物 搭水二聚体 摆放单体 摆放分子 锚距 氢键初猜 片段朝向 水与乙醇 水和乙醇 两个中性分子 双中性片段 反平衡相互作用 neutral cp dimer assembly'],
  ['pubchem', start, 'PubChem 找结构', '公开化合物名称或单个 CID，分两次确认联网', '核对身份和 3D 模型，保存 SDF 或带入空白体系',
    'pubchem cid pugrest 查分子 查结构 找结构 分子名称 名称找结构 按名称找结构 只有名称 没有坐标 下载三维结构 3d模型 查cid 获取sdf'],
  ['sdf', start, '从 MOL / SDF 选构型', '有三维坐标的本地结构文件', '逐条预览或选同拓扑构型组，转 XYZ',
    'sdf mol mdl sdfile v2000 v3000 构型组 转xyz 选构型 选构象 结构转换'],
  ['xyz', series, '多帧 XYZ 测量', '已选方案、同序非周期结构与多帧 XYZ', '逐帧查距离、键角、二面角和波动',
    'xyz 多帧 轨迹 测量 帧间距 键长 测距 夹角 距离 键角 二面角 扭转角 rmsd rmsf 构型变化 trajectory multiframe'],
  ['periodic-rdf', series, '周期轨迹径向分布', '固定正交盒的多帧 XYZ、LAMMPS dump 或手工示例', '看 g、累计数和逐帧近邻明细，导出最近镜像',
    'lammps dump custom lammpstrj lammps轨迹 周期盒 类型映射 rdf 径向分布 径向分布函数 周期轨迹 周期xyz 近邻明细 周期近邻明细 局部快照 最近镜像 跨盒 液相 体相 液体 最小镜像 近邻数 累计近邻数 配位壳 g(r) gab(r) radial distribution function'],
  ['lammps-msd', series, 'LAMMPS 均方位移', '含展开坐标或完整镜像的固定正交盒 dump，或手工示例', '比较窗口平均与首帧起算的三轴和总均方位移',
    'msd 均方位移 平均平方位移 lammps均方位移 均方位移曲线 扩散 迁移 多时间原点 跨界 展开坐标 镜像计数 xu xsu image flags lammpstrj dump mean squared square displacement meansquareddisplacement'],
  ['xrd', solid, '晶体粉末衍射', '完整三维晶胞，显式原子', '离线看几何峰位与相消，可另算结构因子',
    'cif poscar xrd pxrd 粉末衍射 粉末 x射线 x光衍射 衍射峰 晶面 hkl 结构因子 2theta 2θ 布拉格 it92 gemmi'],
  ['search', books, '检索中外文献', '已选方案，可仅规划', '编辑公开检索词，逐次预览并确认来源',
    '文献 文献检索 找文献 搜文献 查论文 找论文 搜论文 查文章 实时检索 检索文献 国际 英文 检索词 关键词 查文献 多源 补查 超时 crossref openalex doaj literature search'],
  ['word', write, '中文研究方案 · Word', '已选方案，可暂无文献或计算', '预览可编辑 DOCX 与题录索引',
    'word docx wps 研究方案 开题 交课题组 中文报告 可编辑 交导师 文档 研究计划 写方案'],
  ['history', start, '切换历史项目', '本机项目列表', '按名称、方法或短号查找并自行打开',
    '历史 旧项目 历史项目 以前的项目 找项目 找回项目 找回之前 打开项目 切换项目 换项目 换个项目 载入项目 重新打开 最近项目 之前的项目 回到项目 项目列表 history'],
  ['study-routes', start, '研究路线', '只需明确手头材料和想回答的问题', '按顺序核对步骤、读数和限制，另存已读清单',
    '研究路线 继续路线 换路线 研究路线图 研究流程 操作路线 工作流程 研究指引 分步指引 路线地图 研究步骤 从哪里开始 如何开始 先做什么 接下来做什么 下一步 路线清单 操作清单 配套练习 studylab workflow'],
  ['examples', start, '浏览示例库', '无需自备文件', '找水二聚体、丁烷、聚醚锂或晶体硅等示例',
    '示例 例子 案例 入门 试用 教学 演示 样例 新手 无引擎 没有引擎 没装引擎 没安装引擎 免安装 不用安装 不装引擎 离线体验 水分子 例题 水二聚体 二氧化碳 四水合锂 h2o co2 example demo'],
  ['structure', start, '输入分子或晶胞', '结构文本或单个文件', '核对格式、几何与电子态',
    'xyz 单帧 smiles smi pdb cif poscar vasp 坐标 晶体结构 分子结构 导入结构 导入文件 粘贴坐标 结构文件 分子模型 扩展xyz'],
  ['systems', start, '管理多个体系', '同一研究问题下的结构', '整理体系顺序和角色，或批量导入',
    '多个体系 多体系 批量导入 批量结构 管理体系 添加体系 反应物 产物 对照体系'],
  ['state', start, '总电荷、自旋与片段', '已知电子态和原子编号', '按体系核对多重度与分片',
    '电荷 自旋 多重度 片段 分片 charge spin multiplicity'],
  ['questions', start, '多问题规划', '已生成方案的项目', '将 2–4 个问题分开比较，导出路线简报',
    '多问题 研究问题 拆题 拆分方向 多个方向 多方向 多个问题 简报 问题组'],
  ['plans', start, '并列阅读方案', '已有方案', '核对方法、基组、取舍与限制',
    '对比方案 方案对比 对比路线 比较路线 更换方案 换方案 方案比较 方法 基组 理由 cost'],
  ['logs', files, '导入计算日志', '选定适用方案和对应体系', '核对 Gaussian 或 CP2K 日志，可按条件作外部对照',
    '导入日志 log out 高斯日志 gaussian cp2k 计算结果 输出文件 外部对照 导入结果 对照图'],
  ['mrc-handoff', files, 'CUBE 三维读图 · PyMOL 体数据交接', '已有 CUBE 网格、项目结果或教学示例', '旋转等值面、逐格读截面，可取图表及 MRC、XYZ',
    'mrc mrc2014 ccp4 pymol体数据 pymol交接 cube转mrc 等值面偏移 采样原点 体数据交接 差分密度转mrc 轨道转mrc 密度图偏移 pymol体数据交接 三维读图 三维等值面 3d等值面 cube等值面 体数据读图 格点读数 逐格取值 体数据截面 等值面图片 isosurface'],
  ['cube', files, '读 Cube 截面', '选定适用方案与格点文件', '按方向查看已有体数据的截面',
    'cube cub 格点文件 截面 等值面 电子密度文件 体数据'],
  ['inputs', runs, '查看计算输入文件', '已准备好输入的方案', '核对可用的结构、参数和输入文件',
    '输入 生成输入 gjf com inp xyz gaussian09 高斯输入 生成分子文件 分子文件 下载输入 计算文件 导出坐标'],
  ['xtb', runs, 'GFN2-xTB 气相单点', '已就绪的气相 xTB 方案', '核对固定几何电子能和计算条件',
    'xtb gfn2 gfn2xtb tblite 半经验 单点 气相 锂离子 聚醚锂 配位簇'],
  ['relax', runs, 'xTB 局部松弛', '非周期单体系，明确电荷和单重态', '预览标准或精细档的优化起点',
    '松弛 几何优化 优化结构 结构优化 构型优化 能量最小化 精修 optimize geometryoptimization'],
  ['frequency', runs, '核验谐振频率', '已收敛的气相 xTB 松弛结构', '核对双步长频率和振型位移',
    'xtb频率 xtb振动 xtb振型 谐振 频率 振型 振动 虚频 负频 频率计算 hessian 力常数'],
  ['infrared', files, 'xTB 红外棒谱', '有总偶极记录的双步长频率', '切换步长、核对峰组与成员振型',
    '红外 红外光谱 红外棒谱 红外强度 棒谱 IR xtb红外 偶极导数 峰组 双步长'],
  ['isotope', files, '同位素重算', '可复核的双步长频率记录', '改质量看振型和频率变化，复用力常数',
    '同位素 氘代 氘 重水 替换质量 质量替换 频移 同位素效应 isotope 13c 18o'],
  ['quantum', runs, 'PySCF 分子单点', '就绪的普通分子量化路线', '核对方法、基组与本机条件',
    'pyscf hf sto3g dft pbe0 def2svp mp2 量子化学 量化计算 从头算 单点能'],
  ['frontier', runs, '前线轨道 HOMO / LUMO', '单体系闭壳层 HF 或 PBE0 路线', '比较两条轨道的空间分布和能级',
    'homo lumo homolumo 前线轨道 分子轨道 轨道能级 能隙 轨道差 空轨道 orbital frontier'],
  ['esp', runs, '分子表面静电势', '单体系闭壳层 HF 或 PBE0 路线', '查看等密度面采样的电势分布',
    'esp mep 静电势 静电位 分子表面 表面电势 电势图 等密度面 electrostaticpotential'],
  ['difference', runs, '差分电子密度', '明确分片的水簇或 Li⁺ 反平衡方案', '查看同基组密度差截面与原子间曲线',
    '差分密度 差分电子密度 电荷密度差 密度差 电子密度差 差分电荷 密度变化 电子增减 原子间曲线 线剖面 deltarho δρ'],
  ['lithium', runs, '单锂含氧簇 · PBE0', '已核对的 Li⁺ 含氧小簇', '预览整簇气相固定几何单点',
    '锂离子配位 锂离子 锂配位 锂氧 聚醚锂 单锂 水合锂 含氧簇 二甘醇二甲醚 二乙二醇二甲醚 li+ li配位 diglyme pbe0复算 pbe0'],
  ['li-cp', runs, 'Li⁺ 与配体相互作用能', 'Li⁺ 和其余中性配体两个明确片段', '比较反平衡校正前后能量与差分密度',
    'li+ 锂配体 锂离子相互作用能 配位相互作用 相互作用能 配体 bsse 反平衡 counterpoise'],
  ['li-basis', runs, 'Li⁺ 换基组复算', '已就绪的 Li⁺ 与配体相互作用能方案', '比较两档基组的反平衡相互作用能与 BSSE',
    '单水合锂 换基组复算 基组对照 基组敏感性 三ζ def2-tzvp tzvp 换基组 比较基组'],
  ['water-cp', runs, '水簇反平衡校正', '中性单重态的水片段', '核对冻结相互作用能与基组重叠误差',
    '水二聚体 水簇 氢键 反平衡 基组重叠误差 相互作用能 bsse counterpoise cp校正'],
  ['solvent', runs, 'ALPB 溶剂对照', '已就绪的命名介质配对路线', '比较同一几何的气相与隐式溶剂模型能量',
    '溶剂 溶剂化 溶剂环境 多溶剂 介质 多介质 配对单点 乙腈 alpb solvent'],
  ['forces', runs, '受力方向图', '成功的气相 xTB 或 CP2K 普通单点', '逐原子查看力的方向和大小',
    '力箭头 受力 力向量 原子力 分子力 逐原子力 受力方向 force forces'],
  ['geometry', runs, '从计算结果选构型出图', 'RDKit 代表构象或收敛的 xTB 末帧', '核对坐标、导出 XYZ 和 VMD 脚本',
    '画图 出图 结果构型 优化后结构 渲染 vmd pymol 分子图 坐标图'],
  ['render', runs, '输入几何 · 外部渲染', '就绪方案的输入结构和本机绘图程序', '核对输入构型与渲染条件',
    '输入出图 初始结构 画图 渲染 vmd pymol 分子图'],
  ['conformers', series, 'RDKit 构象筛查', '可用的普通有机物 SMILES 方案', '找代表构象，查看力场能量',
    'rdkit 构象 构型筛查 构象搜索 构象筛选 mmff 丁烷 乙二醇 conformers'],
  ['torsion', series, '刚性扭转扫描', '合格的 RDKit 代表构象与可旋转键', '沿同一轴看 12 个角度的固定几何能量',
    '扭转 扫描二面角 势能面 旋转键 二面角扫描 扭转势能 torsion'],
  ['exchange', series, '代表构象交接 Gaussian / VMD', '合格的 RDKit 代表构象', '导出同批 GJF 和 XYZ，按原批回读日志',
    '交接 gaussian09 g09 vmd gjf 构象交接 高斯复算 外部复算'],
  ['recalculate', series, '代表构象 PBE0 复算', '合格的 RDKit 代表构象', '选择 1–4 个构象，核对单点输入',
    'pbe0复算 复算 构象复算 代表构象 构象对比 pbe0'],
  ['neighbors', series, '按距离统计近邻', '已保存的非周期多帧轨迹', '按原帧查近邻数、进入与离开成员',
    '近邻 邻居 近邻统计 原帧结构 邻居变化 近邻替换 截断半径 配位数'],
  ['frame', series, '选帧另建项目', '已保存的 SDF 构型组或多帧轨迹', '按来源预览一帧，另行确认建项',
    '选帧 原帧 已有原帧 sdf原帧 sdf选帧 xyz选帧 帧号 选构型另建 拆分构型 提取一帧 单独建项'],
  ['batch', series, '选帧比较 xTB 单点能', 'GFN2-xTB 气相单体系方案', '选 2–8 帧，比较同一批固定几何',
    '选帧计算 选帧复算 批量计算 批次 单点比较 能量比较 多帧单点 距离序列'],
  ['energy', series, '核对原帧单点能', '同源构型组或轨迹及选帧另建项目的实算', '按帧核对结构量、总能和各方法内相对能',
    '比较计算结果 对比计算结果 比较能量 对照能量 能量对照 能量对比 能量比较 相对能 单位换算 换单位 能量换算 单位 eh kj/mol hartree 结构能量 原帧单点'],
  ['periodic', solid, '周期近邻', '完整三维周期结构', '查跨晶胞镜像、平移和距离',
    '晶体近邻 近邻 周期 邻居 周期镜像 跨晶胞 晶格平移 邻近原子'],
  ['cp2k', solid, 'CP2K 晶格与单点', '就绪的三维体相 PBE 或 PBE-D3 方案', '核对晶胞、单点输入及本机条件',
    'cp2k pbe pbed3 晶胞 晶格 晶体 体相 硅晶体 晶体硅 固体 周期材料'],
  ['grid', solid, 'CP2K 网格敏感性', '体相小晶胞 CP2K 方案', '预览四点输入或核对已保存的批次',
    '实空间网格 网格 截断能 cutoff relcutoff 四点 收敛测试'],
  ['kpoints', solid, 'CP2K k 点采样', '体相小晶胞 CP2K 方案', '比较三档布里渊区采样',
    'k点 k点网格 kpoints kpoint 布里渊区 monkhorstpack 倒空间'],
  ['volume', solid, 'CP2K 体积扫描', '体相小晶胞 CP2K 方案', '核对七个体积下的能量与区间内拟合条件',
    '体积 体积模量 压缩 拉伸 晶格常数 状态方程 eos birchmurnaghan'],
  ['journal', books, '按刊名或 ISSN 查期刊', '已选方案和公开刊名或刊号', '查本机中文期刊目录，按需确认联网查刊',
    '中文期刊 国内期刊 英文期刊 中文文献 国内论文 中文论文 中文检索 国内 期刊 刊名 刊号 查刊 issn 常用期刊 单刊 物理学报 有机化学'],
  ['library', books, '核对一般文库', '已选方案，可用本机题录', '检查缺项、校补普通副本或保存书目选择',
    '一般文库 书目校补 校补题录 题录核对 普通书目 手工录入 复用书目 检查题录 缺少署名 缺少作者'],
  ['import', books, '导入已有题录', '本机题录文件或引用文本', '逐条核对、选择并导入普通书目',
    '导入题录 导入文献 导入书目 导入参考文献 导入endnote ris enw noteexpress refworks bibtex bib csljson wos webofscience savedrecs savedrecstxt 科学引文索引 国标 gb7714 gbt7714 期刊引用'],
  ['doi', books, '按 DOI 补录', '明确的公开 DOI', '核对预览，单独授权查题录',
    'doi doi补录 补录 查doi 双源'],
  ['trace', books, '追溯参考文献', '一篇公开论文的 DOI', '经确认查这篇论文引用了谁',
    '参考文献 追溯 引用了谁 引用列表 原始研究 找出处 crossref'],
  ['citing', books, '谁引用了它', '一篇公开论文的 DOI', '经确认查 OpenAlex 收录的引用关系',
    '被引 施引 谁引用 引用它 引证 向前追踪 openalex citations'],
  ['returns', books, '核对两次检索的返回', '本方案有逐次返回证据的查询', '对照只在一边和共同返回的题录',
    '检索历史 历史检索 比较检索 比对检索 两次对照 两次检索 共同doi 重复命中 返回集 补查'],
  ['search-summary', books, '多轮汇总', '当前方案有 2–12 轮带清单的主题检索', '核对各轮新增、独有和共同出现的 DOI，带走检索记录',
    '多轮汇总 多轮检索 多轮对照 检索汇总 汇总检索 多次查询 多次检索 检索去重 首次doi 独有doi 补查新增 多轮共有 本机筛读 继续筛读 筛读决定 人工筛读 拟保留 核对拟保留 拟保留加入草稿 筛读到endnote screening searchsummary'],
  ['reading', books, '题名初筛', '一般文库中的题录', '按中英文术语找值得先读的题名',
    '初筛 题名 标题 阅读顺序 先读哪篇 相关性 文章筛选'],
  ['method', books, '读方法段', '已选方案，有权阅读的方法片段', '按步骤定位方法和基组线索，回原文核查',
    '方法段 读方法 方法部分 阅读方法 方法核对 基组核对 计算细节 methods computationaldetails'],
  ['rankings', books, '本地分区表', '有权使用的 JCR JIF 或中科院大类表', '分别预演替换或清除对已选文献的影响',
    '分区表 导入分区 替换分区 期刊表 jcr jif 中科院 影响因子'],
  ['checklist', books, '文献核对清单', '当前方案的题录，可先看缺项', '分别核对方法、时间、SCIE 和两套分区',
    '分区核对 核对分区 分区 几区 严格文献 证据清单 scie sci 一二区 一区 二区 q1 q2 近两年 审核'],
  ['evidence-compare', books, '跨项目证据对照', '2–6 个本机项目，各自已选方案', '按同一 DOI 核对各方案的原文步骤、资格与缺项',
    '跨项目文献证据对照 证据对照 跨项目对照 证据矩阵 跨方案文献 同篇文章 同一篇论文 同篇论文 跨项目文献 证据缺口 论文支持 同一doi 对比文献 比较证据 证据比较 evidence-matrix'],
  ['ai', books, 'AI 解读方案与证据', '已选方案，发送另需可用接口和授权', '先看支持范围和拟发送内容',
    'ai 人工智能 解读 智能助手 deepseek 模型配置 大模型 api'],
  ['endnote', write, '导出 EndNote 书目', '已选并保存的题录', '区分普通与严格文库，核对 RIS 和 ENW 选项',
    'endnote ris enw 导出ris 导出enw ris导出 enw导出 导出csljson 导出题录 导出文献 书目 导出参考文献 参考文献格式 zotero pandoc csljson'],
  ['merge', write, '跨项目合并书目', '2–8 个本机项目已选的普通书目', '只读预览同 DOI 重复和冲突，手选版本',
    '合并书目 合并文献 文献合并 合并题录 跨项目 跨项目合并 合并endnote 书目去重 去重 合并文库'],
  ['li-receive', write, '复核换基组结果', '单锂换基组复算的独立结果 ZIP，可另备 SHA-256', '重算两档反平衡结果，按原编号量 Li–O 距离，也可对照两份同配体结果',
    '核对换基组zip 复核换基组 收到换基组结果 换基组结果包 换基组收件 核对单锂结果 复核单锂 zip换基组 换基组zip libasiszip 单锂收件 锂氧距离 换基组对照 两份换基组结果 单锂构型对照 锂氧距离变化 单锂ab对照 两份单锂结果'],
  ['screening-receive', write, '核对检索与筛读', '多轮汇总 ZIP 或获准分享的筛读 ZIP，可另备 SHA-256', '回查原检索位置，核对一份筛读或比较同批两份选择',
    '收到筛读包 核对筛读 筛读收件 筛读包 核对检索与筛读 检索收件 汇总包 核对汇总 核对检索 对照筛读 筛读差异 筛读对照 筛读zip 汇总zip screeningzip searchsummaryzip'],
  ['bib-files', write, '核对两份书目', '原交付与回传的 ENW、RIS 或 CSL-JSON，可混用格式', '按 DOI 核对增减、换序、署名与卷页，可下载脱敏清单',
    '书目对照 书目差异 两份书目 书目比较 比较书目 核对书目 比对书目 书目比对 核对副本 书目副本 回传书目 比较enw 比较ris 核对enw 核对ris 对照enw 对照ris ris对照 enw对照 对照副本 comparebibliographies'],
  ['report-check', write, '核对报告 ZIP', '常规完整报告原始 ZIP，可另备对方提供的 SHA-256', '检查文件和摘要，对照方案、结果、图与三组题录',
    '核对报告 核对报告zip 报告核验 报告校验 检查报告 报告收件 收到报告 读报告 收到zip 核验zip 核对zip 检查zip sha256 sha256sums manifest 校验清单 验包 reportcheck verifyreport'],
  ['report', write, '交付完整项目 ZIP', '已选方案，导出前保存文献选择', '核对报告、输入、记录与文件范围',
    '报告 导出 打包 zip 离线报告 下载报告 项目报告 完整报告 打包交付 report'],
  ['credit', write, '软件引用与许可', '无需项目', '查看机理谱署名、版本和许可',
    '版权 版本 署名 引用软件 软件引用 许可 关于 citation license']
]

// Match only our own vocabulary. Preserve word boundaries for short Latin
// strings (AI is not in mail, IR is not in first, and log is not in catalog).
const clean = s => s.normalize('NFKC').toLowerCase().replace(/%\s*t\b/g,'百分透射')
  .replace(/[\s\p{P}\p{S}]+/gu, ' ').trim()
const compact = s => clean(s).replaceAll(' ', '')
const tools = catalog.map(([id, group, title, need, outcome, aliases]) => ({
  id, group, title, need, outcome,
  terms: [...new Set([title, ...aliases.split(' ')].map(compact).filter(t=>t.length>=2))]
}))
export const toolIds = Object.freeze(tools.map(t=>t.id))

function searchKey(q) {
  if (typeof q!=='string'||q.length>120) return null
  if (!q.trim()) return {text:''}
  const words = clean(q).split(' '), breaks = new Set()
  let text = ''
  for (const w of words) {
    breaks.add(text.length)
    text += w
  }
  return text ? {text,breaks} : null
}

const roman = ch => !!ch && /[a-z0-9]/.test(ch)
function score({text,breaks}, terms) {
  if (!text) return 1
  // Count the longest term at each position, not every overlapping synonym.
  const spans = []
  for (const term of terms) {
    if (text===term) return 1000
    let i = text.indexOf(term)
    while (i!==-1) {
      const end=i+term.length
      if ((!roman(term[0]) || !roman(text[i-1]) || breaks.has(i)) &&
          (!roman(term.at(-1)) || !roman(text[end]) || breaks.has(end))) {
        spans.push([i,end])
        break
      }
      i=text.indexOf(term,i+1)
    }
  }
  if (!spans.length) {
    if (text.length===1&&roman(text)) return 0
    return terms.some(t=>t.startsWith(text)) ? 1 : 0
  }
  spans.sort((a,b)=>a[0]-b[0] || b[1]-a[1])
  let rank=0, last=0
  for (const [i,end] of spans) {
    if (end<=last) continue
    rank += (i>=last ? 3 : 0) + 2*(end-Math.max(last,i))
    last=end
  }
  return rank
}

const fieldPlans=['hf-sto3g','pbe0-svp','li-pbe0-svp']
const crystals=['cp2k-pbe','cp2k-pbe-d3']
const gas='xtb-gfn2', rdkit='rdkit-conformers', cp='li-cp-pbe0-svp', pair='xtb-alpb'
const neutralCP='neutral-cp-pbe0-svp'
const separated=[cp, neutralCP, 'li-pbe0-svp', pair]
const array = x => Array.isArray(x) ? x : []
const relaxed = r => r.engine==='xtb-relax' && r.source===r.engine && r.geometry_converged===true &&
  r.electronic_converged===true && r.termination==='converged' && r.atom_count>=2
const molecule = s => s && !s.periodic && !s.cell?.length && !s.pbc?.some(Boolean) &&
  !['surface','bulk','macromolecule'].includes(s.role)
const action = name => `[data-act="${name}"]`
const row = i => `[data-i="${i}"]`
// Only fixed names and array positions are used here, never the content of a project.
const target = (step,selector,label) => ({step,selector,label})
const button = (step,name,label,attr='') => target(step,action(name)+attr,label)
const direction = target(0,'#direction','研究方向')
const file = button(0,'structureFile','导入文件')
const examples = button(0,'examples','示例库')
const generate = target(0,'#generate','生成分析方案')
const plans = button(1,'compare','并列阅读方案')
const inputs = button(2,'files','查看方案输入文件')
const xyz = button(2,'fileTab','多帧 XYZ',row(2))
const lookup = button(4,'lookup','检索文献')
const library = button(4,'library','一般文库')
const gaussian = button(0,'g09ModesOpen','读取 Gaussian 振动')
const offlineIR = '打开合成示例或一份 G09 Freq，再点「对照红外曲线」。可试合成曲线。'
const engines = {xtb:'GFN2-xTB',pyscf:'PySCF',cp2k:'CP2K',rdkit:'RDKit'}
const exampleFor = {
  cp2k:'晶体硅', grid:'晶体硅', kpoints:'晶体硅', volume:'晶体硅',
  frontier:'水分子', esp:'水分子', difference:'水二聚体', 'water-cp':'水二聚体',
  lithium:'二甘醇二甲醚与锂离子', 'li-cp':'二甘醇二甲醚与锂离子', 'li-basis':'单水合锂',
  solvent:'聚醚锂与乙腈溶剂对照', isotope:'线性二氧化碳', infrared:'线性二氧化碳',
  conformers:'丁烷', exchange:'丁烷', recalculate:'丁烷', torsion:'丁烷'
}
const busy = hint => ({status:'busy',target:null,hint})
const ready = (t,hint) => ({status:'ready',target:t,hint})
const prepare = (t,hint) => ({status:'prepare',target:t,hint})

// The rendered entry is authoritative for specialist eligibility. The index
// helps reach it, but does not replace the tool's own review or consent.
function navigator(s, options) {
  if (options.busy || ['queued','running'].includes(s.job?.status))
    return ()=>busy('当前正在处理任务，请完成后再定位。')
  const step = Number.isInteger(s.step)&&s.step>=0&&s.step<=4?s.step:0
  const p = !s.dirty && s.project || null
  const choices=array(p?.plans), current=choices.find(v=>typeof v?.id==='string'&&v.id===p?.selected_plan_id)
  const id=current?.id, systems=array(p?.systems), structures=array(p?.structures)
  const levels=!p?0:id?4:1
  const allowed=t=>t && t.step<=levels && (!options.available || options.available(t.step,t.selector)===true)
  const active=engine=>s.boot?.capabilities?.[engine]?.available===true
  const direct=(t,hint)=>allowed(t)?ready(t,hint):null
  const has=names=>names.includes(id)
  const missing=s.dirty?'当前输入有修改，先核对草稿并生成新方案。':'先核对体系和方向，生成方案。'
  const firstPlan = () => !p||!choices.length ? prepare(generate,missing) :
    prepare(button(1,'selectPlan','当前方案的选择按钮'),'先比较方案，再自行选择一条。仅规划也能查文献、做交付。')
  function choose(ids, hint) {
    if (!p) return prepare(generate,missing+hint)
    const i=choices.findIndex(v=>v?.ready&&ids.includes(v.id))
    if (i>=0) return prepare(button(1,'focus','查看可用方案',row(i)),hint+'请核对该行，再自行选择。')
    return prepare(direction,(choices.some(v=>ids.includes(v?.id))?'此路线仅供规划。':'当前项目没有对应路线。')+hint)
  }

  const supported = p && !id?.startsWith('macro-') && !systems.some(v=>v?.role==='macromolecule')
  const runs=array(p?.results)
  const good=r=>r?.status==='success'&&r.plan_id===id&&!r.comparison&&!r.association
  const recent=(name,label,accept,hint)=>{
    if (!id||!supported) return null
    for (let i=runs.length-1;i>=0;i--) {
      const r=runs[i]
      if (good(r)&&accept(r)) {
        const at=name==='modes'?target(3,`select[data-mode-list="${i}"]`,label):button(3,name,label,row(i))
        const found=direct(at,hint)
        if (found) return found
      }
    }
    return null
  }
  const frequency=r=>r.engine==='xtb-frequencies' && r.source===r.engine && r.termination==='completed' &&
    r.electronic_converged===true && has([gas,rdkit])
  const ir=hint=>recent('infraredOpen','红外棒谱',r=>frequency(r)&&r.infrared===true,hint)
  const trajectory=r=>r.engine==='trajectory'&&r.source===r.engine
  const savedFrames=(name,label,hint)=>{
    if(!p||!supported) return null
    return recent(name,label,trajectory,hint) ||
      (p.sdf_group && direct(button(1,name,label,'[data-source="sdf"]'),'已保存 SDF 构型组。按组内帧号与原条号核对。'+hint))
  }
  function engine(engine, ids, hint) {
    if (!current?.ready || !has(ids) || !current.engines?.includes(engine) || !structures.length)
      return choose(ids,hint)
    if (!active(engine)) {
      const files=array(p.files).some(f=>f.scope==='plan')&&allowed(inputs)
      return prepare(files?inputs:plans,'未配置可用的 '+engines[engine]+'。'+
        (files?'可先看输入，配置后再授权运行。':'先看方法和条件，配置后再运行。'))
    }
    return direct(button(2,'run','运行 '+engines[engine],`[data-engine="${engine}"]`),'已配置 '+engines[engine]+'。自行打开运行提示，核对输入后再确认。')
  }
  const forRun=(route,hint)=>route?prepare(route.target,hint+route.hint):null
  const fieldsTip='需单体系闭壳层 HF 或 PBE0，可试水分子。'
  function field(kind, label) {
    if (!p || !supported || !has(fieldPlans) || !current?.ready) return choose(fieldPlans,fieldsTip)
    const saved=array(p[kind+'_runs'])
    for(let i=saved.length-1;i>=0;i--) {
      if(saved[i]?.status!=='success'||saved[i].plan_id!==id) continue
      const existing=direct(button(3,kind+'View',label,row(i)),'已有独立记录，打开时复核原件。无需重跑，也可在计算页另开预览。')
      if (existing) return existing
    }
    const st=structures[0], system=systems[0], li=id==='li-pbe0-svp'
    const count=st?.atoms?.length
    const allowedElements=li?['C','H','O','Li']:['H','C','N','O','F']
    if (systems.length!==1 || structures.length!==1 || !molecule(st) || system?.multiplicity!==1 ||
        system.charge!==(li?1:0) || !count || count<2 || count>(id==='hf-sto3g'?12:24) ||
        !st.atoms.every(a=>allowedElements.includes(a?.element)))
      return prepare(direction,'当前体系、元素、构型规模或电子态不适用。'+fieldsTip)
    return direct(button(2,kind+'Open',kind==='esp'?'预览表面静电势':'预览前线轨道对照'),
      '普通单点不能代替。'+(active('pyscf')?'请先预览，复核结构和预算。':'未配置 PySCF，仍可预览并下载输入。'))
  }

  function relax() {
    const hint=active('xtb')?'预览起点和收敛档位，需另行授权。':'未配置 xTB，先核对起点和安装条件。'
    const single=systems.length===1&&Number.isInteger(systems[0]?.charge)&&systems[0]?.multiplicity===1
    const n=structures[0]?.atoms?.length
    if (current?.ready && id===gas && single && molecule(structures[0]) && n>=2 && n<=96)
      return direct(button(2,'relaxOpen','以初始结构松弛'),hint)
    const result=recent('relaxOpen','从本批选一帧松弛',r=>r.engine==='xtb-batch'&&r.source===r.engine,hint)
    if(result) return result
    if(id===gas&&current?.ready) return prepare(direction,'需单个非周期体系、2–96 个原子、明确总电荷与单重态。')
    return choose([gas],'请选已就绪的气相 GFN2-xTB 方案。')
  }
  function vibrations(key) {
    const selected=key==='isotope'
    if (key==='infrared') {
      const result=ir('已有带偶极的频率记录。选步长、查峰组或对照自己的曲线。')
      if (result) return result
    }
    if (key!=='infrared') {
      const view=selected?
        recent('isotopeOpen','同位素重算',frequency,'已有可用的频率记录。选原子与同位素，无需再次运行 xTB。'):
        recent('modes','选择振型',frequency,'先选振型，再查看同一次双步长核验的位移。')
      if (view) return view
    }
    const why=key==='infrared'?'需含总偶极的频率记录。':'需先完成双步长频率核验。'
    const from=recent('frequencyPreview','核验谐振频率',
      r=>relaxed(r)&&r.atom_count<=32&&has([gas,rdkit]),
      (key==='frequency'?'已找到收敛的松弛构型。':why)+(active('xtb')?'先复核计算预算。':'未配置 xTB，可先核对条件。'))
    if (from) return key==='frequency'?from:prepare(from.target,from.hint)
    if (structures[0]?.atoms?.length>32)
      return prepare(direction,'本机频率核验支持 2–32 个原子。请核对体系规模。')
    return forRun(relax(),why+'先松弛 2–32 原子的小分子。')
  }

  function frameInput() {
    if (!id) return firstPlan()
    const matches=structures.some(st=>molecule(st)&&st.atoms?.length>=2&&st.atoms.length<=20000&&
      (!current.system_ids||current.system_ids.includes(st.id)) &&
      systems.some(v=>v.id===st.id&&molecule(v)&&['smiles','xyz','pdb'].includes(v.format)))
    if (!matches) return prepare(file,'先提供同原子顺序的非周期初始结构。用单帧 XYZ 即可。')
    if (has(separated)) return prepare(plans,'这条专用路线没有多帧导入。请核对其他普通分子方案。')
    if (p.sdf_group) {
      const group=direct(button(2,'sdfTrajectory','用构型组统计与测量'),'沿用已存构型组，核对原条和帧序。也可在多帧 XYZ 中另选轨迹。')
      if (group) return group
    }
    return direct(xyz,'点「多帧 XYZ」再选导入，按原编号加测量。无需计算引擎。')
  }
  function crystal(key) {
    const powder=key==='xrd'
    const valid=supported&&structures.some(st=>st.periodic===true&&st.pbc?.length===3&&st.pbc.every(v=>v===true)&&
      ['poscar','xyz','cif'].includes(st.format)&&!st.asymmetric_unit&&st.cell?.length===3&&
      st.atoms?.length>0&&st.atoms.length<=2000&&systems.some(v=>v.id===st.id&&v.role===st.role)&&
      (!powder||['primary','bulk','reference'].includes(st.role)))
    const entry = powder ? button(1,'xrdOpen','粉末衍射') : button(1,'periodicOpen','周期近邻')
    if (valid) {
      const hint=powder?'无需先跑 CP2K。可先看几何峰位，结构因子另需 Gemmi。':'查三维周期镜像。真空层体系需核查跨真空的距离。'
      const here=step>1 && direct({...entry,step},hint)
      if (here) return here
      const result=direct(entry,hint)
      if (result) return result
    }
    return prepare(file,powder?'需要完整体相晶胞。导入 CIF 或 POSCAR 后生成方案，也可从示例库选晶体硅。':
      '先导入完整三维晶胞并生成方案。非周期轨迹请用「按距离统计近邻」。')
  }
  function experiment(key) {
    if (!has(crystals)||!current.ready||!current.engines?.includes('cp2k'))
      return choose(crystals,'可试晶体硅，选 CP2K 体相方案。')
    const title={volume:'预览体积扫描',kpoints:'预览三档',grid:'预览四点'}
    return direct(button(2,key+'Preview',title[key]),
      (active('cp2k')?'实算前逐次核对输入和预算。':'未配置 CP2K，可下载输入或核验已有批次。')+'仅适用于受支持的三维体相小晶胞。')
  }
  function begin(key) {
    if(key==='xyz') return prepare(file,'先准备同序单帧结构并生成方案。可用水二聚体示例，再选多帧 XYZ。')
    if(key==='energy') return prepare(generate,'仅支持同源原帧的能量对照与换算，没有通用换算器。'+missing)
    if(key==='frame'||key==='neighbors') return prepare(generate,'先生成方案，保存多帧 XYZ 或选好的 SDF 构型组。')
    const name=exampleFor[key]
    if(!name||s.dirty) return prepare(generate,missing)
    const next=key==='li-basis'?'生成方案后选 Li⁺ 相互作用能与差分密度，再到计算页换基组复算。':
      key==='li-cp'?'选「改为 Li⁺ 相互作用能与差分密度」。':
      key==='infrared'||key==='isotope'?'需依次做 xTB 松弛和频率核验。':'生成方案后核对适用条件。'
    return prepare(examples,'可从「'+name+'」开始。'+next)
  }
  function evidence(key) {
    if (!current) return firstPlan()
    const records=Boolean(p.literature?.length||p.curated?.some(r=>r.plan_id===id))
    const saved=Boolean(p.selected_bibliography_ids?.length||p.selected_literature_ids?.length)
    switch(key) {
      case 'search': return direct(lookup,'核对公开词、时间与来源。预览不联网，确认后才检索。')
      case 'journal': return direct(lookup,'进「检索文献」选「按刊名找 ISSN」，或用国内期刊渠道。查刊与查文分开。')
      case 'library': return direct(library,records?'按题名或 DOI 筛选，核对原记录与校补副本，勾选后单独保存。':
        '暂无普通题录。可先导入、手工录入或检索，再逐条勾选。')
      case 'import': return direct(button(4,'importRefs','导入题录'),'核对文件或粘贴内容，勾选所需条目，确认后才入库。')
      case 'doi': return direct(button(4,'doiOpen','按 DOI 补录'),'每批最多 8 个。先选来源，预览后再确认。')
      case 'trace': return direct(button(4,'traceOpen','追溯参考文献'),'只查它引用了谁。已有追溯清单也可在同页离线比对。')
      case 'citing': return direct(button(4,'citingOpen','谁引用了它'),'用 OpenAlex 找到后续线索。引用关系不代表采用同一方法。')
      case 'search-summary': return array(p.search_history).length
        ? direct(button(4,'summaryOpen','多轮汇总'),'选至少两轮带清单的主题检索。汇总后打开「本机筛读」，继续同一批记录或核对拟保留项，按需加入普通书目草稿。')
        : prepare(lookup,'尚无检索记录。分别核对、授权并检索后，再从记录选择 2–12 轮。')
      case 'returns': return (array(p.search_history).some(r=>r?.kind==='online'&&r.plan_id===id&&r.return_id)&&
        direct(button(4,'returnsOpen','查看返回'),'先看一页的返回，选另一条有返回证据的记录再比较。')) ||
        prepare(lookup,'当前没有可定位的逐次返回。旧检索缺清单时不推断命中。')
      case 'reading':
        if (!records) return prepare(button(4,'importRefs','导入题录'),'一般文库还没有题录，可先导入或检索。')
        return (s.search?.view==='library'&&direct(button(4,'readingOpen','题名初筛'),'在本地按主题词找题名线索，不代替方法核验。')) ||
          prepare(library,'先切到一般文库，再点「题名初筛」。')
      case 'method': return supported?
        direct(button(4,'methodReader','读方法段'),'先选题录语境，再粘贴有权使用的方法片段。文本仅在本页处理。'):
        prepare(direction,'此入口仅适用于常规物化和材料路线。')
      case 'rankings': return direct(button(4,'rankings','本地分区表'),'核对年份、名次与选择变化。JCR JIF 和中科院大类独立处理。')
      case 'checklist': return direct(button(4,'checklistOpen','文献核对清单'),
        records?'先看缺项，再回原文核对。普通书目不能代替严格证据。':'暂无题录。可看空清单，再从本页检索或导入。')
      case 'evidence-compare': return direct(button(4,'evidenceCompareOpen','跨项目证据对照'),
        '另选 1–5 个已有方案的项目，只读核对同篇文献在各方案下的证据。')
      case 'word': return direct(button(4,'researchOpen','中文研究方案 · Word'),
        (saved?'请复核所选题录。':'未保存文献选择也可只写方案。')+'预览后再决定是否下载。')
      case 'endnote': {
        if (!records) return prepare(button(4,'importRefs','导入题录'),'暂无题录，先导入或检索，再选文库。')
        const guide=target(4,'.writing-guide summary','导入写作工具')
        return saved?direct(guide,'核对已保存的选集与文库。RIS 用 Reference Manager，ENW 用 EndNote Import。'):
          prepare(library,'先在相应文库勾选并保存，再选 RIS 或 ENW。候选请分开。')
      }
      case 'merge': return direct(button(4,'mergeOpen','跨项目合并书目'),'只读核对各项目已选普通书目，冲突时手选整条。')
      case 'report': return direct(button(4,'export','导出 ZIP'),'先核对交付范围。报告可能含研究信息，点击按钮才导出。') ||
        prepare(target(4,'.package h2','交付资料'),'先处理尚未保存的筛选和文库选择。')
      case 'ai': {
        const t=button(step===2?2:4,'assistant','AI 解读')
        return s.boot?.assistant?.available===true?
          direct(t,'先看模型和发送正文。仅单独授权后调用，返回内容不作证据。'):
          prepare(t,'未配置可用接口。可查看设置说明，离线规划无需 AI。')
      }
    }
  }

  function route({id:key,group}) {
    // No project state is required for the independent file reader or input editor.
    switch (key) {
      case 'mrc-handoff': return direct(button(0,'mrcOpen','CUBE 三维读图 · 转 MRC 给 PyMOL'),'选择单场 CUBE 或教学示例，预览后打开三维与截面。无需项目或 PyMOL。')
      case 'li-receive': return direct(button(0,'liReceive','复核换基组结果'),'核对一份单锂换基组结果原包，或加入 B 比较同一配体的两个构型。无须项目或 PySCF，导出标注图和坐标需另行确认。')
      case 'screening-receive': return direct(button(0,'screeningReceive','核对检索与筛读'),'只在本机核对原包，私人决定需另行授权。不导入项目，不改筛读。')
      case 'bib-files': return direct(button(0,'bibFiles','核对两份书目'),'可先试虚构练习，或选择原交付和回传副本。确认后只在本机对照，不导入、不改项目。')
      case 'report-check': return direct(button(0,'reportCheck','核对报告 ZIP'),'选择完整报告包，另行确认后只在本机核对。不导入项目，不运行包内文件。')
      case 'study-routes': return direct(button(step,'studyRoutes','研究路线'),'打开后按手头材料挑选步骤。定位不会执行操作，读过的步骤可自行标记。')
      case 'history': return direct(button(step,'history','历史项目'),'可按方法、名称或短号查找。手动打开前请处理未保存修改。')
      case 'credit': return direct(button(step,'about','机理谱 · 关于'),'从软件标识查看来源与授权，论文引用另行核对。')
      case 'plan': return direct(direction,'只有名称时点「从文字开始」。填体系名称和研究方向，再生成方案。无需先安装引擎。')
      case 'examples': return direct(examples,'不装引擎也能比较方案、测量轨迹或看衍射峰位。选择示例前请核对草稿。')
      case 'lammps-msd': return direct(button(0,'lammpsMsdOpen','LAMMPS 均方位移'),'选 dump 或跨盒示例，核对原子类型、单位和每步时长。比较两种起算方式，不自动拟合扩散系数。')
      case 'periodic-rdf': return direct(button(0,'periodicRdfOpen','周期径向分布'),'可读 LAMMPS dump 并核对类型，或为 XYZ 手填固定盒边长。用手工示例计算后展开近邻明细，可取 VMD 快照。')
      case 'gaussian-input': return direct(button(0,'g09InputOpen','读取 Gaussian 输入'),'选择 .gjf 或 .com 文本，核对结构与电荷、多重度。无需项目，不会执行原任务。')
      case 'gaussian-combined': return direct(button(0,'g09CombinedOpen','读取 Gaussian 连算'),'选择一个 Opt Freq 自动连算日志，或试虚构对照。无需项目或安装 Gaussian。')
      case 'gaussian-pair': return direct(button(0,'g09PairOpen','核对优化与频率'),'用一份 Opt 准备独立 Freq 输入，或用两份输出核对末步。无需项目或引擎。')
      case 'gaussian-thermo': return direct(button(0,'g09ThermoOpen','核对 Gaussian 热化学'),'选一份 Freq 输出对账，或试虚构示例。无需项目或引擎。')
      case 'gaussian-opt': return direct(button(0,'g09OptOpen','读取 Gaussian 优化'),'选完整的常规 Opt 日志或合成示例，查看完成状态和逐步结构。无需项目或 Gaussian。')
      case 'gaussian': return direct(gaussian,'选独立的标准精度 Freq 文件，或打开合成示例。无需安装 Gaussian。')
      case 'ir-compare': return ir('在红外棒谱内选步长，再点「对照红外曲线」。换步长前请导出标记。') ||
        direct(gaussian,offlineIR)
      case 'path-replay': return direct(button(0,'pathReplay','核对两侧松弛 ZIP'),'选两侧松弛或末态频率原始 ZIP，再确认本机只读复核。不需要求解器或原项目。')
      case 'path-seed': return direct(button(0,'pathSeed','准备构型路径'),'先核实编号与连接，再预览各帧。初值通过后，符合条件的小分子可另行授权本机能量路径。峰顶曲率通过后可松弛两侧，均收敛后可查末态频率。')
      case 'assembly': return direct(button(0,'assembly','搭建双片段'),'分别核实两个中性单重态分子，选择锚和方向。只预览摆放，带入、下载和计算另行确认。')
      case 'pubchem': return direct(button(0,'pubchem','PubChem 找结构'),'先预览公开名称或 CID，再确认查身份。选定 CID 后另行同意获取模型构象，仍须核对氢和电子态。')
      case 'sdf': return direct(button(0,'molfileOpen','MOL / SDF'),'选文件后先核对条号、氢原子和电荷。不会替你确定电子态。')
      case 'structure': return direct(file,'可单独导入 XYZ、CIF 或 POSCAR。也可选择格式后粘贴。')
      case 'systems': return direct(button(0,'manage','管理体系'),'按行核对各体系的角色、格式及电子态。')
      case 'state': return direct(target(0,'[data-system="charge"]','总电荷'),'核对总电荷、多重度，必要时展开「片段划分」。')
      case 'questions': return p?direct(button(1,'questionsOpen','多问题规划'),'分别核对每个子问题。预览保留原项目。'):prepare(generate,missing)
      case 'plans': return choices.length?direct(plans,'并列查看方法和限制，选定前先核对适用范围。'):prepare(generate,missing)
      case 'xrd':
      case 'periodic': return crystal(key)
    }
    if (group===books||group===write) return evidence(key)
    if (supported && ['frame','energy'].includes(key)) {
      const result=key==='frame'?savedFrames('frameOpen','选帧另建项目','手选来源帧，建项另需确认。'):
        savedFrames('energyOpen','核对原帧单点能','查找同源单点。各方法分别按所选帧内的最低值换算相对能，不能跨方法相减。')
      if (result) return result
    }
    if (!p) return begin(key)
    if (!supported) return prepare(direction,'此入口限普通非周期分子或无害周期材料。请先核对体系范围。')
    switch(key) {
      case 'xtb': return engine('xtb',[gas],'请选已就绪的气相 GFN2-xTB 方案。')
      case 'quantum': {
        if (id===neutralCP && current.ready)
          return direct(button(2,'neutralCpPreview','核对分片与计算预算'),active('pyscf')?
            '分别确认两个中性片段，核对 5 次 SCF 预算。':'尚未配置 PySCF，仍可预览并下载输入。')
        if (choices.some(v=>v.id===neutralCP&&v.ready))
          return choose([neutralCP],'有双中性片段反平衡方案。')
        if (id==='li-pbe0-svp') return route({id:'lithium'})
        const ordinary=choices.filter(v=>v.engines?.includes('pyscf')&&!separated.includes(v.id))
        return engine('pyscf',ordinary.map(v=>v.id),'请选普通 PySCF 单点方案。')
      }
      case 'conformers': return engine('rdkit',[rdkit],'可试丁烷，选择 RDKit 构象筛查。')
      case 'cp2k': return engine('cp2k',crystals,'可试晶体硅，选 CP2K 体相方案。')
      case 'volume':
      case 'kpoints':
      case 'grid': return experiment(key)
      case 'relax': return relax()
      case 'frequency':
      case 'infrared':
      case 'isotope': return vibrations(key)
      case 'esp': return field(key,'查看静电势图')
      case 'frontier': return field(key,'对照轨道')
      case 'lithium':
      case 'li-basis':
      case 'li-cp': {
        const whole=key==='lithium', plan=whole?'li-pbe0-svp':cp
        if (key==='li-basis' && id===plan && current.ready)
          return direct(button(2,'li_basisOpen','换基组复算'),active('pyscf')?'核对分片和 10 次单点预算，另行确认。':'未配置 PySCF，可下载输入或重看已有结果。')
        if (id===plan && current.ready)
          return direct(button(2,whole?'liPreview':'liCpPreview',whole?'核对构型与计算预算':'核对两片段与计算预算'),
            (whole?'核对气相总电荷 +1、单重态。':'请核对 Li⁺ 与其余全部的参考态。')+(active('pyscf')?'确认后才实算。':'未配置 PySCF，可先看条件。'))
        if (choices.some(v=>v.id===plan&&v.ready))
          return choose([plan],whole?'本项目有单锂整簇路线。':'本项目有 Li⁺ 双片段路线。')
        if (whole&&id===gas&&options.available&&allowed(button(2,'liFork','从原始构型新建草稿')))
          return prepare(button(2,'liFork','从原始构型新建草稿'),'可另建整簇单点草稿，不沿用原计算。')
        if (!whole&&has([gas,'li-pbe0-svp'])&&options.available&&allowed(button(2,'liCpFork','另算 Li⁺ 相互作用能与差分密度')))
          return prepare(button(2,'liCpFork','另算 Li⁺ 相互作用能与差分密度'),'需独立的双片段方案，请先核对新草稿。')
        return choose([plan],whole?'可试聚醚锂与单锂气相单点方向。':'可试聚醚锂与 Li⁺ 固定几何相互作用能方向。')
      }
      case 'water-cp':
      case 'difference': {
        const diff=key==='difference'
        if (diff) {
          const found=recent('differenceOpen','查看差分电子密度',r=>r.engine==='pyscf'&&r.source==='pyscf'&&r.density_difference,
            '已有差分场。打开时复核原件，同一记录可查看原子间曲线。')
          if (found) return found
          if (id===cp) return forRun(route({id:'li-cp'}),'还没有可读差分场。')
        }
        const groups=systems[0]?.fragments
        const water=has(['hf-sto3g','pbe0-svp'])&&current.ready&&systems.length===1&&structures.length===1&&
          systems[0].charge===0&&systems[0].multiplicity===1&&!current.solvent_model&&
          array(groups).length>=2&&groups.length<=(id==='hf-sto3g'?2:8)&&groups.length*3===structures[0].atoms?.length&&
          groups.every(g=>Array.isArray(g)&&g.length===3&&g.map(n=>structures[0].atoms[n-1]?.element).sort().join('')==='HHO')&&
          new Set(groups.flat()).size===groups.length*3
        if (water) {
          const result=engine('pyscf',[id],'先核对水片段。')
          return diff?forRun(result,'还没有可读差分场，需同批反平衡计算。'):result
        }
        return prepare(examples,diff?'没有符合条件的差分场。可试水二聚体或 Li⁺ 相互作用能方案。':'需按完整水分子分片，先查看水二聚体示例。')
      }
      case 'solvent': {
        if (id!==pair||!current.ready) return choose([pair],'先选 ALPB 配对方向并明确命名溶剂。')
        if (p.media_runs?.length) return direct(button(3,'solventView','多介质对照记录'),'先核对批次是否完整，也可在计算页新建对照。')
        return direct(button(2,'solventOpen','选择介质'),active(pair)?'选 2–8 种介质，气相只算一次。':'未配置 xTB，可核对并下载输入。')
      }
      case 'torsion':
      case 'exchange':
      case 'recalculate': {
        const [name,label]={
          torsion:['torsionOpen','扭转扫描'], exchange:['g09Open','Gaussian 09 / VMD'],recalculate:['conformerOpen','PBE0 复算']
        }[key]
        if (id===rdkit&&key==='torsion'&&p.torsion_runs?.length)
          return direct(button(3,'torsionResult','扭转扫描记录'),'核对已存扫描的完成状态与角度。')
        const found=id===rdkit&&recent(name,label,r=>r.engine==='rdkit'&&r.source==='rdkit',
          '从一轮代表构象出发。先核对构型和适用范围，预览不计算。')
        return found||forRun(route({id:'conformers'}),'先取得符合条件的代表构象。')
      }
      case 'geometry': return recent('geometryOpen','选已算构型出图',r=>has([gas,rdkit])&&relaxed(r)||
        id===rdkit&&r.engine==='rdkit'&&r.source===r.engine,
        '先选具体运行和构型，再核对 XYZ。可不装外部绘图软件。')||
        forRun(id===gas?relax():route({id:'conformers'}),'当前没有可出图的已核构型。')
      case 'forces': {
        const found=recent('forceOpen','受力方向图',r=>r.engine===r.source&&
          (id===gas&&r.engine==='xtb'&&r.medium==='gas'&&r.converged===true||
           has(crystals)&&r.engine==='cp2k'&&r.normal_termination&&r.scf_converged&&r.method_source==='generated_input'),
        '打开时复核单点。按原编号核对力的模和方向。')
        if (found) return found
        return forRun(has(crystals)?route({id:'cp2k'}):route({id:'xtb'}),'还没有可用的本机单点力向量。')
      }
    }
    if (!id) return firstPlan()
    switch (key) {
      case 'render': {
        if(!structures.length) return prepare(file,'需要可用的输入结构，请先导入并核对。')
        if(id===pair||!current.ready) return prepare(plans,'请先选可渲染的就绪路线，ALPB 配对不提供外部渲染。')
        const t=target(2,'.renderer summary','输入几何 · 外部渲染')
        return active('pymol')||active('vmd')?
          direct(t,'这里使用输入或 SMILES 初猜。要画计算后的构型，请找「从计算结果选构型出图」。'):
          prepare(t,'本机未配置 PyMOL 或 VMD。可查看条件，输入页仍可看结构。')
      }
      case 'logs':
      case 'cube':
        return has(separated)?prepare(plans,'这条专用路线没有通用导入区。请先查看其他方案。'):
          direct(button(2,'fileTab',key==='logs'?'计算日志':'Cube 截面',row(key==='logs'?0:1)),
            key==='logs'?'核对日志格式与对应体系。只读振型可改用「读取 Gaussian 振动」。':'点开 Cube 截面，选择文件和方向。')
      case 'inputs':
        if (id===pair&&current.ready)
          return direct(button(2,'pairPreview','预览配对单点'),'核对气相与指定溶剂的结构、参数和输入指纹。多介质输入可从「选择介质」下载。')
        return current.ready&&array(p.files).some(f=>f.scope==='plan')&&direct(inputs,'查看本方案已生成的输入和格式。')||
          prepare(plans,'这条方案尚无可查看的通用输入，请核对条件和专用预览入口。')
      case 'xyz': return frameInput()
      case 'neighbors': return recent('neighborOpen','按距离统计近邻',trajectory,'按中心、元素与距离找近邻，在原始帧中看进出。')||
        forRun(frameInput(),'需先保存多帧轨迹。')
      case 'frame': return forRun(frameInput(),'需先保存轨迹或 SDF 构型组。')
      case 'energy': return forRun(frameInput(),'这里只比较同源原帧，不提供通用换算器。')
      case 'batch':
        if (id!==gas||!current.ready||systems.length!==1) return choose([gas],'请选单体系气相 GFN2-xTB 方案。')
        return recent('trajectoryBatch','选帧比较单点能',trajectory,'已存轨迹，继续按原帧号选择。')||
          direct(button(2,'batchOpen','选择多帧 XYZ'),'先核对输入，或导入轨迹再选帧。')
    }
    return null
  }

  return tool=>{
    const item=route(tool)
    if (item && allowed(item.target)) return item
    if (p&&allowed(plans)) return prepare(plans,'此项目缺少适用入口，请核对方案、体系与准备条件。')
    return allowed(direction)?prepare(direction,'暂不能定位该工具。请检查体系和研究方向。'):
      busy('当前控件不可用，请稍后重新查找。')
  }
}

function present(tool,navigate) {
  const {id,title,group,need,outcome}=tool
  return {id,title,group,need,outcome,...navigate(tool)}
}

export function toolRoute(id,state={},options={}) {
  const tool=tools.find(t=>t.id===id)
  return tool?present(tool,navigator(state,options)):null
}

export function findTools(query,state={},options={}) {
  const key=searchKey(query)
  if (!key) return []
  const navigate=navigator(state,options)
  return tools.map(tool=>({tool,rank:score(key,tool.terms)}))
    .filter(v=>v.rank>0).sort((a,b)=>b.rank-a.rank).map(({tool})=>present(tool,navigate))
}
