# 机理谱 MolWeave 本机前端

[MolWeave 机理谱 · MolWeave contributors](https://github.com/JuuWaii/molweave) · 下载、使用、修改、分发均须保留原始来源。非商业免费，商用须事先另获书面许可。修改版保留署名并注明改动。详见 [LICENSE](../LICENSE) 与 [NOTICE](../NOTICE)，第三方依赖各自适用独立许可。

## 接入

在仓库根目录的项目 Python 环境执行 `python -m molweave`，打开终端打印的本机地址。入口为 `web/index.html`，静态资源映射完整 `web/assets/` 目录。原生 ES 模块、系统字体和本地 SVG，无需 Node、前端构建或额外 Python 依赖。直接双击 HTML 无法访问项目 API。

- `app.js` 负责同源令牌、项目、每次授权、单任务轮询与下载。使用界面左上角标识查看实际版本、原始来源及本机许可全文。界面跟随系统明暗设置。键盘可用 Tab 移动、Enter 确认、Esc 关闭弹窗，三维预览支持方向键旋转和加减键缩放。科学图与导出的图片保留原有配色。
- `model.js` 与 `scene.js` 负责文字和结构输入、批量导入、三维画布。项目可放 1–8 套独立输入。管理体系可复制、移除或批量追加，下一次编辑前可撤销上次结构操作。片段支持连续编号，例如 `1-6 | 7,8,9`。XYZ 即时预览最多一万原子，超过 500 个原子不在浏览器猜键。测距按笛卡尔距离，不折回晶胞。连线和初猜仅用于核对。
- `pages.js` 负责方案、运行及结果。选择规划方案也能查看文献和打包。没有引擎时可先下载可用输入。选择聚醚锂示例可核对 GFN2-xTB 坐标、电子态、参数和单位，实际运行需已配置独立 tblite 环境并单次勾选。逐原子表仅在成功结果与结构对应时显示，按力或部分电荷排序，完整分量见 CSV。单点总能不提供结合自由能。
- `batch.js` 负责固定几何 GFN2-xTB 多帧比较。在「计算与导入」选择 2–8 帧同序 XYZ，或在「二甘醇二甲醚与锂离子」示例载入三帧人工初猜。在丁烷 RDKit 结果下，可按原代表序号选取已保留构象复算，保留原力场结果。每帧 2–256 个原子，总计最多 1024 个，限符合条件的非周期单体系、气相单重态。浏览器三维预览仅供检查，计算须经服务端校验和本次授权。原子对应关系需用户核对。全批成功才显示相对能、最大力图和本批最低能输入几何，不能据此推断热力学布居。原始逐帧文件在 ZIP 中。
- `relax.js` 在 GFN2-xTB 方案的「计算与导入」提供初始结构松弛，完整批次的「结果图谱」可指定批内帧号，包括 RDKit 代表构象的 GFN2-xTB 复算。仅适用于后端通过检查的 2–96 原子单个非周期气相单重态体系。「四水合锂离子」可用作起点。`/xtb/relax/preview` 预览 XYZ、电子态、方法与预算，未配置引擎可预览。更换起点或步数须重新预览。逐次授权后 `/xtb/relax/run` 启动本机任务，默认 80 步，上限 120 步、241 次评估、600 秒。仅电子和几何都收敛且最大原子力不超过 0.0005 Eₕ/bohr 才能通过 `/xtb/relax/structure` 将末点带入新项目草稿。保留原项目，需重新核对方向、片段和电子态。失败时提供已有诊断点。该过程不验证极小值、热力学稳定性或反应路径。
- Gaussian、CP2K 日志、单场 Cube 和多帧 XYZ 按当前方案绑定。Gaussian 外部对照需单独指定，与所选方案结果隔离。VMD 与 PyMOL 使用输入或 SMILES 初猜，PyMOL 场只用后端确认的同体系本轮成功 PySCF 输出。
- `discovery.js` 处理检索和可选 AI 解读。预览只访问本机，编辑后重新预览，每次请求重新授权。默认官方 DeepSeek 与自定义接口分开显示。单次密钥仅在目标核对后输入，用后清空。AI 建议只在本页保留，建议词经用户选择后替换草稿，支持撤销。检索仍需独立预览与授权。国内期刊可点选刊名，按主刊 ISSN 限定，与通用 OpenAlex、Crossref 各自共享上游，备用来源须手动选择。按 DOI 补录每次 1–8 个，规范化后一次只向所选的 Crossref 或 OpenAlex 查询，核对来源与完整请求后单次授权。检索失败会保留编辑内容。
- `result-ai.js` 仅为当前方案成功的本机 PySCF、GFN2-xTB 单点、完整批次和通过检查的松弛结果显示可选解读入口。预览逐项显示实际发送的数值、单位、方法和限制，可展开完整消息。解读与方案建议独立，含结果的请求单独授权。松弛解读不附加体系名称、方向、坐标、文献或书目。失败、导入、外部对照和 RDKit 力场结果不提供此操作。
- `library.js` 与 `evidence.js` 管理本机题录导入、筛选与分层导出。中文数据库为手动站外入口，不自动传词或登录。可将有权使用的 RIS、EndNote、NoteExpress、RefWorks、BibTeX 导入合并。导入网址只作文本。一般文库默认不限时间与分区，只勾选可导出记录，可含无 DOI 题录。严格筛选单独保存，近两年、SCIE、方法及题录核实、JCR JIF Q1/Q2 或中科院大类 1/2 区均由后端复查。中科院分区仅采用截至 2025 年的历史版本。一般文库与严格筛选的 RIS / ENW 分开导出，ZIP 分目录保存。待核实候选可另下 CSV 及可导出项的 RIS / ENW，建议导入临时库。
- `curation.js` 在一般文库通过 `/curation/preview` 与 `/curation/save` 手工录入或校补未核实的普通候选。作者一人一行，核实全部姓名与顺序。带 DOI 的候选可通过 `/curation/compare/preview` 核对两处目标，单次授权 `/curation/compare` 后逐字段取用，支持撤销。关闭弹窗时，编辑草稿仅在当前页面和当前方案暂存。核对依据必填，请勿填写私人信息。保存的副本需另行勾选，选入 ZIP 后报告保留依据，书目详情保留对照字段。`/curation/remove` 撤回副本时恢复原候选。切换方案保留该方案已保存的副本，原勾选会清空。
- 「复用本机书目」仅从明确选择的其他本机项目读取可用书目，`/curation/reuse/list`、`/curation/reuse/preview`、`/curation/reuse` 依次列出、预览、确认。每次最多 50 条，复制公开题录字段与来源，不转移旧项目标识、私人说明、核验结论和分区。所有人工或复用副本仅进入一般文库。

## 复测

开发测试可用 Node 22.18+ 和本机 Chrome。仅在测试环境安装 Playwright。服务使用仓库 `.venv` 或 `MW_WEB_PYTHON` 指定的解释器。所有临时测试项目、下载和截图位于 `.local/web/`。可用 `MW_CHROMIUM_BUNDLED=1` 改用已安装的 Playwright Chromium。

```sh
node --test web/tests/components.test.mjs
npm install --prefix .local/web --no-audit --no-fund --ignore-scripts playwright@1.55.0
node web/tests/browser.cjs
node web/tests/referrer.cjs webkit chromium
node web/tests/workflows.cjs chromium webkit
MW_WEB_ADVANCED=1 node web/tests/workflows.cjs chromium webkit
```

默认不启动外部引擎。`browser.cjs` 拦截运行、联网检索、AI 发送和人工核对。`referrer.cjs` 可选 `MW_WEB_FIXTURE=1` 使用回环模拟模型、四来源模拟题录及超时。`workflows.cjs` 每种浏览器使用独立本机服务和项目目录，测试未配置引擎、五个模拟检索来源、DOI 补录及部分超时。设 `MW_WEB_ADVANCED=1` 改测人工书目、来源超时、双源差异、草稿、撤回、复用、一般文库 RIS / ENW、勾选前后的 ZIP 与松弛预览。`offline_service.py` 仅供测试，禁止其连接非本机地址。

以下环境变量显式允许测试脚本为内置示例勾选并运行本机计算。仅填对应隔离环境的 Python 解释器绝对路径。

- `MW_WEB_XTB_PYTHON` 让 `browser.cjs` 实算一次聚醚锂单点，并让 `workflows.cjs` 实算聚醚锂单点、三帧比较及丁烷 RDKit 采样、构象复算和指定代表构象的局部松弛。高级测试实际运行聚醚锂一步超限、指定批次第 2 帧松弛及四水合锂初始结构松弛，检查图谱、摘要、回填和独立建项。
- `MW_WEB_PYSCF_PYTHON` 让 `workflows.cjs` 增测水二聚体 HF/STO-3G。结果 AI 经真实工作台接口调用无密钥本机模拟服务。

已在 macOS 无头 Chrome 检查 320、390、820、901、1024、1280、1440 像素宽度，验证结构与文件操作、真实本机 GFN2-xTB、导入统计、合成中文测试题录及各文库导出。WebKit 26 与 Chrome 验证了同源 POST、预览、回环模拟服务、严格筛选、暗色与键盘操作，并在启用隔离引擎后核实 GFN2-xTB 几何松弛及 PySCF 水二聚体。未使用真实模型凭据或实际向在线文献服务发送数据。未验证原生 Windows、Linux、实体移动设备和 EndNote 客户端。
