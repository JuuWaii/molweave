# 原生便携包回归

在与包对应的 Windows x64、Linux x86_64、Linux ARM64 或 macOS ARM64 上使用 64 位 Python 3.11+。宿主测试脚本只用标准库。工作台和频率复核使用包内运行时，GFN2-xTB 计算需要单独授权的解释器。

```sh
python -I -B tests/release/native.py dist/bundles
```

- 可直接指定 ZIP。指定目录时，该目录只能有一个匹配当前平台的 `MolWeave-*-<平台>.zip`。旁边须有打包生成的同名 `.zip.sha256`。CI 建议追加 `--commit` 和构建时的完整提交 SHA。
- 只测试来自可信构建流程的产物。摘要用于检查内容一致性，不能认证发布者。脚本会执行包内启动器。请勿对外部提交者上传的任意 ZIP 使用。
- 默认在系统临时目录创建含中文和空格的独立安装与数据目录，可用 `--work-dir` 指定短路径的可写父目录。Windows 建议避免过长路径。测试不修改已有安装，不打开浏览器，不使用用户配置或模型密钥。默认不执行外部引擎。需要允许本机 IPv4 回环和子进程。
- 非零退出表示检查失败。请保留控制台日志。启动器自检、服务启动、任务轮询均有限时，CI 建议为该步骤预留至少 10 分钟。

## 测试覆盖

1. 先核对 ZIP 摘要、平台、提交和清单，解压后运行原始启动器 `--check`。启动本机随机端口，验证同一数据目录拒绝第二实例。
2. 通过工作台 HTTP 接口选择丁烷构象方案。验证同源限制、离线选择记录、拒绝未授权联网和未授权计算。0.2.0 增测本机双来源检索预览、无预设密钥的默认助手状态、未配置 xTB 时的带电体系输入生成。全程不向在线检索或助手服务提交授权请求。
3. 仅授权这次内置 RDKit 计算。任务完成后关闭服务并重开，核对会话更新和项目完整回读。逐项验收 HTML、Markdown、ZIP 清单与摘要、直接下载、图解和 SDF 相对能量。未勾选合格文献时不应出现正式 EndNote 文件。如有待核候选，检查独立清单与 CSV 下载，符合单独导出条件时也核对候选 RIS、ENW 的标记。
4. 退出时回收专用进程树并清理临时目录。Windows 使用系统 `taskkill` 针对启动器 PID 及子进程，Unix 使用独立进程组。验证监听已关闭。

`python -m pytest tests/release` 只测试检验程序本身，不需要真实包。另见 `tests/platform/smoke.py` 的已解压包轨迹与引擎输入烟测。本回归不涵盖图形浏览器、真实第三方在线服务和外部模拟器。

## 可选的 GFN2-xTB 实算

向主命令追加 `--xtb-python` 和已装 tblite 0.8.0 的独立 Python 可执行文件绝对路径，即授权检验程序执行下述本地计算。0.2.0 执行内置二甘醇二甲醚与锂离子的气相单点，0.3.0 还执行下节多帧验收。Windows 可指定独立 conda 环境下的 `python.exe`，保留该环境的 `Library/bin`。测试不安装依赖，不永久更改 PATH。未传此参数时，即使宿主设置了 `MOLWEAVE_XTB_PYTHON` 也不会执行 xTB。首次启动不带该变量，第二次启动按参数注入，第三次无引擎重开，检查项目和报告仍可读取和导出。

`glyme.json` 是项目自备初始结构的独立数值回归基准。按内置 XYZ 原子顺序，每行依次记录部分电荷和力的 x、y、z 分量。基准由独立 Python 程序直接调用 tblite 0.8.0 的 `Calculator("GFN2-xTB", numbers, positions, charge=1.0, uhf=0)` 获得，坐标由 Å 除以 0.529177210903 转为 bohr，accuracy 设为 0.01。力取能量梯度的负值，生成基准时还用步长 0.0002 bohr 的双侧有限差分核对过全部 72 个分量。此处总能是固定几何单点能。

比较采用绝对误差，总能小于 1e-6 Eh，力分量小于 1e-5 Eh/bohr，部分电荷小于 5e-5 e。同时检查总电荷和净力，容纳自洽阈值与平台浮点差异。正常发布应传完整构建 SHA。本地打包预演要显式使用 `--commit PREVIEW`，不能将该结果当作冻结版验收。

## 0.3.0 的多帧验收

四个平台均沿用同一命令。安装验证任务由 `tests/ci/xtb.py` 负责准备引擎，将有效的独立解释器路径传给本脚本。默认路径只检查多帧预览、输入校验、未授权拒绝和缺少可用引擎时的保护。不要把依赖下载或安装步骤计作工作台的离线测试。

启用 `--xtb-python` 后，检验程序另行执行以下步骤。

1. 选择丁烷 RDKit 结果中的代表 2 和 1，按请求顺序复算，核对原始坐标、代表编号和原有 MMFF94s 结果。聚醚锂采用工作台提供的三个固定几何，原方案、文献和已有单点均应保留。修改预览内容或重放确认不得启动新任务。
2. 复核导出包中的逐帧输入、原始梯度、力、部分电荷、能量排序、对照 CSV、图解和最低输入坐标。验证报告与 ZIP 在移除引擎配置后仍可从同一数据目录恢复。计算均为同组成同电子态的气相固定几何单点，不代表优化、动力学或自由能。
3. 第四次启动在专用测试进程中主动禁止第二帧工作进程启动。其余帧仍调用真实引擎。要求失败任务保留已成功的计算记录，失败帧没有虚构的数值，整批不提供相对能、最低帧或排名图。这次故障注入只影响一次性测试目录。

`xtb_batch.py` 中的对照取自独立的 tblite 0.8.0 计算，设置与上节相同。第一帧为内置初猜，第二、三帧分别将 24 号 Li 从原点沿 x 移动 0.25 Å 或沿 z 移动 0.35 Å，其余原子不动。全部 216 个力分量均以 0.0002 bohr 双侧差分复核。最大原子力按每个原子三维力向量模长取最大值，以 Eh/bohr 表示。每一帧的相对能按该帧总能减去本批最低总能，再乘 2625.49963948 转为 kJ/mol。检验容差为 1e-4 kJ/mol。

初次启动和移除配置后的重开使用原始平台启动器。多帧服务与故障注入通过包内 Python 执行原始 `start.py`，由 `offline.py` 在该进程安装 Python 审计钩子，记录并拒绝非回环地址解析、绑定、连接和数据报发送。应用即使捕获了异常，测试也会失败。此检查不覆盖原生库或子进程直接使用的系统网络接口，不能用作系统级断网证明。

## 0.4.0 的局部几何松弛和书目分层

仍由同一入口按包版本自动选择测试。默认模式额外核对离线松弛预览、越界预算、禁止任意上传、缺少引擎和未授权的拒绝路径。启用 `--xtb-python` 时，除前述单点及多帧，还会执行两次有明确起点和计算预算的 GFN2-xTB 气相局部松弛。

- 内置的 24 原子聚醚锂初始结构最多接受 120 步、评估 241 次。检查起点与提交前预览、快照、原始输入一致。每一步按原始梯度取负重算力，以所有原子力矢量模长的最大值判断是否达到 0.0005 Eh/bohr。接受步的总能严格下降，力无需逐步单调。仅该示例预期末次相对起点降低 30–40 kJ/mol，允许不同平台的迭代次数和末点浮动。这一条件不证明极小值或热力学稳定性。
- 同项目选择原批次第 2 帧，最多接受 1 步、评估 3 次。即使电子计算收敛，力仍超限时必须保留 `step_limit` 和失败状态。允许保存诊断用的 `last.xyz`，不得生成收敛结构或后续新项目草稿。
- 关闭后移除引擎配置再重开，核对原体系、原批次、逐步坐标、CSV、原始工作进程日志、两组 PNG/SVG 图、报告与 ZIP 校验。只有已收敛结构能作为下一项目的草稿，不会自动运行新任务。
- 两种模式都从包内文献目录取一篇已有论文，构造作者未列全的本地 RIS，离线补齐并验证未勾选时不会导出。核对双源查询未授权被拒、候选原记录和严格证据保持原样，重启后普通 RIS/ENW 署名顺序一致。另分别尝试 JCR 和中科院筛选，若当前日期窗口内有内置合格条目，同时选择普通和严格题录并核对两套导出。某一体系没有合格条目时仅跳过该体系的正向合并导出检查，并明确记录 SKIP。测试不为缺失证据创建分区。

四个平台可由 `python -IB tests/ci/xtb.py <便携包路径> --commit <完整提交 SHA>` 验证安装助手和上述实算。此命令会在独立临时目录中授权下载锁定依赖并启用，再将该解释器传入本脚本。网络下载限于安装阶段。仅需离线测试时请直接使用 `native.py` 入口。发行检查不替代学术来源复审或 EndNote 客户端导入测试。

## 0.5.0 的频率、方案与来源保护

四平台保留相同入口和命令，无需给宿主 Python 安装额外依赖。无引擎时检查普通 RDKit 记录不能作为已收敛的松弛末态。两种模式都检查前 12 个示例顺序、线性二氧化碳追加位置、DOAJ 两种来源的离线预览、国内期刊 ISSN 限定和拒绝未授权请求。带实算结果或已校补书目的项目切换方案前，应预览将受影响的数据量。拒绝覆盖后原项目须保持不变；从草稿新建项目时只带入原始输入，不转移历史结果、检索、校补或原有勾选。

启用 `--xtb-python` 后增加两组真实 GFN2-xTB 气相谐振核验。每个示例先从原始结构松弛，再单独点选收敛记录并授权。聚醚锂限 1 步的未收敛记录必须在预览和运行入口被拒绝。预览必须绑定松弛记录与末态 XYZ，不能通过请求自定义几何、步长或求值预算。

| 体系 | 刚体自由度 | 振动模式 | 电子求值次数 |
|---|---:|---:|---:|
| 四水合锂离子，13 原子 | 6 | 33 | 157 |
| 线性 CO₂，3 原子 | 5 | 4 | 37 |

- 删除引擎配置、重开服务后，逐项核对项目 ZIP、原始输入、末态、两组梯度、Hessian、模式及原子方向 CSV 和图解。检查预览和结果记录保留方法限制，报告列出源记录、中心几何摘要、波数单位以及低频、虚频、简并和过渡态判断的注意事项。此时必须仍可审阅记录并拒绝新计算。
- `recompute.py` 在包内 Python 的独立进程中只使用 NumPy 和标准库，按原始梯度记录中的分量和位移还原 0.005、0.010 Å 中心差分，对质量加权的平移、转动向量做 QR 分解，在其正交补上重新对角化。两个步长的有符号波数分别按升序核对，同次原始数据的重算误差须小于 0.001 cm⁻¹。该容差只用于数值一致性检查。另核对主振型的归一化、刚体分量、正交性与特征方程残差，允许简并振型在子空间内旋转。低频、负频和需复核的数量由实测值计算，不固定负频数，也不推断谱线强度、极小值或过渡态。
- 各体系选择最高波数模式，逐原子检查正负 0.1 Å 最大位移、21 帧示意轨迹的两端和中心、PNG、VMD 文件与独立下载包摘要。仅生成新项目草稿，不执行 VMD。该轨迹不代表物理时间。测试不向 DOAJ 或其他文献服务发送查询。

## 0.6.0 的精修与分页

四平台命令及授权方式不变。无引擎也会检查标准与精细两档的默认参数、精细预算上限、拒绝外部指定阈值、更改档位后拒绝使用原预览。检索分页只检查本地预览和未授权时的拒绝行为。在每页 7 条、第 10 页的测试中，核对国内外 Crossref 的 offset=63、OpenAlex 和 DOAJ 的 page=10，同时检查缺省第一页、越界和混选 Europe PMC 的限制。工作台的 Python 套接字审计在这段测试中阻止非回环请求。

启用独立引擎后，继续使用 0.5 的线性 CO₂ 项目。在原频率记录已存在时明确选择较早的标准松弛末态，独立预览、授权续算一次精细松弛，再核验新频率。额外频率任务只需 37 次电子求值。

| 松弛档位 | tblite accuracy | 最大原子力阈值 Eh/bohr | 本例接受步数上限 | 本例求值上限 |
|---|---:|---:|---:|---:|
| standard | 0.1 | 0.0005 | 80 | 161 |
| tight | 0.0001 | 0.00001 | 200 | 401 |

- 按原始梯度重算最大原子力，核对各档的求值计数、接受步数、坐标、能量和停止条件。上表是预算，实际步数由引擎决定。各档能量变化分别从本档重新求值的起点计算。频率中心点复核仍用 0.0005 Eh/bohr，另外保存所选松弛的精度与阈值。
- 用独立的对称伸缩计算检查两条 C–O 键。复算方法为在 x 轴按 −r、0、+r 放置 O、C、O，气相中性单重态，tblite 0.8.0、GFN2-xTB、accuracy=0.0001、300 K。以标准末态的键长为中心，左右各取 0.01 Å，用正向氧原子的 x 梯度符号二分 25 次，得到 r 约 1.14365132 Å。偏离 0.00001 Å 时该分量绝对值约 0.000023 Eh/bohr。测试对精修末态采用 0.00002 Å 的宽容差，并独立要求实际力达标。此参考仅用于本例的数值回归，不能作为实验键长或极小值证明。
- 未收敛记录、频率记录或已有精修结果不能作为续算起点。停用引擎重启后，核对原项目、标准末态与精修起点的逐字节一致性，检查两次计算的原始日志、CSV、报告、结构复用和同一归档中的两套频率、振型、位移草稿及独立复算结果。

## 0.35.0 的查刊与文章检索

离线核对本机刊名与 ISSN、OpenAlex 查刊预览和拒绝未授权查询。单刊组合同时检查通用 Crossref、DOAJ 与 OpenAlex 的参数，后者必含主来源期刊、论文或综述和指定 ISSN。浏览器以 `MW_WEB_JOURNALS=1` 使用合成元数据和替身服务，检查显式选择、独立确认和书目导出。以上不能证明真实上游覆盖或收录状态。

## 0.7.0 的两片段刚性距离序列与单刊预览

四平台沿用原命令。缺少独立引擎时仍检查两片段分组、锚原子顺序、过近接触、帧数、混合来源和逐帧 XYZ，拒绝未授权的计算、变更范围后复用预览、跨用途使用文献预览和缺少引擎时的启动。

启用 `--xtb-python` 后只增加三个水二聚体 GFN2-xTB 单点。保持内置示例第一个水分子不动，将第二个水分子沿原 O1→O4 的 +x 方向平移 −0.3、0、+0.3 Å。以下参照用 tblite 0.8.0 直接在这三组坐标上独立求值，气相中性单重态，300 K，accuracy=0.0001。只比较同一模型三个固定取向采样点的总电子能，不能据此推断平衡距离、结合能、势垒或自由能。

| O–O 距离（Å） | 总电子能（Eh） | 相对最低采样点（kJ/mol） |
|---:|---:|---:|
| 2.6 | −10.144397249711 | 7.650003 |
| 2.9 | −10.147310982003 | 0 |
| 3.2 | −10.146535965506 | 2.034806 |

- 测试从原始 XYZ 独立计算各原子的预期位置，逐点检查刚性平移和锚距，绝对容差 1e−9 Å。总能和最大原子力的对照容差分别为 1e−6 Eh 和 1e−5 Eh/bohr。两个总能之差乘 2625.49963948，传播两项能量容差后取 0.006 kJ/mol。对同次计算原始数值与报告另按原批次规则核对。
- 移除引擎配置重启后检查原始 XYZ、预览帧、逐帧任务与原始输出的摘要、分片与锚编号、CSV、图、最低输入帧、报告和 ZIP。另选第三帧预览解除刚性距离条件的松弛，核对来源，保留原记录，不启动松弛。
- 在本机审计模式下检查国内目录以外的中外 ISSN 和末位 x 的规范化。核对 Crossref 的 ISSN 过滤器及 DOAJ 的期刊字段与页码，拒绝空值、全零、校验位错误、多号和不支持的混选。未授权的请求不得改变原有勾选、检索或校补。仅验证本地检索条件与拒绝行为，不声称期刊被收录或命中任何文章。

## 0.68.0 的周期轨迹近邻

- `MW_WEB_RDF_NEIGHBORS=1 node web/tests/workflows.cjs chromium webkit`。与原 `MW_WEB_PERIODIC_RDF`、`MW_WEB_LAMMPS_DUMP` 分别执行。Linux x64 实包 Chrome 新增一项，检查原帧、稳定行和 ID、选壳与键盘、明细确认、整段包独立性、错误和恢复。
- 原生包核对 `rdf-neighbors.js` 和两个来源的 `trajectory.rdf_neighbors`。用第 2 帧第 3 壳检查 −2 Å 位移、半盒排除、实际附件与校验，拒绝错误选择，重启后拒绝旧票据。启动器 `--check` 复算 dump 的平移、元素身份和边界。VMD 文件仅交接，不自动打开。

## 0.67.0 的 LAMMPS dump 离线读取

- `MW_WEB_LAMMPS_DUMP=1 node web/tests/workflows.cjs chromium`，配合已有 `MW_WEB_PERIODIC_RDF` 分别运行。检查文件读取、分数与笛卡尔坐标、映射、排除第 0 步、过期、恢复及下载后普通 XYZ 回读。测试输入均为构造数据。
- 启动器 `--check` 核对跳号 ID、原帧选段、计数和快照。原生包测试检查 `lammps-dump.js`，使用 `trajectory.lammps_dump` 核验拒绝条件、选段、身份、逐文件摘要、数表与两个分段的复算一致性，并在重启后拒用旧预览。此项不启动外部模拟器。

## 0.66.0 的周期轨迹径向分布

- `MW_WEB_PERIODIC_RDF=1 node web/tests/workflows.cjs chromium` 单独运行。首屏和液相方案入口、手工 Ar–Ne 例、普通轨迹、图表、错误处理、无坐标授权不能下载、改动失效与 ZIP 复读。无需 MD 引擎。
- 原生包测试核对 `periodic-rdf.js` 与 `rdf-view.js`，用 `trajectory.periodic_rdf` 检查服务返回、改分箱拒用、原始计数与独立下载，重启后验证旧预览已失效。历史项目及非周期几何测量另行核对。
- `tests/ensemble/test_periodic_rdf.py` 用人工点集独立枚举 27 个镜像作对照。`tests/core/test_periodic_rdf.py` 检查容量、输入边界与来源、并发、权限和归档。未以教学轨迹验证液体性质。

## 0.65.0 的跨项目证据对照

- `MW_WEB_EVIDENCE_MATRIX=1 node web/tests/workflows.cjs chromium` 用本机项目检查入口、选项、分列阅读与整包导出。与普通书目合并场景分开，不需要联网或引擎。
- 原生门禁核对两份界面模块与包内原件，使用先前通过 CSL-JSON 和期刊文本导入的两个项目，检查无 DOI 独列、清单和核查包一一对应、项目未改、重启后旧预览失效及重新下载。没有新增发布权限。
- 数值与身份边界用 `python -m pytest tests/core/test_evidence_compare.py` 单独验证，含真实内置题录、合成特殊条目、旧记录、来源变动、并发、跨日和规模限制。

## 0.64.0 的任务导航

- `node --test tests/core/task_finder.test.mjs web/tests/finder.test.mjs` 检查中英文匹配、状态分流、目标控件、组合输入保护及无副作用约束。`tests/core/test_task_finder.py` 核对同源模块和隐私边界。
- `MW_WEB_TOOL_FINDER=1 node web/tests/workflows.cjs chromium` 使用临时项目，核对桌面与窄屏、键盘、草稿保留、文件、题录、晶胞与模块失效恢复。无 xTB 也能走通。若设置 `MW_WEB_XTB_PYTHON` 为受信的 tblite 0.8.0 环境解释器，以二氧化碳实算验证松弛、频率、同位素与红外入口。CI 在已有安装测试里运行该场景，并检查原生包返回的两个导航模块与包中原件逐字节一致。

## 0.63.0 的红外曲线对照

- `node --test tests/compute/ir_compare.test.mjs` 检查独立数值模块、两种来源的手选边界、5 万行及 ZIP 文件。`tests/core/test_infrared.py` 和 `tests/core/test_g09_vibrations.py` 覆盖计算原件的再次核对和失败路径。
- `MW_WEB_IR_COMPARE=1 node web/tests/workflows.cjs chromium` 使用自造曲线和合成 G09 振型。设置 `MW_WEB_XTB_PYTHON` 为受信的 tblite 0.8.0 环境解释器后，再用线性 CO₂ 做气相松弛、双步长谐振并切组。两侧均检查导出时未发送曲线。CI 在原受控 xTB 环境单列该场景，原生包检查两个界面模块与独立数值模块逐字节一致。合成曲线不能用作仪器测量。

## 0.62.0 的独立 Gaussian 振型

离线执行 `MW_WEB_G09_MODES=1 node web/tests/workflows.cjs chromium`。从空工作台打开“读取 Gaussian 振动”，用自造格式示例练习选峰、读逐原子位移、下载及错误恢复。安装自检也只用合成数值。服务与数值回归见 `tests/core/test_g09_vibrations.py` 和 `tests/compute/test_g09_vibrations.py`。

经许可持有[公开样本](https://github.com/cclib/cclib-data/tree/fe0f0f7fa4a36e3693a6ec36c5ce6250627bd7cf/Gaussian/Gaussian09)时，可另行本机复核 `benzene_freq.log` 30 项、`dvb_ir_revA.02.out` 与 `dvb_raman_revA.02.out` 各 54 项。后者含 Raman 活性。`benzene_HPfreq.log` 与 `water_gaussian.inp.log` 应分别因双表和缺频率表拒绝。不得随包分发这些日志或将解析称为执行 Gaussian。

## 0.61.0 的红外棒谱

实包沿用双步长作业。重启并停用引擎后，核对 CO₂、四水合锂及精修记录的原始输出和摘要，从每个位移直接重算三分量导数及平方和。Linux x64 独立执行 `MW_WEB_INFRARED=1` 场景，使用已明确启用的 `MW_WEB_XTB_PYTHON`。无引擎时只走预览与拒绝路径。独立 ZIP 的原始坐标和逐点数据仅用于授权的本地复核。

## 0.60.0 的读方法段

原生检查从安装目录重新请求两个本机模块，对照字节并验证当前方案与题录的只读语境。`MW_WEB_METHOD_READER=1 node web/tests/workflows.cjs chromium` 在独立测试目录、随机回环端口运行，使用自写教学片段。检查分句定位、笔记、换题录与重启失效、过期回复、普通副本和人工核验权限。题录请求和故障注入使用本机替身。没有论文全文下载、真实外部模型或自动核验。

## 0.59.0 的粉末衍射

`start.py --check` 仅在内存检查硅的几何及相消。`project_guards.check_xrd` 检查未选方案、无引擎、一次确认、保存及 ZIP。`MW_WEB_XRD=1` 在实包 Chromium 跑通几何、查峰、下载和重启。可在已有可信 Gemmi 0.7.5 的隔离环境，另给 `MW_WEB_GEMMI_PYTHON` 指向解释器做结构因子实测。主安装和 CI 无此依赖。后端合成 f₀ 只验接口和算术，独立实算请对照导出的 s²、f₀、复相位与逐项 |F|²。

## 0.58.0 的分子表面静电势

`start.py --check` 在内存检查核避让和格边插值。`project_guards.check_esp` 核对水分子 HF 与 PBE0 预览、下载、无引擎拒绝与只读边界。`MW_WEB_ESP=1` 在实包 Chromium 验证操作，另指定 `MW_WEB_PYSCF_PYTHON` 才进行真实实算。可用 `MW_WEB_ESP_PBE0=1` 或 `MW_WEB_ESP_SAMPLE=li` 复验水或单水合锂。导出的 Tcl 仅供人工核读与启动，不据此认定已通过 VMD 图形验证。

## 0.57.0 的分区表影响

`start.py --check` 在内存核对无匹配的合成行。`project_guards.check_rank_preview` 经回环服务确认预览和下载不改项目、错表与重放均被拒绝。`MW_WEB_RANK_PREVIEW=1` 在已安装应用中走 Chromium 交互，用合成题录、人工核对和模拟分区测试单刊多学科、SCIE 变化、清除与保留。无须接入订阅数据库。

## 0.56.0 的中文研究方案

`start.py --check` 在内存中生成中文 DOCX，检查标题、列表、可重复表头与页码。`project_guards.check_research_doc` 在已安装工作台预览水二聚体，拒绝变更条件后沿用票据，核对正文、附件清单、校验值和项目未修改。`MW_WEB_RESEARCH_DOC=1` 在浏览器中测试两类文献、预览失效、空项目与有记录的项目。保持原报告与合并书目各自的独立验证。

## 0.55.0 的前线轨道

`project_guards.check_frontier` 检查水分子、HF/STO-3G 与 PBE0/def2-SVP 的输入摘要、网格、独立下载与无引擎拒绝。`MW_WEB_FRONTIER=1` 走浏览器工作流。单独指定 `MW_WEB_PYSCF_PYTHON` 时才跑实算，复核同盒 CUBE 和当前层 CSV。以上检查不启动 VMD。

## 0.54.0 的跨项目合并书目

在本机服务复用 CSL 与期刊引用文本两个教学项目，读取已保存的普通勾选，核对合并包的三份书目、匿名位置与校验文件。服务重启后旧预览必须失效，重新预览仍可导出。只核验交换文件与应用行为，EndNote 桌面导入另验。

## 0.53.0 的同位素重算

在 0.53 起的便携包中核对 `isotopes.js` 和 `isotope-view.js`。启用本机 xTB 实算后，用无引擎的重启进程重读 CO₂ 标准与精修、四水合锂的频率结果。分别替换 ¹³C、²H，检查双步长、波数与位移、核对 ZIP、参数拒绝及项目不变。Linux x64 实包浏览器门禁另用 `MW_WEB_ISOTOPES=1` 和隔离的 `MW_WEB_XTB_PYTHON`。不自动下载其他程序。

## 0.52.0 的多介质对照

`native.py` 对 0.52 起的应用调用 `xtb_alpb.exercise_media`。用同一个水分子按气相、乙腈、水的顺序核对三点输入与预算，未启用引擎时确认不能运行。启用 tblite 0.8.0 时须实际完成三点并拒绝重放。停用后调用 `restored_media`，检查能量、原子力、相对水的单批包、气相参照的报告和原始数据。旧配对门禁独立保留。

浏览器用 `MW_WEB_SOLVENTS=1` 单独跑 `web/tests/workflows.cjs`。无引擎确认可下载输入，指定 `MW_WEB_XTB_PYTHON` 时用 24 原子聚醚锂例实算并调换两种介质的输入顺序，核对参照、取消、旧配对共存和重启。模拟响应或无引擎流程不计作数值验收。

## 0.8.0 的气相与 ALPB 配对、软件署名

四平台仍用本页首条命令。未配置引擎时检查单一介质、两份同构型任务输入、预算、授权、重启及无计算结果的 ZIP。显式传入 `--xtb-python` 后，使用独立 tblite 0.8.0 执行两对单点。只在第二侧向 GFN2-xTB 加入 `Calculator.add("alpb-solvation", solvent, "gsolv")`。单线程，单重态，300 K 电子温度，最多 250 次自洽迭代，accuracy=0.1，每对共用 600 秒。

| 固定几何与介质 | 气相总能（Eh） | ALPB 总能（Eh） | ALPB 减气相（kJ/mol） |
|---|---:|---:|---:|
| 水分子，water | −5.070361164490 | −5.084824533478 | −37.973570 |
| 第 15 个内置示例，聚醚锂 +1，acetonitrile | −32.121549779179 | −32.197279499581 | −198.828354 |

参照值由独立脚本直接用上述 tblite 参数并收紧 accuracy 至 1e−6 得到。中性水分子按 O (0, 0, 0)、H (0.957, 0, 0)、H (−0.239, 0.927, 0) 输入，聚醚锂沿用第 11 个示例全部原子和取向。坐标从 Å 除以 0.529177210544 换到 bohr。两侧水分子力另以每个坐标 ±0.0001 bohr 的中心差分核对。参照值只用于相同取向的数值回归。隐式溶剂模型可能有取向依赖，不宜用此表推断实验溶剂化自由能、结合能或机理。

- 单点总能、最大原子力和水的氧或聚醚锂的锂原子部分电荷分别允许 1e−6 Eh、1e−5 Eh/bohr、1e−5 e 绝对偏差。用同一次运行两项未舍入的总能重算差值，按 2625.49963948 kJ/mol 每 Eh 换算，容差 1e−5 kJ/mol。
- 拒绝介质缺失、混合、未授权、跨项目或重复确认。停用引擎后重开，核对原文、取向、两份任务、日志与原始输出的摘要，逐原子复核力、电荷、CSV、图和报告。故障测试另跑一次真实水分子气相单点，通过审计钩子阻止对应的 ALPB 进程启动，检查保留气相记录且不生成差值和比较图。
- 在创建首个项目前下载本机软件 RIS、EndNote、BibTeX 及 CFF。核对组织作者、软件类型、版本、来源、文件名、包根 CFF 与许可。每次导出均逐字节比较 ZIP 中独立的软件目录和下载文件，核对项目版本、严格文献、普通书目及候选题录的数量和来源。此处验证文件内容，未启动文献管理软件。

## 0.8.1 的 OpenAlex 单次授权与隐私

沿用同一发行命令。原生包在原有回环审计服务中检查关键词检索（含国内期刊）、单源 DOI 补录和双源比对。只使用写在测试里的明显假值，无需配置密钥。0.8.0 及更早的包跳过本节。

- 省略开关和显式关闭时均预览匿名请求。启用后仅列出实际使用 OpenAlex 的来源，逐项核对查询参数和地址与匿名预览一致。预览不能携带密钥。
- 确认请求只覆盖应在本地拒绝的情形，包括未同意、凭据缺失或格式无效、使用其他来源、预览后改选、重放和跨操作复用。保留项目、检索历史、作者校补及题录选择。检查响应禁止缓存，响应、测试服务日志、落盘项目与展开的导出 ZIP 均不含测试密钥。
- 不提交可执行的在线确认。认证请求头、上游 401/403/429 和重试时间的验证由服务层离线替身覆盖。发行测试不验证真实账户、配额或上游可用性。

## 0.9.0 的多帧 XYZ 测量

沿用原生 ZIP 检查命令，无需额外引擎。使用内置水二聚体手工平移的四帧坐标。先验证旧请求，再拒绝错方案与非法编号，检查距离、夹角、有符号二面角和共线导致的未定义帧。重启后比对原文、顺序、空值、图、表、报告和清单。上述测量不运行所选的 PBE0 方法。Linux x86_64 的浏览器回归另用 `MW_WEB_TRAJECTORY=1` 测试选择和阅读流程。

## 0.10.0 的原始轨迹选帧

使用内置二甘醇二甲醚与锂离子的三帧手工初猜。普通离线验收先预览原帧 3、1、2，核对原始坐标、三项 Li–O 距离、所选帧顺序及摘要，拒绝混入文本、重复帧号、改序和未授权运行。未配置 xTB 仍可导出规范 XYZ。

带 `--xtb-python` 时，在同一原生 ZIP 实算三帧，对照 `xtb_batch.GLYME` 原次序的独立参照值。随后移除引擎配置重启，核对跨记录 CSV、固定几何输入、原始输出与报告，并验证批内第 2 帧对应原帧 1 的松弛预览、无体系与文献的解读预览。未请求外部模型。Linux 浏览器回归用 `MW_WEB_TRAJECTORY_BATCH=1` 独立覆盖该入口。

## 0.11.0 的离线 CSL-JSON 互通

`native.py` 在四个原生目标调用 `csl_libraries.py`，用便携版自带的两条合成示例检查本机预览、拒绝重复键、改参和重放、无 DOI 的独立保存，以及未核条目不能加入严格选集。若当前日期下方案有可选的 JCR 文献，再保存一条严格引用。重启后复验三类适用的下载、旧快照字节、报告链接、清单及普通书目 RIS 和 ENW。检验全程不需要网络、账号或真实用户项目。正式发行包不依赖外部文献软件。与第三方应用的格式互通结果须按另行实测的版本报告。

## 0.12.0 国内期刊日期

四平台原生检查在回环服务中预览默认和显式保留边界候选的同一页，比较真实请求参数，拒绝纯通用入口开启、非法日期、非布尔、无授权、改参及重放。校验原项目未变。Linux 浏览器用 `MW_WEB_DATES=1` 单独运行合成响应流程，检查本机筛选、历史复用、普通书目与导出，禁止真实上游请求。

## 0.13.0 单锂含氧簇

四平台发行件在无 PySCF 设置下验证内置 24 原子聚醚锂的新增方案、旧顺序、任务 JSON、预览与同意边界、未运行报告及严格文献隔离。浏览器门禁用 `MW_WEB_LITHIUM=1`，仅预览，不把未安装引擎的检查视为实算。可用独立本机 PySCF 环境另测四原子小簇，见 [Web 测试说明](../../web/README.md)。

## 0.14.0 单锂同构型对照

重启并撤去引擎后，`trajectory.check_li_draft` 对无计算的轨迹验证拒绝逻辑。若指定独立 xTB，还会从实算的三帧批次按原始帧 3、1、2 逐一取草稿，比对 SHA-256，并用其中一帧另建 PBE0 项目。检查新项目未继承授权或结果、缺 PySCF 时只能预览、未实算记录不能参与对照，旧项目读取不变。

浏览器入口测试用 `MW_WEB_LI_COMPARISON=1`。同时配置两个本机解释器并授权 `MOLWEAVE_TEST_XTB=1` 和 `MOLWEAVE_TEST_PYSCF=1` 时，`tests/core/test_li_comparison.py` 另以小水合锂簇实算，撤去引擎后检查两帧子集、单次下载与篡改拒绝。标准便携版无需捆绑 PySCF。

## 0.15.0 本机中英检索词

发行件重启后，`project_guards.check_terms` 读取随包词表并核对中英词对、扩展项、刊名、刊号及缩写边界。对国内期刊 Crossref 做两次本机预览，检查只有主题词变化，拒绝旧票据与未授权请求，核对项目未被改写。浏览器回归用 `MW_WEB_TERMS=1`。该检查不联系索引，也不验证实时命中数。

## 0.16.0 按距离统计近邻

`trajectory.check_neighbors` 在已保存的聚醚锂三帧上比较 2.1、2.3、2.5 Å，核对未舍入边界、数量不变时的近邻更替、零近邻帧、逐帧与逐原子明细、改参失效、ZIP 校验及原项目不变。独立运行浏览器分支 `MW_WEB_NEIGHBORS=1`。示例为手工位移，测试不要求安装引擎。

## 0.17.0 原帧近邻结构

`trajectory.check_neighbor_structure` 针对便携版已存三帧，逐原子复核原始坐标、距离与进出状态，检查无效选择、改参重放、单帧重验和统计 ZIP 保持不变。`MW_WEB_NEIGHBOR_STRUCTURE=1` 在浏览器中独立检查旋转、帧切换、指定候选和图片下载。使用非周期合成输入，不需要计算引擎。

## 0.18.0 文献核对清单

`csl_libraries.checklist` 沿用水二聚体方案和两条无 DOI 的中英练习题录。比较服务端两套严格资格、已保存勾选、正式 CSL-JSON、清单 JSON 与 CSV。核对重启后旧清单不可下载、普通选集不串入严格文献、清单不含项目标识和凭据。`MW_WEB_CHECKLIST=1` 独立覆盖清单筛选、原文核对与撤回、未保存改动、分页、下载及窄屏。使用本机示例和合成分区数据，无需联网或启动模拟器。

## 0.19.0 CP2K 网格敏感性

`cp2k_grid.exercise` 和 `restored` 在便携包内用“晶体硅”验证 PBE / PBE-D3 独立输入、固定网格、校验、署名、未配置引擎拦截、重启后旧授权失效与重新下载一致。`MW_WEB_GRID=1` 的浏览器测试使用合成文本覆盖提交、异常、取消、重验和归档。`tests/solid/grid_fixture.py` 仅从源码包核对后放入隔离测试目录，绝不随应用安装。上述测试不提供真实 CP2K 计算精度或平台兼容性证据。

## 0.20.0 CP2K 结果跨机复核

`cp2k_grid.exercise` 在无引擎实包中验证只接收原生结果、拒绝输入包与损坏包、隔离运行票据和导入票据。`MW_WEB_GRID_IMPORT=1` 通过独立的合成批次覆盖用户选包、核验、保存与派生档下载，测试数据不作为 CP2K 实测。源码回归 `tests/core/test_grid_import.py` 检查版本、同一结构、授权、只读预览、重启、归档和异常回滚。`tests/solid/test_grid_replay.py` 和 `tests/solid/test_grid_cell.py` 覆盖科学记录重建和含 B/C 原子的晶格校验。跨机实测请另用本机成功运行的四点结果，按 [换机复核步骤](../../MANUAL.md#换机复核四点结果) 比较来源、各点总能和同序力向量。

## 0.21.0 单篇参考文献追溯

`native.py` 用已有本机演示项目，检查单个合成 DOI 规范化、Crossref 固定目标、非法来源、未同意和重启后旧票据拒绝。全过程不发出有效的联网授权，不修改既有勾选和项目。`MW_WEB_TRACE=1` 浏览器回归仅接合成上游响应，验证主动查询、保留原编号、筛选勾选、独立 JSON 与另行确认 DOI 补录。测试不代表上游当前可用或某篇论文实际的参考条数。

## 0.22.0 离线比对清单

`node --test web/tests/*.test.mjs` 覆盖多份清单的格式、时间、编号、计数、选取、按 DOI 合并和下载边界。`MW_WEB_TRACE_REVIEW=1` 在浏览器用合成文件单独验证本机读取、交叉筛选、原选与本次勾选、导出和另行补录。原生包验收逐一对照服务返回的三个离线比对模块和包内文件。入口不发送清单，实包浏览器测试只使用测试数据。请保留旧的 `MW_WEB_TRACE=1` 回归，单篇下载格式继续兼容 0.21.0。

## 0.23.0 水片段差分电子密度

便携版不内置 PySCF。`native.py` 比对该包内交互切片模块与回环服务实际返回的脚本。离线运行 `MW_WEB_DIFFERENCE=1 node web/tests/workflows.cjs chromium webkit` 可检查缺引擎提示。配置独立的 `MW_WEB_PYSCF_PYTHON` 后同一指令会实际计算水簇，验证用户确认、交互切片与下载。源码测试 `tests/core/test_density_sections.py` 和 `tests/compute/test_difference.py` 默认按留存矩阵回放。须另行明确设置 `MOLWEAVE_TEST_PYSCF=1` 和 `MOLWEAVE_PYSCF_PYTHON` 才运行引擎测试。8 水 PBE0 还需启用下述大例开关，留足 300 秒预算及测试开销。各平台原生实算需逐项记录。

## 0.24.0 单锂簇反平衡与差分电子密度

`native.py` 检查便携包的两片段入口、聚醚锂原始坐标和分片、五次单点预算与未授权时的拦截。便携包不含 PySCF。`MW_WEB_LI_CP=1 node web/tests/workflows.cjs chromium webkit` 检查无引擎流程。配置独立 `MW_WEB_PYSCF_PYTHON` 后用同一命令在浏览器实算单水合锂。如需内置 24 原子长算例，另设 `MW_WEB_LI_CP_FULL=1` 并只选 chromium。未执行独立引擎时不能把输入预览记为实算。

## 0.25.0 原子间差分密度曲线

`native.py` 核验包内两个曲线模块与回环服务的实际返回。可在上述水簇或单锂簇浏览器实算命令中再设 `MW_WEB_DIFFERENCE_LINE=1`，复核端点、最近格点定位、键盘操作、PNG 与 CSV。`python -m pytest tests/core/test_density_line.py` 在无引擎时回放留存矩阵，核对独立 PySCF 数值、旧记录、导出与失效保护。

八水和 24 原子聚醚锂实算需要额外设置 `MOLWEAVE_TEST_PYSCF_LARGE=1`。同工作树的 pytest 在两个 PySCF 授权开关都开启时独占测试时段，进程退出自动释放。排队发生在运行测试之前，不改变单次任务的墙钟限制。不同工作树或外部服务请另行错开重载。

## 0.26.0 期刊引用文本

使用包内四条虚构引用检查本地解析、逐条定位、单次预览和授权，验证三个接纳项中只有两个作者完整，未补全的条目不能导出。检查普通选集与 CSL-JSON，并在重启后核对项目、ZIP 和 RIS、ENW、CSL-JSON 下载。全程不查询示例，也不要求第三方写作软件。

## 0.27.0 CP2K k 点采样

0.36 起，`cp2k_grid.exercise` 还核对[七点体积扫描](../../MANUAL.md#cp2k-体积扫描)的两种硅方案、固定整数网格、七份输入摘要、100% 中心与基准的字节一致性、跨实验授权拒绝和重启后重新预览。`MW_WEB_VOLUME=1` 使用 `tests/solid/volume_fixture.py` 合成日志验证网页。本地回放只说明软件行为，真实数值另用 CP2K 2025.1 完整批次核验。

`cp2k_grid.exercise` 及 `restored` 从便携版晶体硅的 PBE 和 PBE-D3 入口核对三档采样、独立授权、输入校验和、重启复现和未装引擎的执行拦截。`MW_WEB_KPOINTS=1` 使用合成日志测试工作台。`tests/solid/kpoint_fixture.py` 仅随源码测试，打包验收在临时隔离区复用。真实 CP2K 2025.1 的执行与跨机核验另按[三档步骤](../../MANUAL.md#cp2k-k-点采样敏感性)进行，合成测试不提供数值精度证据。

## 0.28.0 多问题规划

原生包用水二聚体预览氢键相互作用和振动两问，复核独立路线简报、带方案建项、输入文件、拒绝重放、保留原项目与重启回读。另用 `MW_WEB_QUESTIONS=1 node web/tests/workflows.cjs chromium webkit` 测交互。此项无需额外计算引擎或联网。

## 0.29.0 已计算构型出图

原生验证使用本机 RDKit 产生的丁烷代表，拒绝用 #2 的预览确认 #1，重新预览后单独保存 #2。按原多帧 XYZ 核对选中帧字节，检查脚本、测量、PNG、归档与恢复，不增加计算记录。另用 `MW_WEB_GEOMETRY=1 node web/tests/workflows.cjs chromium webkit` 覆盖结果页面与操作。配置 `MW_WEB_XTB_PYTHON` 后增加本机 GFN2-xTB 路线。测试真实 PyMOL 必须另行配置并设置 `MOLWEAVE_TEST_PYMOL=1`。内置图和脚本均不证明 VMD 已实际运行。

## 0.30.0 谁引用了它

`native.py` 检查本地被引页脚本、两步预览、禁用合成清单重开及项目不变，覆盖取消和重启后票据失效。无需网络或密钥。`MW_WEB_CITING=1 node web/tests/workflows.cjs chromium webkit` 通过合成 OpenAlex 响应验证交互与补录边界。此处的离线回归不能说明上游当前可达或返回完整。

## 0.31.0 已存来源校补

`native.py` 从本地便携包核对 `stored.js`。使用带合成 DOI 的离线导入件，检查可查看但不获完整来源资格、服务重启使快照失效及项目未改写。`MW_WEB_STORED=1 node web/tests/workflows.cjs chromium webkit` 使用模拟来源，覆盖从查看差异到确认保存的交互。真实期刊返回值和联网可用性需另行检查。

## 0.32.0 题名初筛

`native.py` 核对便携包内的 `reading.js`，复用 0.31 的本机导入示例验证词语命中、导入题名不可外发、选集未改及重启后的快照失效。`MW_WEB_READING=1 node web/tests/workflows.cjs chromium webkit` 使用合成题录和本机回环服务，检查预览正文与实际模型请求一致、非完整排列被拒、勾选隔离、撤销和延迟响应。只测试协议和交互，未评定模型的实际建议质量。

## 0.33.0 代表构象的 PBE0 单点输入

原生冒烟在丁烷 RDKit 筛查后，按代表 2、1 下载本批输入，逐帧与已保存代表 XYZ 及摘要对照，并确认未授权不执行、票据不能重复使用、项目未改变。浏览器门禁用 `MW_WEB_CONFORMER=1` 另测手选与预览。两项均不要求 PySCF，不能作为实算证明。另行指定受管的 PySCF 2.15.0 解释器，设置 `MOLWEAVE_TEST_PYSCF=1` 和 `MOLWEAVE_PYSCF_PYTHON`，可在源码环境运行 `tests/core/test_conformer_pbe0.py` 及 `tests/compute/test_conformer_pbe0.py` 的真实单点测试。

## 0.34.0 代表构象的 Gaussian 09 文件交接

原生验收使用当前包生成的丁烷 RDKit 代表，按 2、1 比对十位小数 XYZ、VMD 帧序、ASCII 单点输入及标题、输入包 SHA-256，检查损坏日志被拒且项目不变。`MW_WEB_G09=1` 的独立浏览器测试另从同一提交的源码包读取 `tests/compute/g09_synthetic.py`，只用明确标注的合成日志验证逆序回读、确认、撤销与重启。上述验收均不运行 Gaussian 或 VMD。

## 0.37.0 逐条选择本地题录

`--check` 用内置期刊示例核对原条号、跳过项和非连续选集。`native.py` 用三条合成 RIS 核对更换选集后旧预览失效，只导入其中一条。关停再启动后，检查 HTML/Markdown 所在 ZIP 不含其余两条的识别串。再将同一普通书目的 RIS、ENW、CSL-JSON 分别送回本机预览，核对署名、语种、日期、前导零文章号及项目已有匹配。

`MW_WEB_IMPORT_REVIEW=1` 运行题录逐条预览的浏览器测试。公开索引、商业数据库和 EndNote 客户端均不参与上述离线验证。

## 0.38.0 · 正丁烷刚性扭转扫描

原生包重启后用已保存的 RDKit 代表 1 核对 C1–C2–C3–C4、两侧编号和 12 个独立输入。检查原 XYZ、目标角、实测角和逐点摘要。拒绝未授权请求，确认旧票失效且原项目未变。该检查不启动扭转单点。

`MW_WEB_TORSION=1` 运行离线浏览器流程。另行指定 `MW_WEB_XTB_PYTHON` 时，可在合成丁烷上验本机实际计算、取消和无引擎重启。源码测试 `tests/core/test_torsion.py` 和 `tests/compute/test_torsion.py` 的实算用例需显式启用 `MOLWEAVE_TEST_XTB=1` 并配置 `MOLWEAVE_XTB_PYTHON`，其余用例使用本地样例或替身。

## 0.69.0 核心合集纯文本

`native.py` 使用 `csl_libraries.wos_subset` 和 `restored_wos`，从纯文本的第 1、3 条可用记录只取第 3 条。核对跳过项、同一次授权不能复用、重启后旧预览失效、隐私字段未写入、普通书目三种格式与报告字节一致。`MW_WEB_WOS_IMPORT=1 node web/tests/workflows.cjs chromium webkit` 覆盖文件、粘贴、选择、授权、下载、重新打开与大批量。样例完全虚构，本机回读不代表在机构库或 EndNote 客户端实测。

## 0.70.0 外部 Gaussian 优化

- 先跑 `tests/compute/test_g09_optimization.py` 和 `tests/core/test_g09_optimization.py`。两份内置教学结构和其余格式片段均用自造数值。安装自检只读合成文本。原生验收还要比对两份静态资源、两种结局、坐标确认、下载校验和重启失效。
- `MW_WEB_G09_OPT=1 node web/tests/workflows.cjs chromium webkit`。从空工作台打开“读取 Gaussian 优化”，对照完成和耗尽、按键切步、窄屏、归档读回、文件切换和原项目保护。无需商业程序或外部服务。
- 若另有合法的 [cclib-data 固定提交中的 G09 测试输出](https://github.com/cclib/cclib-data/tree/fe0f0f7fa4a36e3693a6ec36c5ce6250627bd7cf/Gaussian/Gaussian09)，可只读核对 `dvb_gopt_revA.02.out` 和 `dvb_gopt_unconverged.log`，分别应为完成与步数耗尽，各 5 步。不要把输出、截屏或衍生包带入仓库或发行物。读取测试不能替代 Gaussian 与 VMD 原厂软件联调。

## 0.71.0 优化末步与独立频率

- `MW_WEB_G09_PAIR=1 node web/tests/workflows.cjs chromium webkit`。核对虚构示例、文件带入、换文件失效、单份 Opt 输入与双文件 ZIP 的单独确认、键盘和窄屏。`native.py` 在 0.71 起检验新资源、两个示例、下载、散列和重启后旧票据失效。无需商业软件或网络。
- 数值测试用自造标准精度文本和非对称四点结构，覆盖正旋转、平移、镜像、换序、近共线、阈值、未完成和明示设置差异。可另按许可在本机以 [cclib-data 固定版的 Gaussian09](https://github.com/cclib/cclib-data/tree/fe0f0f7fa4a36e3693a6ec36c5ce6250627bd7cf/Gaussian/Gaussian09) 的 `dvb_gopt_revA.02.out`、`dvb_ir_revA.02.out` 交叉阅读，并用 `dvb_gopt_unconverged.log` 复查不可交付路径。仓库和便携包不附第三方日志或其衍生文件。解析测试不代表运行过 Gaussian 或 VMD。

## 0.72.0 核对 Gaussian 09 热化学

- 无需项目或商业程序。`MW_WEB_G09_THERMO=1 node web/tests/workflows.cjs chromium webkit`。经“找工具”进入“核对 Gaussian 热化学”，验证 G 校正与总量、低频、误加 ZPE 拒绝、本人选件、带编号双向重读、换件、窄屏、确认下载与重启。`native.py` 对 0.72 起的应用检查静态文件、虚构示例、错误路径、独立导出及失效。
- `tests/compute/test_g09_thermo.py` 和 `tests/core/test_g09_thermo.py` 仅用自造打印数据，包括不同温压的线性及非线性分子。处理有权在本机验读的独立输出时，可按原件逐行复查校正、总量、热量表和打印精度。仓库不收录第三方日志、截图或其导出文件，解析验收不代表运行过 Gaussian。

## 0.73.0 LAMMPS 均方位移

- `MW_WEB_LAMMPS_MSD=1 node web/tests/workflows.cjs chromium webkit`，通过找工具或“体系与机理”进入“LAMMPS 均方位移”。确认未填写积分步时长前不能计算。手工跨盒示例取 `metal`、每步 `0.002` ps、原帧 1–4、type 4。滞后 1 帧对应 0.02 ps，窗口平均 14/3 Å²，首帧起算 1 Å²，滞后 3 帧两者均为 36 Å²。只有折回坐标的反例必须提示缺镜像。
- `native.py` 从 0.73 检查安装后两份前端资源、显式确认、本机结果包和重启后拒绝旧预览。`tests/ensemble/test_msd.py` 用自造轨迹独立逐对求和，`tests/core/test_lammps_msd.py` 覆盖原件/参数重核、权限、脱机 CSV/JSON/SVG 与隐私。这些检查不执行 LAMMPS 或测定扩散。

## 0.74.0 Gaussian 09 自动连算

- 在源码树执行 `MW_WEB_G09_COMBINED=1 node web/tests/workflows.cjs chromium webkit`。从“找工具”输入 `Opt Freq`，打开“读取 Gaussian 连算”。只用自造练习与测试文件核对末结构、三步三振型、冲突拒绝、原行号、模式切换、坐标授权、下载和失效。原四个 Gaussian 入口继续各自回归。
- `native.py` 从 0.74 起追加检查静态文件、内置合成正反例、分享确认和 ZIP。实际程序日志不随包提供。本机格式交叉检查可按权限使用 [cclib-data 固定版的 G09 样本目录](https://github.com/cclib/cclib-data/tree/fe0f0f7fa4a36e3693a6ec36c5ce6250627bd7cf/Gaussian/Gaussian09)，不把原文、标题、坐标或派生图包带入测试、产品或发布材料。通过解析检查不表示实际运行过 Gaussian 或 VMD。

## 0.75.0 读取 Gaussian 输入

- 源码树中用 `MW_WEB_G09_INPUT=1 node web/tests/workflows.cjs chromium webkit`。从“体系与机理”或搜 `.gjf` 进入。验证手工结构、检查点反例、文字与二进制区分、原行号、源文件切换、坐标单独授权、追加和撤销、生成独立方案、新输入回读、重启失效。全部材料为合成教学输入，无需商业软件。
- `start.py --check` 校验正反例。`native.py` 在 0.75 起核查可用资源、结构预览、两项独立确认、草稿内容、ZIP 内两份同帧 XYZ 的摘要和重启后的旧票据。保留旧 Gaussian 入口。Python 回归矩阵单项时限改为 100 分钟，未调整其他作业时限、触发条件、权限或测试范围。

## 0.76.0 研究路线

- 源码树中用 `MW_WEB_STUDY_ROUTES=1 node web/tests/workflows.cjs chromium webkit`。脚本启动隔离的本机服务。验证无项目、有草稿和选方案后的定位、阅读标记及下载。实际运行内置 RDKit 并保存代表构象图，用合成题录核对保存和 RIS、ENW 下载。
- `start.py --check` 核对随包路线版本与导出接口，`native.py` 在 0.76 起比对工作台路线模块及交互脚本与安装目录中的字节。Linux x64 的 Chrome 回归在原 72 项之后追加本场景。

## 0.77.0 核对报告 ZIP

- `MW_WEB_REPORT_CHECK=1 node web/tests/workflows.cjs chromium webkit` 用本机服务从仅规划和已选书目项目各导出一份报告，核对实际文件与回执，并覆盖另行提供摘要、清除重试、键盘、非空草稿、窄屏及迟到响应。剪贴板行为与网络异常另用替身。无需求解器。Linux x64 的 Chrome 独立场景在原 73 项后追加本项。
- `start.py --check` 检查本机模块、入口与版本。`native.py` 从 0.77 起将实际导出的报告通过同一回环接口重新核对，比较整包 SHA、项目原状态、计划与计数。`tests/core/test_report_check.py` 覆盖本机只读、结构和账目冲突、损坏和资源边界。不要把私有报告或临时收件样例列为发行物。

## 0.78.0 CUBE 与 PyMOL 交接

- `MW_WEB_MRC_HANDOFF=1` 单独驱动工作台，保留前 74 个场景。核对首屏教学、外部文件和项目来源、下载及过期。服务测试见 `tests/core/test_mrc_handoff.py`，包括已存单锂反平衡矩阵重建和合成 49³ 辅助场。`tests/visual/test_mrc.py` 独立拆头、核对三轴数据顺序、统计与已知平面交点。
- 不将输入 CUBE、用户路径或测试参考程序放进发布物。安装自检和浏览器演练均不启动 PyMOL。实际查看器验收应另记版本、加载顺序、位置误差与数值差异。

## 0.79.0 本机三维读图

- `MW_WEB_MRC_VIEW=1` 单独运行第 76 项，保留前 75 项及 `MW_WEB_MRC_HANDOFF=1`。从教学示例、单场文件或项目来源核对三维显示、截面位置、下载和失效。优先检查轴向不同的格距、非零原点、负值、零场及复杂度边界。
- `tests/core/test_mrc_view.py` 独立按 MRC 字节偏移核对样点，验证查看和单次下载同源、旧请求撤销与损坏原件。浏览器和文件核对均不代表 PyMOL 已运行。示例是手工场。

## 0.80.0 多轮汇总

- `MW_WEB_SEARCH_SUMMARY=1 node web/tests/workflows.cjs chromium webkit` 通过隔离本机服务和合成上游核对多轮返回、按轮及来源筛选、完整 ZIP 校验、暂选与普通书目导出。Linux x64 Chrome 追加第 77 个独立场景，保留原 76 个。
- 服务定向回归 `python -B -m pytest -q tests/core/test_search_summary.py tests/core/test_search_returns.py tests/core/test_report_check.py`。覆盖旧记录、同秒请求、跨入口重合、过期与并发。结果不代表在线数据库覆盖率或真实 EndNote 客户端验收。

## 0.81.0 本机筛读

- `MW_WEB_SCREENING_DECISIONS=1 node web/tests/workflows.cjs chromium webkit` 用隔离本机项目和合成题录，在多轮汇总中显式打开筛读。核对同一 DOI 的不同题名、无 DOI 同名位置、明确保存和恢复、筛选后导出范围、重新打开及书目暂选。Linux x64 Chrome 保留原 77 项并独立执行第 78 项。
- `python -B -m pytest -q tests/core/test_screening.py tests/core/test_search_summary.py tests/core/test_search_returns.py` 覆盖离线检索替身、原清单与独立文件校验、并发失效、旧项目、导出隔离、撤回和条件确认。无线上平台、外部引擎或 EndNote 客户端验收含义。

## 0.82.0 核对拟保留书目

- `MW_WEB_SCREENING_LIBRARY=1 node web/tests/workflows.cjs chromium webkit` 用隔离项目和合成上下游题录走本机筛读、原勾选和取消、跨页勾取、核对后加入、单独保存、重启及收件方核查。确认普通书目、公开汇总和报告不含筛读信息。Linux x64 Chrome 保留原 78 组，新增本场景为第 79 组。
- `python -B -m pytest -q tests/core/test_screening_library.py` 核对跨窗口改动、过期、无 DOI 来源、题名冲突、校补、容量、三种书目文件读回及常规报告。这里仅用本机测试替身提供上游元数据，不证明真实平台收录或 EndNote 桌面端互操作。

## 0.83.0 核对检索与筛读

- `python -B -m pytest -q tests/core/test_screening_receive.py tests/core/test_report_check.py` 覆盖空白接收机、逐包授权、换摘要、同题无 DOI、同一上游、空页与部分失败、同批对照、版本和内容核验。测试只用合成检索。
- `MW_WEB_SCREENING_RECEIVE=1 node web/tests/workflows.cjs chromium webkit` 从本机服务导出原包，在没有原项目的收件流程核对 A、B 的授权、条件和逐行差异。注意窄屏、键盘、换包清理与迟到响应，核验不导入、不另存、不外发。既有完整报告收件与私人筛读场景保留。

## 0.84.0 单锂换基组复算

- `python -B -m pytest -q tests/core/test_li_basis.py tests/compute/test_li_basis.py` 核对四原子单水合锂和 24 原子二甘醇二甲醚锂的输入、独立预览授权、档位互换、缺片段、取消与重试、无引擎历史和完整报告。默认用留存的教学小簇迭代读数做回放。仅显式设置 `MOLWEAVE_TEST_PYSCF=1` 和 `MOLWEAVE_PYSCF_PYTHON`（PySCF 2.15.0 的独立解释器）时在此组另跑四原子 10 个单点。
- `MW_WEB_LI_BASIS=1 node web/tests/workflows.cjs chromium webkit` 检查分片和预算、无引擎取输入、旧任务仍独立、切换、失效和键盘路径。另给 `MW_WEB_PYSCF_PYTHON` 可选跑四原子实算，去掉引擎配置重启复查结果包和报告。实际比较 CP 行的 TZVP 减 SVP，勿用跨基组整簇总能差。24 原子案例在此仅预览。

## 0.85.0 复核换基组结果

- `python -B -m pytest -q tests/core/test_li_basis_receive.py tests/core/test_li_basis.py tests/compute/test_li_basis.py` 核对两版原包及旧记录重导、独立摘要、重打清单、错分片、混用坐标、未收敛、并发撤销、失效和重启。默认仅回放既有单水合锂教学读数。
- `MW_WEB_LI_RECEIVE=1 node web/tests/workflows.cjs chromium webkit` 覆盖入口、授权、切换与导出。CI 保留此前 81 组，Chromium 新增第 82 项。使用获准的 0.84.0 独立结果原件时，可另设 `MW_WEB_LI_RECEIVE_ZIP`。核对导出 XYZ 和原件一致，Li2 与 O1 在 VMD 分别为 index 1 和 0。无 VMD 时注明仅检查脚本。

## 0.86.0 单锂换基组结果 A/B 对照

- `python -B -m pytest -q tests/core/test_li_basis_pair.py tests/core/test_li_basis_receive.py` 检验原件、配体和环境、编号、跨版、符号、极小差、交接包、过期、撤销和并发隔离。用原单点的精确二进制有理数独立复核差值。不能从测试包推断实算。
- `MW_WEB_LI_PAIR=1 node web/tests/workflows.cjs chromium webkit` 为第 83 个 Chromium 入口及本地双浏览器复验。旧 82 组仍保留。`tests/compute/li_basis_packet.py` 中 `shifted.zip`、`mismatch.zip` 均为构造的测试数据，专供离线交互和数值分支，未进行 SCF。原有四原子回放和经授权的实算原件另行区分。
- 手动从“体系与机理 → 复核换基组结果”分别核对两份获准的同配体 ZIP。先交换方向、确认同号，再查两档 B−A、CP 差值的变化与距离，导出时检查原序双图、XYZ、CSV、JSON 和摘要。重复一份只能说明重复核对，单水合锂和醚配体不能作定量对照。

## 0.87.0 PubChem 找结构

- `python -B -m pytest -q tests/core/test_pubchem.py` 使用自造字段和三维结构，核对授权、身份冲突、受限 HTTP、撤销和归档。仅预览不会查询上游。
- `MW_WEB_PUBCHEM=1 node web/tests/workflows.cjs chromium webkit` 在本机替换上游响应，检查窄屏和键盘、身份选择、模型获取与带入。CI 在前 83 项之后加入第 84 项 Chromium 场景。合成服务通过不代表真实网络或 PubChem 记录已经验收。

## 0.88.0 搭建双片段

- 启动自检以两份水 XYZ 在本机生成 2.9 Å 初猜。`python -B -m pytest -q tests/core/test_assembly.py` 覆盖变换、反平行、近接触、双重编号、独立授权、撤销、并发和两条后续方案，不运行求解器。
- `MW_WEB_ASSEMBLY=1 node web/tests/workflows.cjs chromium webkit` 核对双片段输入、预览、下载、带入和撤销。CI 保留原 84 项，在末尾追加第 85 项 Chromium 场景。小分子坐标为教学初猜，不代表实验或能量结果。

## 0.89.0 双中性片段反平衡

- `python -B -m pytest -q tests/core/test_neutral_cp.py` 离线使用合成回执，覆盖三套原位结构、独立授权、隔离输入、取消、失败、重启和报告核对。不能以合成回执代替 PySCF 验收。
- `MW_WEB_NEUTRAL_CP=1 node web/tests/workflows.cjs chromium webkit` 为第 86 项，保留之前 85 项。检查水与乙醇、手输、草稿撤回和三个确认框。默认无引擎，用拦截响应检查授权失效与取消交互。
- 实算在另行指定的 PySCF 2.15.0 环境中按[水与乙醇示例](../../MANUAL.md#双中性片段反平衡)核验全部五点。核对 AB 36 电子、A 10 电子、B 26 电子，虚中心不改变电子数。检查图、表、回执与两份参照，去掉引擎配置后重开并核对完整报告 ZIP。

## 0.90.0 从文字开始

- `MW_WEB_FIRST_PROJECT=1 node web/tests/workflows.cjs chromium webkit` 为第 87 项。用无坐标的体系名与方向建项目，比较方案，再手选一条进入文献页。保留之前全部场景。
- “体系与机理”中的“文件工具”默认折叠。看到 `#start-tools:not([open])` 时，点击 `#start-tools > summary` 或聚焦它按 Enter，再用原按钮。找工具和研究路线定位时直接聚焦目标，不执行该工具。
- 便携包与源码包应都能在无网环境读取 [用户手册](../../MANUAL.md)、[AI 复核手册](../../AI_MANUAL.md) 和三张工作台截图。

## 0.91.0 晶面吸附规划

- `MW_WEB_SURFACE_PLAN=1 node web/tests/workflows.cjs chromium webkit` 为第 88 项。用两组纯文字材料检查三份参照、缺项、手选、中文与英文检索预览、下载和重启，全程不发真实查询。
- `python -B -m pytest -q tests/chemistry/test_surface_planning.py tests/core/test_surface_plan.py` 检查模型边界、旧版复现、HTTP、分问及导出。安装包内用 `start.py --check` 核对入口和规划。

## 0.92.0 署名核对与文章号

- `MW_WEB_BYLINE_REVIEW=1 node web/tests/workflows.cjs chromium webkit` 为第 89 项。用合成硅材料题录检查通用和国内 Crossref，逐行核对作者、移动和撤销单个数字页码，确认前检查原件与副本。核对重启后 ENW、RIS 和 CSL-JSON 的次序、文章号、空页码与原件。
- `python -B -m pytest -q tests/literature/test_byline.py tests/core/test_byline_review.py` 脱网验证计数、恶意输入、同 DOI 多来源、旧记录、校补授权、真实本机 HTTP 重开和导出读回。无需 EndNote 或真实期刊服务。

## 0.93.0 主题词原位置核对

- `MW_WEB_CHEMICAL_HITS=1 node web/tests/workflows.cjs chromium webkit` 使用离线合成来源，核对两次独立确认、同 DOI 的异名、题名与摘要筛选、恢复和待核提示。
- `python -B -m pytest -q tests/literature/test_matching.py tests/core/test_chemical_hits.py tests/chemistry/test_surface_planning.py` 核对字形边界、来源与页内位置、重复检索、原题录、清单、旧项目和本机 HTTP 重启。没有外网检索或商业软件验收。

## 0.94.0 固定晶胞的位点能量对照

- `MW_WEB_SITE_ENERGY=1 node web/tests/workflows.cjs chromium webkit` 为第 91 项。以五体系输入和受控合成 CP2K 输出检查结果图谱、选择、交换、错配恢复和 ZIP。此项不启用求解器。
- `python -B -m pytest -q tests/core/test_site_energy.py tests/core/test_forces.py` 检查十进制末位、元素与坐标逐号映射、旧项目、跨批和原件损坏、重启、并发与一次性预览。实算回读另用授权项目隔离副本验证，不把计算文件加入仓库。

## 0.95.0 收件复核位点能量

- `MW_WEB_SITE_RECEIVE=1 node web/tests/workflows.cjs chromium webkit` 为第 92 项。用教学合成输出形成常规报告与位点附件，经过本机确认、重核和另存，另查单报告、撤销、错包和恢复。没有启动 CP2K。
- `python -B -m pytest -q tests/core/test_site_receive.py tests/core/test_site_energy.py tests/core/test_report_check.py` 检查二、三、五体系、换序、伪造并重写清单、不同运行和方法、一次授权、并发、重启与旧合同。版本化合成夹具只验证读写分支，历史实算原包另在隔离环境验收。

## 0.96.0 比较两种方法

- `MW_WEB_SITE_METHODS=1 node web/tests/workflows.cjs chromium webkit` 是第 93 项。使用受控教学输出，不启动求解器。旧单报告与双包复核仍用 `MW_WEB_SITE_RECEIVE=1` 单独检查。
- `python -B -m pytest -q tests/core/test_site_methods.py tests/core/test_site_receive.py` 检查角色与跨项目对应、十进制微小差、反向、授权、伪造重打包、回执和重启。正式历史实算另以获准原报告在隔离环境核对，不将原始材料收入测试包。

## 0.97.0 题录缺 DOI

- `MW_WEB_DOI_FINDER=1 node web/tests/workflows.cjs chromium webkit` 是第 94 项。使用自造中文题录与 Crossref 离线替身，逐步授权查找，校补后单独勾选、下载、重启再读。未调用商业软件。
- `python -B -m pytest -q tests/core/test_doi_finder.py tests/core/test_library.py` 另核对外发字段、ISSN、首页、同题和重复 DOI、项目隔离、失效与三种书目格式。

## 0.98.0 位点网格对照

- `MW_WEB_SITE_GRID=1 node web/tests/workflows.cjs chromium webkit` 是第 95 项。仅 GitHub Linux x64 的实包这一项从临时目录使用 `npm ci` 锁定的 Playwright Chromium Headless Shell，以便通过真实目录选择器交回文件。其它场景默认系统 Chrome。安装或启动失败即停止，不回退、不跳过。用教学构造日志检查下载、错配、重新选择、核对、换向与复核包。沿用第 91 至 93 项原位点和报告入口。
- `python -B -m pytest -q tests/core/test_site_grid.py tests/core/test_site_energy.py` 核对原件、晶胞和角色边界、逐点日志、十进制差、受限回传和重启失效。真实 CP2K 2025.1 原件须另在隔离环境验证，不随源码提供。

## 0.99.0 本机位点网格

- `MW_WEB_SITE_GRID_RUN=1 node web/tests/workflows.cjs chromium webkit` 为第 96 项。使用合成单点和本机队列，不执行 CP2K。另以原第 95 项回归便携输入与外部回传，两者不能共用许可。
- `python -B -m pytest -q tests/core/test_site_grid_local.py tests/core/test_site_grid.py tests/core/test_grid.py` 检查网格、原件、状态、失败、保留范围与重启重核。真实安装需另用 CP2K 2025.1 验证，不能把离线夹具当作实算。

## 0.100.0 本机题录对照

- 第 97 项 `MW_WEB_DOI_FILE=1 node web/tests/workflows.cjs chromium webkit` 从无 DOI 的期刊条目进入。检查原位置、同名歧义、跨语种独立确认、离开及过期失效、校补后重新打开。Crossref 429 与超时仅用离线服务。第 94 项继续核对原查找流程。
- 暂存测试文件须在隔离目录核验 `web/tests/doi-file.cjs` 与 `web/tests/offline_service.py`，不向用户包加入样例。解包、报告和计算接收按完整版本 `0.100.0` 复查，不以版本字符串字典序比较。

## 0.101.0 离开预览

- 运行 `python -B -m pytest -q tests/core/test_preview_leave.py`，检查错误身份、格式、多标签后到的旧票、按次消费、重核历史及运行中关闭。用 `node --test web/tests/preview-leave.test.mjs` 检查可延续请求的精确范围。
- 第 98 项 `MW_WEB_PREVIEW_LEAVE=1 node web/tests/workflows.cjs chromium webkit` 使用本机 HTTP 和离线合成材料。重载后依次重放位点下载、八点输入、历史复核、本机 DOI 与联网 DOI 的原许可，均应返回 409。另查新预览、同项目第二个标签、Esc、任务继续和文件回读。模拟往返缓存恢复事件只验证事件处理逻辑。不要用这项结果声称浏览器必定缓存页面或异常退出一定能撤销。
- `tests/ci/test_receipts.py` 检查四种目标的回执与文件摘要，`tests/platform/test_bundle.py` 用临时源码包检查三位小版本的收集、定位和解包。正式交付仍须指定完整提交号并核对四个平台各自的实测记录。

## 0.102.0 同档比较 PBE 和 PBE-D3

- `python -B -m pytest -q tests/core/test_site_grid_compare.py` 从合成日志复核符号、微小差、角色、原始几何、网格、安装数据、双侧损坏、重启、并发、图和 CSV。没有实际执行 CP2K。
- 第 99 项 `MW_WEB_SITE_GRID_COMPARE=1 node web/tests/workflows.cjs chromium webkit` 从已核对本机结果比较两项目批次，核对角色、图表、改选、失败恢复与离开。与 `node --test web/tests/site-grid-compare.test.mjs` 配合验证，不依赖真实项目或求解器。

## 0.103.0 文字项目补充结构

- `python -B -m pytest -q tests/core/test_complete_model.py` 覆盖真实回环 HTTP、重启、混合体系、仅规划与可准备、授权、陈旧与并发、回滚、原项目保留和报告隐私。检查生成的 PySCF 作业参数，不调用求解器。
- 第 100 项 `MW_WEB_COMPLETE_MODEL=1 node web/tests/workflows.cjs chromium webkit` 和 `node --test web/tests/complete-model.test.mjs` 检查原位入口、选择目标、预览、明确另建、失效和重开。使用教学输入，无须外部服务。

## 0.104.0 单轮与分组题名初筛

- `python -B -m pytest -q tests/core/test_focus_screen.py tests/literature/test_focus_screen.py tests/core/test_reading.py tests/literature/test_matching.py` 核对原题名位置、两组与干扰词、无 DOI、冲突、旧记录重开、回环 HTTP、授权与书目导出。上游和 AI 使用合成回复。
- 第 101 项 `MW_WEB_FOCUS_SCREEN=1 node web/tests/workflows.cjs chromium webkit` 与 `node --test web/tests/focus-screen.test.mjs` 核对原位分组、范围、草稿、错误恢复及窄屏键盘操作。检查同一文库项只加一次，原有勾选和筛读决定保持独立。

## 0.105.0 同源模型的单点对照

- `python -B -m pytest -q tests/core/test_sibling_energy.py tests/core/test_complete_model.py`。用合成几何与 SCF 日志走实际本机 HTTP，核同源、重启、缺件、重算清单后的冲突、顺序、换参照、撤销与匿名数表。无真实引擎调用。
- 第 102 项 `MW_WEB_SIBLING_ENERGY=1 node web/tests/workflows.cjs chromium webkit`，另运行 `node --test web/tests/sibling-energy.test.mjs`。在有完整配套源码的临时目录，通过 `tests/ci/xtb.py` 白名单校验 `tests/core/sibling_fixture.py`，不在发布运行时预置数据。核对 320 px、键盘、独立模型与原问题来回切换、指定运行、预览和 ZIP。保留原第 1–101 项。

## 0.106.0 同源单点的几何横轴

- `python -B -m pytest -q tests/core/test_sibling_geometry.py tests/core/test_sibling_energy.py tests/core/test_frame_geometry.py`。合成 XYZ 与日志走本机 HTTP，含法向、镜像、刚体运动、反序、退化、二面角两端、改选、换参照、重启、撤销、原件损坏及匿名 SVG/CSV/JSON。
- 第 103 项 `MW_WEB_SIBLING_AXIS=1 node web/tests/workflows.cjs chromium webkit`，另运行 `node --test web/tests/sibling-geometry.test.mjs`。用已暂存的 `tests/core/sibling_fixture.py` 核对同值、重叠、未定义、表图互查和下载。保留第 1–102 项。复跑 `MW_WEB_SIBLING_ENERGY=1` 和 `MW_WEB_FOCUS_SCREEN=1`，核对旧手选模式及 320px 深色下长英文轮次菜单的焦点、选择和宽度。

## 0.107.0 配位与自旋准备单

- `python -B -m pytest -q tests/core/test_metal_spin.py tests/chemistry/test_complexes.py` 检查教学 XYZ、手输和旧版本号、原件篡改、配体假设、同一直线、角度、容量上限、取消及重启后的单次授权。准备流程不运行 PySCF。
- 第 104 项 `MW_WEB_METAL_STATES=1 node web/tests/workflows.cjs chromium webkit`。在有配套浏览器的隔离目录用本机服务做六水合铁与手输单中心练习。预览、摆动视图、核对两态和几何、下载并复读 ZIP，再验改选和撤销。另执行 `node --test web/tests/metal-spin.test.mjs`。
- 便携启动自检核对内置例的 84 电子、局部 d⁶、五重态的 40 个 β 电子与 15 个夹角，并确认前端入口可读。包内不放测试文件。原金属规划保留手动状态，不能把准备单当成执行授权或算过的能量。

## 0.108.0 六水合铁垂直两态

- `python -B -m pytest -q tests/core/test_metal_spin.py tests/core/test_metal_pair.py tests/compute/test_metal_evidence.py`。仅合成数值和教学几何。第 105 项 `MW_WEB_METAL_PAIR=1 node web/tests/workflows.cjs chromium webkit` 默认临时载入测试夹具，重启移除，核对 320px、键盘、两张独立许可、取消及损坏。原第 104 项继续覆盖准备单。
- 真机核对前由用户指定受信任的 `MOLWEAVE_PYSCF_PYTHON`（绝对路径，PySCF 2.15.0），确认可使用单线程、每态 90 轮、两态合计 30 分钟。`MW_TEST_METAL_PAIR=1 MW_TEST_METAL_METHOD=pbe python -B -m pytest -s -q tests/core/test_metal_pair.py::test_real_pyscf_vertical_pair` 仅跑一对。方法可另选 `pbe0`。也可选浏览器路径 `MW_WEB_METAL_PAIR=1 MW_WEB_PYSCF_PYTHON="$MOLWEAVE_PYSCF_PYTHON" MW_WEB_METAL_METHOD=pbe0 node web/tests/workflows.cjs chromium`。真机模式不进默认 CI，不把测试项目打包。核对记录与能量算法，勿用固定答案代替实算。

## 0.109.0 同几何两态差复核

- `python -B -m pytest -q tests/core/test_metal_compare.py tests/core/test_metal_pair.py tests/compute/test_metal_evidence.py`。合成电子记录配合真实回环 HTTP，核对 0.108 写入版本、无引擎重启、原件变更、反序、拒绝跨项目和异质环境、单次许可与可复现导出。真实 PySCF 仍需上节的独立选择。
- 第 106 项 `MW_WEB_METAL_COMPARE=1 node web/tests/workflows.cjs chromium webkit`。使用两份合成配对，重开后检查单份及双份交付。解压下载件，核对 `index.html` 与 `comparison.svg`、表格和 `SHA256SUMS`，无需运行脚本或联网。

## 0.110.0 同刊换词

- `python -B -m pytest -q tests/core/test_journal_retry.py tests/core/test_article_recovery.py tests/core/test_search_returns.py tests/literature/test_terms.py tests/cnjournals`。使用合成页验证国内三入口、日期筛选、同刊别名、失败或未发送、旧清单、修改和回环服务重启。
- 第 107 项 `MW_WEB_JOURNAL_RETRY=1 node web/tests/workflows.cjs chromium webkit`，另跑 `node --test web/tests/journal-retry.test.mjs`。从单刊中文空页换成英文，先核对条件再授权，用“与原轮两次对照”回看位置。核对取消、键盘和窄屏。仅连接隔离工作台，不能据此声称实际索引的收录量。

## 0.111.0 文献核对日

- 第 108 项 `MW_WEB_REFERENCE_DAY=1 node web/tests/workflows.cjs chromium webkit`。测试服务在隔离目录切换闰日及次日，验证历史起止、按今天核对、勾选和草稿、409、用户再次操作与重启。另跑 `node --test web/tests/reference-day.test.mjs` 和 `python -B -m pytest -q tests/core/test_reference_day.py`。无需改变宿主时钟。
- 真实长任务保持服务本机日。浏览器的精修与频率场景核对操作两端实际日、原件全量指纹和原项目的完整逐日投影。同日直接深比较。新增报告只可追加实际响应对应、下载字节吻合的一项。
- 本版本起，原生包长流程发生跨日时，用受测运行时从原项目按操作日重建公开项目，核对响应全部字段，再按启动日重建用于原有深比较。无效的日历日、窗口或其他字段变化均不得放过。既有原项目文件和原始比较断言保留。

## 0.112.0 精细松弛后的气相热化学

- `python -B -m pytest -q tests/compute/test_xtb_thermo.py tests/core/test_xtb_thermo.py` 以独立配分函数、数值求导及合成档案核对线性、非线性、分压与对称数、双步长阻断、许可、重启和损坏。G09 另跑原热化学测试，保留其旧常数与打印误差规则。
- 第 109 项 `MW_WEB_XTB_THERMO=1 node web/tests/workflows.cjs chromium webkit` 以合成梯度归档走本机 HTTP，覆盖无引擎、冷重启、低频与虚频、改条件、键盘、窄屏和 ZIP。第 105 项 `MW_WEB_METAL_PAIR=1` 按预览编号逐笔核同一撤销地址的乱序返回。离线夹具不证明真实求解器的数值。

## 0.113.0 两份气相热化学对照

- `python -B -m pytest -q tests/compute/test_xtb_pair.py tests/core/test_xtb_pair.py` 覆盖原质量组成、近零差量、对称数和分压、重复几何、方向、原件重核、异步撤销和重启。保留上版单份检查。
- 第 110 项 `MW_WEB_XTB_PAIR=1 node web/tests/workflows.cjs chromium webkit`，另跑 `node --test web/tests/xtb-pair.test.mjs`。用合成归档走真实本机请求和交付，核对两侧来源及下载失效，不能作为真实求解的证据。

## 0.114.0 · xTB 末态的 PBE0 两点复核

- `python -B -m pytest -q tests/compute/test_xtb_pbe0.py tests/core/test_xtb_pbe0.py` 校验两套输入、差值、原件、失败路径、取消、只读重核与下载。另回归旧 `test_conformer_pbe0.py` 和 `test_xtb_pair.py`。
- 第 111 项 `MW_WEB_XTB_REFINEMENT=1 node web/tests/workflows.cjs chromium webkit` 和 `node --test web/tests/xtb-pbe0.test.mjs`。浏览器用合成水记录与受控测试桩，检查双许可、取消、回读和禁用引擎时的历史。不将其当成真实能量。
- 真机另备两份完整的普通中性小分子精细气相频率。配置可信的 PySCF 2.15.0 后按[手册](../../MANUAL.md#用-pbe0-复核两个单点)对两档基组分别授权。核对原始频率中心与两份 `job.json` 的顺序和完整坐标。重启停用引擎，复核 SCF 日志、Eh 与 kJ/mol、原校正和组合量，核对两项目原件摘要。

## 0.115.0 · 同 DOI 双源对照

- `python -B -m pytest -q tests/literature/test_europe_doi.py tests/core/test_europe_comparison.py` 走受控传输替身、精确 DOI、同一项目内单次授权、在途撤销、冷重启与普通书目导出。测试不访问外部服务。
- 第 112 项 `MW_WEB_EUROPE_DOI=1 node web/tests/workflows.cjs chromium webkit` 用合成期刊题录核对 Crossref 与 Europe PMC 的逐项选择、迟到响应、49 位署名、文章号前导零、报告及撤回。再跑 `MW_WEB_OPENALEX=1` 确认旧默认路径。真实可用性及原刊内容须另行核对。

## 0.116.0 · 核对交付书目

- `python -B -m pytest -q tests/bibliography/test_delivery.py tests/core/test_bib_return.py` 覆盖导出、错栏、重排、三种格式的原序与异常、勾选和日期变更、只读回查、脱敏摘要。
- 第 113 项 `MW_WEB_BIB_RETURN=1 node web/tests/workflows.cjs chromium webkit` 使用虚构书目和本机回环服务。按[用户手册](../../MANUAL.md#核对交付书目)复核另存的单份副本。桌面文献管理器互操作须另验。

## 0.117.0 · 核对两份书目

- `python -B -m pytest -q tests/bibliography/test_files.py tests/core/test_bib_files.py tests/core/test_bib_return.py` 覆盖三种格式交叉、换序、冲突、原位置和服务重开后失效，保留项目内的单文件核对。
- 第 114 项 `MW_WEB_BIB_FILES=1 node web/tests/workflows.cjs chromium webkit` 使用[虚构练习](../../MANUAL.md#核对两份书目)核对两份文件与脱敏下载。确认桌面程序另存的字段需另行取得授权样本。

## 0.118.0 · 准备构型路径

- 无项目、无引擎，从“文件工具 → [准备构型路径](../../MANUAL.md#准备构型路径)”进甲酸示例。测试 4、1、3、5，7 帧，对比直线第 4 帧阻止下载和正负弧线。核对 ZIP 解出的每帧坐标、规范摘要及旋向，分帧用 RDKit 读取十进制 XYZ。测试资料不含本机私有信息。
- 第 115 项 `MW_WEB_PATH_SEED=1 node web/tests/workflows.cjs chromium webkit` 使用本机服务，含独立下载回读、窄屏、撤销、重启和合成 xTB 记录。实算用户项目另核。源码测试 `python -B -m pytest -q tests/core/test_path_geometry.py tests/core/test_path_seed.py`，不调用求解器。

## 0.119.0 · 本机能量路径

沿用准备构型路径，用 7 帧甲酸核对直线阻断与弧线方向。`MW_WEB_PATH_NEB=1` 为第 116 项，检查无引擎、授权、取消、离开、复核和下载。不把模拟浏览器响应当成实算。真实检查时给测试解释器配置独立的 tblite 0.8.0，运行[计算模块](../../molweave/compute/README.md#气相-gfn2-xtb-爬山图像路径)中的正反向用例，再核对 `job.json`、`events.jsonl` 与 `review.json`。旧的几何 ZIP 不应因新增求解器而变化或获得提交权限。

## 0.120.0 · 核对峰顶曲率

第 117 项 `MW_WEB_PATH_CURVATURE=1`。从甲酸正向 7 帧 CI-NEB 结果核实唯一峰顶，检查曲率需另行确认。配置独立 tblite 后，核对 0.005 与 0.010 Å、全部九个内部模式、负向与正向实际单点及报告原始证据。验证返回 NEB 仍可单独保存，重启拒绝旧任务。受控合成响应只用于交互与异常路径。数值入口见[计算模块](../../molweave/compute/README.md#ci-neb-峰顶曲率和负模)。Linux x64 的 xtb 实包任务总时限 65 分钟，逐项时限不变。

## 0.121.0 · 较大分子的路径预算

第 118 项 `MW_WEB_PATH_BUDGET=1` 紧随峰顶曲率。通过本机回环服务检查 14 原子正丁烷、20 与 32 原子自造 XYZ 的预算、改档、失效、无引擎回退及几何导出。默认不启动额外计算。独立实算可在显式配置 `MW_WEB_XTB_PYTHON` 后加 `MW_PATH_BUDGET_RUN=1`，核对未充分松弛端点拒绝、正丁烷 7 帧路径与另行授权的峰顶复算、未压缩证据及校验。无引擎和合成结果不能写成实算。近简并等原判据仍可阻止候选标记。

受控后端实测用 `MOLWEAVE_TEST_XTB=1`、独立 `MOLWEAVE_XTB_PYTHON` 与 `python -B -m pytest -q tests/core/test_path_budget.py`。用自己的同序末态复验时，注意 17–24 原子最多 7 帧、25–32 最多 5 帧。超过预算不能开算，只有逐帧几何通过才可以另存几何初值。

## 0.122.0 · 核对两侧落点

第 119 项 `MW_WEB_PATH_DESCENT=1` 紧随 `MW_WEB_PATH_BUDGET`。检查从曲率结果继续、独立许可、取消、重核、两侧探针与接受步、正反配对、原件下载和返回。默认合成响应只检验浏览器交互。实算需明确设置 `MW_WEB_XTB_PYTHON` 指向已安装 tblite 0.8.0 的独立 Python。选甲酸正向 7 帧，分别确认 NEB、峰顶曲率、两侧松弛。重新核实两个落点与 A、B 的四种比较，不能依赖振型符号固定。完整步骤见[核对两侧落点](../../MANUAL.md#核对两侧落点)。

## 0.123.0 · 收件人复核两侧松弛 ZIP

第 120 项 `MW_WEB_PATH_REPLAY=1` 在 `MW_WEB_PATH_DESCENT` 后运行。可独立运行 `MW_WEB_PATH_REPLAY=1 node web/tests/workflows.cjs chromium webkit`。设置 `MW_WEB_XTB_PYTHON` 指向已有的独立 tblite 0.8.0 Python，先完成甲酸实算并保存原包，再在空工作区、无求解器的接收端核对。无此设置时成功响应采用标明的合成数据，仅验交互。

另用留存的真实 0.122.0 原包验证兼容，核对独立摘要、两种配对、步号、能量零点和 SVG。用已重写清单的错误坐标或结论包确认拒收。检查同名换包、较迟返回、取消、清除和重开后不能沿用旧图或运行许可。收件端不得执行原包、保存项目或启动求解器。

## 0.124.0 · 两侧末态频率

第 121 项 `MW_WEB_PATH_MINIMA=1` 紧接 `MW_WEB_PATH_REPLAY`。按既有设置指定 `MW_WEB_PYTHON`、`MW_WEB_OUTPUT` 和受控 `MW_WEB_XTB_PYTHON`，运行 `MW_WEB_PATH_MINIMA=1 node web/tests/workflows.cjs chromium`。只有显式使用真实 tblite 的四阶段链才算实算。合成软模和故障仅测交互与守门。另可在源码环境显式设 `MOLWEAVE_TEST_XTB=1` 与 `MOLWEAVE_XTB_PYTHON`，运行 `python -B -m pytest -q -s tests/core/test_path_minima.py::test_live_formic_acid_both_orders`，核对两种端点顺序、双侧模式、下载与内层松弛原包的无引擎重放。切勿向测试程序提供私有项目或未授权数据。

## 0.125.0 · 离线核对两侧末态频率

第 122 项 `MW_WEB_END_REPLAY=1` 紧接 `MW_WEB_PATH_MINIMA`。按既有设置指定 `MW_WEB_PYTHON`、`MW_WEB_OUTPUT`，运行 `MW_WEB_END_REPLAY=1 node web/tests/workflows.cjs chromium`。配置 `MW_WEB_XTB_PYTHON` 后，发送端用现有 tblite 0.8.0 完成甲酸四阶段，接收端重启、停用引擎后只读核对外包和内包，检查两侧、两档、振型、来源、上游重放和实际保存的 SVG。未设置时使用明确标记的合成交互，不能据此声称实算。

另用旧版原包和另行取得的整包 SHA-256 复验。选错类别、改摘要、改选同名文件、撤销、晚响应、重复打开或核对失败时不可显示旧图。用 `tests/core/test_end_replay.py` 检查重算摘要后的矩阵、坐标、结论、网页及内包篡改，正交简并变换与整体反号，重启后只读且不创建项目。原 120、121 项独立保留。

## 0.126.0 · 导出路径三点给 Gaussian 09 / VMD

第 123 项 `MW_WEB_PATH_EXCHANGE=1` 接 `MW_WEB_END_REPLAY`。配置既有浏览器依赖和 `MW_WEB_PYTHON`、`MW_WEB_OUTPUT` 后可按 `MW_WEB_PATH_EXCHANGE=1 node web/tests/workflows.cjs chromium` 验证。启用 `MW_WEB_XTB_PYTHON` 时发送端用甲酸真实四阶段，接收端在新目录无引擎核对原包并导出。无引擎分支只验证交互，不能作为实算证据。

1. 正向、交换 A/B 和反旋向分别核对 AB、BA。比较 `negative/end.xyz`、`positive/end.xyz` 及内包的 `curvature/job.json`。三组 GJF 坐标须与 VMD 第 0、1、2 帧一致，0 1、Å、原子序和全部氢不变。以 `frames.json`、`frames.csv`、题行和两层摘要复查。
2. 跨过 ZIP 的两秒时间边界重新核对并下载，复验独立松弛包与内含的 `source/path-descent.zip` 逐字节一致。末态包、交接包各自重复下载也须完全一致。0.124.0、0.125.0 旧包用各自真实摘要，不重打包后再判一致。
3. 反例包括软模、虚频、两档不稳定、无唯一指派、换同名文件、篡改并更新清单、错摘要、无明确同意、取消与关闭。拒绝交接时仍能查看有效原件的谱图。不能执行脚本、安装、启动商业软件或把准备输入写成已得到计算结果。

## 0.127.0 · 路径三点本机试算

第 124 项 `MW_WEB_PATH_PBE0=1` 紧接 `MW_WEB_PATH_EXCHANGE`。沿用上项的浏览器、工作台和测试输出目录。用 `MW_WEB_XTB_PYTHON` 生成甲酸原件，或显式设置测试专用 `MW_WEB_PATH_PBE0_SOURCE` 指向独立可信的合格末态 ZIP。仅当另设 `MW_WEB_PYSCF_PYTHON` 为独立 PySCF 2.15.0 的解释器时执行三个单点。缺 PySCF 必须核实没有启动许可和明确标识的合成交互，勿计入活算。CI 单项上限仍为 360 秒，Linux x64 实包任务 65 分钟。三点运行本身每帧 300 秒、合计 900 秒。

`python -B -m pytest tests/core/test_path_pbe0.py tests/compute/test_path_pbe0.py` 默认只用合成记录和受控短进程。要另验真实单点，请用户提供本机可用的合格末态原包，设置 `MOLWEAVE_PATH_MINIMA` 为文件路径、`MOLWEAVE_PYSCF_PYTHON` 为独立解释器、`MOLWEAVE_TEST_PYSCF=1`，单跑 `tests/core/test_path_pbe0.py::test_live_three_points`。确认三帧全部收敛，按角色核对 XYZ、原摘要、电子数和两条相对能量列。复查后重复下载应逐字节一致。换包或重启后复用旧许可须失败。不得将任何外部样本、许可或 Python 环境放进源码或便携包。

## 0.128.0 · 核对 Gaussian 09 三点日志

第 125 项 `MW_WEB_PATH_G09=1` 紧随 `MW_WEB_PATH_PBE0`。使用原浏览器设置。可单设 `MW_WEB_PATH_G09_SOURCE` 指到隔离测试的合格末态频率 ZIP，或用 `MW_WEB_XTB_PYTHON` 生成甲酸原件。先从对应原包导出三份 GJF，利用已列入 CI 暂存的 `tests/compute/g09_synthetic.py` 在内存生成带标识的格式夹具。所有 G09 数值均为构造，不能归作 Gaussian 实算。暂存目录和运行时分别检查，不向源码或应用包添加日志和 QA 原件。

单独运行 `python -B -m pytest tests/core/test_path_g09.py tests/core/test_minima_upload_errors.py tests/compute/test_g09_path.py tests/compute/test_g09_exchange.py`。核对 AB/BA、旧题行、同源乱序、改内容拒绝、取消、重启与离线记录。没有公开授权的原有代表构象日志时，相关 opt-in 测试会跳过。

## 0.129.0 · 重看三点结果

第 126 项 `MW_WEB_PATH_MATCH=1` 紧跟 `MW_WEB_PATH_G09`，沿用原浏览器和逐项时限。通过 `MW_WEB_XTB_PYTHON` 指定测试引擎可从甲酸生成末态频率原件，在独立服务中核对 G09 单份归档。G09 日志按实际交接的 GJF 在内存中合成，仅检查格式、证据和交互，不能作为实算数据。未指定引擎或可用原件的模拟场景只验证界面。

本机另测 PySCF 时，把 `MW_WEB_PATH_MATCH_SOURCE` 和 `MW_WEB_PATH_MATCH_PBE0` 分别设为授权使用的末态频率原 ZIP 及相应 PySCF 归档的绝对路径。`MW_WEB_PATH_MATCH_OTHER` 可选一份来自其它原件的 PySCF 归档。使用 `node web/tests/workflows.cjs chromium`，另可在 WebKit 检查。测试数据只能留在隔离目录。

- 核对旧入口和三点操作，按真实许可分别看单份、双份与换序。更换原件、拒绝异源、关闭及取消后不能恢复旧结果。
- 核对两份报告各自的 A 零点、差量方向和证据边界。下载后以脚本禁用的离线环境检查表、图、校验清单及合成标记。固定同一应用版本，重启、调整选择次序后新下载的字节应一致。
- 原包和结果包都不写入项目或运行时资源。另在无引擎环境用 `tests/core/test_path_match.py` 核对上传、受损件、票据及重放。

## 0.130.0 · 复查文献更新

在已配置的本机离线浏览器测试环境中运行 `MW_WEB_REFERENCE_UPDATES=1 node web/tests/workflows.cjs chromium webkit`，Chrome 是第 127 项。用 `offline_service.py` 的 `sample_updates` 合成应答，禁止向真实服务发送测试标识。

- 对旧勾选和手填 DOI 先做本机预览，确认前零请求。撤稿原文的两来源同一通知只记一次，通知标明反向。验证更正保留、关切/异常待核、未见、超时、未收录、错 DOI、限流和剩余未发送。
- 验证改稿、撤销、过期和冷重启阻断旧许可。键盘和窄屏核对下载清单、离线 HTML、JSON 与项目原件不变。真实网络和真实论文的判读须另行核验。
