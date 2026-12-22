# 机理谱 MolWeave

**下载前请阅读 [LICENSE](LICENSE) 和 [NOTICE](NOTICE)。** 本项目原创部分公开源码，非商业用途免费。下载、使用、修改和分发均须保留来源。商用须事先另获相应权利人书面许可。

**原项目** [MolWeave 机理谱](https://github.com/JuuWaii/molweave) · Copyright (c) 2026 MolWeave contributors

单机中文计算化学工作台。输入体系和研究方向即可比较路线，补充结构、总电荷和自旋多重度后再生成合适的计算输入。项目、结构图、日志和报告保存在本机。默认离线，日常分析不需要登录、API 密钥、付费 AI 或外部引擎。

## [下载最新发行版](https://github.com/JuuWaii/molweave/releases/latest)

在发行页的 Assets 选择与系统对应的 ZIP，完整解压后启动。首次体验建议下载便携版，无需单独安装 Python。

| 系统 | 压缩包结尾 | 如何启动 |
| --- | --- | --- |
| Windows x64 | `-windows-x64.zip` | 双击 `Start-MolWeave.cmd` |
| Linux x86_64 | `-linux-x86_64.zip` | 在解压目录运行 `sh start.sh` |
| Linux ARM64 | `-linux-arm64.zip` | 在解压目录运行 `sh start.sh` |
| macOS Apple 芯片 | `-macos-arm64.zip` | 打开 `Start-MolWeave.command` 或运行 `sh start.sh` |
| 自备 Python 3.11 或 3.12 | `-source.zip` | 先按下方源码版说明安装依赖 |

Windows x64 便携版依赖系统的 [Microsoft Visual C++ v14 x64 运行库](https://learn.microsoft.com/en-us/cpp/windows/latest-supported-vc-redist?view=msvc-170)。缺少运行库时请从微软获取并安装后再启动。

**0.2.0 体验路线**　从示例库打开“二甘醇二甲醚与锂离子”，选择 GFN2-xTB 初筛，检查坐标与电子态。可以直接下载输入，或配置独立的 tblite 后在本机实算。在“文献与导出”用公开关键词预览检索，也可离线导入中文题录。分别保存阅读清单和核验通过的参考文献，导出图文报告。

[查看聚醚锂示例的工作台截图](https://github.com/JuuWaii/molweave/blob/main/docs/workbench.png)

## 下载、使用与再分发

原创代码、文档和资源采用项目专用的《MolWeave 非商业使用与来源署名许可 1.0》`LicenseRef-MolWeave-NC-Attribution-1.0`。本许可不属于 [OSI 批准的开源许可](https://opensource.org/osd)。第三方组件、期刊资料、数据和外部软件各自适用其权利声明。

- **个人下载和自用**时保留随附的 LICENSE、NOTICE、版权说明和原有可见来源即可。可私下修改、构建和研究，无须公开修改或私人研究。输入与输出不因使用本软件归属本项目。
- **公开研究、报告或演示**时在方法、致谢或页脚注明来源。例如“本工作使用 MolWeave 机理谱（MolWeave contributors，https://github.com/JuuWaii/molweave）。”
- **非商业再分发、镜像和提供下载页**时，源码和二进制均须随附两份文件，并在页面或说明中可见地注明原项目、贡献者、版权与来源链接。修改版应说明差异，例如“本版在原项目基础上增加校内题录格式，修改由本实验室完成”。
- **商业研发、咨询、收费服务、商业代部署、SaaS 或捆绑销售**等商用情形，包括使用修改版，须事先另获书面授权。可在 [项目 Issues](https://github.com/JuuWaii/molweave/issues) 提出联系请求，请勿提交机密。提出请求不表示获得授权。

## 打开工作台

便携版请**先完整解压**到可写的本地短路径。只需现代浏览器。Linux 使用 glibc 2.28+ 环境。请核对下载来源和配套 SHA-256，使用系统安全设置允许的版本。便携版和源码版均未做正式发行签名。

**便携版无参数启动会自动选择本机空闲端口。** 有图形桌面时会尝试打开默认浏览器。保持终端开启，如果浏览器没有打开，请访问终端打印的 `http://127.0.0.1:端口号/`。手动加参数时，`--no-browser` 仅在 8765 端口启动，`--port 0 --no-browser` 自动选端口，`--port 9001 --open` 指定端口并打开浏览器，`--check` 只检查便携版。完成任务后按 Ctrl+C 停止服务。

下载的源码 ZIP 需要 Python 3.11 或 3.12，首次在包目录使用 `Install-Online.cmd` 或 `sh install-online.sh` 并按提示确认联网安装。Git 工作树的安装方法见文末。

## 无需另装计算软件的两条路线

- **丁烷构象筛查**。在示例库选择丁烷并生成方案，选择 ETKDGv3 + MMFF94s，勾选本次运行。内置 RDKit 在本机采样、松弛、去重，导出代表构象的 SDF、XYZ、能量表和筛选记录。比较相邻构象的二面角及相对力场势能。出现次数不能代替平衡布居，势能差也不能代替 DFT 自由能。
- **多帧结构统计**。在水二聚体中选择方案后，使用“计算与导入”页的四帧演示或导入自己的多帧 XYZ。演示数据由手工平移第二个水分子产生。程序先与项目核对元素顺序，再等权对齐到第一帧，计算 RMSD、几何回转半径、RMSF 并导出代表帧。用户需预先展开周期边界，核实同种原子编号。文件限 16 MiB、2000 帧和累计 25 万行坐标。未给时间或平衡依据时不能据此推断速率。

## 水二聚体的量化路线

1. 保留首屏水二聚体示例，拖动查看结构。H···O 标距来自输入几何。点击“生成分析方案”，并列查看方法、基组、计算成本和限制。
2. 想先看几何与频率的输入和文献，可选含色散的几何与振动路线。下载 Gaussian 输入后检查片段、路由和计算资源。没有引擎也可以导出方案、结构和文献。
3. 想复算冻结几何相互作用能，可配置 PySCF 后选 PBE0 / def2-SVP。核对两个片段分别为 1,2,3 和 4,5,6，确认均为中性单重态，再勾选本次授权。工作台按原始几何分别计算整个体系、各片段及带虚基函数的各片段。HF / STO-3G 只作教学对照。
4. 在“结果图谱”核对 SCF、单位、片段能量、反平衡校正和警告。相互作用能采用整体能量减去冻结片段能量和。它不含形变、热力学和溶剂贡献，不能作为结合自由能。PBE0 路线未加入色散校正，基组有限，需独立收敛与方法验证。
5. 在“文献与导出”按一套分区筛选、勾选并保存，再导出 ZIP。完整解压后打开 `report.html`。切换方案会清空本项目此前的输入任务、结果和文献选择，已导出的快照保留。修改体系后重新生成会新建项目。可从历史项目恢复原工作。

## 可输入什么

| 研究对象 | 建议输入 | 输出及边界 |
| --- | --- | --- |
| 仅有研究设想 | 文字体系、角色和方向 | 可比较与导出研究规划。无坐标、未给电子态或不满足方法条件时不能直接运行 |
| 普通分子、离子、自由基、非共价簇 | 单帧 XYZ、SMILES 或 PDB，填电荷与多重度 | 三维预览、结构文件、几何指标和方案。SMILES 的三维结果是待检查的初猜 |
| 反应、过渡态、IRC、构象 | 添加反应物、产物、过渡态或参照等多份几何 | 检查组成、原子映射、电子态和虚频。后续 IRC 等需人工判读的输入不自动串行执行 |
| 电子、光谱、溶剂与热力学 | 几何、相态、溶剂、目标性质 | 方案按条件生成输入。频谱强度、轨道和其他物理量取决于实际日志内容 |
| 金属配位、聚合物、大体系 | 明确配位环境、自旋、链模型、边界或已有坐标 | 可比较建模与验证路径，不默认补全金属参数、磁序或力场 |
| 晶体与表面 | VASP 5+ POSCAR、显式 P1 的 CIF、含晶胞的扩展 XYZ | 合适的非磁性周期体系可生成 CP2K 能量与力输入。需核查晶胞、赝势、截断、k 点和相互作用参照 |
| 生物大分子 | 既有结构或文字描述 | 限常规静态几何和非操作性物化统计。高风险生物、危险化学及功能改造流程不在支持范围内 |

每个项目最多 8 个体系。XYZ 使用 Å，保留第二行注释。片段按原子顺序从 1 计数，不重复且覆盖全部原子。单帧结构至多 400 万字符、2 万个原子，生成 SMILES 初猜至多 160 个含氢原子。大型结构支持查看和规划，计算模板另有较小的适用范围。PDB 不自动补缺失原子，CIF 不自动展开对称操作。周期测量未计跨胞镜像。见[结构输入与图形说明](molweave/visual/README.md)。

## 聚醚锂配位簇的固定几何初筛

示例采用单个明确定义的气相簇，共 24 个原子，电荷 +1，单重态。用 RDKit 生成配体构象并约束醚氧间距松弛，再将 Li⁺ 放在距三个醚氧各约 2.10 Å 的位置。整个簇尚未优化。请先检查结构，尤其是 Li⁺ 的配位环境。

1. 选择 GFN2-xTB 后可直接导出 XYZ、复算参数 JSON 与说明。该方法使用内置参数化轨道，无需另选 Gaussian 基组。适用于一个已准备的非周期分子或簇，2 至 256 个原子、电荷 −6 至 +6、闭壳层单重态及[支持的元素](molweave/compute/README.md)。不自动加入连续介质。
2. 如需计算，先参照[独立环境安装步骤](molweave/compute/README.md)配置 [tblite](https://tblite.readthedocs.io/en/latest/installation.html) 0.8.0。选择方案和检查配置均不会启动引擎。确认本次运行后，可查看总能量、逐原子梯度与力、部分电荷及收敛记录。力为能量负梯度，单位 Eh/bohr。
3. 将初筛结果用于比较相同组成、电子态与计算条件的候选几何。单个簇的总能不足以确定结合能、配位自由能或离子迁移率。需要更高层级验证时，可按方案比较设置独立参照和 DFT 复核。其他体系须重新判断参数、边界条件和自旋是否适用。

## 外部程序与日志

在启动工作台的终端设置本机环境变量，再启动或重启。程序路径由本机管理员配置，浏览器不能提交路径或命令。状态“已配置”只说明找到了文件，不检查许可证或通过试算。每次执行和在线检索均需单独确认。只应配置可信本地程序。便携版不附带下列引擎或商业授权。

| 变量 | 配置及用途 |
| --- | --- |
| `MOLWEAVE_PYSCF_PYTHON` | 单独安装了 PySCF 的 Python 绝对路径。气相固定几何，限支持的元素、规模和电子态 |
| `MOLWEAVE_XTB_PYTHON` | 单独安装了 tblite 0.8.0 的 Python 绝对路径，使用固定的 GFN2-xTB 单点与原子力程序 |
| `MOLWEAVE_GAUSSIAN_EXE` | 已授权的 Gaussian 命令行程序绝对路径。图形壳使用文件交换。勿把脚本内容或参数放入变量 |
| `MOLWEAVE_CP2K_EXE` | 本机 CP2K 命令行程序绝对路径，无 MPI 启动器前缀 |
| `MOLWEAVE_CP2K_DATA` | CP2K 数据目录，含 BASIS_MOLOPT 与 GTH_POTENTIALS，D3 另需 dftd3.dat。省略时使用程序自身的数据目录 |
| `MOLWEAVE_VMD_EXE` | VMD 可执行文件绝对路径。也可将 ZIP 中同一目录的 XYZ 和 Tcl 脚本一起使用 |
| `MOLWEAVE_PYMOL_PYTHON` | 可导入 PyMOL 的独立 Python 解释器绝对路径，用于无界面光线追踪。不能填 PyMOL 图形程序 |

例如在 Linux/macOS 中，以下可选命令会从软件源安装开放计算依赖。Windows 可将第二行解释器换成 `.venv-pyscf\Scripts\python.exe`，用 PowerShell 的 `$env:MOLWEAVE_PYSCF_PYTHON` 指向该文件的绝对路径。平台可用性见 [PySCF 安装说明](https://pyscf.org/user/install.html)。

```sh
python3.11 -m venv .venv-pyscf
.venv-pyscf/bin/python -m pip install -r molweave/compute/requirements.txt
export MOLWEAVE_PYSCF_PYTHON="$PWD/.venv-pyscf/bin/python"
```

- 也可在“计算与导入”选择体系、程序类型并导入 UTF-8 的 Gaussian 或 CP2K 输出文本，最大 10 MiB。仅解析文本，程序不会运行日志中的内容。日志来自用户指定的关联，须核对方法、原子顺序、几何和参数。状态异常或数据不全时保留记录及限制。
- **旧日志仅作对照**。在 Gaussian 日志导入确认框勾选“仅作外部对照图”，按日志原方法和基组绘制已有的几何、红外、拉曼或电子跃迁等数据。须有正常终止和完整结果，且原子顺序、电荷及自旋多重度与已准备的非周期分子结构相符。同种原子映射仍需人工检查。外部对照独立标记，不能当作方案的计算结果，方案文献也不为该外部方法背书。
- 按照实际数据绘制结果图和表。外部 Cube 文件的单标量场截面需明确轨道振幅或总电子密度，采用 bohr，最多 16 MiB。图形和结构文件保留对应的原始数据及说明。
- **外部渲染**在“计算与导入”的本机软件中展开。VMD 和 PyMOL 渲染输入构型或 SMILES 初猜。PyMOL 仅可附加同一项目、方案、体系最近一次成功 PySCF 记录生成的密度与 HOMO 网格，不传入外部上传的 Cube。正负相位不能解释为正负电荷。无网格时只画结构。已核对原子顺序的非周期日志输出几何另附 VMD 脚本，和相邻的 XYZ 一起使用。
- 单次模拟批次默认上限 300 秒，VMD 和 PyMOL 每个结构 120 秒。较重的任务可下载输入在适合的计算环境运行。引擎隔离工作目录不能代替操作系统级沙箱。

## 题录和 EndNote

### 检索与中文导入

先选方案。内置库只覆盖部分公开论文，可完全离线使用。检索和导入的记录按当前方案保存。**更换方案会重置该方案的题录、核对、选择和计算结果**。如需比较方案，请先导出当前报告或另建项目。

- **在线扩展**会在本机提炼检索词，可编辑词、来源、起止日期和各来源的返回上限。预览显示实际条件和目的地。请检查词中是否有私密体系信息，确认后只发送本次预览的查询。每次修改须重新预览。默认选 [Crossref](https://www.crossref.org/documentation/retrieve-metadata/rest-api/) 和 [Europe PMC](https://europepmc.org/RestfulWebService)，也可以选 [OpenAlex](https://developers.openalex.org/api-reference/works) 和国内期刊专查。
- **国内期刊**入口按目录中的 ISSN 限定 OpenAlex 的期刊范围，和通用 OpenAlex 共用元数据。可用“氢键”等中文词，也可将支持的中文刊名单列为一个词限定刊物。它覆盖的期刊与年份有限，不提供知网、万方或维普的全库访问。单个来源失败时保留其他来源的结果和失败说明。重复命中按 DOI 或保守的书目信息合并，保留来源。检索范围和返回条数均不代表全库覆盖。
- **本地导入**适用于用户有权使用的知网、万方、维普等导出文件。选择文件或粘贴题录，支持 RIS、EndNote Tagged、NoteExpress、RefWorks、BibTeX。每批最多 500 条、200 万字符。检查中文编码与预览。来源、语种和期刊归属是独立字段，中文或国内数据库命中本身不能证明是国内期刊。导入过程不会访问题录内的链接。

### 三种用途分开保存

| 用途 | 选择和规则 | 文件 |
| --- | --- | --- |
| 正式参考文献 | 近两年、方法证据、SCIE 与所选分区同时满足，且已明确勾选 | ZIP 内 `references/` 的 RIS 和 ENW |
| 普通书目 | 从完整题录中另行勾选，可含早年、未分区、非 SCIE、无 DOI 记录 | 独立下载或 ZIP 内 `bibliography/` 的 RIS、ENW 和来源 JSON |
| 待核实候选 | 未通过严格核验的条目，建议另建临时库 | ZIP 内 `candidates/` 的 CSV 与 JSON。完整候选另可单独下载 RIS 或 ENW |

普通书目可筛全部年份、近 1/2/5/10 年或自定义日期。按 JCR Q1–Q4 或中科院大类 1–4 区、未知分区、语种、期刊归属、文献类型和来源组合筛选后，勾选并保存。无 DOI 仍需题名、作者、刊名或载体和年份。导出保留普通书目标识，未自动核准，也不作为 AI 证据。

### 严格核验

以本机日期向前推两个日历年，含起止日。工作台区分方法与基组一致、只覆盖部分步骤、待核实候选。请核对关联理由、体系差异与原始论文。扩大检索期和勾选普通书目不会改变严格资格。

- **JCR JIF** 按数据年份和学科筛 Q1/Q2。[JIF 分区口径](https://supportcenter.clarivate.com/s/article/Journal-Citation-Reports-Quartile-rankings-and-other-metrics?language=en_US) 与 [SCIE 收录](https://clarivate.com/academia-government/blog/journal-citation-reports-2024-simplifying-journal-evaluation/) 分别核查。单有分区或只入选 ESCI 均不足以证明 SCIE。
- **中科院大类** 独立筛 1/2 区。[中科院文献情报中心声明](https://nssc.ac.cn/library/dtxx/202604/t20260409_8183275.html) 指明自 2026 年起停更。只接受不晚于 2025 年的历史表，保留版本标识，不以其他榜单替代。
- 在“本地分区表”按体系导入有权使用的受信 UTF-8 CSV。每次只替换本项目的对应表，重算并清空此前选择。表头为 `journal,issn,year,category,rank,source`，刊名或 ISSN 至少一个，填写数据年、具体学科或大类、区号、可追溯出处。JCR 使用 Q1 到 Q4，中科院使用 1 到 4。可完整追加 `index,index_source,jif` 三列，单独给出索引及出处，JIF 可留空。表格不能补齐缺失的论文方法证据。公开核验和用户受信表的来源分别标明。
- **核对新文章**。打开待核实条目的原文核对表单，人工核对完整题录、稳定 DOI、原文、章节或页码、实际方法与基组以及和方案的差异。填写出处并确认后，报告与 EndNote 标明“用户核对原文”，可撤回，不能替代独立的 SCIE 及分区证据，也不能覆盖已核实的内置论文。选定和导出时会重新检查滚动时间窗。DOI 和已核 PMC 原文入口会在主动点击时联网打开新页。用户录入的来源网址只作为文本保存。
- 已选合格文献导出 UTF-8 的 `references.ris` 与 `references.enw`。在 EndNote 的文件导入窗口分别选 Reference Manager (RIS) 或 [EndNote Import](https://docs.endnote.com/docs/endnote/2025/v1/windows/en/content/08import/creating_a_taggedenimprtfl.htm) 筛选器，字符集选 UTF-8。同一组题录任选一种格式，避免重复导入。若无合格选择，报告说明缺口并省略正式题录文件。

## 可选 AI 解读

选择方案后可打开解读面板。未配置时显示 [DeepSeek 官方接口](https://api-docs.deepseek.com/) 和 `deepseek-flash`，无需设置环境变量。预览在本机生成。请核对完整目标地址、模型和消息，使用专属的单次密钥，另行勾选后才会发送。第三方可能留存数据并收费。

默认只发送方案字段和少量匹配的已核内置证据摘要。附带体系名称与方向简述须主动开启并重新预览。结构正文、坐标、日志、导入题录和分区表不进入消息。单次密钥、AI 解读和建议不会写入项目与报告。解读可能出错，不能执行计算或添加文献。采用建议词时仍须检查实际查询并单独同意检索。

使用自有兼容服务时，请在后端同时设置 `MOLWEAVE_AI_BASE_URL` 与 `MOLWEAVE_AI_MODEL`，需要时由管理员配置 `MOLWEAVE_AI_API_KEY`。仅接受本机回环 HTTP 或 HTTPS。**自定义端点仅填写该服务的专用密钥。** 工作台不会从不完整的自定义配置回退至官方服务。请勿将密钥写入项目、URL 或仓库。本机兼容服务也可能转发数据，详见[协议与隐私说明](molweave/assistant/README.md)。

## 本地数据与回滚

默认目录为用户主目录下的 `.molweave`，可通过 `MOLWEAVE_HOME` 指向独立可写目录。启动器会独占此本地数据目录，即使自动分配了不同端口，重复启动也会提示并退出。可在多个浏览器标签页访问同一个服务的本机地址。需要另开独立实例时，先设置不同的 `MOLWEAVE_HOME`。服务退出或异常终止后可直接重启，无须删除锁文件。若旧进程仍在运行，请先在原窗口按 Ctrl+C 停止。便携版 `--check` 自检可单独运行。请勿将数据目录放在网络共享盘或由多台机器同步写入。

项目按编号隔离，单项目生成文件上限 500 个或 256 MiB，导出快照另存于项目的 `exports`。使用本机账户权限保护数据，不要在共享、不可信主机上运行，也不要把端口转发到公网。

ZIP 含 `report.html`、`report.md`、原始输入、可用的结构与计算文件、图文和数据表、所选证据、`metadata/project.json`、`manifest.json`、`SHA256SUMS`、`LICENSE` 和 `NOTICE`。完整解压后可用 `sha256sum -c SHA256SUMS` 检查。检索与导入记录、候选题录、原始日志、结构及出处可能包含私人信息，分享前请检查。报告快照用于阅读和复核，不能替代整个数据目录的备份。

升级前停止服务，备份数据目录，保留原程序。新版本解压到新目录。回滚时停止新服务，使用原程序和升级前备份的副本。Git 用户可用 `git worktree add --detach ../molweave-previous <提交号>` 恢复指定版本，在独立数据目录启动。不要直接覆盖工作中的项目或运行中的目录。

## 从 Git 工作树开发

Python 3.11 或 3.12。从仓库根目录运行，安装依赖时需联网或已有本地软件源。Windows 使用 `.venv\Scripts\python.exe` 替换下方解释器。

```sh
python3.11 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
.venv/bin/python -m molweave --port 0 --open
.venv/bin/python -m pytest -q
```

共享环境也可用 `uv venv --python 3.11` 和 `uv pip install -r requirements-dev.txt`。默认测试不会启动真实模拟器。要复测聚醚锂，请配置独立的 tblite 环境与 `MOLWEAVE_XTB_PYTHON`，再设置 `MOLWEAVE_TEST_XTB=1`。可在专用测试终端配置本机引擎并显式设置 `MOLWEAVE_TEST_PYSCF=1` 运行真实水分子和水二聚体回归。在此基础上配置 PyMOL 并设置 `MOLWEAVE_TEST_PYMOL=1`，可复测水二聚体结构、总电子密度和 HOMO 的两视角渲染。设置 `MOLWEAVE_TEST_G09_LOGS` 指向自备的 [Gaussian 公开回归样本目录](molweave/compute/README.md) 可测试旧日志对照绘图。其他验证说明见相应模块。接口、可选字段、分区及授权规则见 Git 仓库的 `contract.md`。打包工具按 HEAD 提取允许发布的文件，可在仓库根目录执行 `python packaging/bundle.py fetch` 获取依赖，随后执行 `python packaging/bundle.py build`，输出位于 `dist/bundles`。
