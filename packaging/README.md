# 机理谱发行包

[MolWeave 机理谱](https://github.com/JuuWaii/molweave) 自有代码及文档使用非商业署名许可。下载、使用、修改、分发均需保留来源、版权说明、[LICENSE](../LICENSE) 和 [NOTICE](../NOTICE)，商用须事先另获书面授权。第三方组件单独适用其各自的[许可与说明](THIRD_PARTY.md)。

每份软件包的根目录都保留 [CITATION.cff](../CITATION.cff)。在工作台点击“引用本软件”即可复制中英文署名，或下载 CFF、RIS、EndNote 文本（ENW）与 BibTeX。无需创建项目或联网。软件引文使用当前运行的版本，和项目的论文、方法依据与期刊分区分开。

## 首页、手册与离线查阅

便携包和源码包都保留 [中文首页](../README.md)、[完整用户手册](../MANUAL.md)、[AI 助手入口](../README_AI.md) 和 [AI 复核手册](../AI_MANUAL.md)。三张工作台实图在 `docs/`。打包程序用包内文件逐条核对本地链接、手册章节与许可。后续功能细节放进对应手册，首页只保留起步路径和索引。

## 怎么使用

完整解压到可写的新目录，先读包内 `START-HERE.txt`。便携版含 CPython 3.11.18、离线依赖和全部本地前端，无需自行安装 Python、Node 或计算软件。

| 目标 | 入口与条件 |
|---|---|
| Windows x64 | 双击 `Start-MolWeave.cmd`。需系统已有 [Microsoft Visual C++ v14 x64 运行库](https://learn.microsoft.com/cpp/windows/latest-supported-vc-redist)，缺少时先从微软安装。 |
| Linux x86_64、ARM64 | 在解压目录运行 `sh start.sh`，需 glibc 2.28 及以上和发行版基础运行库。 |
| macOS Apple 芯片 | 打开 `Start-MolWeave.command`，也可运行 `sh start.sh`。 |
| 应用源码 ZIP | 需 64 位 CPython 3.11 或 3.12，含 venv 和 ensurepip。先运行 `Install-Online.cmd` 或 `sh install-online.sh`。确认联网后从 PyPI 下载已锁定的原始 wheel，在当前目录独立安装。 |

无参启动自动选用空闲回环端口，桌面会话尝试打开默认浏览器。终端显示实际 URL，按 Ctrl+C 退出。无图形 Linux 或未转发图形界面的 SSH 会话可从终端启动。显式参数原样转发。`--no-browser` 默认 8765，`--port 0 --no-browser` 自动分配端口。`--version`、`--check` 不启动服务。`--check` 会核对包内文件、频率分析所需的线性代数、标准与精细松弛方案、水二聚体距离预览、乙腈 ALPB 配对方案、文献选页、本机刊名匹配、OpenAlex 查刊预览、三源单刊 ISSN 参数、多轮汇总和本机筛读模块的接口标记，以及四种软件引文。它只使用本地示例，无需联网或安装 xTB。外部计算、渲染和在线功能仍需另行授权。

## 可选安装 tblite 0.8.0

仅四个便携版提供助手。无需进入项目、填写密钥或使用管理员权限。普通启动、`--check` 和助手 `--status` 都不会下载依赖或试跑模拟。Web 无安装接口。建议保留约 1 GiB 临时空间。

1. 在本机可写的解压目录打开 Windows 的 `Setup-xTB.cmd`、Mac 的 `Setup-xTB.command`，或在 Linux / Mac 执行 `sh setup-xtb.sh`。输入 `INSTALL` 批准下载、安装和导入自检，空回车取消。已安装时优先复用。来源和上游条件见 [第三方说明](THIRD_PARTY.md)。macOS 需 15 以上版本。
2. 输入 `ENABLE` 单独启用环境。也可回车维持旧设置，稍后重开助手再启用。重启当前目录工作台后，单点、气相与 ALPB 配对、多介质对照、多帧比较、轨迹选帧、片段距离采样、标准与精细松弛、谐振频率核验仍需逐次授权。这些任务使用同一独立环境，无需另装频率分析工具。外部变量 `MOLWEAVE_XTB_PYTHON` 优先，设置后助手不会覆盖它。源码版继续使用该变量指向用户另备的独立 Python 绝对路径。
3. 输入 `DISABLE` 停用助手管理的环境。输入 `REPAIR` 授权重新安装到新目录，成功后仍需另行启用。失败可原地重试。新环境通过完整性和导入检查后才原子更新选择记录。旧环境不会随安装删除。前缀位于解压目录的 `.molweave-xtb/` 中，不可移动。移动或升级后请在新目录重新安装。请勿重新打包本地环境。
4. 终端可在助手文件名后加 `--status` 查询已安装、启用和外部覆盖状态，或用 `--python` 读取已启用助手环境的解释器路径。`--install`、`--enable`、`--disable`、`--repair` 仅限定可选择的动作，均仍需输入对应大写指令。

普通启动会在本机核对安装位置、依赖锁、解释器和 tblite 关键文件。若接口文件或原生扩展丢失，工作台仍可离线启动。请用助手运行 `REPAIR` 再单独启用。旧版安装记录没有绑定文件哈希，只能检查其是否存在。此项自检不覆盖全部动态库。

### 导出 Gaussian 09 和 VMD 文件

选择丁烷并完成 RDKit 筛查即可试用。在“结果图谱”点“Gaussian 09 / VMD”，选择代表 2、1，预览并下载。便携包无需外部引擎即可导出和核对，`--check` 不探测商业程序。`representatives.xyz` 的 VMD 帧号从 0 起。每份 `single.gjf` 需用户在获授权环境单独运行。回读时按原运行与相同的代表顺序重新预览，选择完整输出并手动确认。只保留本机核对字段和摘要，不提供外部执行或真实性认证。

### 离线核对代表构象

选择丁烷示例，完成 RDKit 筛查后，在“结果图谱”选择该次运行的“PBE0 复算”，依次选代表 2、1。所有便携包均可核对和下载同一组选定构型的 XYZ 与 JSON，也能回读带记录的批次。`--check` 检查此路径所需模块和独立工作脚本，不会启动量化计算。需要实算时，由管理员将 `MOLWEAVE_PYSCF_PYTHON` 指向装有 PySCF 2.15.0 的独立解释器绝对路径并重启。每批仍需本人明确确认。用于测试的丁烷原始样例只放入源码包。

### 离线核对题名

0.32 起，`--check` 在本机以合成题名核对 `MoS₂`、`CO` 与 `Co` 的词界和来源限制。工作台中可选“水二聚体”的“含色散的几何与振动”，在“一般文库”打开“题名初筛”。筛选无需模型或密钥。只有另行手选可核对的未核在线候选并逐次预览确认，才会把这些题名交给所示服务。

### 对照气相与一种隐式溶剂

选择“聚醚锂与乙腈溶剂对照”示例，选用 GFN2-xTB 的 ALPB 配对方案。在本机检查预览中的乙腈、总电荷、构型和两次单点预算。修改溶剂时请在项目中明确指定一种支持的介质，重新选方案并核对预览，不能用普通气相单点替代配对。

授权后依次计算该构型的气相与 ALPB 单点。仅两项均成功时比较能量、原子力和部分电荷。能量差按 ALPB 减气相计算，限于当前模型和构型，不能直接当作实验溶剂化自由能、结合能或溶解度。

在相同方案下，“多介质对照”可单独选择 2–8 个不同介质，另行预览和授权。气相只算一次，整批 3–9 个单点共用 600 秒。无引擎可下载输入，移除引擎后仍能重开已有项目，核对批号和切换参照。单批 ZIP 按所选参照导出，项目报告始终以气相为参照。

同版本源码 ZIP 在 `tests/compute/evidence/xtb-alpb/` 保留这组聚醚锂示例的气相和乙腈 ALPB 输入、原始输出与运行日志，共六份文件。复核时先检查两份输入的原子顺序、坐标和电荷，再按各自的介质设置核对结果。

### 预览两个片段之间的距离

选择“水二聚体距离序列”示例和 GFN2-xTB，用第 1、4 号氧原子作为锚点，先在本机预览从 2.6 到 3.8 Å 的 7 帧。第一个片段固定，第二个片段沿两个锚点的原始连线整体平移。换用自己的 XYZ 时，请明确指定两个完整片段，确认分组没有切断共价键，逐帧核查原子位置后再授权计算。预览本身无需安装引擎。

仅在各帧均成功时比较固定构型的相对总电子能。采样中能量最低的一帧不能单独确定平衡距离、结合能或势垒。选帧后另行授权松弛会解除刚性距离条件。

同版本源码 ZIP 的 `tests/compute/evidence/xtb-gfn2/distance/` 保存了 2.6、3.2、3.8 Å 三个距离的输入、原始输出和日志。复核时请先比对锚点和距离，再比对帧号与能量。启动自检和发行实测采用 2.6、2.9、3.2 Å。

### 从已有松弛记录开始

线性二氧化碳示例可用于练习精修。先用默认标准级别松弛，选择已收敛的那条记录，核对末态和预算后再确认精修。标准松弛默认 80 步，精细松弛默认 200 步、上限 240 步，仅适用于符合条件的 2–32 原子体系。精修保留原结果。旧版合格的标准记录仍可选，未收敛的结果和精细松弛记录不能再作为续算起点。

在结果中选择已收敛的 GFN2-xTB 松弛记录，核对来源结构、步长和求值次数，再单独授权频率核验。可先用四水合锂离子示例练习。主项目 ZIP 保留原始梯度、分析表和模式方向。每个振型的图、XYZ 和 VMD 脚本按需另行下载。正负位移只生成待确认的草稿。低频、负频和两组步长下的结果差异需要结合方法局限解释，不能单独证明结构是极小值或过渡态。

### 查阅示例数据和文献

完整的计算回归数据和复算说明在同版本源码 ZIP 的 `tests/compute/evidence/` 下，便携版可直接使用内置示例。在线检索默认第 1 页，可指定第 1–10 页，每页每源最多 50 条。选中 Europe PMC 时只能请求第 1 页。复用本项目当前方案的历史条件只填入表单，翻页后须重新预览和授权。DOI 补录和离线推荐不分页。

精确检索单个 ISSN 时请保留主题词，来源可选通用 Crossref、DOAJ、OpenAlex 中的一项或多项。用“按刊名找 ISSN”先查本机目录，联网查刊与检索文章分别授权。通用 OpenAlex 在指定 ISSN 时仅收主来源为期刊且明确列出该号的论文和综述。刊号可写成 8 位或在中间加短横，末位可以是 X。请预览规范刊号和检索目标。系统只接收返回数据能核对该刊号的记录，不自动扩展到同刊的另一个 ISSN。命中刊号不能证明 SCIE 收录或分区。

### 离线题录交换

0.12 起，`--check` 在本机核对闰年二月及国内三入口预览。打开边界候选时上游参数应与默认相同。该自检不请求任何文献来源。

0.36 起，`--check` 在同一晶体硅示例上核对[七点体积扫描](../MANUAL.md#cp2k-体积扫描)，检查 100% 输入与基准单点、体积比的立方根和不随体积跳变的整数 k 网格。便携包包含输入生成、离线复核与报告组件。此检查不启动 CP2K，不验证本机引擎配置。

0.27 起，`--check` 比对[晶体硅 k 点三档](../MANUAL.md#cp2k-k-点采样敏感性)与四点基准输入，核对只有作业名与指定网格变化。无需 CP2K。跨机复核用原生结果 ZIP，不能混用两类实验。

0.26 起，`--check` 还会在本机解析[虚构的期刊引用练习](../MANUAL.md#导入期刊引用文本)，核对保留的原编号、署名缺项和跳过条数。便携版不需要联网或安装引文管理软件。

0.11 起，`--check` 使用随包中英文示例核对 CSL-JSON 读写。无需 Pandoc、Zotero 或外部 Schema 依赖。可在“文献与导出”导入本地题录。严格文献、普通书目、待核候选分别保存为 `references.csl.json`、`bibliography.csl.json`、`candidates.csl.json`，无有效题录的组不生成下载文件。[使用说明](../MANUAL.md#用-csl-json-离线写作)

## 从已验收的提交生成候选资产

[GitHub Actions 工作流](../.github/workflows/ci.yml) 仅申请 `contents: read`。使用 [GitHub 托管运行器](https://docs.github.com/en/actions/reference/runners/github-hosted-runners) 和[完整提交 SHA 固定的 Actions](https://docs.github.com/en/actions/reference/security/secure-use)。没有发布步骤、定时任务、自托管 runner 或个人凭据。

1. 推送 main、普通 PR 和手动运行均执行 Linux Python 3.11 / 3.12 回归、Ruff、Node 组件测试。通过后默认四个平台并行构建（Apple 芯片使用 macos-26），逐包校验，核对同版本软件引文及离线 ALPB 预览，真实解压并调用 `tests/ci/check_portable.py` 与 `tests/release/native.py`。Linux x86_64 另生成应用源码 ZIP。普通 PR 和 push 不上传制品，不安装可选引擎。
2. 在 Actions 选择此工作流，点击 Run workflow。选择已验收的分支或标签，在 `commit` 输入该 ref 指向的完整小写 40 位 SHA。手动运行才会保留 `checked-<SHA>-<平台>` 中间制品七天。若 SHA 不匹配，请核对目标，流程不会切换到输入值指定的其他代码。
3. 保持默认的 `xtb` 勾选。四个独立任务使用本次运行的 ZIP，直接操作解压后的安装助手，验证拒绝、单独启用、复用、停用、损坏恢复和重启。随后使用该解释器，保留单点、XYZ 和 RDKit 批次及失败帧测试。对聚醚锂的已存轨迹按原帧 3、1、2 比较几何与单点能，重启后复核导出和松弛起点。在同一构型上分别实算气相与 ALPB 配对，核对能量差、原子力、来源和重启结果。对水二聚体距离序列，检查实际锚间距、能量比较和重启回放。0.52 起另用三点多介质对照检验停用引擎后的核验和参照切换。带电聚醚锂示例另外验证几何松弛收敛、步数用尽、力、轨迹、结果导出和历史重开。在四个平台分别用四水合锂离子和线性二氧化碳的已收敛记录核验谐振频率。再对二氧化碳从标准末态精修、重算频率，停用引擎后检查两代轨迹、原始梯度、来源、振型、导出与报告。文献选页与单刊 ISSN 只在本机验证预览、边界和授权。Linux x86_64 另用包内 Python、应用和前端运行无头 Chrome，串行执行默认、扩展、谐振频率、精修与选页、距离采样与单刊检索、ALPB 配对与软件引用、多介质对照（`MW_WEB_SOLVENTS=1`）、同位素重算（`MW_WEB_ISOTOPES=1`）、带原始总偶极的红外棒谱与无引擎重开（`MW_WEB_INFRARED=1`）、读取合成 Gaussian 09 振型（`MW_WEB_G09_MODES=1`）、两列曲线与 G09 及 xTB 双步长棒谱手动对照（`MW_WEB_IR_COMPARE=1`）、按实际状态找工具与定位（`MW_WEB_TOOL_FINDER=1`）、OpenAlex 单次授权、多帧 XYZ 测量、追溯清单、差分电子密度缺引擎指引等工作流，使用临时测试目录和模拟的在线响应。OpenAlex 测试只使用显式假值，覆盖切换访问方式、拒绝、限流和本次密钥清除，不接入实际账户。该任务必须拿到同次构建的源码包，启动浏览器前核对源码提交、应用、实际执行的测试脚本和夹具。单独在本机测便携包时也可将配套源码包放入同一目录，启用这组核对。每个平台在全部实测成功后才写出 `tested-<SHA>-<平台>` 中间制品，保存七天，仅含提交、目标、ZIP 文件名和实测前后一致的 SHA-256。失败时可仅重跑失败任务。取消勾选只生成诊断包，跳过实算和最终汇总。
4. 全部通过后在制品列表下载 `MolWeave-<SHA>`，保留十四天。内含五个 ZIP、各自的 `.zip.sha256`、`SHA256SUMS`、`RELEASE.json`、`LICENSE`、`NOTICE` 和 `CITATION.cff`。汇总时重读目标 Git 树，校验所有应用字节、内嵌提交、版本、架构、启动器和许可。四份实测记录必须与待汇总的四个便携 ZIP 逐一匹配。如重新构建后校验值改变，应对新 ZIP 重跑实测。正式发布由负责人逐次核对后手动操作，下载页也要标明原项目。SHA-256 仅用于校验完整性，制品未签名、未公证。

**托管 macOS 无法排队时**　仅手动运行可勾选 `local_macos`，默认关闭。启用后仅构建 Linux x86_64、Linux ARM64 和 Windows x64，源码 ZIP 随 Linux x86_64 生成。保留 `xtb` 才会在这三台原生运行器上实算并生成各自的回执。此模式始终跳过云端汇总，无四平台成功记录。push 与 PR 不受影响。

使用完全相同的提交在 Apple 芯片 Mac 上单独构建 `macos-arm64`，按下节在本机对这份 ZIP 运行 `tests/ci/check_portable.py`、`tests/release/native.py` 和 `tests/ci/xtb.py … --receipt`。最后在本机用 `packaging/release.py --commit <SHA> --collect <包目录> --tested <记录目录>` 复核五份 ZIP、各自摘要和四份真实的测试回执。缺少任一项时不可作为完整的实测交付。请标明各平台的实际构建与测试来源。

### Python 回归的并行核对

第 83 个浏览器场景 `MW_WEB_LI_PAIR=1` 复用同一组离线夹具，覆盖逐份授权、同号核对、交换 A/B、双图和下载。改变几何的算术测试包为人工构造，未运行求解器，不能当作实算结果。保留原有单包流程。

第 103 项 `MW_WEB_SIBLING_AXIS=1` 使用同一合成工厂，核对同源模型几何量和电子能的交互与交付。运行时包含 `sibling-geometry.js`、测量模块与矢量图模块。启动自检核对有向高度符号和界面资源。题名初筛的 320px 长词菜单回归继续由 `MW_WEB_FOCUS_SCREEN=1` 检查。

第 119 项 `MW_WEB_PATH_DESCENT=1` 紧随路径预算。测试核对两侧落点，默认用明确标注的合成计算响应。显式配置测试用独立 tblite 后可用甲酸走三次独立授权和原件下载。运行包沿用路径和精细松弛工作进程，保留第 95 项专用浏览器设置。

第 120 项 `MW_WEB_PATH_REPLAY=1` 紧随两侧松弛。运行包收录接收、数值重放、绘图模块和本地页面，不含外来报告或浏览器夹具。CI 用真实引擎生成一份新报告，再由没有该引擎的独立服务从原始 ZIP 核对。未显式配置测试引擎时，合成响应只能用于界面测试。

第 127 项 `MW_WEB_REFERENCE_UPDATES=1` 在“文献与导出”[复查文献更新](../tests/release/README.md#01300--复查文献更新)。运行时保留 `molweave/reference_updates.py`、`molweave/literature/updates.py` 和 `web/assets/reference-updates.js`。浏览器夹具与测试只进入源码及 CI 暂存区。

第 126 项 `MW_WEB_PATH_MATCH=1` 在同一份末态频率原件上[重看一份或两份三点报告](../tests/release/README.md#01290--重看三点结果)。运行时须含 `molweave/_path_upload.py`、`path_match{,_audit,_report}.py` 及 `web/assets/path-match{,-data,-view}.js`。复用已有三点输入、报告模板和核验模块。测试生成器仅用于开发与 CI，接收端不要求安装计算引擎。

第 125 项 `MW_WEB_PATH_G09=1` 使用原三点交接生成的 GJF 与合成日志，验证[本机回读与下载](../tests/release/README.md#01280--核对-gaussian-09-三点日志)。运行时须含 `path_g09.py`、`path_g09_report.py`、`compute/_g09_path.py`、已有的 G09 输入和解析模块、`web/assets/path-energy.js` 与 `path-g09{,-data,-view}.js`。测试专用生成器只放入开发资料与 CI 暂存。此场景不调用 Gaussian。

第 124 项 `MW_WEB_PATH_PBE0=1` 紧接三点交接。运行时须含 `molweave/path_pbe0.py`、`path_pbe0_runner.py`、`path_pbe0_report.py` 和 `web/assets/path-pbe0{,-view,-data}.js`。复用隔离的 `_conformer_worker.py`。便携版不内置 PySCF。CI 的 xTB 环境可生成原件，缺 PySCF 时须验证禁用与模拟交互，不能据此宣称单点实算。可选本地验证见[原件与执行要求](../tests/release/README.md#01270--路径三点本机试算)。

第 123 项 `MW_WEB_PATH_EXCHANGE=1` 紧接末态原件重放。核对两侧松弛、末态频率与三点交接的重复导出以及接收机无引擎交接。应用与源码均须包含 `molweave/path_exchange.py` 和 `web/assets/path-exchange.js`。无需打包 Gaussian 09 或 VMD。

第 122 项 `MW_WEB_END_REPLAY=1` 紧随末态频率。接收端只读核对频率和内含的两侧松弛原包，沿用现有浏览器环境与时限。运行包带本机重放、双侧谱图和已有数学依赖，不需要接收方安装 tblite。

第 121 项 `MW_WEB_PATH_MINIMA=1` 在重放之后，沿用相同的实算环境和超时。仅本机成功且有效的两侧松弛可另行申请末态频率，不在只读 ZIP 接收端启动任务。运行包包含投影及重合核对、服务、离线报告与对应页面。

第 118 项 `MW_WEB_PATH_BUDGET=1` 检查本机路径档位、正丁烷和较大分子的预览、撤销与几何导出。默认不启动求解。运行包包含 `_path_budget.py` 和 `path-budget.js`，示例松弛脚本只随源码。Linux x64 目录选择仍仅第 95 项使用锁定的 Headless Shell。

第 117 项 `MW_WEB_PATH_CURVATURE=1` 从本机已收敛的单峰路径进入，另行授权双步长梯度与两侧能量检查。仅使用随包的频率工作进程与已配置的独立 tblite。原 NEB 与曲率任务、下载许可分开。

第 116 项 `MW_WEB_PATH_NEB=1` 覆盖准备后的本机 GFN2-xTB 能量路径。独立 tblite 解释器只运行随包的 `_neb_worker.py` 和相邻模块。工作台核对记录时无需导入 tblite。无引擎的浏览器夹具仅检验界面和许可，不证明计算通过。

第 115 项 `MW_WEB_PATH_SEED=1` 检查两份 XYZ 或已归档末态的几何初值与下载。运行时包含 `molweave/path_{arc,geometry,report,seed}.py`、`web/assets/path-seed.js` 和 `path-seed-view.js`。离线启动自检用内置甲酸核对直线风险与单键转动，不运行引擎。浏览器测试留在 CI 暂存区。

第 114 项 `MW_WEB_BIB_FILES=1` 在无项目下核对两个文件，含跨格式练习和脱敏清单。发布包收录 `molweave/bib_files.py`、`molweave/bibliography/handoff.py` 和 `web/assets/bib-files.js`。浏览器测试仅在 CI 暂存区运行。

第 113 项 `MW_WEB_BIB_RETURN=1` 从已保存勾选导出并只读回查三种格式。应用包含 `molweave/bib_return.py`、`molweave/bibliography/delivery.py` 与 `web/assets/bib-return.js`。浏览器场景和虚构数据仅暂存用于验证。

第 112 项 `MW_WEB_EUROPE_DOI=1` 用离线合成题录复核逐项校补、单源补录、撤销和冷重启。运行时包含 `molweave/literature/_europe_doi.py` 和 `web/assets/doi-compare.js`，测试服务与场景仅在验证阶段暂存。

第 111 项 `MW_WEB_XTB_REFINEMENT=1` 覆盖 xTB 频率末态上的 PBE0 单点复核。便携包包含 `molweave/xtb_pbe0*.py`、`molweave/compute/_xtb_pbe0.py`、与旧构象复算共用的隔离进程及 `web/assets/xtb-pbe0*.js`。仅验收目录按同版源码再暂存 `tests/compute/xtb_pbe0_fixture.py`。合成日志不作为 PySCF 实算证据。

第 110 项 `MW_WEB_XTB_PAIR=1` 在同一热化学入口复核两份结果、方向和下载。便携包带 `molweave/compute/_rrho_pair.py`、`molweave/xtb_pair*.py` 和 `web/assets/xtb-pair*.js`。测试时从同一提交的源码核对并暂存 `tests/compute/xtb_thermo_pair_fixture.py` 及下列单份夹具，两者都不进用户运行时。

第 109 项 `MW_WEB_XTB_THERMO=1` 验证停用引擎时的气相热化学、诊断和原件重核下载。应用包含 `molweave/compute/_rrho.py`、`molweave/xtb_thermo*.py` 和 `web/assets/xtb-thermo*.js`。合成梯度夹具 `tests/compute/xtb_thermo_fixture.py` 与浏览器场景只从同提交源码核验暂存，不进应用。

第 108 项 `MW_WEB_REFERENCE_DAY=1` 在本机验证跨日、历史起止、草稿、旧确认、报告与重开。便携包提供 `molweave/reference_day.py` 和 `web/assets/reference-day.js`。测试另从同提交源码暂存 `tests/core/reference_day_oracle.py` 和浏览器脚本并逐项核验，仅在测试中读取隔离项目副本。

第 107 项 `MW_WEB_JOURNAL_RETRY=1` 在暂存目录用合成国内期刊页验证同刊换词、历史复核和单次授权。便携包包含 `molweave/journal_retry.py` 与 `web/assets/journal-retry.js`。启动自检检查中英双向和歧义词，浏览器脚本与离线替身仅供测试。

第 106 项 `MW_WEB_METAL_COMPARE=1` 复用同一合成夹具，验证无引擎重开、单份与两方法复核、下载及失效。便携包带离线交付模块和界面，测试脚本与夹具不进用户运行时。

第 105 项 `MW_WEB_METAL_PAIR=1` 用受控合成夹具核对两张独立授权、任务、取消和离线重启。只在 CI 暂存 `tests/compute/metal_fixture.py`。运行时自检只核实六个水、设置与界面，包含独立 worker，不要求安装 PySCF。

第 104 项 `MW_WEB_METAL_STATES=1` 读取内置六水合铁模型与自建 XYZ，核对配位选择、自旋计数与一次性下载。主包保留 `metal-spin.js` 与 `metal_spin*.py`，启动自检验证教学模型、电子数和界面资源。该步骤无需计算引擎。

第 102 项 `MW_WEB_SIBLING_ENERGY=1` 核对同一文字问题补成的不同模型、手选运行与参照，以及重读和导出。只在临时浏览器目录从配套源码校验并暂存 `tests/core/sibling_fixture.py` 合成工厂。便携包自检只做离线单位换算与组件检查，无需求解器或样本。

第 101 项 `MW_WEB_FOCUS_SCREEN=1` 仅使用合成的本机题录和回复。便携包核对 `molweave/focus_screen.py` 与 `web/assets/focus-screen.js`。验收时暂存 `web/tests/focus-screen.cjs`，沿用 `offline_service.py`，不附带真实检索页或用户文库。

第 100 项 `MW_WEB_COMPLETE_MODEL=1` 仅用教学和合成输入。程序包核对 `molweave/complete_model.py` 与 `web/assets/complete-model.js`。`web/tests/complete-model.cjs` 只进入浏览器验收暂存目录。

第 99 项 `MW_WEB_SITE_GRID_COMPARE=1` 使用合成的两份本机八点批次。沿用前一版的固体测试夹具，只在测试目录暂存 `web/tests/site-grid-compare.cjs`。程序包核对 `site_grid_compare.py`、`site_grid_compare_files.py` 和 `web/assets/site-grid-compare.js`，启动自检不读任何项目。

第 98 项 `MW_WEB_PREVIEW_LEAVE=1` 复用原有离线数据。只在验收目录暂存 `web/tests/preview-leave.cjs`、`web/tests/offline_service.py` 和原网格夹具。应用必须含 `web/assets/preview-leave.js`。0.101.0 起启动自检和便携版重开检查都核对该模块。版本取完整数字段，收集文件名形如 `MolWeave-0.101.0-<提交号前12位>-source.zip`。

第 97 项 `MW_WEB_DOI_FILE=1` 的合成材料在 `web/tests/doi-file.cjs` 和 `web/tests/offline_service.py` 内。浏览器暂存须从同一提交的源码包核验并取用两者。运行时只需应用模块 `molweave/literature/doi_file.py` 与 `web/assets/doi-file.js` 等，启动自检不联网。0.100.0 采用完整三位小版本号，CP2K 网格归档与运行版本的双方案矩阵计 6,806 组。

第 95、96 项都要从配套源码包校验 `tests/solid/site_grid_fixture.py` 和它依次读取的 `kpoint_fixture.py`、`grid_fixture.py`。仅在临时验收目录中放入这些文件，核对清单和摘要后才运行浏览器。用户便携包不含测试文件。

第 96 个浏览器场景 `MW_WEB_SITE_GRID_RUN=1` 使用离线测试引擎检查本机授权、轮询、取消与重启核验。保留 `site_grid_local.py`、`site_grid_store.py` 与 `site-grid-run.js`。启动自检不调用求解器。

第 95 个浏览器场景 `MW_WEB_SITE_GRID=1` 使用八个合成单点，无求解器。保留 `site_grid.py`、`site_grid_files.py`、`solid/_site_grid.py` 与 `site-grid.js`。启动自检检查四档参数和资源，不运行外部任务。

第 94 个浏览器场景 `MW_WEB_DOI_FINDER=1` 用合成题录与离线响应核对无 DOI 的 GB18030 导入、两种查询、独立许可、校补和三格式重开。打包保留服务与文献模块下各自的 `doi_finder.py` 和 `doi-finder.js`，启动自检只预览条件。

第 93 个浏览器场景 `MW_WEB_SITE_METHODS=1` 使用两份合成完整报告检查固定 PBE-D3 减 PBE 的方向、角色、原件复核和下载。发行包保留 `site_methods.py` 与 `site-methods.js`。不需要 CP2K。

第 92 个浏览器场景 `MW_WEB_SITE_RECEIVE=1` 用自造单点输出验证双包复核、单报告自选、角色交换与回执。发行包须含 `site_receive.py`、`site_report.py` 和 `site-receive.js`。接收端无需 CP2K。

第 91 个浏览器场景 `MW_WEB_SITE_ENERGY=1` 用合成 CP2K 回显核对固定晶胞 A/B 能量、共有基底和两份冻结客体，不增加求解器要求。`--check` 从示例生成五份真实输入并核对晶胞和采样。

第 90 个浏览器场景 `MW_WEB_CHEMICAL_HITS=1` 核对 CO、Co、晶面、多来源与原位置筛选。`--check` 使用合成题名检查大小写、计量与构词边界。

第 89 个浏览器场景 `MW_WEB_BYLINE_REVIEW=1` 用合成 Crossref 响应核对署名缺项、保留原件、校补普通书目和三种下载。`--check` 离线核对丢弃的原始位置与可见署名。

第 88 个浏览器场景 `MW_WEB_SURFACE_PLAN=1` 核对锐钛矿与水、Pt(111) 与 CO 的周期方案、缺项、中英检索预览和报告。`--check` 增加两组纯文字规划，检查未带入坐标、未生成计算许可及公开检索词。

第 87 个浏览器场景 `MW_WEB_FIRST_PROJECT=1` 核对初始示例、纯文字草稿、选择方案前的限制，以及文件工具的键盘定位。定位不授权读取、计算或联网。 运行 `--check` 时，工作台还会以水与乙醇的名称和研究问题在内存重建规划，检查无结构时不会沿用示例或生成可直接执行的作业。

第 86 个浏览器场景 `MW_WEB_NEUTRAL_CP=1` 从水与乙醇走到三套 XYZ、输入和单独授权。无须安装 PySCF。`--check` 离线重建双中性片段五点任务，检查工作进程与界面模块已随包提供。真实五点计算只在用户配置本机 PySCF 2.15.0 且逐次确认后启动。

第 85 个浏览器场景 `MW_WEB_ASSEMBLY=1` 用两份本机 XYZ 检查双片段摆放、模型包和草稿交接。`--check` 直接核对水例方向、分片和最近接触。应用包须含 `assembly.py`、`assembly_geometry.py` 和 `web/assets/assembly.js`。无需引擎或网络。

第 84 个浏览器场景 `MW_WEB_PUBCHEM=1` 只在本机测试服务替换上游为合成数据。验证查找、确认获取模型、结构 ZIP、带入与后续操作。启动自检仅核对离线请求预览，应用包不附第三方结构样本。

第 82 个浏览器场景 `MW_WEB_LI_RECEIVE=1` 在无 PySCF 条件下复核换基组独立结果并导出。复用现有教学小簇读数生成的测试包，测试脚本和离线读数仅在源码及测试暂存区使用。便携包内只保留接收模块和几何自检。

单锂换基组复算使用已有可选 PySCF 环境，安装包不内置求解器。启动自检只核对教学输入、两档共 10 个任务及前端入口。第 81 个浏览器场景 `MW_WEB_LI_BASIS=1` 沿用原有打包浏览器任务和单项 360 秒上限。默认不在持续集成启动本项的 PySCF 复算。真实教学小簇可由测试者另行指定 `MW_WEB_PYSCF_PYTHON`。

Linux 两个 Python 环境各自运行 `python -B tests/ci/regression.py`。先以 pytest 收集全套用例，再以从 0.19.0 开始的每个归档版本、所有不晚于它的运行版本、PBE 和 PBE-D3 两个方案独立计算应有的四点结果回读组合。0.130.0 共 12,656 项，包含 0.129.0 的 12,432 项。两个完整回归任务各限 180 分钟。Linux x64 的 xtb 实包任务总上限为 65 分钟，各浏览器场景仍限 360 秒，原生包和收集时限不变。GitHub Linux x64 用 `tests/ci/node_modules/.bin/playwright install chromium --only-shell` 将锁定版本安装到任务临时目录。只有第 95 项 `MW_WEB_SITE_GRID` 的目录选择使用该 Shell，其余场景保留系统 Chrome，不将浏览器装进交付包。其余用例保持一个完整分组。进程数按可用 CPU 限制，最多四个，回读分成两个或三个等量组，使用独立用户目录、临时区和缓存。用例过多时仍全部执行。

逐个核实收集、分配、执行和回执。缺失、重复、回读跳过或子进程异常都会让任务失败。最后一行列出实际通过与正常跳过数，耗时包含收集和并行等待。常规本机命令 `python -B -m pytest -q` 不受影响。用 `python -B -m pytest -q tests/ci/test_regression.py` 可单独核对调度和失败路径。

## 本地构建和复核

在仓库根目录使用 Python 3.11。示例采用 POSIX shell。打包本身仅用标准库和只读 Git 命令，测试依赖见根目录 `requirements-dev.txt`。

```sh
python -B -m pytest tests/platform tests/ci -q
python -IB packaging/bundle.py fetch
python -IB packaging/bundle.py build --preview
# 确认 HEAD 已完整提交，再从同一提交离线构建
python -IB packaging/bundle.py build
python -IB packaging/bundle.py verify dist/bundles/*.zip
# 仅限可信、与本机架构匹配的 ZIP
python -IB tests/ci/check_portable.py dist/bundles "$(git rev-parse HEAD)"
python -IB tests/release/native.py dist/bundles --commit "$(git rev-parse HEAD)"
```

- `fetch` 只补齐缺失的公开输入，缓存到 `.local/pack/cache/`，遇到哈希错误立即停止。输入齐备后可断网。`fetch` 和 `build` 均可重复加 `--target`，目标为 `windows-x64`、`linux-x86_64`、`linux-arm64`、`macos-arm64`、`source`。
- `build --preview` 读工作树，写入 `.local/pack/preview/` 并标记 PREVIEW。正式构建按应用版本、提交和平台输出到 `dist/bundles/`。如需本地汇总，将本次的五对 ZIP 和校验文件复制到**单独的空目录**，执行 `python -IB packaging/release.py --commit "$(git rev-parse HEAD)" --collect 该目录`。禁止混用历史产物。
- 本地汇总默认仅校验文件。要复核四个平台的实测记录，在上述命令末尾加 `--tested 记录目录`，目录内只放四份 `平台名.json`。Actions 汇总必做这项检查。可用 `python -IB -X utf8 tests/ci/xtb.py 包目录 --commit "$(git rev-parse HEAD)" --receipt 新记录目录` 在本机重新实测并生成该平台记录。执行这条测试命令即授权在临时目录中联网安装、启用并实算，测试结束删除临时安装。仅对已核验的可信包使用。
- `tests/platform/smoke.py 解压目录/MolWeave` 还可验证已安装的源码版。检查水二聚体、晶体硅、四帧轨迹、输入文件、图片及报告。需要额外验证 xTB 时，给原生回归命令添加 `--xtb-python 已安装tblite的独立解释器绝对路径`，仅对可信包使用。可选引擎不会进入 ZIP。

## 维护锁和发布边界

- 从 0.78 起，PyMOL 体数据交接随包附带 `molweave/mrc_handoff.py`、`molweave/visual/mrc.py` 和 `web/assets/mrc-handoff.js`。`start.py --check` 以 9 × 7 × 5 教学样点检查格式、阈值与先关闭归一化的命令顺序，不启动 PyMOL。
- 从 0.77 起，完整报告收件工具随包附带 `molweave/report_check.py`、`molweave/_report_zip.py` 和 `web/assets/report-check.js`。安装自检核对入口及版本，原生验证复读当前服务生成的完整报告。无需额外依赖或求解器。
- 从 0.76 起，应用和源码均含 `molweave/study_routes.mjs` 与 `web/assets/study-routes.js`。前者只含独立路线、练习编号和通用 Markdown 生成器。自检核对版本和导出，原生回归核查两份本机资源的字节。练习册独立提供，应用不捆绑或在线加载课件。

- 版本取自 `molweave/__init__.py`。构建与核验均按仓库固定的 CFF 1.2.0 字段布局检查软件版本、作者、仓库地址和许可链接。更新版本时同步修改根 `CITATION.cff`，汇总与包内各保留同一提交的原件。应用源码 ZIP 另保留同一快照的测试、样例证据、打包工具和工作流。便携版不含开发测试树。前端随包分发 `web/index.html` 和 `web/assets/`。校验必需模块、说明、工作进程、离线题录证据及前端本地引用。新增文件类型或数据路径时同步审查 `bundle.py` 的 `selected`、`check_resources` 和 `REQUIRED`。文献方法和分区有效性由文献模块验证。
- 应用依赖变化时用 uv 和公网执行 `python -IB packaging/lock.py`，检查 `lock.json` 中每个平台的 PyPI 文件、哈希与 Python 发行清单。运行时和同标签源归档的固定来源见 [第三方说明](THIRD_PARTY.md)。更新轮子时重新审查授权、原生依赖及 `wheels.py` 的组件范围。特别检查 PE 依赖名、ELF 的 DT_NEEDED 和 Mach-O 动态库。未经复核不要替换 Windows 别名或更改签名二进制。
- `tests/ci/test-*.txt` 针对 Ubuntu x64，用 uv 从 `requirements-dev.txt` 解析对应 Python 版本的 wheel 后，仅保留平台匹配的 PyPI SHA-256。测试检查锁与应用一致。Linux x64 和 macOS 15+ ARM64 从 `tests/ci/xtb-*.txt` 读取原始 PyPI wheel 地址和哈希。Windows x64 和 Linux ARM64 使用 [micromamba](https://mamba.readthedocs.io/en/latest/user_guide/micromamba.html) 2.10.0-1 的固定哈希及 conda-forge 显式清单，Python 3.11、tblite-python 0.8.0 和 OpenBLAS，未使用默认频道。更新时为两个平台各自重新解析并复核每个包的 SHA-256。测试环境用后清除。
- 0.46 起核对实包 `search-source.js` 和同一页的查文等待预算，拒绝多源延长和未授权请求。Linux x64 的 `MW_WEB_SOURCE_RECOVERY=1` 门禁用合成响应检查按原入口补查、重新确认、历史和原有选集，不连接公开索引。

- 0.48 起检查实包 `periodic-neighbors.js`、`periodic-map.js` 和只读复核、枚举及归档模块。内置晶体硅 PBE 和 PBE-D3 均无须 CP2K。检查半径 2.3、2.5、4 Å 下 0、4、16 个镜像，核对晶胞、静态 SVG、局域 XYZ、校验清单及过期预览。Linux x64 实包浏览器增加 `MW_WEB_PERIODIC_NEIGHBORS=1` 门禁。
- 0.49 起核对 `force-view.js` 与 `force-map.js`。启用 xTB 的原生验收用聚醚锂单点核对 24 个坐标、72 个力分量的负梯度符号与受力包，撤去引擎并重启后复核同一条结果。Linux x64 浏览器另跑 `MW_WEB_FORCE_VIEW=1`。CP2K 的离线模拟测试不代表实机执行。

- 0.47 起核对实包 `frame-geometry.js`、几何读数与导出模块。水二聚体移除 xTB 重启后，用已核单点量 O1–O4 距离，核对原帧 2、4 的 2.98 和 3.22 Å、含等号的近邻统计与成员变化、SVG 及全轴 ZIP。Linux x64 实包浏览器增加 `MW_WEB_FRAME_GEOMETRY=1`，原有门禁照常执行。

- 0.45 起核对实包 `frame-energy.js` 与无引擎空态。指定 xTB 后，从同一条水二聚体轨迹另建第 4、2 帧两个同名项目，各自完成单点。重启移除引擎后，核对原始运行、相对能和 ZIP，拒绝坐标相同的另一条轨迹。Linux x64 实包浏览器另跑 `MW_WEB_FRAME_ENERGY=1`，保留原有构型组与原帧建项门禁。

- 0.44 起核对实包 `frame-project.js`、原构型与带映射轨迹的非首帧独立建项、未测量 XYZ 原帧 4 的新 Gaussian 输入及重启后的来源和 ZIP。Linux x64 实包浏览器单列 `MW_WEB_FRAME_PROJECT=1`，不替代 `MW_WEB_SDF_GROUP=1`。

- 0.43 起在原生包检查中用实际生成的丁烷 SDF 逆序选帧，核对独立建项、统计与单点预览。Linux x64 的实包浏览器用例包含 `MW_WEB_SDF_GROUP=1`，与单条 `MW_WEB_MOLFILE=1` 分开运行。以实际回执判断是否通过。

- 浏览器测试依赖锁在 `tests/ci/package-lock.json`，安装时关闭 npm 安装脚本。CI 使用运行器中的 Chrome。请从工作流日志判断具体提交是否已经通过原生验证。兼容层或其他架构上的静态校验不能代替目标系统实测。

0.28 起，`--check` 用水二聚体的两个问题核对首选路线和[独立简报](../MANUAL.md#多问题规划)，不保存项目、不运行引擎。便携包包含本机规划模块与浏览器入口，开发测试文件仅随源码包提供。

0.55 起，`--check` 离线检查前线轨道的输入与网格边界。原生门禁检查水分子的两种预览与输入 ZIP，在缺少引擎时验证拒绝执行。Linux x64 的 `MW_WEB_FRONTIER=1` 保留无引擎路径，实算需另行配置 PySCF 2.15.0。便携包不增加计算引擎。双 Python 回归各限 60 分钟，其他作业额度与权限不变。

0.54 起，包内保留 `molweave/merged_library.py`、`molweave/literature/merged.py`、`web/assets/merged-library.js` 和 `web/assets/merged-view.js`。原生门禁用两个本机项目检查合并导出及重启失效。Linux x64 浏览器门禁 `MW_WEB_MERGED_LIBRARY=1` 用合成题录检查冲突取舍、筛选与只读下载。

0.51 起，包内须有 `molweave/search_returns.py` 与 `web/assets/search-returns.js`。自检验证题名命中词与无逐次记录的旧档。原生门禁检查未确认的检索没有可回放记录。Linux x64 浏览器门禁 `MW_WEB_SEARCH_RETURNS=1` 用合成来源测试本次返回、两次对照、重启和书目导出，无须外网或密钥。

0.50 起，包内须有 `molweave/literature/plan_terms.py` 和 `web/assets/search-guide.js`。自检还会分别核对水二聚体的 PBE0 基组词与 B3LYP 红外词。原生门禁从规划页带词建项，再在独立项目重新获取建议并预览国内和通用来源。Linux x64 浏览器门禁 `MW_WEB_SEARCH_GUIDE=1` 另测方案切换、草稿保护和检索到普通书目导出，使用本机服务与合成题录，不向文献平台发请求。

0.29 起，便携包包含结果构型核验、内置双视图和对应浏览器模块。`--check` 检查出图入口可加载，无需配置渲染器。原生验证会从已完成的丁烷筛查中取代表 #2，核对所选原精度坐标、配套脚本、图、三维测量与来源文件，重启后再读。操作见[从计算结果出图](../MANUAL.md#从计算结果出图)。
