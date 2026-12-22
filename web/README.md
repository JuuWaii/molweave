# 机理谱 MolWeave 本机前端

[MolWeave 机理谱 · MolWeave contributors](https://github.com/JuuWaii/molweave) · 下载、使用、修改、分发均须保留原始来源。非商业免费，商用须事先另获书面许可。修改版保留署名并注明改动。详见 [LICENSE](../LICENSE) 与 [NOTICE](../NOTICE)，第三方依赖各自适用独立许可。

## 接入

在仓库根目录的项目 Python 环境执行 `python -m molweave`，打开终端打印的本机地址。入口为 `web/index.html`，静态资源映射完整 `web/assets/` 目录。原生 ES 模块、系统字体和本地 SVG，无需 Node、前端构建或额外 Python 依赖。直接双击 HTML 无法访问项目 API。

- `app.js` 负责同源令牌、项目、每次授权、单任务轮询与下载。使用界面左上角标识查看实际版本、原始来源及本机许可全文。
- `model.js` 与 `scene.js` 负责文字和结构输入、批量导入、三维画布。项目可放 1–8 套独立输入。管理体系可复制、移除或批量追加，下一次编辑前可撤销上次结构操作。片段支持连续编号，例如 `1-6 | 7,8,9`。XYZ 即时预览最多一万原子，超过 500 个原子不在浏览器猜键。测距按笛卡尔距离，不折回晶胞。连线和初猜仅用于核对。
- `pages.js` 负责方案、运行及结果。选择规划方案也能查看文献和打包。没有引擎时可先下载可用输入。选择聚醚锂示例可核对 GFN2-xTB 坐标、电子态、参数和单位，实际运行需已配置独立 tblite 环境并单次勾选。逐原子表仅在成功结果与结构对应时显示，按力或部分电荷排序，完整分量见 CSV。单点总能不提供结合自由能。
- Gaussian、CP2K 日志、单场 Cube 和多帧 XYZ 按当前方案绑定。Gaussian 外部对照需单独指定，与所选方案结果隔离。VMD 与 PyMOL 使用输入或 SMILES 初猜，PyMOL 场只用后端确认的同体系本轮成功 PySCF 输出。
- `discovery.js` 处理检索和可选 AI 解读。预览只访问本机，编辑后重新预览，每次请求重新授权。默认官方 DeepSeek 与自定义接口分开显示。单次密钥仅在目标核对后输入，用后清空。AI 建议只在本页保留，建议词经用户选择后替换草稿，支持撤销。检索仍需独立预览与授权。国内期刊按指定主刊 ISSN 检索，与通用 OpenAlex 共享上游。检索失败会保留编辑内容。
- `library.js` 与 `evidence.js` 管理本机题录导入、筛选与分层导出。中文数据库为手动站外入口，不自动传词或登录。可将有权使用的 RIS、EndNote、NoteExpress、RefWorks、BibTeX 导入合并。导入网址只作文本。一般文库默认不限时间与分区，只勾选可导出记录，可含无 DOI 题录。严格筛选单独保存，近两年、SCIE、方法及题录核实、JCR JIF Q1/Q2 或中科院大类 1/2 区均由后端复查。中科院分区仅采用截至 2025 年的历史版本。一般文库与严格筛选的 RIS / ENW 分开导出，ZIP 分目录保存。待核实候选可另下 CSV 及可导出项的 RIS / ENW，建议导入临时库。

## 复测

开发测试可用 Node 22.18+ 和本机 Chrome。仅在测试环境安装 Playwright。服务使用仓库 `.venv` 或 `MW_WEB_PYTHON` 指定的解释器。所有临时测试项目、下载和截图位于 `.local/web/`。可用 `MW_CHROMIUM_BUNDLED=1` 改用已安装的 Playwright Chromium。

```sh
node --test web/tests/components.test.mjs
npm install --prefix .local/web --no-audit --no-fund --ignore-scripts playwright@1.55.0
node web/tests/browser.cjs
node web/tests/referrer.cjs webkit chromium
```

浏览器测试默认拦截运行、在线检索、AI 正式发送和人工核对。设置 `MW_WEB_XTB_PYTHON` 为隔离的 tblite 环境解释器绝对路径，才会在 `browser.cjs` 中对内置聚醚锂示例勾选授权并实际执行一次本机 xTB。设置 `MW_WEB_FIXTURE=1` 运行 `referrer.cjs` 可通过真实工作台接口验证无密钥回环模拟模型、四来源模拟数据及部分超时；`offline_service.py` 仅供测试，不随应用分发。

已在 macOS 无头 Chrome 检查 320、390、820、901、1024、1280、1440 像素宽度，验证结构与文件操作、真实本机 GFN2-xTB、导入统计、合成中文测试题录及各文库导出。WebKit 26 与 Chrome 验证了同源 POST、预览、回环模拟服务和严格筛选。未使用真实模型凭据或实际向在线文献服务发送数据。未验证原生 Windows、Linux、实体移动设备和 EndNote 客户端。
