# MolWeave · 工作台接口契约

沿用 schema_version=1。以下按版本从新到旧排列，0.130.0 优先。旧项目在读取时不做破坏性迁移。浏览器只接受已声明的输入文本、指定的原生 ZIP、本机追溯清单和选项，不能覆盖服务器生成的计划、证据、程序路径或执行参数。

## 0.130.0 · 复查文献更新

`schema_version=1` 不变。`/api/projects/{pid}/reference-updates/` 下均为已认证同源回环 JSON POST，最多 8192 字节，无额外查询参数、自带凭据或自定义上传头。P 代表 `plan_id` 与 `updated_at`。只读，不添加检索轮次。

- `selected` 收 P，返回 `dois,total,duplicates,missing`。按普通书目已保存次序提取可用 DOI，未提供或不适用的以一基位置列入 `missing`。超八条保留，用户手工分批。
- `preview` 收 P 和 `dois` 字符串数组（1–8 项，每项至多 320 字符），返回规范化去重的 `dois,queries,warnings,preview_id,expires_in`。不请求网络。
- `check` 收同一请求和 `preview_id,consent=true`。按预览顺序逐个 GET Crossref `/works/{DOI}`，共用 DOI 节流、每项最多 10 秒、本批最多 45 秒的请求预算。限流停止余项，不跟随重定向或通告地址。返回 `result_id,expires_in,result`。`result` 含 `checked_at,rows,warnings`，每行 `doi,status,label,advice,checked_at,events,notes`。状态为 `retraction,concern,correction,notice,conflict,unknown,none,missing,mismatch,unavailable` 之一。时间为 UTC，跳过项为空。
- `events` 每项有 `direction,kind,label,doi,evidence`。`updated-by` 给出关联通知，`update-to` 给出被更新文献。每个方向最多处理 32 条，异常时给出提示。同方向、同类型、同一有效关联 DOI 归组，来源 `publisher,retraction-watch,unknown` 和可用更新日期按记录列出。没有可用 DOI 时不合并。原始字段、标题和网址不进入清单。
- `download` 收 P 和 `result_id,confirmed=true`，返回 `MW-reference-updates.zip`，含 `report.html`、`updates.json`（`molweave.reference-updates/1`）、软件归属与清单，附 `X-MolWeave-Zip-SHA256`。`revoke` 仅收 `preview_id`，可传预览或对应结果的许可，返回 `revoked=true`。预览和下载分步单次、各 600 秒。授权不足 403，失效 409，越限 413，字段不符 422。
- 新 Crossref 检索的 `select` 同时含 `update-to,updated-by`。恢复老轮次时按旧字段清单重建并比对完整请求，不能重用旧许可。新查询内按规范 DOI 汇总风险。更正原文可带 `update_note`，通知与不明确的更新不作为新论文。旧归档按原版本核对，旧项目无追溯改写。

## 0.129.0 · 重看三点结果

`schema_version=1` 项目不变。仅经授权的本机同源回环 POST，沿用 `X-MolWeave-Token` 和禁缓存约束。先核对原始末态频率 ZIP。两个接收路径与末态回放、三点交接、三点实算准备、G09 日志核对共用有界上传槽。均不启动求解器。

- `/api/path-match/preview` 明确同意后按选择顺序拼接原始末态频率 ZIP 与一或两份三点结果 ZIP 原字节，`Content-Type: application/octet-stream`，无分隔、文件名或路径。唯一 `X-MolWeave-Check: confirm`、`X-MolWeave-SHA256`（原频率包 64 位小写摘要）、`X-MolWeave-Sizes`（2 或 3 个正十进制字节长，逗号分隔，无空格或前导零，和等于 Content-Length）。原包 ≤48 MiB，每结果 ≤2 MiB、展开 ≤4 MiB，整体接收 ≤52 MiB、30 秒。
- 完整重放 `path-minima` 0.124.0 至 0.130.0、内层松弛和原始记录。仅合格指派和双侧正曲率可重建三帧。`path-pbe0` 0.127.0 至 0.130.0 与 `path-g09` 0.128.0 至 0.130.0 各至多一份，结果生成版本不得早于原包。两者均为原软件的固定 ZIP 格式。仅无补丁版本。严格核对成员与元数据、清单、指纹、输出、逐帧证据和派生文本，绝不加载对方页面。
- 成功返回 `{result,preview_id,expires_in}`。`reports[].method` 为 `pyscf` 或 `g09`，`index` 仅 UI 标注本次选择位置，从 1 计。`frames` 的 frame 从 0 计，固定 A、peak、B，保留 sign、step、image、对应摘要、各方法 eh 十进制字符串和 relative 数值。`differences` 固定 B−A、peak−A、peak−B，`values` 与 `shifts` 均为 kJ/mol。单份时 `g09_minus_pyscf` 为 null。`orders` 从低到高，平局沿帧序。`synthetic` 是显式测试标记。详见[复核边界](AI_MANUAL.md#重看三点结果)。
- `/api/path-match/download` 须另行同意并重送完全相同的有序字节、上述头和 `X-MolWeave-Export: confirm`、`X-MolWeave-Preview`（本次 32 字符许可）。重新核对，600 秒内仅用一次。返回 `MW-path-match.zip` ≤2 MiB，响应含 `X-MolWeave-Source-SHA256` 和 `X-MolWeave-Zip-SHA256`。同一构建、同一组输入重新预览后即使换序仍输出相同字节。`comparison.json` 的 schema 为 `molweave.path-match/1`，不记选择位置。
- `/api/path-match/revoke` 只发 ≤1024 B JSON `{preview_id}`，仅微小撤销可在离开时使用 keepalive。缺同源许可 403，收件超时 408，摘要、忙碌或许可冲突 409，长度缺失 411，超限 413，介质错误 415，结构或证据不符 422。无持久化会话或执行权。
- 保存项目时，单个 Store 仅协调同项目 `project.json` 的验证读取与原子替换。保留文件类型与链接限制、旧版读取规则，无新增项目字段。

## 0.128.0 · 核对 Gaussian 09 三点日志

仅已授权本机回环同源 POST，使用会话 `X-MolWeave-Token`。先用[原始末态频率 ZIP](MANUAL.md#核对-gaussian-09-三点日志)完成核对。只对两侧双步长正曲率且唯一指派的原件重建 MW126 三份输入。以下操作独立于原件、交接与 PySCF 授权，不进入项目或历史，不启动程序。

- `/api/path-g09/preview` 明确同意后送 `application/octet-stream`。正文顺序为原 ZIP（≤48 MiB）与三份日志（各≤2 MiB）的原始字节，无分隔符、文件名或 multipart。须唯一 `X-MolWeave-Check: confirm`、`X-MolWeave-SHA256`（所见原包小写完整摘要）、`X-MolWeave-Sizes`（四个正十进制字节数，以半角逗号连接，无空格，合计与唯一 Content-Length 相等）。总上限 54 MiB，单槽共用，收齐正文限 30 秒。禁止额外凭据、编码、查询或控制字段。
- 重放通过后按题行和三处几何配对。仅全部通过才回 `{result,preview_id,expires_in}`。`result.frames` 固定为 A、peak、B，`log_index` 是本次选择的序号（从 1 计）。另有三处定位及题行行号、原日志 SHA、收敛证据、原 GFN2-xTB 与 G09 的 Eh、各自相对 A 的 kJ/mol 和方法变化。`differences` 依次 B−A、peak−A、peak−B。`xtb_order,g09_order,order_changed,warnings,interpretation` 说明排序与相近项。`synthetic` 是已识别的测试标记，不能据此认证真实来源。服务端仅暂存许可摘要，最多 600 秒。
- `/api/path-g09/download` 另行确认后带相同头和完全相同的四份有序字节，另须 `X-MolWeave-Export: confirm` 与 `X-MolWeave-Preview`（32 字符下载许可）。重放原包与日志，绑定本次具体文件摘要、次序与净化读数，单次消费。返回 `MW-path-G09.zip`（≤2 MiB，固定 22 项）与 `X-MolWeave-Source-SHA256`、`X-MolWeave-Zip-SHA256`。归档 `molweave.path-g09/1` 按角色，不含 `log_index` 或原日志。见[格式与数值范围](molweave/compute/README.md#路径三点高斯回读)。
- `/api/path-g09/revoke` 仅 JSON `{preview_id}`，≤1024 B，成功返回 `{revoked:true}`。只有此小请求可在离开时用 keepalive。关闭、改选、清除或失败废弃旧结果。原件与许可冲突、过期、重用或忙返回 409。超限 413，收件超时 408，缺长度 411，错误类型 415，参数或日志无法核对 422，未通过本机会话检查 403。

## 0.127.0 · 本机对照三点电子能

仅同源回环 POST，沿用启动令牌及严格请求校验。事先[核对末态频率原包](MANUAL.md#离线核对两侧末态频率)，只读核对与外部交接均不签发运行或下载许可。以下路径前缀为 `/api/path-pbe0`。

- `/prepare` 按 `/api/end-replay/check` 再送同一 ZIP 字节，须唯一 `X-MolWeave-Check: confirm`、`X-MolWeave-Prepare: confirm` 与 `X-MolWeave-SHA256`（所见的完整外包摘要）。限 48 MiB，共用单一接收槽。重放合格且可交接才回 `sha256,package_version,descent_zip_sha256,assignment,frames,config,runnable,reason,task_id,preview_id,expires_in`。末态按实际指派提取，顺序 `A,peak,B`。缺配置或超规模返回 `runnable=false`、空 ID 和零秒，不签发许可。仅保留从重放确定的三帧输入与必要字段，不缓存原包或写项目。
- 其余操作仅 JSON ≤1024 B。下称 Q 为 `{task_id,sha256}`，32 位随机任务号及小写外包摘要。`/start` 须 Q 加预览给的 `preview_id` 与 `confirmed:true`，绑定任务、原包、三帧与解释器，10 分钟单次。同一服务同时最多保留 8 项，共用本机单任务执行器。中性闭壳层 CHNOF，4–12 原子、≤60 电子、≤144 个球基函数。RKS PBE0/6-31G(d,p)，单线程串行，单帧与整批分别限 300、900 秒。
- `/status` 和 `/cancel` 仅 Q。与启动均返 Q 加 `status,message,progress:{phase,completed}`，阶段 `check/A/peak/B/audit`，状态 `running/canceling/canceled/failed/succeeded`。取消先于启动到达时撤销预览，迟到的启动返回 409。任一帧失败不发布部分结果。`/forget` 仅 Q，成功 `{forgotten:true}`，撤销该项、请求停止在算子进程。仅此小请求允许在离开时尽力 keepalive。收起、换包、退出时清除旧操作和迟到结果。完成后最多保留 30 分钟，服务重启不恢复。
- `/review` 仅 Q，三帧全部通过才返 Q 加 `result,preview_id,expires_in`。新下载许可替换该任务的前一下载许可，最多 600 秒且不超过剩余寿命。`/download` 须 Q 加该许可与 `confirmed:true`，复核后单次取 `MW-path-PBE0.zip`（≤2 MiB、24 项，固定时间与次序），回 `X-MolWeave-Source-SHA256`、`X-MolWeave-Zip-SHA256`。保存前核对原文件、当前视图和两个摘要。数据字段见[证据说明](molweave/compute/README.md#路径三点本机单点)。403 未确认，409 忙碌、摘要冲突或授权失效，413 超限，422 参数或原包不符。

仅对本机会话校验通过的 `/api/end-replay/check`、`/api/end-replay/exchange` 和 `/api/path-pbe0/prepare`，若请求头不合规而提前返回 415 或 422，且请求体长度已知、合法、无额外编码，可在最多 0.5 秒内分块丢弃正文，避免客户端上传未完时丢失错误提示。此时不解包、不签发许可。

## 0.126.0 · 导出路径三点给 Gaussian 09 / VMD

- 沿用[离线核对](MANUAL.md#离线核对两侧末态频率)。`POST /api/end-replay/check` 另返 `exchange:{available,reasons,frames}`。只有重放得到唯一 AB 或 BA 且两侧均为 `positive` 才给三行 `{frame,role,sign,step,image,energy_eh}`。角色顺序固定为 A、peak、B。VMD 帧号 0–2。两侧 `sign` 为 −1 或 1，`step` 为最后接受步，`image=null`。峰中心 `sign=0`、`step=null`，`image` 是曲率复算的 NEB 图像号（1 基）。未通过时 `frames=[]`，保留各项原因和原重放读数。
- 用户另行点击才同源 `POST /api/end-replay/exchange`。沿用下方检查接口的原始 ZIP 字节、大小、令牌、长度与确认要求。另须唯一 `X-MolWeave-Export: confirm` 和唯一 `X-MolWeave-SHA256`（上次所见外包字节的 64 位十六进制摘要）。不传项目、路径、文件名、脚本、参数或坐标。无数据库或预览缓存，核对与交接共用一个并发槽。每次都先核对原始摘要，再从头重放内外包。摘要不符或忙返回 409，缺确认、伪造字段、原件或判据不符返回 422。其余失败沿用核对接口。无计算授权。
- 成功为 200 `application/zip`、`MW-path.zip`（≤1 MiB），`X-MolWeave-Source-SHA256` 和 `X-MolWeave-Zip-SHA256` 分别对应上传与返回的原字节。保存前在浏览器核对当前请求、包长和两项摘要。清空、取消、换包、换类别、旧响应、出错及关闭后不得复用。
- `manifest.json` 的 `kind=path-exchange`。`frames.json` 的 `schema=molweave.path-exchange/1`，`source.minima_zip_sha256` 为末态原包摘要，`descent_zip_sha256` 为其中的松弛包摘要。三组 ASCII XYZ 和 GJF 用固定文件名。题行 `MW126-<帧号>-<角色>-<原包摘要前24位>-<单帧XYZ摘要前20位>`。另有三帧 `path.xyz`、固定 `view.tcl`、`frames.csv`、`README.txt`、许可、署名和逐件 `SHA256SUMS`。无日志导入、自动执行或项目写入。
- 自本版起 `path-descent`、`path-minima`（含嵌套）和 `path-exchange` 以固定 ZIP 时间、普通文件属性及名称排序写出。同一环境和同一组原件复下载保持字节一致。旧档仍对原字节逐项核验，不改时间后再比较。

## 0.125.0 · 离线核对两侧末态频率

同一[文件工具](MANUAL.md#离线核对两侧末态频率)的两个只读入口。旧 `POST /api/path-replay/check` 保留。新增同源回环 `POST /api/end-replay/check`，一次只接收一个原包，内存中至多一份请求在核对该类报告。使用单个 `X-MolWeave-Token`、`X-MolWeave-Check: confirm`、`Content-Type: application/zip`、唯一 `Content-Length`，可选 `X-MolWeave-SHA256` 为独立取得的整包 64 位十六进制值。正文为原 ZIP 字节，不接受查询参数、项目、任务号、文件名、命令、另行提供的结构或结果。

- 仅 `path-minima` 0.124.0、0.125.0、0.126.0、0.127.0、0.128.0、0.129.0 和 0.130.0，原包 ≤48 MiB、展开 ≤64 MiB，固定 22 项。唯一的嵌套项 `source/path-descent.zip` 须为同版本同提交声明的 25 项松弛原包，≤32 MiB、展开 ≤64 MiB。版本及类型由内容核实。每侧梯度另受原任务预算控制。核对[矩阵与振型](molweave/compute/README.md#末态频率原包的离线复核)及表格、网页、程序署名与全部清单。不导入、不执行、不发放任何作业许可。
- 成功返回 `{kind:"path-minima",version,package_version,file_count,bytes,sha256,compared,limits,descent,result,figure_svg,exchange}`。`descent` 与独立核对上游的结构相同，`compared=false`。`result` 为重放所得 `path-minima/review` 中的成对结果，保留软模、负模、未配对和不确定判断。`figure_svg` 是两侧同标尺完整波数图，嵌套的 `descent.figure_svg` 是上游原图的本机重建版。无任务号、授权、上传的 HTML 或活动内容。
- 失败仅返回 `{error}`，同源或令牌失败 403，缺少长度 411，过大 413，媒体类型错误 415，确认、类别或证据不符 422，独立摘要不符或正在核对另一包 409。文件、摘要、类别和请求次序必须仍与响应一致。取消、清空、改选、失败、关闭及重开均丢弃旧结论和保存入口。

## 0.124.0 · 核对两侧末态频率

同源回环 `POST /api/path-minima/{action}`，沿用令牌、192 KiB 限制、互斥作业和单次许可。[用户操作](MANUAL.md#核对两侧末态频率)与[计算规则](molweave/compute/README.md#两侧末态频率)。Q 表示顶层 `{input,neb_task_id,curvature_task_id,descent_task_id}`。`input` 是原始初值请求，三个号须来自同一条仍可重放的本机路径。服务重建末步，不接受额外坐标、侧别、数值、设置、路径、命令或 ZIP。

| 动作 | 请求字段 | 结果 |
| --- | --- | --- |
| `prepare` | Q | `{runnable,reason,config,preview_id,expires_in}`。仅双侧收敛且来源一致。引擎不可用时返回 false、说明、空许可和 0 秒。 |
| `start` | Q 加 `preview_id,confirmed:true` | 消费独立运行许可并返回本阶段任务。 |
| `status` / `cancel` | `task_id` | 与 NEB 同任务状态。`progress={phase,evaluations,side_evaluations}` 分别为阶段（check、negative、positive、audit）、累计数与当前侧次数。 |
| `review` | Q 加 `task_id` | 逐层重放并返回 `{result,preview_id,expires_in}`。计算成功只表示成对记录完整。 |
| `download` | Q 加 `task_id,preview_id,confirmed:true` | 重核并消费另一次保存许可，返回 `MolWeave-path-minima.zip`。 |
| `revoke` | `preview_id` | 仅撤销本阶段该次许可。 |

`config` 含原参数与各阶段输入和日志摘要、`last_steps`、`steps_angstrom`、`max_evaluations_per_side`、`max_evaluations`、`max_log_bytes_per_side`、`timeout_s` 及判据。`result` 含 `config,versions,masses_amu,assignment,matched,evaluations,both_positive,verdict,limits,sides`。两侧按负、正排列，分别返回末态、中心读数、来源、收敛力、两套模式及 `positive|negative|uncertain`。`assignment` 仅沿用松弛阶段的 `AB|BA|null`。`modes[].group` 为一基首末号。任一侧数值或来源校验失败不发布半份结果。失效、改源、超过原 NEB 截止或重启必须重新准备。

`path-minima` 归档含 `review.json`（`schema=molweave.path-minima/1`、`result`、`descent_zip_sha256`）、`report.html`、`summary.csv`、`modes.csv`、两份末态 XYZ、输入与原始梯度、双档矩阵、软件来源许可、清单及一份 `source/path-descent.zip`。原松弛格式和下载不变。0.124.0 的接收端只认松弛原包。0.125.0 起两种原包均可独立复核，均不从报告启动作业。

## 0.123.0 · 两侧松弛原包重放

[文件与读法](MANUAL.md#核对两侧松弛-zip)。沿用 `molweave.path-descent/1` 导出，不改原有计算、许可、项目或 ZIP。新接口只读，不接受任务号、项目号或可运行输入，不产生预览许可。

- 同源回环 `POST /api/path-replay/check`，单个 `X-MolWeave-Token`，逐次确认 `X-MolWeave-Check: confirm`，可选 `X-MolWeave-SHA256` 为另行取得的整包 64 位十六进制摘要。`Content-Type: application/zip`，原包直接作为请求体，须有唯一 `Content-Length`。不传文件名、查询串、额外凭据、分段或附加压缩。
- 仅 `path-descent` 0.122.0 / 0.123.0 / 0.124.0 / 0.125.0 / 0.126.0 / 0.127.0 / 0.128.0、0.129.0 / 0.130.0。原包上限 32 MiB，展开合计 64 MiB，25 项白名单，单项限额及任务预算见 `molweave/path_replay.py` 和 `path_replay_audit.py`。内存中同时最多核对一份。失败仅返回 `{error}`。403 表示来源或令牌错误，409 表示繁忙或独立摘要不符，413 表示超限，415 表示媒体类型错误，422 表示缺少确认、格式或重放不符。不得用上一份成功结果覆盖错误。
- 成功返回 `{version,package_version,kind,bytes,file_count,sha256,compared,seed,neb,peak,result,limits,figure_svg}`。`version` 是本机版本。`compared` 只表示已核对另行提供的整包摘要。`seed.source_digest` 为 `review.json` 中 `source` 经 `storage.encode` 编码的 SHA-256。`neb`、`peak` 和 `result` 分别为按包内原始记录重建的路径、峰顶与落点结果，不含运行凭据。`matched=false` 是可读结果。`limits` 列出不可验证的字段。`figure_svg` 仅从重建结果生成，用户明确选择后另存，无须再次传包。
- 不打开归档中的 HTML，不请求外链或执行程序。客户端按所选文件整包字节摘要、长度、请求次序和版本绑定响应。换包、改摘要、清除、取消或关闭时丢弃本次结论和图。重开需重新选择和确认。

## 0.122.0 · 峰顶两侧独立松弛

[操作和边界](MANUAL.md#核对两侧落点)。同源回环 `POST /api/path-descent/{action}`，原令牌和 192 KiB 未压缩 JSON 限制。下表的 Q 表示 `{input,neb_task_id,curvature_task_id}` 三个顶层字段。`input` 是原始 `path-seed/preview` 请求，两个任务号均由本服务生成。服务重核原件、重放完整路径和双步长梯度及探针。只认原任务范围，不接受额外坐标、方向标记、数值、脚本、路径或执行参数。

| 动作 | 字段 | 返回 |
| --- | --- | --- |
| `prepare` | Q | `runnable,reason,config,preview_id,expires_in`。引擎不符时无票。严格候选判据未通过时拒绝，原曲率与 NEB 下载独立保留。 |
| `start` | Q 加 `preview_id,confirmed=true` | 独立一次授权，沿用本机互斥与受控进程。返回任务，令牌用后失效。 |
| `status` / `cancel` | `task_id` | `task_id,status,message,progress`。阶段 `check/negative/positive/audit`，求值数 `evaluations` 两侧累计，`step,max_force_eh_bohr` 按当前侧。状态沿用 NEB。 |
| `review` | Q 加 `task_id` | 重放两侧原件后返回 `result,preview_id,expires_in`。成功返回不保证两侧收敛或匹配。 |
| `download` | Q 加 `task_id,preview_id,confirmed=true` | 再次核对，单独消费保存许可，返回 `MolWeave-path-descent.zip`。 |
| `revoke` | `preview_id` | 仅撤销该阶段的指定许可。运行中用 `cancel`。 |

`config` 含方法、峰号、预算、二面角编号、阈值及上游输入输出 SHA-256。`result` 含 `versions,peak_energy_eh,evaluations,references,sides,reference_rmsd_angstrom,landing_rmsd_angstrom,pairings,matched,assignment,verdict,reasons,limits` 和 `config`。`sides` 依次为负向和正向，含 `sign,steps,evaluations,converged,reason,stop_reason,input_sha256,log_sha256,trajectory,comparisons`。第 0 步复算起点，`evaluation` 从 1 起且包括回退。`AB/BA` 分别按两侧顺序标参考端，未通过为 null。票据与操作、原输入、双亲任务及记录绑定，最长 600 秒。每阶段最近四次、最早原件到期即失效，不跨服务重启。导出 `review.json` 使用 `molweave.path-descent/1`，只留必要原件与几何，不含用户注释、任务号或授权。

## 0.121.0 · 路径计算预算和正丁烷

在 0.118–0.120 的原接口上增加只读字段，授权和任务分离不变。[操作与分档](MANUAL.md#路径计算预算)。

- `POST /api/path-seed/inspect` 的 `{"source":{"kind":"butane"}}` 选择团队自建正丁烷坐标。`kind=example` 仍为甲酸。两例在 `inspect` 和 `preview` 顶层返回 `suggestion`，含 `method=arc,images=7,direction=positive` 和 `atoms`，正丁烷为 `[1,2,3,4]`，甲酸为 `[4,1,3,5]`。建议不代表确认。`preview` 仅发送原请求字段，带同一 `source,source_digest` 和明确的映射、状态确认。
- `inspect`、`preview` 及 `POST /api/path-neb/prepare` 的响应顶层新增 `budget`。`atoms_count,spatial_orbitals,threads,log_limit_bytes,allowed_images` 为规模、资源和可算档。`options` 按 5、7、9 帧列出 `images,allowed,reason,max_steps,max_evaluations,timeout_s,log_bytes`。`curvature` 含 `max_evaluations,timeout_s,log_bytes`，含可能的两侧求值。日志估算为未压缩字节上界。`engine_available` 仅表示已指定可执行环境，`reason` 可提示未配置、几何或所选档问题。`allowed` 只描述规模，`ready` 仅代表几何。计算仍以当次 `prepare.runnable` 和明确授权为准。
- `prepare` / `start` 均由原件重建。超出档位返回 422，不自动降档。更改来源、帧数或其他条件须重做预览。可单独保存无风险初值。配置、输出与峰顶延续都重核。两份计算 ZIP 的 `review.json` 追加静态 `budget`（不含本机配置状态和顶层原因）、本阶段 `raw_log_bytes`，曲率包另列 `neb_log_bytes`。保留原 schema 与逐步记录，不授予导入或执行权限。

## 0.120.0 · 核对峰顶曲率

[操作与数值边界](MANUAL.md#核对峰顶曲率)。既有 `/api/path-neb/` 独立保留，新增同源回环 `POST /api/path-curvature/{action}`，工作台令牌、未压缩 JSON ≤192 KiB，拒绝额外字段。`input` 是原路径请求全文，`neb_task_id` 是本机暂存的原 NEB 任务号。不得上传结果、坐标数组、频率、梯度或指定求解器。原始两端 XYZ 或项目来源仍须由 `input` 重建。

| 操作 | 请求 | 响应 |
| --- | --- | --- |
| `prepare` | `{input,neb_task_id}` | 复核原件与原路径，返回 `runnable,reason,config,preview_id,expires_in`。无配置或环境已变时不给运行票。 |
| `start` | 上述字段另加 `preview_id,confirmed:true` | 独立授权后占用本机单线程任务，返回新 `task_id,status,message,progress`。 |
| `status,cancel` | `{task_id}` | 只用曲率任务号。`status` 同 NEB。`progress.phase` 为 `center,fine,coarse,sides,audit`，`evaluations` 计梯度求值。 |
| `review` | `{input,neb_task_id,task_id}` | 不再调用求解器。重放原带和两组梯度后返回 `result,preview_id,expires_in`，结果票只用于本次下载。 |
| `download` | review 正文另加 `preview_id,confirmed:true` | 重核、一次保存 `MolWeave-path-curvature.zip`。内含 NEB 原路径输入输出、双步长求值、模式、坐标和条件满足时的两侧实算。 |
| `revoke` | `{preview_id}` | 仅撤销曲率阶段的指定许可。已启动后请用 cancel。 |

票据有效期取剩余父任务时间与 600 秒中较短者。两个阶段的 id、许可与暂存区分离，每种至多保留 4 份。原任务失效时不得继续复核。重开服务后旧任务全部不可用。未授权 403，过期、重用、忙或原件变化 409，体积超限 413，未达到复核条件或请求无效 422。

`result.config` 绑定 `neb_input_sha256,neb_log_sha256,peak_index` 与方法、限额和判据。`atoms,masses_amu,energy_eh,gradient_eh_bohr,true_max_ev_angstrom` 为中心信息。`negative_counts,significant_counts,asymmetry` 均按 0.005、0.010 Å 排列，最后一项为 max|H−Hᵀ|/max|H|。`modes` 依有符号波数升序给出 1 基序号、`frequency_cm1,coarse_cm1,overlap,tangent_overlap,tangent_angle_deg,stable,vector,coarse_vector`，位移方向 N×3 按最大原子范数归一。`mode_index=null` 表示无可用负模，`sides=[]`。实算侧点的 `sign` 为 −1、+1，`delta_kj_mol` 相对中心，`outward_slope_eh_angstrom` 为沿向外有向幅度的能量导数。仅 `candidate,verdict,reasons,limits` 表示筛查结论。`review.json` 使用 `molweave.path-curvature/1`，重建所需原始位移、梯度、输入与 SHA-256 见报告。没有接收归档执行入口。

## 0.119.0 · 本机能量路径

几何工具独立保留。计算为回环 `POST /api/path-neb/{action}`，工作台令牌和未压缩 JSON，请求 ≤192 KiB。`input` 是下节 `/api/path-seed/preview` 的完整原请求（含来源、两项人工确认），不得用摘要、初始帧数组、外部任务、梯度或客户端能量替代。后端逐次从原件生成，范围见[本机能量路径](MANUAL.md#本机能量路径)。

| 操作 | 输入 | 返回与约束 |
| --- | --- | --- |
| `prepare` | `{input}` | `runnable,reason,config,preview_id,expires_in`。只读检查来源、帧、原子数（0.119–0.120 为 4–12，0.121 起按上文分档）、预算和本机配置，不启动求解器。无配置返回 false，无计算票。 |
| `start` | `{input,preview_id,confirmed:true}` | 核对本次预览与指定环境，消费一次许可。经共享单线程队列在临时目录调用隔离工作进程。禁止提交路径、代码或求解器设置。 |
| `status,cancel` | `{task_id}` | 与启动同样返回 `task_id,status,message,progress`。任务标识只在这次本机服务中有效。进行中可以请求取消，等待进程退出清理。 |
| `review` | `{task_id,input}` | 仅本次已完成的完整求值记录，复核输入、原件与结果摘要，返回 `result,preview_id,expires_in`。不再求解。 |
| `download` | `{task_id,input,preview_id,confirmed:true}` | 复核通过才可一次保存 `MolWeave-path-neb.zip`。若为项目末态，打包后再查两边原件。 |
| `revoke` | `{preview_id}` | 只撤销对应的计算或保存许可，返回 `revoked:true`。已启动的任务用 `cancel`。 |

`progress` 为 `phase,step,evaluations,max_force_ev_angstrom`，依次可见 `endpoints,neb,ci,audit`，尚无带力用 null。`status` 为 `running,canceling,canceled,failed,succeeded`。最后一项表示可以读报告，科学判断还须看 `result.converged,reason`。取消、超时、端点或电子计算不合格、几何风险与日志不全都不给结果。未确认 403，忙、使用过、失效或原件变化 409，超限 413，格式或几何不符 422。每次许可 600 秒，最近四份任务结束后各至多 1800 秒可复查，不持久化。切源、修改、关闭应清掉查看状态、撤销未用许可并忽略晚响应。

`result` 含 `config,versions,input_sha256,log_sha256,initial,frames,steps,evaluations,ci_start_step,ordinary_max_ev_angstrom,max_force_ev_angstrom,peak_index,climb_index,peaks,forward_kj_mol,reverse_kj_mol,warnings,limits` 等。初值与末轮帧均按 1 基给 `index,atoms,dihedral_deg,energy_eh,relative_a_kj_mol,relative_b_kj_mol,gradient_eh_bohr,true_force_ev_angstrom,true_max_ev_angstrom,tangent,band_force_ev_angstrom,band_max_ev_angstrom`。固定端点不定义带力和切线。两方向候选仅在收敛并分辨出唯一最高内峰且高于两端时提供。未定义用 null。`review.json` 的 `schema=molweave.path-neb/1`，`source` 为去除注释和项目标识的来源，`result` 与复核响应一致。`job.json` 与 `events.jsonl` 是重放所需的实际求值输入和有序输出，不提供用户回传执行接口。

## 0.118.0 · 准备构型路径

只读回环 `POST /api/path-seed/{inspect,preview,download,revoke}`，本机会话令牌、无查询参数、未压缩 JSON ≤192 KiB。无项目写入、网络、求解器或任务授权。各层拒绝额外字段、重复键、私有路径参数和客户端计算值。

1. `inspect` 收 `{source}`。来源严格三选一，`{kind:"example"}` 为内置甲酸，`{kind:"xyz",a,b}` 两个 UTF-8 普通 XYZ 字符串各 ≤32 KiB，`{kind:"xtb",project_id,query}` 为 A 项目及既有 `thermo-pair/preview` 的完整 `Pair` 请求。归档沿用 A/B 两份精细松弛、原质量频率、版本、登记和文件复核，不沿用热化学许可。两端须为同序气相分子。无热化学总值不代表几何不可看。
2. 返回 `kind,source_digest,formula,atoms_count,electrons,a,b,bonds,axes,alignment,warnings,blockers`。每侧 `atoms:[{index,element,x,y,z}]` 和 `geometry_sha256` 对应规范 XYZ。仅归档含另列的 `archive_sha256`。坐标 Å，编号从 1 开始。`alignment` 给出等权 `raw_rmsd,aligned_rmsd,determinant,rotation,translation`，行向量 `B_aligned = B @ rotation + translation`。`bonds` 为两端共同近邻，`axes` 每个可尝试的有向轴给 `axis:[j,k],atoms:[i,j,k,l],moving`。`blockers` 非空不可生成。
3. `preview` 重发 `source,source_digest` 加 `method,images,atoms,direction,mapping_confirmed:true,state_confirmed:true`。核实同编号同连接与两端气相中性闭壳层单重态。图像数 5、7 或 9。`linear` 的旋向须为 null，可留 `atoms:[]`。`arc` 须选连续相邻的 4 个不同编号，`direction` 取 `positive` 或 `negative`。两种都可测二面角。调用方不能指定跟随原子、角度值或原件核验标记。
4. 返回端点信息和 `method,images,atoms,direction,moving,turn_deg,frames,ready,limits,preview_id,expires_in`。每帧 `index,t,atoms,dihedral_deg,kl_angstrom,closest,closest_nonbonded,risks,warnings`，`t` 为从 0 到 1 的插值比例。`kl_angstrom` 是所选末段距离，未选时为 null。`radii_angstrom` 记录各元素的两种筛查半径。距离对象 `{i,j,distance}` 或 null，角度单位 °，未选或无定义用 null。帧中有风险则 `ready=false`、许可 null、有效期 0。其余只发一次 600 秒预览许可。
5. `download` 收 `{input,preview_id,confirmed:true}`。`input` 为原预览请求全文。重核来源、输入和逐帧结果，归档在打包后再核对两边的文件与项目快照，最终消费一次许可。下载 `MolWeave-path-seed.zip`，含 `A.xyz,B.xyz,path.xyz,frames.csv,review.json,README.txt` 与清单、许可、署名。`review.json` 使用 `molweave.path-seed/1`，XYZ 文件以可往返的十进制坐标编码。JSON 保留原顺序坐标、变换、条件、摘要和逐帧依据，不含项目标识、原注释或许可。`revoke` 收 `{preview_id}`，只撤这一笔。换源、改条件、过期、离开和迟到响应应清除旧结果。未确认 403，过期或原件失效 409，超限 413，格式或几何不支持 422。

数值层 `path_geometry.inspect(a_xyz,b_xyz)` 和 `path_geometry.seed(view,method,images,atoms,direction)` 只用于可信进程内调用，始终从原件重建 `view`，再看 `ready`。风险筛查与路径初值不构成执行许可。详见[用户手册](MANUAL.md#准备构型路径)。

## 0.117.0 · 核对两份书目

不依赖项目。仅同源回环，前缀 `/api/bibliography/files/`，POST 需工作台令牌及未压缩 JSON。无导入、外联、AI、项目写入和文件缓存。两边必须分别由用户提供。不得传文件名、路径、密钥、项目或查询参数。

- `GET example` 按需返回 `baseline,received`，各含 `ris,endnote,csl-json` 三段可另存的虚构练习文本。
- `POST check` 严格接受 `{baseline:{format,text},received:{format,text},confirmed:true}`。格式 `auto/ris/endnote/csl-json`，浏览器各自解码。单文件 8,000,000 字节、每侧 2,000,000 字符、500 条（含跳过）、20,000 个有效署名，标签格式 40,000 非空行。沿用 0.116 的单条及 CSL 结构限制。请求与返回各至多 20 MiB。
- 返回 `baseline_format,format,counts,rows,warnings,order,fingerprint,expires_at`。`format` 为副本实际格式。沿用下节的组别、字段与统计，两侧都有 1 基序号与物理行范围，按基准顺序列组，再列仅副本有的组。按显式 DOI 精确对应，无标识逐位置保留，重复只分组不配对。`order.paired` 计两边唯一 DOI 对数。`order.changed` 指这些对应项相对次序发生变化，与字段状态独立，少于两对时 false 不作判断。跨格式只比较署名文字和顺序，两侧 CSL 另查姓名结构。
- `POST summary` 和 `POST html` 重发已确认的同一正文，加 `fingerprint`（64 位小写十六进制）、`expires_at`（Unix 秒整数）。每次服务启动生成独立密钥，按版本、失效秒、两侧次序、格式与完整文本摘要核对，10 分钟内可分别下载，重新解析后再次校验。只绑定读入内容，无法感知磁盘另存。`summary` 返回 `version,baseline_format,format,counts,order,warnings,rows`。行仅含 `status,changes,baseline,received`，两侧只给序号数组。`html` 返回 `{html}`，从同一脱敏数据生成无脚本、无外链的静态打印页。两种均含全部组，省去题录值、DOI、指纹、文件名与原文。无持久许可，切换或离开撤下结果。未确认 403，过期或不符 409，超请求或响应限额 413，格式和字段不符 422。

## 0.116.0 · 核对交付书目

- 同源 `POST /api/projects/{pid}/bibliography/return` 只读 JSON，沿用工作台令牌。严格接受 `plan_id, updated_at, as_of, kind, selected_ids, reference_filter, format, text, confirmed:true`。`as_of` 取本机 `reference_window.as_of`，组别只取 `bibliography` 或 `references`。须与该组已存有序 ID、当前方案、项目修订、核对日一致。普通组传 `reference_filter:null`，正式组传已存 `{scheme,ranks}` 并按当天重验。无勾选、失效、过期分开提示。拒绝携带查询参数、密钥、文件名或任意附加字段。
- `format` 取 `auto/ris/endnote/csl-json`。发送已解码文本。文件端 8,000,000 字节，JSON 请求 10 MiB。副本和同格式现导基准各限 2,000,000 字符、500 条。读取原始顺序及行范围。异常条目仅返回受控原因，混合格式、非法编码、超限等拒绝整份。按唯一显式 DOI 对应，拒绝由标题或链接猜配。每个原位置只出现一次。
- 返回 `kind,plan_id,updated_at,as_of,reference_filter,format,counts,rows,warnings,fingerprint`。两边 `baseline/received` 中各位置有 `index,start_line,end_line,fields`。序号与行号从 1 计，基准行号为空，跳过项不含题录值。仅对照 `title,authors,journal,date,volume,issue,pages,article_number,doi,issn`。`counts` 中两侧为原条数，`matched,changed,missing,extra,duplicate,unresolved,skipped` 为各状态分组数。重复组保留全部副本位置与冲突键，缺 DOI 各列一项。仅对比本格式可复核的核心字段。
- `POST /api/projects/{pid}/bibliography/return/summary` 必须重复本次请求并携带 `fingerprint`。摘要绑定应用版本、项目、方案、日期、选择、格式、输入文本和对照内容。服务端重新核对，返回 `version,kind,format,as_of,counts,warnings,rows`。各行只含 `status,changes,baseline,received`，两侧仅为序号数组。摘要无 DOI、题录、项目标识、会话数据、原内容或指纹。指纹只校验一致性，无操作权限。服务器不保存副本，不创建导入许可。未确认 403，请求过大 413，格式或字段错误 422，选择失效或旧摘要 409。

## 0.115.0 · 同 DOI 逐项核对

同源 `POST /api/projects/{pid}`，沿用本机会话令牌、当前方案、单次预览与校补。无新项目字段。第二路只在本轮显式选择，原请求省略时继续 OpenAlex。

| 路径 | 请求、响应与副作用 |
| --- | --- |
| `/curation/compare/preview` | `{plan_id,reference_id,secondary_source?}`。后者为 `openalex` 或 `europe_pmc`。仅限当前未核实、尚无普通副本且有 DOI 的原候选。返回 `reference_id,doi,sources,queries,preview_id` 等，两路依次为 Crossref 与所选第二来源。仅本机预览。 |
| `/curation/compare` | 原参数加 `preview_id,consent:true`。两路各一次，返回 `comparison_id,original,options,differences,warnings,compared_at,source_status`。状态 `ok/partial/unavailable`。每项含 `source,record,warning`，缺项 `record=null`。有效欧洲记录另含 `identity`，如 `MED:82001` 或 `PMC:PMC6789`。不写项目。 |
| `/curation/compare/revoke` | `{plan_id,preview_id}` 或 `{plan_id,comparison_id}` 二选一，按项目、方案和票据撤销，成功 `{revoked:true}`。在第一路等待时撤销可阻止下一路。已发送的流量不能收回。不会删除已存副本或其他窗口的许可。 |
| `/curation/preview`、`/curation/save` | 仍用 `plan_id,reference_id,fields,basis,comparison_id`，保存另加这一步的 `preview_id,confirmed:true`。服务端重取对照，保存到独立普通副本 `curation`，无新增严格资格。旧副本不迁移。 |
| `/literature/doi/preview`、`/literature/doi` | `{plan_id,dois,source?}`，1–8 项，默认 `crossref`，也支持 `openalex` 或 `europe_pmc`。后者执行时同样加 `preview_id,consent:true`，保存检索与候选。逐 DOI 看 `providers`。预览可经 `/literature/doi/revoke` 用 `{plan_id,preview_id}` 单独撤销。 |

Europe PMC 仅用 `https://www.ebi.ac.uk/europepmc/webservices/rest/search`，规范小写 DOI 作为 `DOI:"…"` 的唯一引号内值，URL 编码，固定 `format=json&pageSize=4&resultType=core`。不带密钥、游标或主题字段。仅核对一个精确命中或字段一致且编号互证的一组 MED 与 PMC 镜像，镜像保留 MED。冲突或多义为 `ambiguous`，有效空页为 `not_found`，错 DOI 为 `mismatch`。错误、超时与上游拒绝不能当空页。不会跟随跳转或切换来源。复用既有署名和期刊字段映射，`pageInfo` 仅到 `pages`。披露的是必要题录字段，不保留返回全文、地址或响应正文。

预览与对照有效期各 600 秒。核对原件、项目修订和当前方案。未同意 403，失效、撤回或串票 409，非法选项或密钥 422。对照结果仅驻内存，重启失效。已明确确认保存的普通副本保留两路快照、对照时间、核对依据，须另行选择才随普通书目交付。

## 0.114.0 · 两份频率末态的 PBE0 单点复核

`POST /api/projects/{pid}/xtb/frequencies/thermo-pair/pbe0/`，当前 A 为路径项目。严格同源 JSON ≤2048 字节，拒绝查询串、额外字段、数值结果、文件、命令与路径。下称 A 定位为 `{plan_id,run_id,updated_at}`，双份请求为下节 `preview` 的原请求。

- `preview` 传双份请求加 `pair_id`（下节仍有效的双份许可）、`basis`（`def2-SVP` 或 `def2-TZVP`）、`comparable:true`。返回 `{ready,detail,preview_id,expires_in,settings,formula,electrons,basis_functions,a,b,warnings,direction,eh_to_kj_mol,identical_geometry}`。先核对两份原件和条件，配置缺失或额度不足返回 `ready:false` 且无票。预览不启动引擎。
- `run` 再加本次运行 `preview_id,confirmed:true`。原子性核销两张许可。两项目共用现有任务互斥，同项目只占一次。返回既有作业和 `xtb_pbe0_run_id`（12 位批次号），查 `GET /api/jobs/{id}`。`cancel` 传 A 定位和 `job_id,batch_id`，返回 `{cancelled:true}` 后继续查到终态。取消归入 `failed`。关窗不取消已授权作业。
- `history` 传 A 定位，返回 `{active,history,max_runs:16}`。历史无能量，按个人选择从 A 的频率运行号读取。`result` 再传 `batch_id`。按登记的另一运行与原条件重核，返回原预览的设置、两份单侧核对结果、`version,batch_id,recorded_at,record_sha256,pair_sha256,points,rows,preview_id,expires_in`。`points` 固定 A、B，含能量、轮数、网格点、Tr(DS)、SCF 轨迹、版本及摘要。`rows` 依次 `xtb_eh,pbe0_eh,xtb,pbe0,shift,zpe,pbe0_zpe,g,pbe0_g`，前两项 Eh，其余 kJ/mol。差值 B−A，`shift` 的原值栏均为空。详见[读数](MANUAL.md#用-pbe0-复核两个单点)。
- `download` 在 `result` 请求加结果 `preview_id,confirmed:true`，再次重核并交付 `MolWeave-xtb-pbe0.zip`。`revoke` 仅传本功能运行或下载 `preview_id`。仅小撤销请求可在 `pagehide` 延续。两份对照原许可按下节撤销。各许可 600 秒内一次，重启即失效。未确认 403，忙、过期、缺件或冲突 409，参数或支持范围错误 422，超限 413。

## 0.113.0 · 两份气相热化学对照

沿用 0.112 单份接口，另在 `POST /api/projects/{pid}/xtb/frequencies/thermo-pair/` 下增加四个同源操作。当前 A 为路径项目，JSON ≤1536 字节，不接收查询串、用户给出的能量、频率、质量、坐标或文件。项目只读，不调用引擎。

- `list` 接受 A 的 `{plan_id,run_id,updated_at}`，可加 `keyword`（至多 80 字）与 `offset`（整数 0–8192）。按需读取本机索引，按归档时间、项目号和运行号倒序，排除当前条目。返回 `{formula,items,total,offset,limit:30,skipped}`。条目含 `project_id,name,plan_id,run_id,updated_at,recorded_at,formula,atom_count,charge,multiplicity,linear,geometry_sha256,reason`。只作定位，`reason` 非空则不可选。损坏或不可读索引及异常记录计入 `skipped`。每份索引 ≤32 MiB，至多 2048 个项目、合计 256 MiB 和 8192 条精细频率登记，整体超限即停止。
- `preview` 传 A 单份预览六字段和 `other:{project_id,plan_id,run_id,updated_at,geometry_sha256,symmetry_number}`。A、B 共用 T 和 p，各自 σ 显式填写。同项目可选不同频率运行。服务重核两份单份原件、原质量组成与协议。只在两侧都就绪时发单次许可 `preview_id,expires_in=600`。响应 `{version,direction:"B-A",formula,ready,identical_geometry,warnings,blockers,eh_to_kj_mol,a,b,rows}` 的 `a,b` 为不含许可的单份视图。坐标点集比较不推定原子映射。任一侧有不可靠波数或条件不适用时，200 返回诊断和 `rows=[]`，不给许可。
- `rows` 每项 `{key,label,unit,a,b,delta}`。依次为 `model_eh,model,zpe,model_zpe,u,model_u,h,model_h,s,minus_ts,g,model_g`。除 `model_eh`（Eh）与 `s`（J/(mol·K)）外均为 kJ/mol。`delta` 始终为 B−A，见[计算与读表](MANUAL.md#两份气相热化学对照)。
- `download` 加 `preview_id,confirmed:true`，绑定方向、两份项目原文摘要、运行号与条件。再次核对原件，生成 `MolWeave-xtb-thermo-pair.zip` 后复查两侧文件及项目摘要，再消费许可。`revoke` 仅传 `preview_id`，与单份和其他窗口独立。它是第 12 个允许在 `pagehide` 延续的同源小撤销请求。离开通知不保证送达，过期或重启后重核。未确认 403，冲突、忙、失效 409，超限 413，不可比或参数不合法 422。

## 0.112.0 · 精细 xTB 气相热校正

只读，不新增项目字段。`POST /api/projects/{pid}/xtb/frequencies/thermo/` 下列后缀使用同源会话 JSON，≤1024 字节，不接收查询串、外来文件、频率、质量、能量或引擎参数。

- `preview` 必填 `{plan_id,run_id,updated_at,temperature_k,pressure_kpa,symmetry_number}`。`run_id` 为已完成的频率运行，须核验精细松弛、原质量、原坐标及双步长梯度。T 为 1–5000 K，分压 0.001–10000 kPa，σ 是用户核实的整数 1–120，线性只允许 1 或 2。
- 响应含 `conditions,source,atoms,linear,mass_amu,moments_amu_angstrom2,rotational_temperatures_k,modes,components,totals,warnings,blockers,ready`。`source.energy_eh` 来自频率中心，`source.source_run_id` 为松弛运行。U/H/G/ZPE 校正为 kJ/mol，S 为 J/(mol·K)。任一档非正、低正频 <100 cm⁻¹、原有步长不确定或经典转动等条件不合格时，200 仅供诊断，`ready=false,totals=null,components=[]`，不给许可。可用时发 `preview_id,expires_in=600`。
- `download` 同一组字段另加 `preview_id,confirmed:true`。重读原件并单次消费，返回 `MolWeave-xtb-thermo.zip`（`kind=xtb-rrho`），含末态坐标、原质量、运行标识与时间、摘要、数值、分项和逐模表，详见[气相热化学](MANUAL.md#气相热化学)。未确认 403，过期、重放、忙或原件冲突 409，超限 413，无效条件 422。
- `revoke` 仅传 `preview_id`，精确撤销并返回 `{"revoked":true}`。这是第 11 个允许在 `pagehide` 延续的同源微小撤销请求，计算和下载不延续。清除、切换和迟到响应须失效，异常离开不保证送达，重启或过期需重新核对。

## 0.111.0 · 文献核对日

- `GET /api/reference-day` 只读，返回 `{"as_of":"2028-02-29","window_start":"2026-02-28"}` 这类日期对象。核对日取本机服务收到请求时的本地日，一次请求共用。两年前周年日和当日均计入，无同月日则取 2 月 28 日。事件时间仍为 UTC。没有设置审阅日的产品接口。
- 有方案且有题录的项目 GET 与各保存响应增加相同结构的 `reference_window`，按当天重评文献。日期不全、未知、未来、过期不满足严格窗口。原 `project.json` 不写入此字段。保存普通校补副本、勾选普通或严格书目时不把当日文献视图写回原条目。实际审阅、换表、合并新题录仍受原规则约束。
- 工作台对有题录项目的 `POST /references`、`GET /references.csl.json`、`POST /export` 发送单个 `X-MolWeave-Reference-Day`，值为本页核对日。服务按原访问规则校验，日期与本次不符、格式异常或重复返回 409，未执行操作。旧客户端省略时仍按本次重核。检索已预览的明确日期区间沿用原条件，日期条件或有日期签发的预览变化时须重新核对。
- 完整报告的 `metadata/project.json.reference_window` 与 HTML、Markdown 的第 04 节记录生成时的核对日。收件核对这一版式、日期范围和严格条目，不以收件日重分类。原未记录核对日的历史报告继续按原合同核查。

## 0.110.0 · 同刊换词

- 本机同源 `POST /api/projects/{pid}/literature/journal-retry`，仅 UTF-8 JSON 正文，限 24 KiB。会话令牌沿用原请求头。不得加 URL 参数、API 密钥、网络授权或其他字段。必填 `plan_id, updated_at, index, return_id`。后两项分别为 `search_history` 的零基位置和唯一的 32 位小写十六进制清单号。
- 原轮须为当前方案的 `online`，仅有 `cn_crossref`、`cnjournals` 或 `cn_doaj` 之一，目录解析出一个主刊号，且有主题，来源为 `ok/partial/empty`。按当前目录重建并复核原请求、绝对日期、明确的 `include_partial_dates`、逐次清单摘要和来源状态。老记录缺必要条件不猜。0.110 的国内索引有页内统计时在 `providers[]` 增加可选 `page_stats:{received,title_misses}`，分别为此页送入筛选的位置数和未命中首个中文主题的题名数。后者仅用于国内 Crossref。原 `date_stats` 是核对过题名等字段后、去重前的日期计数。不得由空清单反推上游空页。
- 初次响应回显 `project_id` 和四个绑定字段，返回 `journal:{name,english_name,issn}, source, upstream, original, topics, outcome, rows, warnings`。`original` 含 `terms,sources,date_from,date_to,limit,page,include_partial_dates`。`outcome` 含 `status,count,imprecise_dates,incomplete_records,date_stats,summary`，缺统计用 `null`。`rows` 按主题位序列出对应译词和改变范围的相关查法，复用本机词表，不替换期刊条件。`options=null, previous=[], omitted=0`。
- 追加 `topics` 字符串数组，必须与原主题等长，改动至少一项，不能塞入刊名或重复项。服务端原位替换，复用普通检索词校验并返回第一页 `options`。`previous` 仅列当前方案同主刊号且逐项主题和次序一致的可复核单路记录，优先同条件，每组按历史下标倒序，最多 12 项，`omitted` 为超出项数。每行有 `index,return_id,source,upstream,topics,date_from,date_to,page,limit,include_partial_dates,outcome,same,differences`。`same` 核对完整公开请求及日期规则，不比较本地等待时长和访问凭据。失败或未发送按状态另示。无可复盘记录不能声称从未查询。
- 用户明确选择带入时再传相同参数加 `apply:true`。再次核对后作废项目内旧 `literature` 预览及仍在途的写回许可。不改项目、不发查询、不签发权限。匿名临时编辑默认等待 10 秒。重新预览、勾选和确认联网沿用原接口。403 会话或来源不符，409 记录、方案或修订不符，413 超限，422 格式、改词或范围不支持。

## 0.109.0 · 垂直自旋差复核与交付

沿用下节本机 `/api/projects/{pid}/metal-spin/` 前缀、令牌、24 KiB 严格 JSON。仅在当前项目选择 `metal-dft` 且有成功配对时使用。见[步骤与读法](MANUAL.md#复核与交付垂直自旋差)和[接口操作](AI_MANUAL.md#复核与交付垂直自旋差)。

| POST | 请求 | 返回 |
| --- | --- | --- |
| `compare` | `updated_at,plan_id,run_ids`，1 或 2 个不同的 12 位小写十六进制短号 | `version,records,change_eh,change_kj_mol,sign_changed,files,warnings,preview_id,expires_in` |
| `compare-export` | 同序原请求加 `preview_id,confirmed:true` | 重核并生成 `MolWeave-metal-review.zip`，固定九件，内容合计不足 1 MiB |
| `compare-revoke` | `preview_id` | `revoked:true`，按项目和动作隔离，只撤此预览 |

- `records` 沿用 `result` 并增加 `producer_version` 和由原占据数列核对的 `occupations[{multiplicity,alpha,beta,orbitals}]`。双份固定按 PBE、PBE0 排列，变化为后者 Δ 减前者 Δ，严格异号才标记变号。单份的两项变化量和变号标记均为空。只信本机原件，以记录指纹、请求顺序、结果读数和项目快照绑定，600 秒单次下载。过期、换选、冲突、核验失败须重新预览。
- 沿用原始 v1 记录。相同项目、坐标、配位与态集合、共同数值控制、逐态网格点数及依赖版本，AO 重叠逐元绝对差不超过 10⁻¹⁰。不同试算程序小版本可在上述条件下复核。无新运行、落盘、引擎或数据导入权限。

## 0.108.0 · 六水合铁两态垂直试算

仅 [指定的金属 DFT 气相模型](MANUAL.md#六水合铁的两态垂直试算)，单独授权，保留下方四个准备动作。新增同源 POST，仍在 `/api/projects/{pid}/metal-spin/`，同样严格令牌与 24 KiB JSON 限额。操作次序与解释见 [AI 接口说明](AI_MANUAL.md#核对六水合铁两态试算)。

| 动作 | 请求 | 返回或约束 |
| --- | --- | --- |
| `run-preview` | 下方 `preview` 请求加 `worksheet_id, method` | `ready,detail,settings,method,waters,source_sha256,xyz_sha256,warnings,preview_id,expires_in`。无引擎不发票 |
| `run-revoke` | 试算 `preview_id` | 仅撤销这次试算预览 |
| `run` | `run-preview` 请求再加试算 `preview_id, confirmed:true` | 单次同时要求准备与试算凭据，返回任务和 `metal_run_id`。同一项目独占，串行后台执行 |
| `history` | `updated_at, plan_id` | `active, history, max_runs`，不返回能量 |
| `cancel` | `history` 请求加 `job_id, run_id` | 保存前尽力中止本项目本次任务 |
| `result` | `history` 请求加 `run_id` | 重验原件，返回 `selection, settings, waters, states, versions, observations, warnings`、方法和来源、`delta_eh, delta_kj_mol, record_sha256` |

- 仅服务端重建固定输入。工作目录执行受控的 `_metal_worker.py`，不加载用户代码。两态均须收敛，M=5 减 M=1。`states[].spin` 为 M−1，准备单仍为总自旋 S。失败、过期、丢件和冲突不得沿用数字。
- 独立 `metal-spin-local` 目录，每批预留 2 MiB 和 5 个文件，最多 16 批。仍受项目容量上限约束。原项目清单、通用运行入口、报告和准备包不变。

## 0.107.0 · 单中心配位与垂直自旋准备

同源 `POST /api/projects/{pid}/metal-spin/{action}`，带本机令牌，严格 JSON ≤24 KiB，不接受客户端坐标、计算选项或读数。仅在已有 `metal-dft` 或 `metal-casscf` 规划复核。无项目迁移、任务、写回、远程服务或外部程序。沿用未选或已选规划，`plan_id` 必须等于已保存的 `selected_plan_id`（含 `null`）。

| action | 请求字段 | 结果 |
| --- | --- | --- |
| `inspect` | `updated_at, plan_id` | 结构 S 含 `source_sha256, xyz_sha256, example, formula, atom_count, charge, multiplicity, electrons, metal_index, warnings` 与 `atoms[{index,element,x,y,z,distance,eligible}]` |
| `preview` | 同上加 `source_sha256, center, donors, oxidation, closed_shell_ligands, multiplicities` | `structure:S, selection, ligand_charge, d_electrons, distances[{index,element,distance}], angles[{a,b,degrees}], states[{multiplicity,spin,n_alpha,n_beta,s2}], warnings, preview_id, expires_in` |
| `export` | 原预览请求加 `preview_id, confirmed:true` | 重核、重算并消费本次确认，返回 `MolWeave-metal-spin.zip`，含坐标，无能量 |
| `revoke` | `preview_id` | 对本项目指定许可撤销，返回 `{"revoked":true}` |

- 用 `molweave.metal_spin.inspect(store, project)` 重解析并核对登记、原始 XYZ 和整理坐标，再用 `prepare(structure, selection)` 重算。一个未分片的气相普通 XYZ，primary/complex，3–128 原子，≤128 KiB，单个 Sc–Zn，配体 H/B/C/N/O/F/Si/P/S/Cl/Br，电荷 −6 至 +6。参见[用户操作和限制](MANUAL.md#配位与自旋准备单)。
- `center` 与 `donors` 用原件一基原子号。手选 2–8 个互异非氢供体，按选中顺序列距离（Å）和供体组合在中心的夹角（°）。多重度有序二元组。`s2` 是目标 S(S+1)，单位 ℏ²。仅显式假设配体闭壳层时提供局部 d 计数，否则为 `null`。
- 许可仅在本机内存保留 600 秒，绑定项目、修订、已选方案、原件和全部选择。换源、改选、离开、重启、撤销、使用后须重新预览。无同意 403，原件或许可冲突 409，越限 413，输入不适用 422。结构图仅用于投影定位。准备单不能充作运行许可、论文证据或计算结果。

## 0.106.0 · 同源单点的几何横轴

沿用下节的项目、选择、限制、原件回放及一次性许可。定义 Q 为原 `preview` 请求 `{updated_at,selections,reference}`。只在本机按需复核，数据不写入项目、普通报告、网络检索或 AI。原手选模式仍省略 `metric`，响应与 ZIP 字段不变。

- `POST /api/projects/{pid}/sibling-energy/atoms` 只收 Q。完整复核后给 `elements` 与按手选顺序的 `models[{index,project_id,run_id,xyz_sha256,original_sha256,coordinates}]`。坐标为原件 XYZ 按行读取的三列 Å 数值，未对齐。不发下载许可。
- `preview` 可在 Q 上加 `metric:{kind,atoms}`，仅允许 `height`（X,A,B,C）、`distance`（A,B）、`angle`（A,B,C）、`dihedral`（A,B,C,D）。全为互异的 1 基整数，按实际原子数校验。响应增加 `geometry:{metric,elements,label,unit,values:[{index,value,reason,original_sha256}]}`，与 `rows` 同序。值为有限数值（Å 或 °），未定义时返回 `null` 和原因，仍保留零点与能量。原始 XYZ 文本 SHA 与整理后 XYZ 的 SHA 分列。
- `export` 需复交相同 Q 与相同的可选 `metric`，另附 `preview_id,confirmed:true`。改变几何量、编号次序、模型、运行或零点会使旧票据不适用。沿用 13 件 ZIP，几何模式 `comparison.json` 增加 `geometry`，`energies.csv` 追加 `metric,atoms,unit,value,reason,original_sha256`。编号空格分隔，未定义值留空。无坐标原文、内部 ID 或许可。点图仅绘可定义项。详见[用户手册](MANUAL.md#同源模型的几何横轴)。

## 0.105.0 · 同源单点对照

`POST /api/projects/{pid}/sibling-energy/{list,preview,export,revoke}`。同源令牌，严格 JSON ≤24 KiB。仅从已保存的单一文字体系或其直接补结构项目进入。按需查，本机只读，无新后台任务或项目写入。

- `list` 只收入口项目的 `updated_at`。回 `parent_id,updated_at,projects,warnings`。以 `model_origin` 与本机来源回执找关联，按创建时间、项目编号排序，最多 256 项、1,024 条记录。各项含项目和 XYZ 摘要、电子态及方案提示，`runs[]` 给运行编号、时间、选择摘要与阻断原因。此时未重放能量。
- `preview` 收 `updated_at,selections:[{project_id,run_id,sha256}],reference`。手选 2–12 份不同模型，每项目一次，参照用 1 基序号。锁定原问题和模型，重建 XYZ、作业输入，逐一复核日志、结果 JSON、体数据几何和摘要。每次运行所核输出上限 16 MiB。限本机中性单重态、非周期气相 RKS PBE0/def2-SVP 固定几何、网格 3、同元素次序及软件版本和控制。拒绝重复坐标和不相容记录。回 `rows`（含源编号、运行时间、XYZ/输入/日志/结果 SHA-256、`energy_eh` 与 `relative_kj_mol` 十进制字符串），方法、版本、换算因子、参照、提示与有效期。
- `export` 加同一预览 `preview_id,confirmed:true`，重新核验后一次性给 `MolWeave-sibling-energy.zip`，去掉本机标识、坐标和日志。待取消的 `revoke` 只收 `preview_id`。许可按入口、版本、顺序、内容和参照隔离，最长 600 秒，重启失效。403 缺授权，409 失效或证据异常，422 请求或选择不合，413 超过请求上限。
- 新建补结构项目在本机保留 `model_question_sha256`，新单点事件用 `model_point_sha256` 绑定运行与产物。0.103–0.104 沿用原有来源与可重放证据，不回写。完整报告不包含这两项私有摘要。旧原帧入口仍使用自己的来源回执。

## 0.104.0 · 题名初筛与单轮返回

`POST /api/projects/{pid}/reading/focus` 只读。与 `/reading` 同源、同一项目锁和令牌限制，正文为至多 16 KiB 的 JSON。只接收以下六个必填字段。

| 字段 | 含义 |
| --- | --- |
| `plan_id, updated_at` | 当前方案及当前项目修订 |
| `terms, also, separate` | 三个数组，每组 0–8 个词或短语，每项 1–64 字，须含文字或数字。组内规范化去重，保留首次拼写。首组空时取建议词，第二组空时不加条件，第三组空时不旁列 |
| `return_id` | `null` 用当前一般文库。指定单轮时传本项目该方案有清单的 `search_history[].return_id`，32 位小写十六进制 |

- 保留 `/reading` 的 `terms, suggestions, rows, warnings, snapshot_id`，顶层 `rows` 仍按一般文库首组判定。新增 `focus={updated_at,return_id,also,separate,rows}`。文库按当前原序。单轮按已核对清单逐位置返回，来源状态见同次 `providers`。不按题名或 DOI 合并。
- `focus.rows[]` 含 `title,bibliography_id,status,reason,first,also,separate,occurrence`。不能唯一回指时 `bibliography_id=null`。三组各含 `hits:[{term,start,end}]` 和 `doubtful:string[]`。每词首个明确命中以原串 Unicode 码点、从 0 起的 `[start,end)` 定位。每组任选一项，启用的前两组须同时满足。`matched` 符合，`conflict` 符合且含干扰词，`separate` 含干扰词但未满足所需组，`review` 待判断，`missed` 未命中。均保留。
- `occurrence` 在一般文库为 `null`，单轮为 `{source,position,doi,journal,date,metadata_incomplete,metadata_conflict,curated,abstract_hits}`。页内位置从 1 起，未知为 `null`。摘要只传原清单已存词组，未记录为 `null`，不参与本次判定。条目不可用时不猜内容。
- 不写项目、报告或筛读。暂选仍需用户明确加入本机书目草稿并另行保存。`/reading/preview` 和 `/reading/order` 保持原授权及资格检查，单轮还须核对快照中的清单、原题名与当前文库映射，禁止跨轮借用。用户词组不写入 AI 请求。旧快照、轮次或方案冲突返回 409，非法输入 422，超量 413。

## 0.103.0 · 给保存的文字体系补充结构

沿用同源回环、会话 token 和项目锁。`POST /api/projects/{pid}/complete-model/{preview,create,revoke}` 只收 JSON 正文，最多 4 MiB。无上传路径、命令、隐式联网或任务。每次只替换一个实际保存为 `description` 的体系，允许未选方案。以下是已打开水分子项目的预览请求示意，修订值与方案必须取自当前项目。

```json
{"updated_at":"<当前 updated_at>","plan_id":null,"system_id":"s1","source":"example","format":"xyz","text":"","charge":0,"multiplicity":1}
```

- `preview` 全字段必填。`system_id` 为原顺序 s1–s8，`plan_id` 须与 `selected_plan_id` 一致。`source=text` 只接收 XYZ、POSCAR 或 P1 CIF（`format=xyz|poscar|cif`），结构文本最多 1 MiB UTF-8，开头可带一个 BOM。`source=example` 只接受 `xyz` 和空 `text`，后端从内置水分子生成教学 XYZ。电荷为 −999 至 999 整数，多重度为 1 至 999 整数，各自可为 `null`。原位置的分片清空，未知态不补值，原有解析与化学限制继续生效。
- 响应含 `project_name,system_id,source,format,structure_sha256,structure,plans,warnings,previous_plan_id,preview_id,expires_in`。SHA-256 取 `structure.original` 的 UTF-8。项目名从体系名加后缀生成。重放其它结构时校验原件、XYZ 及结构记录，不能原样复现或含 SMILES 初猜则拒绝。保留方向、溶剂、体系名称、角色、次序和其余输入。只作本机预览，不写项目。
- `create` 重发完整原请求，并加 `preview_id` 与 `confirmed:true`。只认当前会话签发的单次许可，最长 600 秒。锁内复核源项目全内容、修订、选择、请求、结构和新方案。暂存新项目、生成结构资料并重读，发布前再次核对源和许可。返回独立项目，`selected_plan_id=null`，没有原证据、选择、任务或许可。`model_origin={source_project_id,system_id,source,format,structure_sha256}` 和创建事件中的 `model_origin_sha256` 只在本机追溯，不随完整报告分发。原项目移走后仍可使用新项目。
- `revoke` 只收 `{"preview_id":"…"}`，仅撤销该项目此入口对应的一份许可，返回 `{"revoked":true}`。编辑、取消和离开时弃用旧响应，页面退出仅对该小型撤销请求允许 keepalive。异常断开不能保证送达。403 未确认或会话无效，409 过期、已用、源变化、忙或原件不符，413 超量，422 格式、范围或状态错误。

## 0.102.0 · 同档比较两种方法的本机位点网格

仅本机，沿用同源令牌、严格 JSON 和 4096 字节上限。`POST /api/projects/{pid}/site-grid/` 下新增四个只读操作。要求当前原项目与用户另选的项目不同，方案分别为 `cp2k-pbe`、`cp2k-pbe-d3`。无上传、自动选批、启动或写回。旧单批复核许可独立。

| 后缀 | 输入与响应 |
| --- | --- |
| `compare-options` | `result` 的五个字段 `updated_at,plan_id,run_id,records,site_grid_run_id` 加 `receipt_sha256,other_project_id`。复核当前原件，读取指定项目的批次登记。返回 `other_project_id,plan_id,revision_sha256,batches`，按时间倒序至多 8 条成功记录，仅 `id,created_at,systems,batch_sha256`。索引不证明另一批合格。 |
| `compare` | 上项请求再加 `revision_sha256,other_grid_run_id`。只接受用户选择的同序批次。返回 `site-grid-compare-v1` 回执与 `preview_id,expires_in`。 |
| `compare-download` | 比较请求再加 `preview_id,consent:true`。重读两边原件，打包后再验，消费 600 秒单次许可，返回 `MolWeave-site-grid-compare.zip`。 |
| `compare-revoke` | 仅 `preview_id`，精确撤销比较许可。加入下一节同源离页撤销白名单，不用于计算、导出或其他请求。 |

按旧登记的有序批次摘要重建匹配的源运行。核对晶胞、元素与输入坐标、电子态、周期条件、k 点、CP2K 与共享数据文件摘要、完整八点输入、日志、力与同档网格。禁止自动换向，单边反向、同方法、失败批次、错配或旧票均拒绝。两份原项目按编号顺序占用现有互斥锁，比较与下载共用两席并发上限，撤销不等待读数。

回执 `settings` 仅含共用的程序版本、基组与赝势、k 网格及数值控制，`methods.pbe,d3` 各含方案、项目版本、源运行号、本机批次号、时间、体系序号、登记与原件摘要、原八点 `points`。`rows` 按 a、b、c、d 返回两项 Ry、各自整胞 B−A、`delta`（D3 档减同网格 PBE 档）与 `vs_base`（该差减 a 档）。`changes` 返回五条有向差。按原打印十进制串相减，保留 `exact_eh`。`receipt_sha256` 覆盖去掉自身和临时许可字段的回执。ZIP 含 `comparison.json`、`comparison.svg`、`levels.csv`、`changes.csv`、`points.csv`、使用说明、软件署名、清单及校验，不含坐标、标题、路径、项目 ID 或原始日志。

## 0.101.0 · 离开页面时撤销位点和 DOI 预览

沿用同源、令牌、项目作用域及短期一次许可。无新接口、项目字段或自动重试。仅在 `pagehide` 同步清理时允许下列本机 `POST /api/projects/{pid}/` 使用 `fetch keepalive`。路径中 `pid` 为 32 位小写十六进制，无查询串和片段。请求体严格为 `{"preview_id":"…"}`，其中值是 32 个 ASCII 字母、数字、下划线或连字符。无文件、外部地址或附加字段。

| 后缀 | 仅撤销当前页面持有的许可 |
| --- | --- |
| `site-energy/revoke` | 原项目的位点对照 |
| `site-grid/revoke` | 便携输入或回传核验 |
| `site-grid/local-revoke` | 本机八点运行前的预览或成功记录的复核下载 |
| `doi-finder/revoke` | 联网预览或本机、联网结果。可用已知请求号撤销它对应的迟到结果。 |

服务确认撤销返回 `{"revoked":true}`。无效、过期、已用或错误作用域返回 409。错误令牌与畸形请求仍拒绝。畸形撤销请求不得顺带销毁有效许可。关闭对话框、选项改变时沿用普通撤销。标签切换或窗口失焦不触发离开，往返缓存恢复不复用旧预览。无票不发，迟到旧撤销不能清除新票。不得将延续请求用于启动、取消任务、上传、搜索、导出或保存。

服务端仍按签发时间限制 600 秒，许可使用、替换和服务重启沿用原规则。浏览器异常中止、服务不可达或响应中尚未取得标识时，不能假定撤销已完成。已接受的批次及已写入的记录不受撤销影响。

## 0.100.0 · 对照本机题录中的 DOI

沿用 0.97 的 `POST /api/projects/{pid}/doi-finder/`、本机令牌与原件资格。以下 `B` 仅含 `plan_id,updated_at,reference_id`。保留 schema 1 和原导入、校补、检索及导出接口。

- `file-preview` 提交 `B` 加 `format`（`auto / ris / endnote / bibtex`）、`text`。该路径请求最多 12,001,024 字节，文本最多 2,000,000 字符、500 个原位置。界面选文件限 8,000,000 字节，只送解码文本。最多同时解析两份。只对照期刊条目，不解包、不请求外站、不导入文件。
- 返回 `{reference_id,provider:"local",format,source_sha256,returned,items,skipped,notes,result_id,expires_in}`。`format` 为解析得到的具体格式。摘要按输入字符串 UTF-8 字节计算，在解析换行之前取值。`returned` 含跳过，`position,start_line,end_line` 为 1 基。跳过项给 `reason`。其余列 `doi,url,title,journal,issns,date,volume,issue,pages,article_number,authors,warnings,checks,blocked_reason,can_apply,requires_translation`。`checks` 沿用线上八项，再列署名和 DOI。按刊、年、卷、首页或文章号交叉定位，检查题名、署名、期号等冲突。同 DOI 多位置不折叠，若仍有多个合格 DOI 则不准带入。题名不做大小写折叠或相似度推断。中英文须额外由本人确认。
- `file-apply` 最多 8192 字节，传 `B` 加实际 `format,source_sha256,result_id,position,doi,reviewed:true,translation_reviewed`。末项须为与所选记录 `requires_translation` 相同的布尔值。返回 `{reference_id,position,doi}`，仅供当前校补草稿填空。原件、勾选和其他字段不变。服务只留有界、一次性摘要许可，最长 600 秒，绑定当前条目、修订、方案、重复情况、格式与具体文本。沿用 `revoke {preview_id:result_id}`。换源、切模式或退出撤销，重启失效。新预览取代同项目旧许可。请求超限 413，内容无效 422，未确认 403，失效 409。
- `search` 失败沿用 502 与 `error`，区分等待超时、限流和有效空清单。仅有可用等待时间时另给 `retry_after_seconds` 和 UTC `retry_at`，提示含本机时区。无自动重试、后台换源或上游错误原文。

## 0.99.0 · 本机位点网格八点

同下节原机的 `Q={updated_at,plan_id,run_id,records:[A,B]}`。每项仅 `system_id,input_sha256,output_sha256`。有序角色、程序数据、原项目登记与批次均需重验。仅当前项目令牌授权的 `POST /api/projects/{pid}/site-grid/`，每项 JSON 上限 4096 字节，拒绝额外字段。无文件上传、路径、命令或可调参数。与下节便携许可分开。

| 后缀 | 请求 | 用途 |
| --- | --- | --- |
| `local` | Q | 同 `preview` 加 `local={ready,detail,point_seconds,total_seconds,points,threads,max_batches,reserve_mib,history,active}`。只核对文件和登记。新本机预览替换该项目的旧本机许可。 |
| `run` | Q 加本机 `preview_id,consent:true` | 消耗一次本机授权，按管理员配置执行 8 个独立单点。返回 job。 |
| `cancel` | `job_id,plan_id,run_id` | 同项目、同原运行的活动任务可请求取消，等待任务终态。已进入最终保存时拒绝取消。 |
| `result` | Q 加 `site_grid_run_id` | 按原件重放成功记录，返回下节 `verify` 的读数、`archive_sha256:null` 和 `local` 证据，换发新的一次下载许可。 |
| `review` | 同 `result` 加新 `preview_id,consent:true` | 重新核验并下载 `MolWeave-site-grid-local.zip`。不含原件和本机路径。 |
| `local-revoke` | `preview_id` | 撤回一个未消费的本机许可。不取消任务。 |

`GET /api/jobs/{id}` 返回 `id,project_id,status,message,site_grid_run_id,completed,point`。32 位十六进制作业号仅在当前会话有效，12 位原 `run_id` 标识位点来源，12 位 `site_grid_run_id` 标识新批次。`queued/running/success/failed` 沿用单写队列。取消的终态也是 `failed`。关页不停止计算，可经同次同序 `local.active` 重新连接。许可限 600 秒，启动后不受预览到期影响。服务重启后无旧许可或自动续算。

`history` 只列同源同序的 `id,created_at,status,completed,failed_point,message,batch_sha256`，状态为 `success/failed/cancelled`。成功仅说明登记时已完成，重开和下载必须核对原件。结果 `local` 另含 `installation_sha256,evidence_sha256,command,threads,point_seconds,total_seconds`。`local.command` 对应本机 `cp2k -i input.inp`，顶层 `command` 保留便携示例。独立目录串行单线程，600 秒每点，共 4800 秒，512 MiB 临时区。原始标准输出每点限 2 MiB、输入 64 KiB，合计 12 MiB，另限标准错误每点 256 KiB。

原项目旁的 `site-grid-local/{批次号}-{登记摘要}/record.json` 绑定同一有序来源和安装文件摘要，成功时同目录保存八个子目录的 `input.inp,run.out,stderr.txt`。在同一文件系统完整写入后再改名发布。失败或取消仅登记诊断。不改 `project.json`、原位点记录及常规报告。每项目限 8 批，每批预留 16 MiB 和 25 个文件。摘要用于一致性核对，无签名或身份认证含义。

## 0.98.0 · 位点能量的网格对照

沿用项目会话令牌。以下均为 `POST /api/projects/{pid}/site-grid/` 下的 JSON，请求体不得有额外字段。Q 为 `{updated_at,plan_id,run_id,records}`，沿用位点对照的记录身份，仅允许同一运行中有序、不同的 A、B。保留原来的体相网格合同。此处不启动作业，不改项目，不登记外部结果。

| 后缀 | 请求 | 返回与权限 |
| --- | --- | --- |
| `preview` | Q | 重验原项目、登记、输入与日志。返回 `preview_id,expires_in,batch_sha256,source,points,command,warnings`，替换同项目的网格许可。 |
| `inputs` | Q 加 `preview_id,consent:true` | 一次 `MolWeave-site-grid-inputs.zip`，仍允许用该票核验一次。无需先下载。 |
| `verify` | 同上，加 `archive` 或 `files` 二选一 | 重新构造八个输入并核验回传原件。成功时换发新 `preview_id`，另有 `receipt_sha256,archive_sha256,rows,changes,baseline_repeat` 和逐点证据。 |
| `download` | Q 加新 `preview_id,consent:true` 与同一回传内容 | 独立重核后一次下载 `MolWeave-site-grid-review.zip`。不含坐标正文和日志。 |
| `revoke` | 仅 `preview_id` | 撤销当前许可，返回 `revoked=true`。核验响应尚在传递时可用原票撤销。 |

- 标准输入固定 CP2K 2025.1、ENERGY_FORCE、PBE 或 PBE-D3、EPS_SCF 1e−7。`source` 为原 A/B 核验结果。`points` 遍历 a、b、c、d，每档按 A、B 排列。目录 `7{key}{system_id}`，只改变 CUTOFF / REL_CUTOFF 两项，依次 500/60、750/60、500/85、750/85 Ry。
- `archive` 是整个普通 ZIP 的标准 Base64。`files` 是十六个 `目录/deck.inp`、`目录/run.out` 相对名到各自 Base64 的映射，此时 `archive_sha256` 为空。无数据 URL 前缀。压缩后及原件合计各 ≤12 MiB，单份输入 ≤64 KiB、输出 ≤2 MiB。控制请求 ≤4096 B，带回传的请求 ≤16 MiB + 8192 B。只在内存处理。
- `points` 核对后提供 `energy_printed,scf_steps,evidence_lines,orbitals,pw_meshes,max_force,max_atoms,forces_sha256` 及输入输出 SHA-256。力为 Eh/bohr，行号与原子号从 1 起。`rows[].delta` 是本档整胞 B−A，`vs_base` 再减回传 a。`changes[].change` 是 to 减 from，含原项目到 a。`baseline_repeat.A/B` 为各自回传 a 减原读数。各差以 `exact_eh` 十进制字符串保留，另列 `eh,ev,kj_mol`，按整胞换算。输入与日志可见控制相符不等于认证执行或证明网格收敛。
- 许可 600 秒。拒绝无同意或无权请求、失效或错配、超限和无效文件，分别提示 403、409、413 或 422。改选、错误、关闭或重启均须清除结果并重新预览。

## 0.97.0 · 查找缺失的 DOI

仅当前方案中已保存、无 DOI 的未核候选或普通副本。沿用本机令牌、同源 JSON POST，路径均在 `/api/projects/{pid}/doi-finder/`，请求至多 8192 字节。无项目写入，不进检索历史。不得附加密钥、作者、备注或项目文本。

- `preview` 提交 `{plan_id, updated_at, reference_id, query}`。单行题名 `{mode:"title",title:"CO on a model oxide"}`，或 `{mode:"index",issn:"0567-7351",year:"2025",volume:"83",locator:"52"}`。只接受明确的一路。题名 2–500 字，卷与首页或文章号各 1–32 位，ASCII 字母数字及内部连字符、点，定位号须含数字，页段取首页。返回 `preview_id,expires_in,reference_id,provider,endpoint,params`。唯一上游 `GET https://api.crossref.org/works`，`query.bibliographic` 为整理空白的公开题名或 `2025 83 52`，后一种另加 `filter=issn:0567-7351`。固定 `rows=5`、`select=DOI,type,title,container-title,ISSN,issued,volume,issue,page,article-number`。
- `search` 重交同一正文加 `preview_id, consent:true`。共用 Crossref 串行限流，不跟随重定向，不自动重试。返回同一请求说明、`result_id, expires_in, returned, items, skipped, notes`。保留 1 基位置。仅列有规范 DOI 的 journal-article，单刊要求返回条目本身明确包含目标 ISSN。比对基于保存的原件，不以查询词代替原题。`checks[].status` 取 `same / different / partial / missing`，同题多 DOI 保留各项。仅提示，不给相似度结论。
- `apply` 重交预览正文加 `result_id,position,doi,reviewed:true`。返回 `{reference_id,position,doi}`，仅供用户确认后填入空 DOI。两阶段各单次，最长各 600 秒，绑定来源内容、项目、方案、修订和查询。`revoke` 传 `{preview_id}`，也接受结果号。新预览替换同项目旧许可，旧响应不得回填。无效输入 422，越限 413，未许可 403，失效 409，上游失败 502。
- 独立使用既有 `curation/preview`、`curation/save`。以无 DOI 普通副本为起点时 `reference_id` 填该副本 ID，必须补入非空有效 DOI。原件仍在，普通书目只展示未被取代版本，撤回先撤最新一份。仅手工校补与普通勾选会写入，不新增证据资格。

## 0.96.0 · 比较两种方法

- 原手选与附件模式保留。新增一次性 `POST /api/report/site/prepare` 形态 `{consent:true,reports:[{bytes,sha256,expected,plan_id,run_id,systems},…]}`，只允许两个互异完整报告。每份均按 0.95 的原件与手选形态核对，须 PBE 和 PBE-D3 各一，角色数相同且为 2、3 或 5。各报告可来自不同项目。
- `POST /api/report/site/check` 的 `X-MolWeave-Check: methods` 仅可消费本形态许可，原序拼接两份 ZIP，合计 256 MiB 以内。每份标准报告 0.91.0 起，展开和索引限制同单包。两份 SHA-256 和长度均核过后，按原件独立重放，逐角色核输入坐标和晶格十进制、元素、状态、CP2K 版本与数值控制，只允许预定的色散处理差异。拒绝错位，不自动翻转。其余会话、限时、互斥、撤销与旧模式相同。
- 响应 `{version,mode:"methods",expires_in,reports,change,notes,csv,receipt}`。`reports` 固定 PBE 在前，PBE-D3 在后，含 `{index,report,result,locations}`，`index` 为原请求 1 基序号。`change` 中 `delta` 与 `frozen` 同单方法结构，数值逐项由 PBE-D3 的方法内差减 PBE 的方法内差，用打印十进制 Eh 后换算，三体系不扣客体。`csv` 含 UTF-8 BOM，回执和表格供本机保存。详见[方法核对](AI_MANUAL.md#比较两种方法)。

## 0.95.0 · 完整报告与位点对照包

原 `POST /api/report/check` 新增 `site_runs:[{run_id,plan_id,systems:[{system_id,atom_count}]}]`，空数组表示没有可选批次。此处仅据登记筛选，复核在另一次用户确认后进行。适用完整报告 0.91.0 至 0.130.0，要求原项目有逐点受力登记，位点附件版本为 0.94.0、0.95.0、0.96.0、0.97.0、0.98.0、0.99.0、0.100.0、0.101.0、0.102.0、0.103.0、0.104.0、0.105.0、0.106.0、0.107.0、0.108.0、0.109.0、0.110.0、0.111.0、0.112.0、0.113.0、0.114.0、0.115.0、0.116.0、0.117.0、0.118.0、0.119.0、0.120.0、0.121.0、0.122.0、0.123.0、0.124.0、0.125.0、0.126.0、0.127.0、0.128.0、0.129.0 或 0.130.0。原一般报告检查仍从 0.76.0 开始。

以下接口均为本机 POST，沿用会话令牌、来源、内容长度和禁止缓存规则。无 URL 参数、文件名或项目读写。确认和撤销仅接受 4 KiB 内的严格 JSON。

- `/api/report/site/prepare` 必填 `{consent:true,report,site,selection}`。`report` 和非空 `site` 各为 `{bytes,sha256,expected}`，绑定实际正整数字节数和小写 64 位十六进制 SHA-256。`expected` 为另行取得的同格式值，未给则填 null。有位点附件时 `selection:null`。自选时 `site:null` 且 `selection:{run_id,systems}`，运行号为 12 位小写十六进制，体系依次为 A、B、S、GA、GB 的前 2、3 或 5 项，`s1` 至 `s8` 互异。返回 `{preview_id,expires_in}`。本机只保留有界的摘要、大小和选择，限 600 秒。
- `/api/report/site/check` 要求 `Content-Type: application/octet-stream`、`X-MolWeave-Check: site` 和 `X-MolWeave-Preview: <preview_id>`。严格按长度分隔完整报告与可选位点包的连续原字节。报告上限 256 MiB，展开 512 MiB。位点包及其展开上限各 2 MiB。核前消费授权。忙、超时、已用或文件变化返回 409，过大 413，格式或核验不符 422，不返回部分结果。未提交原件可向 `/api/report/site/revoke` 传 `{preview_id}` 撤销。
- 返回 `{version,mode,report,site,result,locations,notes,receipt,expires_in}`。`mode` 为 `paired` 或 `manual`，后者 `site:null`。附件信息含 `version,bytes,sha256,compared`，位点包另列自报 `commit` 或 null。`result` 与项目位点预览共用重算结构，不带票据。`locations` 按角色列 `system_id,source,structure,input,output,result`，均为报告内受控位置。`receipt` 供用户另存纯文本。前端在换包、换序、取消、离开、失败或到期时清空核数与另存入口。
- 0.95.0 项目端的原位点预览及 `site-energy.json` 增加 `registration_sha256`。按 `site-records-v1`、项目编号与版本、方案、运行、事件时间与所选结果登记时间、依序的体系号和受力回执、排序的相关文件登记做有序 JSON 摘要。排除标题、检索、书目、导出时间与私有存储键。0.94.0 对照仍按原字段核对。所有原附件的清单和逐项摘要均重新校验，位点 JSON、CSV、SVG、说明由报告原件重建后按对应版本比对。工作台不打开附件页面、不运行命令、不将 ZIP 解压到磁盘。自洽不认证来源。

## 0.94.0 · 固定晶胞的位点能量对照

`POST /api/projects/{pid}/site-energy/{preview,download,revoke}` 只读本机接口，沿用令牌、来源、严格 JSON 和无缓存保护。请求上限 4096 字节。仅限当前 CP2K PBE 或 PBE-D3 方案中同一批本机成功的普通 `ENERGY_FORCE`。无项目迁移，无独立计算授权，无新增报告成员。

- `preview` 接受 `{updated_at,plan_id,run_id,records}`。每项只传 `{system_id,input_sha256,output_sha256}`。从 A、B、S、GA、GB 依次取前 2、3 或 5 份互异体系。GA、GB 对应界面的 A′、B′。核验同一批登记、结构来源、逐点输入和输出、控制参数、正常收敛和力表。先核 A/B 的整胞计量，再按需核 S 与两个余集。按 CP2K 输入元素与 12 位小数的原位 Å 坐标精确匹配。
- 返回 `preview_id`、`expires_in`、版本与方法、`controls`、`cell`、`k_mesh`、截断、单位、警示和逐项 `records`。每项带体系号、原结构/XYZ/输入/输出/结果摘要、元素数、电子态、SCF 步数、打印能量、最大原子力模及并列编号、原日志行号。`delta` 为整胞 B−A，包含 `exact_eh`（字符串）及 `eh, ev, kj_mol`。`substrate` 和 `frozen` 未选为 null。前者含基底及余下原子数和两侧到整胞原编号的 1 基映射。后者含 `a,b,guest_delta,delta`，最后一项为扣除周期客体差后的 B−A。
- `download` 接收原预览请求加 `preview_id`。同一项目只有最新预览有效，限 600 秒，重新核验选择与原件后一次性签出 `MolWeave-site-energy.zip`。无票据的结果 JSON、分项 CSV、图、说明和清单不含输入坐标、原日志、项目名称或路径。`revoke` 仅接收 `{preview_id}`，撤销本项目指定票据。换项目、重启、条件不符或原件失配需重新选择。格式错误 422，过大 413，核验不符或过期 409。

## 0.93.0 · 按原位置核对命中

- 复用 `POST /api/projects/{id}/literature/returns`，结构与授权不变。`rows[].a[] / b[]` 的 `hits`、`status`、`reason` 只表示该次题名按当前规则重读的结果。`abstract_hits` 为题名外的原检索词，`[]` 表示查过且无额外词，`null` 表示未核。`partial_title_hits` 为未命中短语中的独立普通英文词。两者随项目报告 `literature/search-returns.json` 返回，读取旧文件时容许缺失。没有逐次清单不得推补。
- `molweave.search-returns.v1` 存储仅在有可核摘要时加可选 `abstract_hits`，受该次条件、来源、原位置及内容摘要绑定。无摘要正文。题名及短语片段只在复核时计算。已保存检索、旧摘要、筛读决定、汇总与私人筛读格式不迁移。筛选只作用于本机视图。
- `matching.py` 统一国内与通用入口的字面判定，区分 `CO` 与 `Co`。同 DOI 保留每个来源的题名，异名不借分。手工初筛仍将短记号列为待判断。0.93 起的表面方案只把明确的硅、碳酸钙、方解石与相邻且唯一的受支持晶面加入公开词候选。不代查、不改变人工核实与引文资格。

## 0.92.0 · Crossref 署名核对

沿用既有授权、检索、DOI 补录与校补接口。仅新解析的 `crossref`、`cn_crossref` 署名缺项附 `byline_review`，可见于 `literature[]` 以及属于该来源的 `source_records[]`。主条目须能与同来源的一份提示和有序作者逐项对应。仅供说明，不改变资格，缺失时不推测。已存题录和已交付报告无需迁移。

- 仅接受 `{status,total,kept,issues}`。未给或空列表用 `missing`，列表格式错误用 `invalid`，两者计数为 0、问题列表为空。部分保留用 `partial`，`1 ≤ total ≤ 10000`，`0 ≤ kept < total`，`kept` 等于作者数组长度，`kept + len(issues) = min(total,100)`。前 100 条外不逐项读取。计数与序号均为整数，布尔值无效。
- `issues` 仅含 `{position,reason}`，原位置从 1 起严格递增，不大于 `min(total,100)`。原因限定为 `name_only`、`missing_family`、`empty`、`invalid`、`too_long`、`unsafe`。不保存被滤内容。不同来源的遗漏可以不同，不改变历史检索的返回位置、身份指纹或证据字段。损坏的可选提示在重开时忽略，读取不改写项目。
- `/curation/preview` 在本机校验题名、署名顺序、载体、日期、核对依据及查重。清空页码要显式提交 `pages=""`。`/curation/save` 仍须同项目、方案、修订、原始候选和副本内容，10 分钟内的一次有效确认。保存普通副本，保留原件，勾选和导出分开。普通副本不具严格证据资格。
- 实包场景 `MW_WEB_BYLINE_REVIEW=1` 使用合成题录。见[用户操作](MANUAL.md#核对署名和文章号)和[复核步骤](AI_MANUAL.md#核对署名和文章号)。

## 0.91.0 · 晶面吸附规划

沿用项目、方案选择、多问题预览、检索和报告接口。当前版新建输入同时核对体系和研究方向。仅经判定的板层吸附方案提供可选 `surface_study`。其中 `reason`、`substrate`、`comparison`、`limit` 是固定中文说明，`references` 依次为吸附态、清洁表面、孤立吸附物三项 `{label, detail}`，`follow_up` 是可空字符串数组。方案卡、比较与多问展示同一份内容。缺项仍以 `blockers` 为准，不能把有说明或已选方案当作可执行。0.90 及更早版本按原规则回读。

`/literature/guide` 沿用 `groups` 和 `focuses`，`topic` 与 `zh` 供逐项核对。默认预览只用受控公开术语、吸附及对应方法，不发送项目名或方向原句。规划、选词和本机预览均不授予联网或计算许可。新场景 `MW_WEB_SURFACE_PLAN=1`。

## 0.90.0 · 从名称和研究方向开始

- “体系与机理”保留明确标出的水二聚体示例。“从文字开始”在浏览器内准备一份空白文字草稿，已有实际输入先确认，编辑前可撤销。“新建”沿用离开保护。清除示例结构、片段、溶剂和电子态，不把未知解释为中性单重态。不自动提交或更改已存项目。
- `POST /api/projects` 仍可仅接收 `{"name":"水与乙醇","direction":"气相分子间相互作用与氢键如何分析"}`。不提供 systems 时按名称准备一个 `role=primary`、`format=description` 的体系。表单也可显式传入该体系，`text` 留空时沿用它的名称。未知 `charge` 和 `multiplicity` 保持 `null`，无片段用 `[]`，溶剂留空。项目名称与研究方向分别上限 128、1200 字。服务器保留结构缺项，缺条件的方案不能生成计算作业。
- 手动选择方案后可继续按原合同预览检索。预览不外发，联网、执行、重选和导出各走原有检查。文件工具分为 Gaussian、周期轨迹与体数据、ZIP 核对。查找和路线定位只展开并聚焦。没有新增服务端授权、字段或存储。
- [用户手册](MANUAL.md#从示例开始)与 [AI 复核手册](AI_MANUAL.md#帮研究者选方案)保留详细操作。两个 README 为入口，继续保留既有书签。四份文档与配图随各平台包分发，新增任务细则放入手册。

## 0.89.0 · 双中性片段固定几何与反平衡校正

沿用 0.88 的组装输入 P、回环权限和授权票。`POST /api/assembly/preview` 增加 `neutral_cp:{available,reason}`。`POST /api/assembly/neutral` 只收 `{input:P,preview_id,xyz_sha256,confirmed:true}`。重验组合构型，通过后与 `apply` 互斥消费，返回原带入字段以及 `direction,systems`。本步不落项目。方向精确为“双中性片段气相固定几何相互作用能与反平衡校正”。溶剂空。三份非周期 XYZ 依次为复合物、片段 A、片段 B，角色 `complex,fragment,fragment`，必须逐一给出电荷 0、多重度 1。仅 AB 有先 A 后 B 的两组连续完整全局编号，参照按 AB 原序原位核实。只支持显式全氢、水或饱和无环醇、醚、烷烃，分子式不同，至少一片含氧，合计 ≤24 原子。逐片筛查距离、邻接、夹角与完整性，仍须人工核实。

用户另建项目并选择 `neutral-cp-pbe0-svp` 后生成 `inputs/neutral-cp-pbe0-svp/s1-pyscf-job.json`。不复用水簇、锂和通用计算授权。仅 `POST /api/projects/{pid}/pyscf/neutral-cp/` 下列四个端点，JSON 请求体 ≤4096 字节，不接受外部凭据、查询参数、重复键或多余字段。

- `preview {plan_id}` 重读结构、输入和既有记录。返回 `preview_id,expires_in,ready,project_id,system_id,plan_id,xyz,cp_fragments,reference_sha256,source_sha256,geometry_sha256,calculation_xyz_sha256,input_sha256` 与固定参数。`ready` 表示本机解释器可定位，具体 PySCF 版本在运行时核实。票据绑定本次项目快照、环境和参数，最长 600 秒。
- `run {plan_id,preview_id,confirm_a:true,confirm_b:true,consent:true}` 一次性授权本地五点，返回任务，轮询 `GET /api/jobs/{id}`。`discard {preview_id}` 撤销预览。`cancel {plan_id,job_id}` 只请求取消本项目中的同一运行，以轮询终态为准。缺确认 403，超限 413，非法 422，错源、缺件或过期 409。旧项目不会自动获此授权。
- 每批按 `system,fragment_1,ghost_1,fragment_2,ghost_2` 独立做气相 RKS PBE0/def2-SVP 网格 3，单线程、每点 80 轮上限，整批最长 600 秒。成功记录在 `results/{run_id}/output/`，含任务、本批运行号、实际计算 XYZ、日志、回执、结果 JSON、`neutral-cp.csv`、`neutral-cp.svg`。预览 `geometry_sha256` 指向项目标准 XYZ，`calculation_xyz_sha256` 指向计算 XYZ，后者等于结果的 `geometry_sha256`。按 Eh 原量求 AB 减两个自身基组片段总能（未校正）、AB 减两个各带对方虚中心的片段总能（CP），校正量取 CP 减未校正。仅五点全部核实才给 Eh 与 kJ/mol，失败记录不含部分能量。重开、下载与完整报告均核对原始输入及计算证据。

## 0.88.0 · 搭建双片段

仅回环、同源、当前工作台令牌、POST JSON。`/api/assembly/` 下请求体 ≤192 KiB，拒绝重复键、额外字段、查询参数和外部密钥。无项目、持久化、联网、AI 或计算任务。适用于非周期、稳定、普通非生物中性闭壳层单重态小分子。手工确认不能由程序推断。

- `inspect {xyz}`。每份 UTF-8 原文 ≤32 KiB，单帧 2–64 原子，原子行仅元素和三个 Å 数值，允许 BOM、CRLF 和十进科学记数法。仅 H、B、C、N、O、F、Si、P、S、Cl、Br、I，坐标绝对值 ≤10000 Å。返回 `sha256,formula,atom_count,electrons,atoms`，元素和坐标按原序，`index` 从 1 起。检查明显的状态冲突、单位、周期、片内距离和连通性。无自动补氢或重排。
- `preview` 只收 P = `{a,b,anchor_a,anchor_b,distance,direction,from_a,align_b,twist}`。两侧各为 `{xyz,charge:0,multiplicity:1,confirmed:true}`。局部整数编号。距离 1–20 Å。`direction` 为 `+x|-x|+y|-y|+z|-z` 时 `from_a=null`，为 `atom` 时从 `from_a` 指向 A 锚。`align_b=null` 保持初始朝向，否则将 B 锚到 `align_b` 的方向旋至同向，两处方向各需不同原子。`twist` 在 −180° 至 +180°。返回 `preview_id,expires_in,a,b,parameters,xyz,xyz_sha256,fragments,axis,anchor,nearest,transform,water_pair,warnings`。两对读数均含 `a,b,global_a,global_b,distance`。全局 A 在前，B 加 A 原子数。`transform` 用列向量 `target + rotation @ (x_B - pivot)`。A 固定，B 输出 12 位小数，回读检查锚点、片内距离和逆变换至 10⁻⁹ Å。
- `download` 和 `apply` 均只收 `{input:P,preview_id,xyz_sha256,confirmed:true}`，分别重算并核对。`download` 只读，生成 `MolWeave-assembly.zip` 前后校验票据。含 `A.xyz,B.xyz` 原文及注释、`combined.xyz,atoms.csv,assembly.json,README.txt,manifest.json,SHA256SUMS` 与署名。`apply` 一次性消费，仅回 `{xyz,xyz_sha256,fragments,role:"complex",format:"xyz",charge:0,multiplicity:1,water_pair}`。由工作台核对目标、保存撤销点并带入新草稿，不自动建项。
- `discard {preview_id}` 撤销。本机预览仅在内存保留指纹，最长 600 秒，至多 256 个。重启、过期、已使用、撤销或摘要变化返回 409。未确认 403，超量 413，内容或几何不适用 422。更改输入或关闭须清除预览，迟到的响应不得用于其他草稿。

## 0.87.0 · PubChem 结构查找

独立于项目。固定 `POST /api/pubchem/` 加下列动作。要求本机令牌、同源、JSON、明确长度 ≤2,048 字节，不接收查询串、上游密钥或任意网址。以本机短时内存保存候选和原件，最多 16 批，每批自查到身份起最长 600 秒。请求预览单次有效，取消、过期、替换或重启需重新核对。数据不进搜索历史、AI 或既有项目。

| 动作 | 参数和结果 |
| --- | --- |
| `preview` | `mode` 为 `name` 或 `cid`，`query` 为单个公开名称（1–80 字）或 1–9 位无前导零的正整数字符串。返回原条件、`requests` 和 `preview_id`。名称预览的 `{CIDS}` 只可替换成该请求命中的 1–8 个不同 CID。 |
| `lookup` | 同条件加 `preview_id` 和 `consent:true`。名称取编号和批量属性最多两次 GET，CID 直接取属性一次。返回实际请求、`lookup_id`、`rows` 和 `warnings`。每行给 `cid, formula, charge, iupac_name, smiles, connectivity_smiles, inchikey, available, warnings`，未命中为空表。 |
| `structure-preview` / `structure` | 前者用 `lookup_id` 和可用记录的整数 `cid` 生成单独的三维请求及预览号。后者同条件加 `preview_id` 和 `consent:true` 后仅取该 CID 的一份 3D SDF。返回 `structure_id, cid, source_url, record, xyz, sdf_sha256, xyz_sha256, warnings`。 |
| `download` / `apply` | 均要求 `structure_id, cid, sdf_sha256, xyz_sha256, confirmed:true`。前者返回 `MolWeave-pubchem.zip` 含原始 SDF、XYZ、来源、说明、署名与校验。后者还要一基整数 `target` 1–8，回传目标、CID、两份摘要与原序 XYZ，消费结构。客户端须再次比对目标、草稿和响应，仅填唯一空白体系或追加新位。电子态留空。 |
| `discard` | 传 `id` 撤销对应预览、候选或模型。取消在途操作不撤回已发请求。 |

仅 `lookup` 和 `structure` 使用固定官方 HTTPS 地址 `https://pubchem.ncbi.nlm.nih.gov/rest/pug/compound/`。名称按 UTF-8 编码为单段，属性固定为 `MolecularFormula,Charge,InChIKey,IUPACName,SMILES,ConnectivitySMILES`，结构用 `cid/{cid}/SDF?record_type=3d`。单服务同一时间一项，GET 间隔至少 0.4 秒，每次预算 12 秒，套接字单次等待最多 8 秒。无重定向、自动重试、代理或替代来源。JSON ≤64 KiB，SDF ≤256 KiB。上游 429/503 暂停。403 缺许可，409 陈旧或冲突，413 请求超限，422 内容或适用范围，429 限流，502 响应错误，504 超时。

只读一份三维 V2000，需标题和属性 CID 一致、坐标类型含 2 不含 1、单片、显式氢齐全、原子 ≤128。实际元素与形式电荷合计须符合属性。显式键长须在两端共价半径之和的 0.50–1.55 倍。沿用隔离的 MOL/SDF 核对并复核连通图、SMILES 声明的立体及 InChIKey。原件字节独立保存于下载包内，XYZ 不含键级或自定义标签。依据见 [PUG REST](https://pubchem.ncbi.nlm.nih.gov/docs/pug-rest) 与 [PubChem3D](https://doi.org/10.1186/1758-2946-3-32)。

## 0.86.0 · 两份单锂结果 A/B 对照

保留 0.84.0 的独立结果和 0.85.0 的单包核对。A、B 各自经下节 `check` 得到不同的有效预览号。仅本机处理，原始字节和结果不写项目。新端点只接收 `application/octet-stream`，正文为完整 A 后紧接完整 B，两份各 ≤2 MiB、分别按原规则限量展开和重算。禁任意附加查询、用户文件名或外部凭据。

- `POST /api/li-basis/pair` 须携当前工作台令牌，`X-MolWeave-Check: confirm` 及 `X-MolWeave-Mapping: confirm`（用户已核对同种配体和逐号对应）。`X-MolWeave-A-Bytes` 指 A 的十进制正整数字节数，`X-MolWeave-A-Preview`、`X-MolWeave-B-Preview` 分别为单包预览号。原来有独立摘要的一侧相应重传 `X-MolWeave-A-SHA256` 或 `X-MolWeave-B-SHA256`。两包同序核实，复核计算条件、依赖版本与配体编号邻接。成功返回 `kind=li_basis_pair`、版本、两侧 SHA-256、`mapping_confirmed`、`preview_id`、`expires_in`、`geometry_status`、`max_pair_distance_change_angstrom`、`lithium`、`distances`、五组差值和 `warnings`。`same_file`、`same_coordinates` 或 `same_distances`（逐对距离差最大值 ≤10⁻¹⁰ Å）只核对重复或一致性，其余 `different`。
- `distances` 按原氧号逐项给出 `oxygen,a_angstrom,b_angstrom,delta_angstrom`。`svp,tzvp` 各为 B−A，`a_delta,b_delta` 各为 TZVP−SVP，`contrast` 为 (B−A)TZVP − (B−A)SVP。每组含 `raw,cp,bsse` 三项的 `_eh` 和 `_kj_mol` 两套数值，全部以未舍入 SCF 电子能带符号求和后换算。
- `POST /api/li-basis/pair-download` 重送同一完整正文和上述请求头。另传 `X-MolWeave-Preview` 配对预览号、`X-MolWeave-Oxygen` 原一基编号、`X-MolWeave-View` 共同投影 xy/xz/yz、`X-MolWeave-Export: confirm`。重核两原件和全部条件后导出 `MolWeave-li-basis-pair.zip`，含两份计算 XYZ、两侧单点表、双图、全部氧距离、能量表、复核 JSON、说明和软件署名校验。无日志、文件名、票据和脚本。
- 每张票仅存摘要，有效 600 秒，生效范围取三张票的交集。配对绑定有序单包票与各自原包摘要、大小及独立核对条件。响应生成前后在锁内同时核实，换侧、过期、重启或 `discard` 任一侧后旧对照均不可下载。交换顺序需要新对照。错误沿用单包状态码，失败不返回部分对照。

## 0.85.0 · 复核换基组结果

独立只读，不改 0.84.0 原包和项目合同。仅接受 0.84.0、0.85.0、0.86.0、0.87.0、0.88.0、0.89.0、0.90.0、0.91.0、0.92.0、0.93.0、0.94.0、0.95.0、0.96.0、0.97.0、0.98.0、0.99.0、0.100.0、0.101.0、0.102.0、0.103.0、0.104.0、0.105.0、0.106.0、0.107.0、0.108.0、0.109.0、0.110.0、0.111.0、0.112.0、0.113.0、0.114.0、0.115.0、0.116.0、0.117.0、0.118.0、0.119.0、0.120.0、0.121.0、0.122.0、0.123.0、0.124.0、0.125.0、0.126.0、0.127.0、0.128.0、0.129.0、0.130.0 的 `MolWeave-li_basis.zip`，计算版本不得晚于打包版本。本机工作台令牌、同源、明确长度。二进制请求为 `application/zip`，原字节 ≤2 MiB，传 `X-MolWeave-Check: confirm`，可另传 `X-MolWeave-SHA256` 64 位十六进制。不带查询、文件名或外部凭据。

| POST 路径 | 参数和结果 |
|---|---|
| `/api/li-basis/check` | 本机核对一份独立结果。返回 `kind,version,package_version,commit,sha256,compared,bytes,file_count,checked_count,hashes,preview_id,expires_in,result,atoms,lithium,distances,warnings`。`result` 为核验重建的 `summary.json`，含计算时 `producer_version`。`atoms` 用一基 `index,element,x,y,z`，`lithium` 为 Li 编号，`distances` 为按未舍入距离和编号排序的 `oxygen,distance_angstrom`。 |
| `/api/li-basis/download` | 另确认当前整簇坐标和视角。重送相同原包和摘要条件，另传 `X-MolWeave-Preview`（32 位预览号）、`X-MolWeave-Oxygen`（本包一基氧编号）、`X-MolWeave-View`（`xy/xz/yz`）及 `X-MolWeave-Export: confirm`。重验成功返回 `MolWeave-li-basis-review.zip`。 |
| `/api/li-basis/discard` | 令牌和 JSON `{"preview_id":"…"}`，≤128 字节。撤销本次预览，返回 `{"discarded":true}`。 |

仅内存处理。按受限原生 ZIP 核对布局、19 项内容和边界、许可、版本、CRC 和 18 项 SHA-256，展开合计 ≤1 MiB。用项目原有回放器重建输入、XYZ、两档分片及 ghost、SCF 记录与回执，按未舍入电子能重算三项和大档减小档，再重建 CSV、JSON 和说明逐字节比对。预览仅留短时摘要，10 分钟内更换氧或投影须再次明确确认导出。重启、清除或换源要重新核对，下载生成后再验有效性。会话失配 403，独立摘要、预览冲突或忙碌 409，超量 413，类型错误 415，记录或参数错误 422。

交接包只含重新生成的 `review.json`、两表、距离表、标注投影、原计算 XYZ、固定 VMD 脚本、使用说明、署名和清单。附原始 ZIP 与成员摘要，原项目文本和求解器日志不转交。VMD 使用重算的零基 index。两种核对均不能认证真实执行。

## 0.84.0 · 气相单锂反平衡换基组复算

只在当前已选、就绪的 `li-cp-pbe0-svp` 下另行授权。复用原方案资格、原 XYZ 和两分片，不读取既有单点能，不扩展原 `/pyscf/li-cp` 的合同。只有新批次写入可选的 `li_basis_runs`。旧 5 次 SCF 仍为 600 秒，差分密度从旧入口获取。

### 请求与失效

以下均为 `POST /api/projects/{pid}/li_basis/{action}`，本机工作台令牌和严格 JSON，最多 2048 字节。每项都传 `plan_id:"li-cp-pbe0-svp"`。不接收自定义基组、坐标、片段、程序和超时参数。

| action | 另传字段 | 返回和作用 |
|---|---|---|
| `preview` | 无 | 核对原始与准备后 XYZ、方案、输入及来源，返回本地预览和 `available, detail, preview_id, expires_in`。不调用 PySCF。 |
| `inputs` | `preview_id` | 重核预览，下载 `MolWeave-li_basis-inputs.zip`。没有引擎也可取。 |
| `run` | `preview_id, confirm_fragments:true, consent:true` | 独立确认分片与本次 10 次 SCF。授权一次有效。用 `GET /api/jobs/{id}` 跟踪，按 `message` 读进度，成功取 `li_basis_run_id`。 |
| `cancel` | `job_id` | 仅取消当前项目对应的运行中复算。已完成的批次保持不变。 |
| `result` | `run_id` | 按 12 位小写十六进制编号重读原件，返回计算条件、结果、新的结果 `preview_id, expires_in`。 |
| `check`、`download` | `run_id, preview_id` | 仅接受该批结果的预览，再验原件，分别返回 `{valid:true,run_id}` 或 `MolWeave-li_basis.zip`。 |

预览绑定项目快照、方案、操作和本次输入或批次。运行还核对可执行文件身份。10 分钟过期，同类再次预览、项目变化或服务重启后请重新核对。缺确认 403，超限 413，字段错误 422，冲突、过期或原件不符 409。未收敛、取消、超时、引擎版本或记录不一致均不接受部分对照。每项目本方案至多保留 8 批并受文件配额限制。换方案前提示需清除的批次。

### 记录与读数

预览和结果均有 `system_id, xyz, atom_count, electrons, charge, multiplicity, cp_fragments` 及 `source_sha256, geometry_sha256, parent_input_sha256, input_sha256`。依次对应原始 XYZ、计算 XYZ、原 CP 方案输入、新 `job.json`。`bases` 按 def2-SVP、def2-TZVP 排列。同一气相几何，PySCF 2.15.0，RKS PBE0，球谐基，Å，网格 3，不做密度拟合。1 线程，PySCF 工作内存 1024 MB，SCF 能量阈值 10⁻¹⁰ Eh、最多 80 轮，整批上限 5400 秒。

项目列表项含 `run_id, created_at, status, system_id, plan_id, method, basis, svp_cp_kj_mol, tzvp_cp_kj_mol, delta_cp_kj_mol`。结果含 `producer_version, versions, levels, delta, eh_to_kj_mol`。每档 `points` 按 AB、A、B、A_ghost_B、B_ghost_A 顺序列出有效及 ghost 原子号、电子态、电子数、球谐基函数数、格点数、收敛与迭代轮数、`energy_eh`。分别用未舍入能量计算 `raw_eh, cp_eh, bsse_eh` 与相应 `*_kj_mol`，`CP = raw + BSSE`。`delta` 按 def2-TZVP 减 def2-SVP 比较上述三项，不含跨基组总能差。

完整报告按 `li_basis/<run_id>/` 单列 `geometry.xyz, job.json, run.txt, done.json, output.log, receipt.json, points.csv, comparison.csv, summary.json, README.txt`，有批次时清单加 `li_basis_count`。核对报告 ZIP 时按输入、事件、批次、原件及数表重放。单项 ZIP 另附署名和校验。保留 0.76.0 起旧完整报告核验和旧项目读取。校验只说明内部一致，不能证明计算来源、基组收敛或实验意义。

## 0.83.0 · 核对检索与筛读

- 单包只读 `POST /api/screening/check`，无项目。沿用同源与单会话令牌、固定 Content-Length、二进制 `application/zip` 与 `X-MolWeave-Check: confirm`。禁查询、文件名和上游凭据。可选 `X-MolWeave-SHA256` 另行取得的整包摘要。私人包必须另有 `X-MolWeave-Private: confirm`，检查目录后、展开任何成员前先验证该项。比较 B 时另传 `X-MolWeave-Summary` 指定 A 的公开汇总摘要，必需私人许可。两个摘要均为 64 位十六进制。
- 仅接受 0.80.0–0.130.0 公开汇总 14 项与 0.81.0–0.130.0 私人筛读 16 项原包。每份 ZIP 32 MiB、展开 64 MiB，公开和私人正文分别限 16、18 MiB。沿用报告的受限目录、文件头、压缩流、CRC 和 `SHA256SUMS` 核对，另验完整成员集合、软件署名、许可、清单与版本。按原绝对日期、公开词、页码和入口在本机构造请求条件，不联网。按每处原位置复核 2–12 轮、最多 4,200 处记录，重建公开汇总、各路及上游统计、CSV 与提示。私人包还核对逐行状态、理由、位置与计数。只认原格式，不接受重新保存的 CSV。
- 成功返回 `version, package_version, kind, bytes, sha256, compared, summary_sha256, file_count, summary, screening`。`compared` 表示已用另行提供的整包摘要比对通过。`kind=summary` 时 `screening=null`。`kind=screening` 时另含 `counts, status_labels, reason_labels, entries`，逐行 `row_number, status, reason`，行号从 1 开始。比较只收与 A 完全相同 `summary.json` 字节摘要的私人包。页面另验 A 未更换、轮次和逐行数据相同，逐项比较状态与理由。无 DOI 各占原行。两项可同时不同，不判定作者身份或谁正确。
- 摘要失配、不同批或正忙返回 409，体积越限 413，格式或授权不符 422，媒体类型不符 415。只在内存核对，一次一份，服务不留 A，不保存或回写任何决定，不生成回执文件。更换 A 或关窗清理两侧，退出对照只保留 A。原汇总、私人筛读及项目报告导出合同不变。

## 0.82.0 · 核对拟保留书目

在 0.81.0 的本机筛读内增加两条只读 JSON POST，前缀 `/api/projects/{pid}/literature/screening/library`。同源、单个会话令牌，每次 ≤1 MiB，禁查询串、上游凭据及额外字段。保留原筛读五个接口与 4096 字节上限。

- `/preview` 传 `plan_id, updated_at, return_ids, summary_sha256, preview_id, revision` 和 `draft_ids`。取当前筛读票和本页普通书目草稿全部 ID，保持原序、不可重复，最多 5,000 条。服务重读项目字节与筛读文件，按原轮次及位置恢复 `keep`，复核方案、来源、校补副本、普通导出资格和草稿。回显上述字段及 `project_id, library_preview_id, expires_in, limit, remaining, counts, rows`。核对票 600 秒，原筛读票也须持续有效。
- `rows` 按原汇总序排列，含 `row_number, row_key, reference_id, bibliography_id, curated, saved, code, detail, duplicate_of`。无法唯一定位时对应 ID 可为空。`saved` 指该书目 ID 是否已保存。`counts.keep` 为本批拟保留总数，下列八类互斥。`available` 可新增，`checked` 草稿已勾，`removed` 已保存但草稿手动取消，`incomplete` 需补题录，`unmatched` 无法回指，`ambiguous` 对应不唯一，`conflict` 须核对来源，`duplicate` 已有同一书目。多行指向同一可新增项时 `duplicate_of` 指向首个可用汇总行，其余为 null。无 DOI 严格按已存原始来源指纹定位，不按题名认领。
- `/add` 重传原请求，另传 `library_preview_id, row_numbers, confirm_add:true`。仅接受严格递增的 1–4,200 个 `available` 原汇总行号。重建同一批，复核两票、原件、修订、草稿顺序、剩余名额及合并后选集，整批成功才回显原请求字段（不含确认位）及 `project_id, added_ids`。核对票仅用一次，退回时可用原筛读 `/revoke` 单独撤销该票。格式错 422，超限请求 413，快照、行号资格或容量冲突 409，私有文件异常 503。
- 两接口均不修改项目或筛读。浏览器核对当前上下文和草稿未变才按原行序追加。本次勾取可跨页，筛选不缩小之前的勾取。最终保存仍需用户单独确认，沿用原 `/bibliography` 请求及三种格式的导出检查，不携带筛读字段。实包场景 `MW_WEB_SCREENING_LIBRARY=1`。

## 0.81.0 · 本机筛读

`/api/projects/{pid}/literature/screening` 仅接本机同源、带会话令牌的 JSON POST，每次最多 4096 字节，不接查询串、上游凭据、题名或自由备注。先按 0.80.0 在原项目汇总。以下字段均取自响应，不能用页面筛选后的行号替代原序。

- `/open` 传 `plan_id, updated_at, return_ids, summary_sha256`。必须是 2–12 轮原编号升序的完整选择，且至少有一条汇总项。服务端重读项目、按原范围和逐次摘要复建公开 `summary.json`。返回上述字段及 `project_id, preview_id, expires_in, revision, counts, entries`。每条 `row_number` 从 1 起，`row_key` 绑定批次、位置和身份，`status, reason` 仅取下列枚举。`counts` 分别统计四种状态。读取不会创建文件。
- `/save`、`/clear`、`/download` 均重传打开时的四字段和筛读专用 `preview_id, revision`。票据 600 秒、只用一次，与原公开 ZIP 授权分开。写入或发包前再核项目字节、选择、私有修订和授权。`/revoke` 只传 `preview_id`，关闭时仅撤销对应票据。重启不能复用旧授权。
- `/save` 另传 `row_number, row_key, status, reason, confirm_reset`。状态为 `unread, review, keep, exclude`，理由是空串或 `method, system, metadata, fulltext, goal, other`。排除必选理由。仅撤回为未处理时要求空理由及 `confirm_reset:true`，其余必须为 false。`/clear` 另传 `confirm_clear:true`，只清本批。禁止无变化写入。成功返回完整新视图和新修订，其他窗口同项目旧修订失效。
- 数据目录根部每项目一份 `screening-<摘要>.json`，不改项目索引、文库、报告或 AI。批次按项目、方案和原有序轮次定位，再绑定逐次清单摘要。无 DOI 每个保留位置一项。只保存非未处理决定，最多 64 批、共 12,000 条、4 MiB。清空保留新修订，文件校验不代替访问控制或数字签名。请求过大 413，格式错误 422，过期、快照不符或容量冲突 409，文件损坏或存储异常 503，禁止当空文件覆盖。
- `/download` 另传 `confirm_private:true`，至少已有一项决定。`MolWeave-Screening.zip` 覆盖本批全部行，含 `screening.csv`、`screening.json`、公开汇总的三表与 `summary.json`、说明、署名、校验。按汇总序号连接私有决定和保留位置，内部批次与行键、修订、授权及项目标识不出包。不提供导入。实包场景 `MW_WEB_SCREENING_DECISIONS=1`。

## 0.80.0 · 多轮汇总

当前项目 `/api/projects/{pid}/literature/summary` 下仅支持本机令牌保护的 JSON POST。每次请求最多 4096 字节，不收查询串、上游凭据或客户端题录。保留 `/literature/returns` 及报告 `literature/search-returns.json` 原协议。

- `/preview` 传 `plan_id, updated_at, return_ids`。后者为当前方案 2–12 个互异的原主题检索清单 ID。原始历史从 1 计，按原编号递增返回 `return_ids` 和 `rounds`。由已存绝对日期、词序、页码及筛选条件本机复建参数，比对当次查询、摘要与逐入口状态，不执行已存 URL。
- 返回 `project_id, plan_id, updated_at, preview_id, expires_in, summary_sha256, return_ids, counts, rounds, sources, upstreams, rows, warnings`。`rounds[].providers` 给入口、上游、状态、实际主题词、保留位置数与 DOI、无 DOI 数。`new_dois` 相对所选较早轮次，`cumulative_dois` 为累计并集，`unique_dois` 为全选集中仅该轮出现的 DOI。`rows` 按所选历史首次出现次序，`history_numbers` 去重，`occurrences` 保留入口、位置、原题刊名、日期和缺项标记。不同入口的请求状态单独计，入口和上游各自按轮号、DOI 去重。无 DOI 每次单列，不按题名合并。
- `/download` 重传预览返回的有序选择和版本字段，另加 `preview_id, summary_sha256, confirm_public:true`。有效期 600 秒，一次下载。内存票据绑定同一项目、方案、修订、项目索引字节、轮次和 `summary.json` 字节摘要。编包后再核对项目和授权。`/revoke` 只传 `preview_id`。同项目新预览替代旧汇总，撤销、重启、失效或变更均须重新汇总。请求过大 413、格式错误 422、快照或清单不符 409。
- 每份索引最多 32 MiB，所选最多 12 × 7 × 50 个保留位置，公开 JSON 最多 16 MiB。`MolWeave-Search-Summary.zip` 含 `summary.json`、`rounds.csv`、`sources.csv`、`occurrences.csv`、说明、软件署名、许可、清单与逐文件摘要。导出所选完整轮次，不导出项目及题录内部编号、预览凭据、自由笔记、当前文库状态或来源原文。页面筛选和暂选不写项目。实包独立场景 `MW_WEB_SEARCH_SUMMARY=1`。

## 0.79.0 · 在本机查看三维等值面与截面

- 沿用下节预览的三种来源和所有限额。`POST /api/mrc/preview` 另返回 `xyz_sha256`。预览摘要绑定同份 MRC、XYZ、原始来源及适用时的项目快照。令牌和本机回环限制沿用原接口。无新的文件入口。
- 明确打开时 `POST /api/mrc/view`，重传完整预览请求及 `preview_id, source_sha256, confirm_view:true`。原件、物理量、项目与授权复核通过后返回 `preview_id, source_sha256, grid, mrc_base64, xyz`。`grid` 与同份交接包 `grid.json` 相同。MRC 为标准 base64，解码长度 `1024 + 4 × points`，最多 8,001,024 字节。XYZ 为固定格式 ASCII。服务端将全部存储样点与转换值逐一核对，浏览器校对两份 SHA-256、坐标、量程和轴向。服务端只保留预览摘要及短时状态，响应不可缓存。
- 每次预览可请求一次查看，不延长原 600 秒有效期。在该次本地视图内可往返查看和预览。下载仍需单独明确 `confirm_coordinates:true`，重新核验且只能成功一次。允许跳过查看直接沿用旧下载流程。换源或取消时用 `POST /api/mrc/revoke` 仅传 `preview_id`，成功返回 `{"revoked":true}`。过期、重启、重复或来源变化需重新预览。迟到的撤销不能影响更新的预览。
- 浏览器本地处理三维视图、逐格读数、PNG 和 CSV。三维使用同源 Worker，每个符号至多 185,000 顶点、300,000 三角形，复杂度超限时保留截面，不抽样造面。`MW_WEB_MRC_VIEW=1` 覆盖读图，既有 `MW_WEB_MRC_HANDOFF=1` 继续验证原流程。无第三方传输，不改历史、报告、VMD 和 MRC 交换文件。

## 0.78.0 · PyMOL 体数据交接

- 本地令牌 JSON POST `/api/mrc/preview`。必传 `confirm_local:true`，来源三选一。手工教学用 `example:"signed"`。单份外部文件用标准 `content_base64` 与 `quantity`（`density`、`orbital` 或 `difference`）。当前项目用 `project_id, plan_id, updated_at, file_id, file_sha256`，查当前方案中的导入事件或同次成功 PySCF 原件。反平衡复核同次矩阵与场，不接受外部路径、命令或自由参数。
- 返回 `source`（`example/file/imported/pyscf`）、版本、原始字节数和 SHA-256、物理量和单位、形状、三轴首末点、间距、单元长度、原始与存储极值及一基位置、误差、展示阈值、说明、固定命令、文件名、`mrc_sha256`、`preview_id` 和 `expires_in`。本机只保留短时预览摘要。新预览取代旧预览。
- 下载 `/api/mrc/download` 重传同一来源和确认，加 `preview_id, source_sha256, confirm_coordinates:true`。复读并核对原件、来源、预览和项目快照后一次返回 `MolWeave-PyMOL-MRC.zip`。仅内存处理，单并发。过期（600 秒）、重启、改源或重放需重新预览。沿用 409 冲突、422 不支持、413 超限及既有权限。完整报告和原二维 CUBE 读取保持兼容。
- 限 16 MiB、60 万行、两注释各最多 4096 字符，数值行至多 65536 字符。正原子数 1–20000，单场，每轴正向 2–512，至多 200 万点。原子与网格用 bohr（0.529177210544 Å），X 慢 Z 快。MRC2014 小端 MODE 2，ISPG 1，列、行、层为 X、Y、Z，首点由 ORIGIN 定义，CELLA/M 为步长。逐点比较头部读回位置，单轴偏差不超过 2×10⁻⁶ Å 和步长的 10⁻⁴，避免单精度下相邻点重合。场值要求有限、非零值转单精度后为规格化数，相对舍入差最多 2⁻²⁴，非恒定场不能塌缩为常数。统计取实际存储值。不执行查看器。
- `MW_WEB_MRC_HANDOFF=1`，导航 `mrc-handoff`，入口 `mrcOpen`。安装检查对非立方手工网格执行内存转换。真实查看器和引擎验收另计。

## 0.77.0 · 核对报告 ZIP

- 无项目、无引擎可用。用户选单份原始完整报告、勾选本次本机核对并提交后才向回环服务 `POST /api/report/check`。沿用工作台来源、会话 `X-MolWeave-Token` 和长度检查，单个 `Content-Type: application/zip`、`X-MolWeave-Check: confirm`、二进制正文，可选 `X-MolWeave-SHA256` 64 位十六进制。禁止 URL 参数、凭据、文件名头和传输编码。每次只在内存核对当次字节，未绑定项目，不留服务器回执或后续票据。
- 仅 0.76.0、0.77.0、0.78.0、0.79.0、0.80.0、0.81.0、0.82.0、0.83.0、0.84.0、0.85.0、0.86.0、0.87.0、0.88.0、0.89.0、0.90.0、0.91.0、0.92.0、0.93.0、0.94.0、0.95.0、0.96.0、0.97.0、0.98.0、0.99.0、0.100.0、0.101.0、0.102.0、0.103.0、0.104.0、0.105.0、0.106.0、0.107.0、0.108.0、0.109.0、0.110.0、0.111.0、0.112.0、0.113.0、0.114.0、0.115.0、0.116.0、0.117.0、0.118.0、0.119.0、0.120.0、0.121.0、0.122.0、0.123.0、0.124.0、0.125.0、0.126.0、0.127.0、0.128.0、0.129.0 与 0.130.0 常规完整报告。限制 ZIP 256 MiB、展开 512 MiB、8,192 项，连续普通 DEFLATE 成员、安全相对路径、无注释或扩展目录。限制清单 4 MiB、项目快照 64 MiB、候选及逐次检索各 48 MiB、两种报告正文各 32 MiB，另限 JSON 结构量与嵌套。核对目录与本地头、长度、CRC、逐项 SHA-256、清单、来源、登记资产、方案和结果标题、检索索引、选集及题录输出。没有执行权，不做签名认证、逐字正文比对或科学复算。原有报告字段和导出范围不变。
- 成功返回 `version/report_version/created_at/sha256/compared/bytes/expanded_bytes/file_count/checked_count`、`plan`、`systems`、`results`、`counts`、`ranking`、`csl_counts`、`highlights/notes/suggestions/files/receipt`。浏览器核对本地 SHA、长度、版本及计数再展示。`files` 为实际包内相对名、用途、字节数和实算摘要，`suggestions` 只定位已列文件。`checked_count` 为文件总数减一。`compared` 仅指另行提供的摘要相符。回执为受控纯文本，不打包正文、项目名或题录。摘要冲突或并发忙返回 409，超限 413，错误格式或内部不一致 422。换源、编辑、取消及退出废弃旧结果，迟到响应不恢复旧界面。
- 导航 `report-check` 和两处 `reportCheck` 控件，独立实包场景 `MW_WEB_REPORT_CHECK=1`。原项目、草稿、授权与检索均不变。

## 0.76.0 · 研究路线

浏览器按需读取同源静态模块 `/assets/study-routes.mjs`，源码为 `molweave/study_routes.mjs`。无新上传、项目字段、进度接口或持久存储。`version` 与应用版本一致。`studyRoutes` 为只读数组，顺序即默认阅读顺序。

- 每条含 `id,group,title,brief,materials,steps`。每步含 `title,action,read,limit,targets`，分别指任务、操作、应核对的读数或文件、解读限制和可选择的入口。
- `targets[]` 含 `id,label,exercise`。按数组项选择，允许多个分支定位到同一个工具。`id` 必须能在找工具目录解析，复用 `toolRoute` 与工作台的实际控件检查。重新打开和定位前按当前上下文确认，保护未处理的表单。导航不点击目标、不代用户执行。`exercise` 是原编号或 `null`。`exercises` 提供 35–41、43–75 的原名对照，`exerciseLabel` 在无号时返回空串。没有课件链接或数据请求。
- `routeMarkdown(id, readSteps=[])` 只从指定路线和主动勾选的 1 基步号生成 UTF-8 清单。未知路线、非数组、重复、非整数和越界拒绝。下载由用户显式触发。标签页内按路线记住当前步和阅读标记，刷新清空。工作台状态、项目材料和文件不会进入清单。

可在解压后的应用根目录用 Node 离线读取目录，不需要运行工作台。

```sh
node --input-type=module -e "import {version,studyRoutes,exercises} from './molweave/study_routes.mjs'; console.log(JSON.stringify({version,studyRoutes,exercises}))"
```

## 0.75.0 · 读取 Gaussian 输入

`gaussian-input` 是无项目、无引擎的只读结构提取工具。三个同源令牌 JSON POST 位于 `/api/gaussian/input/`，正文至多 354,000 字节。来源二选一，`content_base64` 是单份完整输入的规范 Base64，`example` 为 `water` 或 `checkpoint`。拒绝多余字段、重复键、查询串、文件名、路径与凭据。只接收有权使用的普通非生物单分子或分子簇输入。文件至多 256 KiB。不会读取输入引用的其他文件或执行任何指令。

- `view` 只传来源。返回 `version,example,synthetic,preview_id,expires_in,source_sha256,source_bytes,xyz_sha256,xyz,formula,atom_count,electrons,charge,multiplicity,unit,units_explicit,route_line,charge_line,first_atom_line,last_atom_line,atoms,warnings`。单位 `angstrom`，行号和原子编号从 1 开始。`atoms[]` 含 `index,line,element,atomic_number,x,y,z`。三分量保留数字文本，D/d 指数转 E。源摘要按原字节，单帧 XYZ 摘要按实际 ASCII、LF 及末尾换行计算。
- `select` 重新提交同一来源与 `preview_id,source_sha256,xyz_sha256,confirm_state:true`。仅返回 `xyz,source_sha256,xyz_sha256,charge,multiplicity`。浏览器核对同一草稿后填入空白体系或追加，最多 8 套，生成方案前不写项目。后续沿用原 XYZ、总电荷与多重度字段。
- `download` 同样重交来源、预览号和双摘要，另须 `confirm_coordinates:true`。返回 `MolWeave-G09-input.zip`，含 `structure.xyz`、同一帧的定点十进制 `decimal.xyz`（另以 `manifest.json` 的 `decimal_xyz_sha256` 绑定）、`source.json`（预览核查字段，去掉 XYZ 正文、票据和时限）、`README.txt`、署名、`manifest.json` 与 `SHA256SUMS`。文件含坐标、电子态和摘要，无原文、标题、指令、路径或运行许可。
- 同类预览仅保留最新的摘要凭据，最长 600 秒。带入与下载分开确认，均须重读并重新解析，核对同一来源类型和完整预览，下载生成后再次核验。切换或取消丢弃页面状态。并发忙、失效或来源错配 409，超限 413，格式或确认无效 422，缺少同源权限 403。重启须重选原件。原 Gaussian 计算、日志与连算接口不变。

## 0.74.0 · 读取 Gaussian 连算

`gaussian-combined` 只读一份完整 G09 气相闭壳层 Opt Freq 自动连算。独立于项目、通用日志汇总、双文件核对及单作业阅读器。两个同源令牌保护的 JSON POST 位于 `/api/gaussian/combined/`，无查询串、项目参数、脚本、路径或文件名。严格拒绝重复键和未知字段。请求体 ≤5,600,000 字节，唯一来源为 `content_base64`（原始文件标准 Base64，≤4 MiB）或 `example`（`matched`、`conflict` 均为虚构练习）。仅本机内存处理。

- `view` 仅传来源。返回 `version,example,synthetic,source_sha256,preview_id,expires_in,link_line,opt,freq,checks,thermo,warnings`。`opt` 沿用优化诊断数据，`freq` 沿用振型阅读数据。两段各有 `start_line,end_line`，引用同一完整文件 SHA-256、同一预览，原行和编号均从 1 开始。`freq.checkpoint_line` 定位检查点读取。`freq.stationary_check` 可为空，尾部复查不增加优化步数。
- `checks` 含 `rmsd_a,max_residual_a,max_distance_delta_a,energy_delta_eh,energy_tolerance_eh`。两段构型按原序核对，能量差取 Freq 减 Opt 末步。`thermo` 仅在气相正频热化学完整对账后返回 `temperature_k,pressure_atm,zpe_eh,gibbs_eh,temperature_line,zpe_line,gibbs_line`，否则为空并有解释。详见[连算核对范围](molweave/compute/README.md#单文件-opt-freq)。
- `download` 重交同一来源及 `preview_id,source_sha256,mode_index,confirm_coordinates`。振型号为表内正整数，坐标分享确认只能为 `true`。重读原件并在生成前后核验预览，返回 `MolWeave-G09-combined.zip`。含优化全部坐标、频率结构和全部振型位移、所选振型动画、图表、来源摘要与校验，不含原文和会话票据。
- 同类入口只保留最近一次预览的证明，最长 600 秒。新预览撤销上一份，重启后须重选。页面换件、切换振型或关闭时清除下载同意。忙、过期或摘要错配 409，超出正文或文件上限 413，输入不支持、冲突或缺少明确确认 422。原来的 Opt、Freq、双文件与独立热化学接口仍各自要求独立任务。

## 0.73.0 · LAMMPS 均方位移

只读独立工具，项目格式、RDF 的 XYZ / dump / 近邻及其导出不变。入口“体系与机理”或找工具 `lammps-msd`。仅在本机处理有权使用的普通非生物材料轨迹，不启动 LAMMPS、写项目、调用 AI 或拟合自扩散系数。算法见[随包说明](molweave/ensemble/README.md#lammps-均方位移)。

三个同源令牌保护的 JSON POST 共用 `/api/lammps-msd/` 前缀，不接收查询串、凭据、项目参数、文件名或路径。正文上限 16 MiB + 4096 字节。每次都提交 `editor`（每次开窗独立生成 32 位小写十六进制）与唯一原件 `text` 或 `example`（`walk` 跨盒教学，`wrapped` 缺镜像反例）。`text` 是完整 UTF-8 原文，保留 BOM 与换行，最多 8 MiB。只接受标准 ITEM 标题与 ASCII 数字列。重复键和额外字段拒绝。

| 路径尾段 | 附加字段及核对 |
| --- | --- |
| `inspect` | 无。核验全文件，不算 MSD。返回 `inspect_id`、版本、窗口、示例标识、源字节 `source_sha256`、原始步号、步距、帧和原子数、类型分布、原点、盒长、列序、单位声明（可为 null）、展开方式、舍入及越界提示。 |
| `view` | `inspect_id,source_sha256,confirmed=true,units,timestep,first,last,atom_type`。`units` 必选 real 或 metal，须与已声明的头部相符。每积分步时长为十进制字符串，≤32 字符，可用 e/E。首末帧是从 1 起且包含两端的整数，至少两帧。`atom_type` 为 null（全部）或原文件某个整数 type。复验后返回新 `preview_id`、原摘要（`declared_units` 保留原声明）、选择、`timestep_ps,frame_ps,selected_atoms,selected_frames,pairs,rows`。 |
| `download` | 原 `view` 完整请求再加 `preview_id,confirm_export=true`。重新解析、计算并核对结果摘要和时效，交付 `MolWeave-LAMMPS-MSD.zip`。`msd.json`、`msd.csv`、`msd.svg` 包含所有滞后、两种统计、三轴与总量。另有说明、署名、许可、清单及 SHA-256。仅带盒长、类型分布、步号、列名、选段等必要信息，不带原点坐标、位置、ID 表、原件、路径、票据或窗口号。 |

- 只收 2–2000 帧，每帧 1–2048 颗原子，共 ≤20 万个位置、≤64 个类型。步号 0 至 2⁵³−1，严格等距递增。id 1 至 2⁵³−1，type 1 至 2³¹−1。`ITEM: UNITS` 可缺省、首帧前一次或每帧前一致。仅 `BOX BOUNDS pp pp pp`、三向固定，原子表头及列序全文件一致，行序可变。超限、变盒、id 漂移、缺列、拼接导致的断步、含混坐标或仅有折回位置时均不计算。
- 选段 F 帧、M 个原子时，顶层 `pairs=M×F×(F−1)/2` ≤2000 万。每个 `lag=k` 从 0 到 F−1，`time_ps=k×frame_ps`、`delta_steps=k×stride`，`frame=first+k` 和 `step` 为单原点对照的末帧与原始步号。`origins=F−k` 和 `pairs=M×origins` 为窗口对应计数。`window`、`single` 各有 `x,y,z,total`，单位 Å²。后者始终 1 个原点和 M 对。保留整体平移，不对重叠时间窗做独立性假设。
- 临时核对和结果各自有效 600 秒，只保留摘要。同一编辑器重读撤销两种票据，重算撤销其上次结果。下载绑定原核对号、输入字节、方式、计算参数及完整结果，成功计算后从结果出具时起计时。并发只容一份本工具的校验与统计，其他工具可用。权限或会话不符 403，过期、换件、并发 409，体积、帧工作量或配对总量超限 413，格式与参数错误或未明确确认 422。关闭或换文件后清前端状态。

## 0.72.0 · 核对 Gaussian 09 热化学

同源令牌保护的只读 POST，前缀 `/api/gaussian/thermo`。仅本机服务内存，严格 JSON ≤5,600,000 字节，规范 Base64 解码后 ≤4 MiB。文本与独立 Freq 入口同限。无项目、任意文件路径、用户修正、计算或外发参数。原日志汇总、振动、配对接口不变。

- `/view` 只接收 `{content_base64}` 或 `{example:"lesson"|"conflict"}`。后一种练习特意在 E 中重复加 ZPE，预期 422。只核对普通气相单重态基态、受限 HF 或支持的 DFT、完整正频、默认质量、单份常规未缩放 RRHO 输出。温度 10–3000 K，压力 0.01–100 atm，转动对称数 1–200 的整数。标准频率四位小数，SCF 至少六位，四组读数六至十二位，分项三至八位，温压至少三位和五位小数。
- 成功回 `version,example,synthetic,preview_id,expires_in,source_sha256,revision,method,scf_method,basis,settings,charge,multiplicity,atom_count,linear` 及 `route_line,charge_line,orientation_line,basis_line,frequency_line,thermo_line,termination_line,vibration_warning_line`。原行号从 1 起，未见相应警告时为 null。`scf,temperature,pressure,symmetry` 均为 `{printed,value,line}`，保留原打印串。
- `terms` 依次是 `zpe,e,h,g`，各有 `key,label,correction,total,correction_kj_mol`，打印读数均用 Eh。`components` 依次为 `total,electronic,translation,rotation,vibration`，各含 `key,label,line,energy,cv,entropy`，原单位为 kcal/mol、cal/(mol·K)、cal/(mol·K)。另有 `rt_kj_mol,ts_kj_mol,mode_count,low_count,modes,constants,warnings`。每个 `modes` 元素含 `index,frequency_cm1,frequency_printed,line,low,zpe_kj_mol,entropy_j_mol_k`。
- `checks,supplemental` 的每条含 `key,label,left,right,delta,tolerance,unit,lines,ok`。差值为左减右。按打印末位的一半传播，和差取各界之和，乘法另保留交叉项。四个总量须与同一 SCF 的舍入区间相容。校正与总量各自核算 H − E 和 H − G，另核表内求和与单位、独立复算及重复打印值。涉及旧物理常数时按常数留 3 ppm，不能给同单位加减或表内求和套百分比误差。详见[计算说明](molweave/compute/README.md)。超界、缺项、特殊模型或不支持的打印格式只报错误，不输出部分判断。
- `/download` 重交原请求和 `preview_id,source_sha256,confirm_export:true`。复算并校验当前版本、原始字节和报告内容的摘要，归档前后均验预览。下载 `MolWeave-G09-thermochemistry.zip`，含 `thermochemistry.json`、`terms.csv`、`components.csv`、`modes.csv`、`checks.csv`、`thermochemistry.svg`、说明、清单、散列、署名和许可。无坐标、文件名、标题、原日志、路径和票据。预览同类新读即失效，有效期 600 秒，重启不恢复。同一服务同一时刻只处理一次热化学请求。失效或繁忙报 409，超限 413，格式、核对或确认失败 422。

## 0.71.0 · 核对 Gaussian 09 优化末步和独立频率

同源令牌保护的只读 POST，前缀 `/api/gaussian/pair`。仅本机内存，严格 JSON ≤11,200,000 字节，每份规范 Base64 解码 ≤4 MiB，文本限制同优化页。无项目、路径、引擎或自由参数。读两份时分别通过独立 Opt、Freq 解析器，不能拆分组合任务。配对工具同一服务限一个请求处理中。

- `/view` 只接受 `{opt_base64}`、`{opt_base64,freq_base64}` 或 `{example:"rotated"|"different"}`。返回 `version, example, synthetic, preview_id, expires_in, status, can_prepare, prepare_reason, route, can_download, checks, warnings, opt, freq, geometry, energy_delta_eh, energy_tolerance_eh, vibrations`。状态为 `opt_only`、`matched` 或 `mismatch`，未呈现的对象为 null。`checks` 每项 `key, label, ok, detail`。新读取替代该工具上一次预览。
- 两端记录各自的 `source_sha256, synthetic, revision, method, scf_method, basis, settings, charge, multiplicity, atom_count, elements, xyz, energy_printed, energy_eh` 及 `route_line, charge_line, basis_line, orientation_line, first_atom_line, last_atom_line, scf_line, termination_line`。Opt 另有 `step_count, max_steps, status, status_line, step_line`，Freq 另有 `frequency_line`。序号、原文行号从 1 起。核对完成标志、修订号、闭壳层单重态、基组含 d/f 约定、明示 SCF 和积分网格、原子顺序、几何以及 SCF 打印差（Freq − Opt，绝对值 ≤10⁻⁶ Eh，两边至少六位小数）。
- 若同序，`geometry` 含 `raw_rmsd_a, rmsd_a, max_residual_a, max_atom, max_pair_delta_a, max_pair, rmsd_limit_a, residual_limit_a, pair_limit_a, degenerate, reflection_risk, rotation, translation_a, aligned_xyz, atoms`。行向量 `Freq @ rotation + translation_a`，等权、无反射，逐原子 `index, element, raw_a, aligned_a, residual_a` 的位移均按 Freq 减 Opt，单位 Å。六位坐标叠合 RMSD 上限 √3×10⁻⁶ Å，残差和原子对距离差各限 2√3×10⁻⁶ Å，各另加 10⁻¹⁰ Å。若末步叠合最大残差超过 10⁻¹⁰ Å，但另有较早步残差不超过 10⁻¹⁰ Å 且 SCF 打印小数相等，保守阻断联合解读。仅相符时给出 `vibrations` 的 `mode_count, linear, negative_count, low_count, modes`。模式含 `index, frequency_cm1, ir_km_mol, line, first_atom_line, last_atom_line`。
- `/prepare` 重交仅 Opt 的原请求及 `preview_id, opt_sha256, confirm_coordinates:true`。仅 `can_prepare` 且原文件无教学标记、明确完成、支持的 2–100 个 H 至 Ar 原子和可重建的内置基组可取 `MolWeave-G09-frequency.gjf`。`/download` 仅限 `matched`，重交双文件或双文件示例的原请求及 `preview_id, opt_sha256, freq_sha256, confirm_coordinates:true`，取 `MolWeave-G09-pair.zip`。两者在 600 秒内重核字节和解析，生成前后核对票据，页面每次下载另行确认。超限 413，内容不支持或未确认 422，繁忙、摘要不符、过期或重启 409。

## 0.70.0 · 独立读取 Gaussian 09 优化

同源工作台令牌保护的只读 POST，前缀 `/api/gaussian/optimization`。严格 JSON ≤5,600,000 字节，不收路径、项目或执行选项。原文仅在本机内存中读取。同一服务限一个正在处理的请求。该阅读器只保留最近一次预览的摘要票据，进入下一次读取即撤下旧票据。与普通日志导入、构象回读和振动入口分开。

- `/view` 只接收 `{"content_base64":"…"}`（规范 Base64，解码 ≤4 MiB，UTF-8/ASCII，LF 或 CRLF，最多 100,000 个换行、每行 8,192 字符）或 `{"example":"converged"}` / `{"example":"exhausted"}`。仅接受完整的单作业闭壳层单重态、气相基态、常规 HF/受支持的 DFT、无约束 Opt。2–200 原子，≤500 步，≤50,000 个原子位置。`example` 标识内置来源，`synthetic` 也标识含 `MOLWEAVE SYNTHETIC EXAMPLE` 的文件。
- 返回 `version, preview_id, expires_in, source_sha256, example, synthetic, revision, method, scf_method, basis, charge, multiplicity, atom_count, elements, step_count, max_steps, status, route_line, charge_line, status_line, termination_line, trailing_orientation_line, steps, warnings`。仅在优化完成、报告驻点且正常结束时给 `converged`。仅在明确用尽上限且有完整匹配的错误终止时给 `exhausted`，供诊断。终止时复印同一标准取向不增加步数，无复印则行号为空。所有行号与步号从 1 起。
- 每步 `index, xyz, energy_printed, energy_eh, delta_first_kj_mol, delta_previous_kj_mol, orientation_line, first_atom_line, last_atom_line, basis_line, scf_line, step_line, table_line, criteria`。标准取向保留打印的六位 Å 坐标。能差由 SCF 打印小数相减，再乘 Eh 到 kJ/mol 的换算常数，首步上步差值为空。判据依次为 `max_force, rms_force, max_displacement, rms_displacement`。每项 `key, value, threshold, ratio, flag, line`，按原表原子单位，`ratio=value/threshold`，`flag` 保留 YES / NO。
- `/download` 重交同一来源，另需 `preview_id, source_sha256, step_index`（整数）及 `confirm_coordinates:true`。10 分钟内重核字节、来源、步号和预览，生成 `MolWeave-G09-optimization.zip`。明确包含所选与全部步结构、能量、判据及行号，不含原文和票据。每次更换所选步或再次下载需在界面重新确认。重启、过期、换源或繁忙返回 409，非法内容或不适用记录 422，超限请求或文件 413。

## 0.69.0 · 核心合集纯文本

- 继续使用 `POST /api/projects/{id}/literature/import/preview` 与 `POST /api/projects/{id}/literature/import` 的逐条协议。`format="wos"` 或 `"auto"`，`source="auto"` 或 `"import"`，必须 `review_items=true`。回复 `format="wos"`、`source="import"`。旧的非逐条模式对 WoS 拒绝，不提供优先绕过确认的入口。
- `FN … VR 1.0 … PT … ER … EF` 只接收一份完整文本。结构歧义、混档、截断与超量整批拒绝。按 `PT` 到 `ER` 给出含首尾的行号与含跳过项的 `index`。不支持的类型、缺项与身份冲突见 `warnings`。`items` 另有 `print_issn`、`electronic_issn`（缺失为空串）、`issns`（按 SN、EI 去重，缺失为空数组）。规则详见[格式子集](molweave/bibliography/README.md#web-of-science-核心合集)。
- 确认带相同输入与 `selected_indices`、`preview_id`、`consent=true`。按原文件顺序重新核对，选择、文本、来源、格式、方案或项目状态变更须重新预览。历史仅保留确认的导入统计与必要来源快照，`import_format=wos` 不授予证据。不会把原文件、跳过项、未选记录、条号、UT、CR 或分区声明写入项目。普通书目仍须单独保存。

## 0.68.0 · 周期轨迹单中心近邻

在同一独立 RDF 服务上增加两种**可选请求形状**。原三种调用和整段 ZIP 保持兼容。无项目 ID，不收执行参数、坐标路径、票据以外的凭据或客户端结果。正文、会话、输入、授权、盒长与工作量上限沿用 0.66、0.67。

- `POST /api/periodic-rdf/view` 以完整主图 `view` 请求加 `preview_id,detail:{frame,shell,center_row}` 请求明细。原帧、壳和中心行均为从 1 起的整数，原帧必须在选段内，中心行必须属于 A。首次打开可省略 `center_row`，返回首个 A 的实际行号。稳定行号指 XYZ 原子行或 dump 按 ID 升序排列后的行。无 ID、步号返回 null，步号 0 保留。
- 响应 `preview_id,detail_id,expires_in,source_sha256,center,neighbor,centers[{row,id}],center_row,center_id,frame,step,shell,lo,hi,count,cumulative,mean,frames,members`。`frames[]` 为该中心逐原帧 `frame,step,count,cumulative`，`mean` 为全部中心和选段在本壳上沿的 N。`members[]` 含除自身外全部目标 `row,id,symbol,distance,delta,shift,half,region,local_row`，按精确距离平方、稳定行排序。位移、距离和壳边界用 Å，三轴整数平移加给目标。`half` 标记恰半盒的轴，取原差同号的像。`region` 取 `inner/shell/outside`，`local_row` 对外层为 null，内层及本壳从 2 起。
- `POST /api/periodic-rdf/download` 传同一明细请求（须含实际中心行），另加 `detail_id,include_coordinates:true`。返回 `MolWeave-rdf-neighbors.zip`。仅授权本帧中心及上沿内局部坐标、全部目标位移、逐帧计数、编号、映射、来源和解释，不含整段轨迹。详见[交接范围](MANUAL.md#从壳层回到原子)。
- 每个编辑器仅保留最新主图和明细的短期核对凭据。服务只缓存摘要及主图至多 500 个累计计数，无轨迹、注释或原子表。按进程限 256 个编辑器，最长 600 秒，换主图、重新读取或重启失效。切帧、壳和中心时清空旧显示与下载确认，重验原输入和主图绑定，只遍历一个中心。新明细替换同窗口旧明细，不延长主图期限。下载先核对两层、重算主图和明细，打包后再次核对。跨窗口、选择或来源错配与过期拒绝。

## 0.67.0 · LAMMPS dump custom 接入周期轨迹

复用下方 0.66 的 `POST /api/periodic-rdf/{inspect,view,download}`、权限和窗口隔离。只有显式附加 `format:"lammps"` 才读取这种格式。普通 XYZ 的输入不变。不接收任何路径、命令、额外字段或项目 ID。

| 动作 | 相对 0.66 的字段与检查 |
| --- | --- |
| `inspect` | `editor,format,text` 或 `editor,format,example:true`。返回 `format,source_sha256,example,frames,atoms,positions,pairs`，以及 `steps,stride,units,origin,box,columns,scaled,types[{type,count}],allowed_elements,rounded_box,rounded_coordinates,outside,notes`。`units` 未声明时为 null。舍入坐标分量数、盒外或恰在上界的位置数按完整文件统计。仅示例另回 `text`。 |
| `view` | 在原请求加 `format,units,mapping,first,last`。`box` 必须与核对结果一致，`units` 只允许本人明确确认的 `real` 或 `metal`。`mapping` 逐项为 `{type,symbol}`，与已读类型升序对应，元素限规范符号。首末原帧号为正整数，连续且含端点，至少两帧。中心和近邻在合并同元素类型后选取。`source_sha256` 始终绑定所提交的原 dump。 |
| `view` 返回 | 0.66 的帧数、元素与结果表按选段计算，另给 `format` 和 `dump`。后者含原始 `frames,steps,stride,origin,box,columns,scaled,types,rounded_box,rounded_coordinates,outside`，确认的 `units,mapping,first,last` 及转换后 `xyz_sha256`。`blocks` 的帧号相对选段从 1 起。 |
| `download` | 原 `view` 请求加 `preview_id,include_coordinates:true`。重读整份文件，检查预览摘要和转换依据，生成前后核对时效。原 ZIP 格式附 `dump.json`，载明声明单位、输入盒边界、步号与 `selected_steps`、行号和 ID 对应、舍入和来源。`trajectory.xyz` 仅含选用帧的完整坐标。`shells.csv` 追加 `source_first_frame,source_last_frame,first_step,last_step`。 |

只收 [LAMMPS 约定子集](MANUAL.md#从-lammps-轨迹开始)。UTF-8 可带起始 BOM，数字和标题均为 ASCII，LF 或 CRLF，每行不超过 256 字符（含规范化换行）。非负步号和正整数 ID 不超过 2⁵³−1，正整数类型不超过 2³¹−1。个数、类型、ID、列序、逐轴上下界、严格等步号及所有坐标均在取选段前检查。有限十进制可用 e/E，数值词 ≤48 字符，十进制表示的有效指数绝对值 ≤100，边界与坐标绝对值 ≤100000 Å。先换算后取偶，原值和转换值都须通过周期重合检查。原始 dump 和所选 XYZ 分别最多 8 MiB，前者按整份文件执行 0.66 的帧、位置和原子对预算。

## 0.66.0 · 周期轨迹径向分布

三个独立 POST 接口在 `/api/periodic-rdf/` 下。保留本机会话、Origin、JSON、无缓存与禁止额外凭据的校验。拒绝查询串、重复键、额外字段、非有限数及错误类型。每次打开工具生成一个随机 `editor`（32 位小写十六进制），用于隔离临时预览。无项目、文件路径、运行授权、联网或磁盘记录。

| 操作 | 请求 | 成功返回 |
| --- | --- | --- |
| `inspect` | `editor` 和 `text`，或 `editor` 和 `example:true` | `source_sha256` 对提交文本的 UTF-8 字节取摘要。含 `frames, atoms, positions, pairs, elements[{symbol,count}], example`。仅示例请求另回 `text`。 |
| `view` | `editor, text, source_sha256, box:[Lx,Ly,Lz], center, neighbor, radius, bins, source_type, confirmed:true` | 复读输入。除概要与规范化的计算条件外，返回 `volume, bin_width, n_a, n_b, effective_b, rows, blocks, notes, preview_id, expires_in`。 |
| `download` | 原 `view` 请求加 `preview_id, include_coordinates:true` | 重算并核对来源、参数和结果，交付 `MolWeave-periodic-rdf.zip`。坐标含全部原帧，原注释清空。 |

- `source_type` 为 `example`（内置构造，按序列数值识别）、`test`（教学或测试）或 `md`（用户声明等间隔等权模拟轨迹）。`confirmed` 须明确确认使用权、非生物范围、Å、固定三向周期正交盒、编号与来源。嵌入盒或扩展字段、变盒、额外列、帧间元素序不一致及重合会被拒绝。格式核对无法代替采样声明。
- 数值与规模见[周期径向分布](MANUAL.md#周期轨迹径向分布)。输入为 UTF-8，LF 或 CRLF，允许起始 BOM。头行 ≤64、原子行 ≤256 字符（含换行），注释 ≤2048 字符。坐标为 ≤48 字符的十进制数，可用 E/D 指数，按展开后精度校验。XYZ ≤8 MiB，整个请求 ≤16 MiB + 4096 字节。单实例同一时刻只处理一份。超出请求大小 413，输入或条件错误 422，忙、过期或来源错配 409。
- `rows` 以 `index` 从 1 起。`lo,hi,mid` 单位 Å，`shell_volume` 单位 Å³，`count,cumulative` 为本壳及累计有向对总数，`g` 无量纲，`n` 为严格小于 `hi` 的每中心平均数。`blocks` 以 `floor(F/2)` 拆为前、后段，`first,last` 为一基含端点的帧号，分别按本段 `frames` 归一，`rows` 同构。
- 预览摘要与作用域有效期 600 秒，0.68 起另保留上述短期累计计数。新核对或计算废止同一编辑器旧预览。下载须再次传原输入和坐标分享确认，打包前后分别验证，重启失效。界面编辑、切换、关闭或取消要清除旧读数并忽略晚到响应。

## 0.65.0 · 跨项目证据对照

沿用回环服务与本机会话校验。两个接口只接受严格 JSON（≤8 KiB，不允许重复键、多余字段或类型转换），不写项目，不联网，不触发外部程序。

| POST 路径 | 请求与响应 |
| --- | --- |
| `/api/projects/{pid}/references/compare` | `{projects:[{id,plan_id,updated_at},…]}`。首项为当前项目，含首项共 2–6 项，ID 唯一且每项已经选定方案。顺序即 P 号。返回 `preview_id,expires_in,as_of,window_start,software,projects,groups,counts,notes`。 |
| `/api/projects/{pid}/references/compare/download` | 同一有序 `projects`，另传 `preview_id` 与 `confirmed:true`。返回 `MolWeave-evidence-compare.zip`。每次显式下载均复验。搜索和筛选仅在界面生效，不能缩小文件范围。 |

- `projects[]` 含本机核对用 `id,updated_at`，以及 `index,plan_id,plan,summary,saved_filter`。`groups[]` 含 `id,doi,differences,records`。按首次出现排序，只有相同的有效规范 DOI 可同组。每条 `record` 沿用文献核对清单的可分享字段，补 `project,position,date_status`。前两项从 1 起，指向本次项目和该项目原清单。题录有差异时并列保留。跨项目不转移人工核对、分区、SCIE、资格或选择。
- `counts.records` 为总行数，`groups,shared,all,partial,invalid,conflicts,no_doi` 依次计组数、至少两个项目列出、全部列出、已列项目仅部分符合各自保存条件、含已选失效、题录差异、无有效 DOI。多行不冒充多个项目。仅普通书目不参与严格引用。未列不当作不合格。
- 每项目的 `project.json` 限 32 MiB，合计 96 MiB，原清单合计 3000 行，每项候选分区关联上限 18000，核对数据最多 12 MiB。持有选中项目短锁，读取本地索引的题录和判据，不跟随文件、计算或父项目。比较前后复验原索引字节。这里仅判断文献资格，不读取或验证计算文件。凭据绑定本次服务、当前项目、当天、全部有序索引摘要与对照内容，最长 600 秒。同一当前项目再次成功预览替代旧凭据。忙、变更、损坏、过期或超出对照规模拒绝（409），未确认拒绝（403），全空可预览但无下载（404）。
- `manifest.json` 的 `kind=evidence-compare`。`evidence.json` 去除本机项目 ID、更新时间和预览凭据，保留公开方案编号和所有对照值。`evidence.csv` 每项一行并防表格公式执行，`index.html` 为离线简报。另附说明、校验、许可与软件引用。项目名、个人核对内容、用户表原始出处和未选项目不输出。分区表的已核分类、数据年及题录仍会出现在包中。

## 0.64.0 · 找工具

同源 `GET /assets/task-finder.mjs` 仅提供静态模块。`findTools(query, state, {busy, available})` 在内存中按固定词表和现有状态返回 `{id,title,group,need,outcome,hint,status,target}` 数组。输入最多 120 个 UTF-16 码元，空白列出全部，未知词无结果。`toolIds` 为有序标识，`toolRoute(id,state,options)` 重新求单个目的地，未知标识返回 `null`。无新写接口、计算权限或项目字段。

`ready` 表示可以定位，`prepare` 标出尚缺条件和准备入口，`busy` 不可跳转。`target` 为空或 `{step,selector,label}`，step 取现有 0–4，选择器只含预定义控件和本机列表下标。`available(step,selector)` 对实际界面做二次检查。定位前复核项目、方案、所在页、待处理工作和当前目标。允许展开说明、切换到可达步骤并聚焦，禁止自动点击。保留未保存输入和既有离开保护。页面、用户输入和文件内容都不作为索引，查找词不写入项目、URL、存储、日志、AI 或网络请求。

## 0.63.0 · 红外曲线手动对照

同源 `GET /assets/ir-compare.mjs` 提供独立纯数值模块。`inspectCurve(bytes)` 只拆列预览。`parseCurve(bytes,{x_column,y_unit,header})` 要求列号 1/2、单位 A/T/%T 和布尔表头，核对整表后等待用户确认。`makeSource('g09',view)` 与 `makeSource('xtb',view,side)` 只从原有已核对的棒谱视图提取 IR，side 分别为 0 或 1。`compare(curve,source,marks)` 与 `report(curve,source,marks)` 只接受本次解析的对象。最多 32 项 `{line,index}`，原行号唯一，计算原编号或同一步长组号从 1 起，null 保留未配对。参见[单位和边界](MANUAL.md#对照红外曲线)。

下载前的同源 POST 只复核计算来源。`/api/gaussian/vibrations/verify` 接收该入口原 `download` 的字段但不收 `mode_index`，核对示例或原日志字节并重新解析。`/api/projects/{pid}/xtb/infrared/verify` 复用该入口原 `download` 请求字段和锁，重验频率原件、松弛、修订与步长。两者复用原预览时效与授权边界，仅返回 `{ok:true,preview_id,source_sha256}`。回执错配、过期或条件变化时取消交付。两接口均不接受曲线、文件名、标记或用户提供的计算值。

浏览器本地生成 `MolWeave-IR-compare.zip`。`curve.csv` 含所有采样行数字，`sticks.csv` 含计算值与手选资格，`marks.csv` 按标记顺序记录 Δ（采样−计算），另有 `summary.json`、`comparison.svg`、`README.txt`、`manifest.json` 和 `SHA256SUMS`。曲线不写项目、浏览器存储、主报告、检索或 AI。

## 0.62.0 · 独立 Gaussian 09 振型

同源、带工作台令牌的只读 POST，路径前缀 `/api/gaussian/vibrations`。请求为严格 JSON，≤5,600,000 字节，最多同时处理两份。无项目或文件路径参数，文件只在本机内存中处理。独立于既有项目导入和 xTB 频率。

- `/view` 仅收 `{"example":true}` 或 `{"content_base64":"…"}`。标准 Base64 原文 1–4,194,304 字节，UTF-8，LF 或 CRLF。详见[支持范围](MANUAL.md#读取-gaussian-振动)。返回 `version, example, preview_id, expires_in, source_sha256`、理论层级、电子态、元素、标准取向 `xyz`、行号、计数、警告和 `modes`。每项含 `index, symmetry, frequency_cm1, ir_km_mol, raman_a4_amu, reduced_mass_u, force_constant_mdyne_a, displacements, near_indices, line, first_atom_line, last_atom_line`。编号、原始文本行号从 1 起。Raman 缺列为 null。
- `/download` 重发相同来源，另加 `preview_id, source_sha256, mode_index`。核对示例标志和原始字节，重新解析后按整数编号生成 `MolWeave-G09-vibrations.zip`。同一预览可另选振型再下载。服务重启、来源变更或 600 秒过期后需重新读取。不同预览各自绑定原件。仅在内存保留临时凭据与摘要，不保存上传文件或导入历史，不触发 AI 或计算。

## 0.61.0 · 气相谐振红外棒谱

既有 `/xtb/frequencies/preview` 明示 `infrared=true`，纳入原单次授权。仍限已核对的成功松弛、2–32 原子，最多 385 次电子求值、600 秒。当前 `job.json` 带 `dipole_source=tblite-result-dipole-v1`。每个 gradient 增加 `dipole_e_bohr` 和 `point_sha256`。摘要输入为 `[input_sha256,去除 point_sha256 的整条记录]` 的 UTF-8 JSON，键排序，分隔符为逗号与冒号且无空白。成功时原始结果和结果行带 `infrared=true`，Hessian 归档含同一来源及按序的 `dipoles_e_bohr`。旧格式无此标记。不解释残缺记录。

同源 POST `/api/projects/{pid}/xtb/infrared/` 下两项只读操作。沿用工作台令牌、1 KiB 严格 JSON、项目锁与当前修订，不接收任何文件或坐标。

- `view` 只收 `plan_id, run_id, updated_at`，用频率运行号回查成功松弛和双步长原件。返回来源、几何、电子态、质量、中心总偶极、两套 `stencils`、归一判据、`preview_id, expires_in, source_sha256`。每套含 `step_angstrom, modes, groups, cartesian_derivatives_e, max_strength_e2_u, negative_count, low_count`。各组由一基 `mode_indices` 定位。非正模式无组，未归一的 `relative` 为 null。方向数组仅供显示。详见[计算约定](molweave/compute/README.md#从总偶极读红外棒谱)。
- `download` 另传 `preview_id, source_sha256`，重新核验后返回 `MolWeave-infrared.zip`。相同项目和运行的新预览替代旧预览。修改、过期、缺件、重启或错配时拒绝，请重新打开。没有新计算、联网、AI 或写入项目。原有主报告、振型 ZIP 和同位素接口保持独立。

## 0.60.0 · 读方法段

同源 POST `/api/projects/{pid}/method-reader/context` 只收工作台令牌和 ≤2 KiB 的严格 JSON。正文恰含 `plan_id`、`updated_at`、`reference_id`，最后一项是 null 或本方案一般文库当前可见的 ref-/bib- 编号。禁止查询串、额外字段、密钥、原文和词项。只读校验当前方案及记录，含校补后的可见副本。宏分子方案及 macromolecule 角色不可用。

响应含请求三项、版本 `version`、当前进程绑定 `binding`、`method`、`basis`、`targets[{kind,label}]`、`limitations` 和 `citation{doi,year}`。绑定关联本项目、修订时间、方案与可选题录快照，不授予写入权限。分析、下载笔记与转人工核对各自重取上下文，换项目、旧响应或绑定不一致不能沿用。重启不恢复原文和阅读状态。

`/assets/method-clues.mjs` 为随包同源模块。仅在浏览器调用 `analyze(text,ctx)` 和 `note(result,ctx)`。上限 6,000 UTF-16 单位、64 个带线索分句、160 处不重叠词项，超限拒绝。每条 `segments[].hits[]` 含原文字段的绝对位置 `[start,end)`、类别、规范标签、单项关系和提示。显式下载 `molweave.method-clues.v1` JSON 仅保留必要语境、术语及位置、版本与说明，无原文、标题、内部编号或票据。无分析上传端点、项目迁移、自动勾选或核验写入。完整流程见[读方法段](MANUAL.md#读方法段)。

## 0.59.0 · 粉末衍射

同源 POST `/api/projects/{pid}/xrd/`，工作台令牌，严格 JSON ≤2048 字节。每步带 `system_id`、当前 `plan_id`（未选用 null）和 `updated_at`。每个项目同时只允许一个操作，同一服务至多两个衍射请求。无联网、无 CP2K 或 AI。只取原始有序三维体相的 POSCAR、P1 CIF 或晶胞 XYZ。所有索引从 1 开始，Miller 指数保留符号。

| 操作 | 另传 | 响应及校验 |
| --- | --- | --- |
| `preview` | `wavelength` 0.5–3 Å，`two_theta_min`、`two_theta_max` 在 0–165° 内严格递增 | 只读几何视图、引擎配置提示、600 秒 `preview_id`。不启动解释器 |
| `save` | 上述参数、`preview_id`、`mode` 为 `geometry` 或 `it92`、`consent=true` | 核对完整体相及保存意愿，IT92 须另确认本机执行。一次性消费，成功返回 `project` 和 `view`。最多 8 条，计入项目原配额 |
| `result` | `run_id` 12 位小写十六进制 | 重读原件、摘要、事件与该次记录，按原有 f₀ 复算，返回新视图和凭证 |
| `download` | 同一组参数、`mode`、`run_id`（预览为 null）、`preview_id` | 重验后取 `MolWeave-xrd.zip`，含完整晶胞、坐标与核对资料。下载不写入项目 |

`molweave.xrd.v1` 视图含原子、晶胞、来源摘要、逐项 `reflections`、按组 `peaks`、数量及说明。`phase` 按 `elements` 首现顺序给实虚部，`cancelled_count` 计反射条数。组角与 d 取首条，正负指标都计入。几何阶段 `f0`、`f`、`f2`、`sum_f2`、`relative` 为 null。IT92 仅使用 `MOLWEAVE_GEMMI_PYTHON` 指定的可信本机绝对路径，隔离运行固定脚本一次，15 秒内核对 0.7.5、元素和 s² 上的原始数值。操作范围与物理口径见[粉末衍射](MANUAL.md#粉末衍射)。

`xrd_runs` 可缺省，公开项目仅列头信息。以结构为准保存，切换或重置计算路线不清除，不写入主计算、文献或 AI。一次新预览或历史查阅取代该项目上一次衍射凭证。修订、换项目、参数改变或过期须重新预览。非法输入 422、未确认 403、失效或记录不一致 409。

跨平台读取 P1 CIF 时先逐字节核对原件、存档 XYZ 和原子表。仅当晶胞重算不一致时，允许每个正弦或余弦取相邻的双精度值，相同角度的同一函数共用一个值。整套晶格和按原序重算的坐标必须精确复现。回放沿用该晶胞及已核验的 f₀，d 和 s² 仍逐值核对，不用接收机的新计算覆盖历史。

## 0.58.0 · 分子表面静电势

同源 POST `/api/projects/{pid}/esp/`，须工作台令牌。沿用 0.55 的 2048 字节严格 JSON、当前就绪方案及单次引擎授权，任务、会话票据与存档独立。每次均须 `plan_id`（`hf-sto3g`、`pbe0-svp` 或 `li-pbe0-svp`）。仅气相单体系闭壳层固定几何，采用同一 SCF 的密度矩阵。保留普通单点、反平衡及轨道任务的执行方式。

| 操作 | 附加字段 | 响应与约束 |
| --- | --- | --- |
| `preview` | 无 | `molweave.esp.v1`，计算条件、原子、共同网格、预算、可用性与 600 秒预览 |
| `inputs` | `preview_id` | `MolWeave-esp-inputs.zip`，可离线取输入 |
| `run` | `preview_id`、`consent=true` | 只消费本次授权，返回任务号及 `esp_run_id`。进度见 `/api/jobs/{id}` |
| `cancel` | `job_id` | 限同一项目、方案和任务类型，未进入保存阶段 |
| `result` | `run_id` | 核对原件、SCF、密度和电势，重建交点与查阅票据 |
| `check`、`download` | `run_id`、查阅的 `preview_id` | 重新核对，分别用于保存当前视图前检查与取 `MolWeave-esp.zip` |

项目仅在有记录时返回 `esp_runs` 的历史摘要。每方案最多 8 次且须满足总配额。当前计划变更会清除原件，需按原流程预览确认。结果来自 49³ 网格，`points` 每行含 XYZ（Å）及 V（Eh/e）。`edges` 同序列方向号 X/Y/Z = 0/1/2、三维起点格号和沿正方向插值比例。格号和两极值索引从 0 起。按 X、Y、Z 方向依次遍历，方向内按格号字典序。每条格边须一端低于 0.001 e/bohr³、另一端达到或超过它。恰在端点时去重，盒面须低于阈值。`below_scale` 与 `above_scale` 始终按 ±0.05 Eh/e 统计。

独立包及报告 `esp/<run_id>/` 保留 `job.json`、XYZ、SCF 摘录与矩阵、两份 CUBE、`electronic.bin`（与 CUBE 同序的电子库仑积分，小端 float64）、原件摘要和只读派生图表。复核逐点重建密度、核项与双场关系，电子项保留原始积分值及独立积分抽查记录。完整性检查不认证外部来源。未通过时不得以先前图像代替。

## 0.57.0 · 本地分区表影响预览

同源 POST `/api/projects/{pid}/rankings/`，要求本机令牌与 UTF-8 JSON，最长 24 MiB。禁用查询串、重复键、额外字段和外部凭据。基础字段为 `plan_id`、`updated_at`、`scheme`（`jcr` 或 `cas`）、`action`（`replace` 或 `clear`）、`text`。替换须提交完整非空 CSV，最多 800 万字符、5 万数据行。清除只接受空串。

| 子路径 | 追加字段 | 结果 |
| --- | --- | --- |
| `preview` | 无 | 本机按当前方案、当日及已保存条件重算。返回 `preview_id`、`expires_in`、两张表的采用统计、未用行数与前 100 条示例、逐篇对照、`summary` 和 `saved_filter`。 |
| `download` | `preview_id` | 原样重交基础字段，重新核验后取全部题录的 `MolWeave-ranking-impact.json`，省略项目标识、用户表学科名、JIF、私有出处和未用行。下载不消费确认。 |
| `apply` | `preview_id`、`trusted:true`、布尔 `keep_selected` | 重验后一次原子保存，返回项目。界面默认 `false` 清空严格勾选。`true` 仅按原顺序保留更换前后均符合已保存条件的原勾选，不改筛选或普通书目。 |

预览和下载不写盘。一次预览绑定本次服务、完整项目版本、表格文本、操作、日期和对照结果，600 秒有效。同项目新预览替代旧预览。一次保存确认后不能重放。结构或 CSV 错误 422，未确认 403，项目忙、过期或版本冲突 409。预演限制为 1 万条题录，当前表组和拟导入表各最多 10 万个候选匹配组合、800 万个关联分区标签字符。仅使用项目中当前方案题录，普通校补副本不作严格候选。原 `POST /rankings` 仍接受旧式 `scheme, text, trusted`，保留清空全部严格勾选的原语义。

## 0.56.0 · 可编辑中文研究方案

同源 POST `/api/projects/{pid}/research-doc/`，仅工作台会话令牌与 UTF-8 JSON。上限 2048 字节。拒绝重复键、查询串、额外参数、凭据、路径与任意文档内容。只读操作，无执行、联网、模型或保存副作用。

| 子路径 | 字段 | 响应 |
| --- | --- | --- |
| `preview` | 当前 `plan_id`、单行 `title`（0–80 字，空值用“研究方案”）及三个必填布尔值 `include_results`、`include_references`、`include_bibliography` | `preview_id`、`expires_in`、`title`、`plan_id`、`plan_title`、`ready`、`counts`（systems / results / references / bibliography）、`sections`（heading / paragraphs）、`warnings` 与 `files` |
| `download` | 同一组参数另加 `preview_id` | 再读项目和原件，按当天资格重新生成并匹配逐文件摘要。返回 `MolWeave-research-doc.zip`。同一预览在当前服务内有效 600 秒，可重下。新预览替代本项目旧票据 |

项目按原配额受限，索引至多 32 MiB。两组题录只取当前方案已保存的勾选，顺序独立，合计至多 200 条。正文预览与编号索引上限分别为 2、4 MiB。超限、损坏、过期或版本不一致请重新核对，不能静默跳项。参数错误返回 422，过大请求 413，冲突 409。预览及附件不授予运行权限。

独立 `research-plan.docx` 含原生排版和唯一的固定 PAGE 页码字段。`index.json` 的 `scope` 列明日期与本稿选择。`references` 中 `[R1]` 等条目按原严格门槛核对，另附可分享的 `evidence`。`bibliography` 中 `[B1]` 等以普通书目校验。`position` 从 1 开始，与同组非空 RIS、ENW 一一对应。`manifest.json`、`SHA256SUMS`、`README.txt`、软件引文与许可独立。工作台接口测试见 `tests/core/test_research_doc.py` 和 `MW_WEB_RESEARCH_DOC=1`。

## 0.55.0 · 前线轨道对照

同源 POST `/api/projects/{pid}/frontier/`，须工作台令牌和 JSON。上限 2048 字节，拒绝重复键、额外字段、上传数据与脚本。下表各项均需 `plan_id`，只能为当前已就绪的 `hf-sto3g`、`pbe0-svp`、`li-pbe0-svp`。独立运行不改变普通 PySCF 作业。

| 子路径 | 其他字段 | 返回与约束 |
| --- | --- | --- |
| `preview` | 无 | 仅核对原始输入、几何、电子态、计划、预算与引擎入口。回 `available`、`detail`、`preview_id`、`expires_in`、输入摘要及网格，未启动引擎 |
| `inputs` | `preview_id` | 复查预览，下载 `MolWeave-frontier-inputs.zip` |
| `run` | `preview_id`、`consent=true` | 一次授权只算一个体系的一次 SCF。任务号查 `/api/jobs/{id}`，另回 `frontier_run_id` |
| `cancel` | `job_id` | 仅取消同项目同方案尚未进入保存阶段的本任务。取消、超时、验证失败均不生成成功记录 |
| `result` | `run_id` | 重核当前历史与原件，回只读票据、能级、场、单位、证据摘要和警告 |
| `check`、`download` | `run_id`、结果的 `preview_id` | 保存当前视图前检查，或取同次完整 `MolWeave-frontier.zip`。复核输入和整组结果 |

执行和查阅票据分开，均在 600 秒、项目当前版本与当前服务会话内有效。执行另绑定引擎入口，同类新预览使旧票失效。`frontier_runs` 仅在有历史时返回，公开运行号（12 位小写十六进制）、时间、方案、体系、方法、基组、成功状态、前线轨道号和间隔。私有原件不列入用户任意读写的文件列表。每个当前方案最多 8 次。换方案重置须另行确认。

报告 `frontier/<run_id>/` 与独立包均保留原件和复查图表。`levels` 为全部能级，`orbitals` 为 HOMO−1 到 LUMO+1 中存在的轨道。只读结果的 `values_b64` 为小端 float64 的 49³ 振幅，X 外 Z 内，单值位置为 `(i*49+j)*49+k`（内部 0 起）。字段 `grid.origin_angstrom`、`grid.step_angstrom` 单位为 Å，CUBE 头为 bohr。可见层号、CSV 索引与轨道号从 1 起。重开与下载不需要 PySCF。普通单点和旧记录不会被当作本次结果。

## 0.54.0 · 跨项目合并普通书目

- 同源带令牌 POST `/api/projects/{pid}/merged-library/preview`。仅收 `projects:[{id,plan_id,updated_at},…]`，共 2–8 个不同项目，首个是 URL 当前项目且已选方案。按请求顺序只读各自当前方案的 `selected_bibliography_ids`。无方案或无勾选的其他项目计空，返回原因。旧档无需改写。合计最多 2,000 条、公开题录 5 MiB、单项项目索引 32 MiB、合计 96 MiB，两个请求体均限 32 KiB。
- 返回 `preview_id,expires_in,projects,counts,groups`。`input` 是原条数，`folded` 是完全重复的版本份数，`groups` 是分组数，`conflicts` 是多版本组数，`similar` 为有相近提示的组数。提示与其他计数可重叠。组内 `variants` 给出独立版号、完整公开 `record` 和 `origins`，原位置按已保存普通书目的顺序从 1 起算。仅规范 DOI 相同者归组，无 DOI 仅折叠公开字段相同的条目。`differences` 为差异字段，`similar` 最多列 12 个相近组号，`similar_count` 给出总数。
- POST 同前缀 `/download` 交原 `projects`、`preview_id` 和非空 `variant_ids`，只收不重复的整数版号，每组至多一个。按组首次出现顺序生成 `MolWeave-merged-library.zip`。三种书目、无脚本 `review.html`、匿名 `manifest.json`、软件署名和 `SHA256SUMS` 只含所选公开题录及必要的对照信息。
- 各项目按 ID 顺序取得互斥访问，核对版本、方案、保存时间、完整选集与索引字节摘要。下载前重读重建，输出前再次核对。只读票据在当前会话内有效 600 秒，可调整勾选后再下载。相同当前项目的新预览替代上次预览。项目忙、变动、过期或不可核对返回 409，非法选择返回 422。合并无项目写入、无查询或模型调用。

## 0.53.0 · 已完成频率任务的同位素重算

沿用项目 schema 1。以下为本机 `POST /api/projects/{pid}/xtb/isotopes/` 子路径，严格 JSON 上限 8192 字节，须同源和工作台令牌，禁止额外字段、路径、坐标、矩阵和自填质量。均不启动引擎、不联网、不写项目。频率任务从 0.53 起在事件中另存 `source_digest`。旧项目沿用原运行、文件清单、摘要、完整日志和振型复核。

| 动作 | 输入与结果 |
| --- | --- |
| `source` | `plan_id, updated_at, run_id`，运行号指完整成功的本机 `xtb-frequencies`。复核对应松弛与两组梯度，返回 `source_sha256`、来源、末态 XYZ、元素、支持的质量表和原 `baseline`。 |
| `compare` | 在上述请求加 `source_sha256, a, b`。两组各自以原质量为起点，每项仅 `{atom,isotope}`，编号 1 起、互异递增，最多 32 个，核素须与元素一致。接受 H-1/2、C-12/13、N-14/15、O-16/17/18、Li-6/7 的逐一完整代码。A 可空，B 不可空，组成须不同。返回两组独立的 `masses_amu, center_of_mass_angstrom, modes` 及 `preview_id, expires_in`。 |
| `mode` | 在比较请求加 `preview_id, side, mode_index`。选 `a` 或 `b` 及本组 1 起序号，返回所选波数、提示、PNG 和 21 帧 XYZ，最大单原子位移 0.10 Å。 |
| `download` | 同 `mode`，重新核验后返回 `MolWeave-isotopes.zip`。含原子坐标、原始及两组质量、波数、位移向量、两套重建矩阵、所选振型、来源摘要、说明、软件署名与校验清单。 |

比较号仅供同次只读查图和下载，绑定当前项目版本、方案、运行、来源和有序替换，600 秒失效。新比较取代同一运行的旧预览。原件、选择或项目变更须重验。`delta_cm1` 是各自双步长同序波数的绝对差。`nearby` 仅列同组主波数相差 ≤5 cm⁻¹ 的其他编号，不构成振型配对。

## 0.52.0 · 共用一次气相的多介质对照

- 限已选、就绪的 `xtb-alpb` 单体系，双点接口不变。下列为 `POST /api/projects/{pid}/xtb/media/` 后缀，严格 JSON，限 2048 字节。`preview` 提交 `plan_id="xtb-alpb"`、`updated_at` 和有序 `solvents` 数组，2–8 个不同的 `alpb_solvents` 代码。返回 `run_id`、`preview_id`、`expires_in`、`ready`、结构和配置、气相在前的 `media`、每点输入摘要与整批预算。项目原 `project_solvent` 保留。预览不运行引擎。
- `inputs` 追加上述批号和预览号，复核并下载输入，不消费运行授权。`run` 另需 `consent=true`，一次授权绑定当前项目、方案、结构、顺序、批号和执行环境。新预览替代该项目旧票，600 秒失效。无引擎或配额不足时只能下载输入。返回原作业接口可轮询的任务。`cancel` 仅传 `plan_id` 和 `job_id`。整批单线程串行限 600 秒，首错停止。已核实点以外不保存数值。
- `media_runs` 可缺省。项目只返回各批次索引，独立于 `results`、配对与 AI。`view` 传 `plan_id`、`updated_at`、`run_id` 重核原输入、事件、回执、日志、原始数值和版本，返回 `points`。仅完整批次有 `delta_eh` 和 `delta_kj_mol`（本点减气相）。`download` 另传 `reference` 为 `gas` 或同批介质代码，保留气相差并增加 `reference_delta_kj_mol`。未完成批只接受 `gas`，差值全空。项目导出复核全部批次并按气相写入 `media/{run_id}/`，清单有 `xtb_media_count`。

## 0.51.0 · 本次返回与两次对照

- 完成带预览的主题检索后，`search_history[]` 内 `kind=online` 的记录增加随机 `return_id`（32 位小写十六进制）、`return_occurrences`（各来源本页保留的位置数）和 `return_count`（合并同 DOI 后的行数，无 DOI 每个位置各一行）。保留原 `returned`、`added` 和逐来源状态。空页和失败也能留记录，不用历史文库重建旧页。导入、DOI 补录、内置题录均不创建返回清单。
- 本机同源 `POST /api/projects/{pid}/literature/returns` 只接收 `plan_id, updated_at, return_ids`。传 1 或 2 个不同编号，按提交顺序作 A 和 B。正文最多 4096 字节，沿用会话令牌，不收网络授权。参数错误 422，超长 413，方案、项目修订、编号或校验不符 409。此操作只读，不发请求给上游，也不消费联网许可。
- 响应含 `project_id, plan_id, updated_at, return_ids, counts, rows, warnings`。行按首次出现排序。`side` 和 `counts` 使用 `a_only, both, b_only`，只看一页时均在 A。`counts.uncertain` 是 A 或 B 单边行中的无 DOI 子集。显示时将 `identity=uncertain` 单列待核并从“只在”扣除。其余按规范 DOI 分组。`a[], b[]` 分别保留来源、位置、当时题名、刊名、日期、元数据标记、`previous_sources` 和本机题名初筛 `status, hits, reason`。只用该次各来源的主题词。
- `reference_id` 与 `bibliography_id` 仅用于跳转至当前原条与普通书目，不能定位时为 `null`。`curated` 提示已有普通校补副本，`exportable` 仅对应当前普通书目资格。书目仍需手选并另存，`POST /bibliography` 可附 `updated_at`，版本不符则 409，旧客户端可省略。切换并重置方案按原规则清除该方案检索记录。
- 各次清单以项目、方案、原记录位置、条件、状态和保留条目合算本机摘要，读取和导出时校验。项目公开视图只给历史摘要。报告 ZIP 有逐次记录时增加 `literature/search-returns.json`，按 `history_number`（从 1 开始）和 `return_id` 对应 `metadata/searches.json`。本机一致性检查不能认证上游，也不增加核验等级。

## 0.50.0 · 按研究问题和方案选词

以下入口均为同源 `POST /api/projects/{pid}` 下的本机操作。沿用会话校验。只处理常规非生物物化与无害材料，无新增引擎、模型、联网入口或项目字段。

- `/questions/preview` 和 `/questions/download` 仍按 0.28 请求。响应及路线简报 `plan.json` 中每问增加 `search_guides`，与本问 `plans` 顺序和编号一一对应。`public_terms` 限首选的前 12 个去重词，供旧客户端使用。`index.html` 在每个计划下逐项说明。简报含用户填写的题文，尚未检索，分享前请核对。
- 每个建议对象含 `plan_id, guide_id, groups, focuses, notes`。`groups[]` 按 `kind` 区分 `method, basis, goal, topic`，另含 `label, terms, reason`。`focuses[]` 用 `id`、`label, terms, reason` 列最多五个可选的检索重点，每组 1–5 个公开短词。无可靠词时允许空组列表或空重点列表。`guide_id` 是题文和建议的本地内容摘要，不是权限或文献依据。
- `/questions/create` 可选 `search_choice:{"guide_id":"…","focus_id":"method"}`。有选择时必须给本问的 `plan_id`。重新准备并核对题组、计划、建议与 600 秒单次票据，失败不保存半成品。仅此路径在独立项目响应内附临时 `search_draft`，含 `project_id, plan_id, updated_at, question_id, guide_id, focus_id, terms`。由服务端从该重点取词，不收客户端自报词，经前端核对后仅填检索框，不写入项目或继承外发许可。
- `/literature/guide` 仅传 `plan_id, updated_at`。按当前项目和版本重新计算并核对已选方案，返回 `project_id, plan_id, updated_at, guide`。原方案不符、修订过期或超出范围返回 409。无匹配建议仍可手填公开词。只有用户主动应用才改编辑器。
- `/literature/preview` 可附 `updated_at` 拒绝旧页面请求，旧客户端可省略。该字段、题文和建议标识不进入上游参数。改词需重新预览并另行单次确认 `/literature`。编辑后的实际词和来源遵循原检索条件、配额、历史与证据规则。

## 0.49.0 · 复核普通单点受力

`POST /api/projects/{pid}/forces/` 下两项只读操作，同源令牌、严格 JSON、每次 ≤ 4096 字节。只接收标识，不接受文件、坐标、权重或脚本。

- `preview` 传项目 `updated_at` 和目标结果 `plan_id,engine,run_id,system_id,input_sha256,output_sha256`。限已选 `xtb-gfn2` 的气相 `xtb` 或 `cp2k-pbe,cp2k-pbe-d3` 的周期 `cp2k`，来源须为本机同名引擎的成功普通单点。按运行、体系、原结构和计划重建输入，复查原始计算文件、收敛、原子次序、分量和结果 JSON。新运行另记 `force_bindings` 一致性摘要，旧版无此摘要仍须完整回放。不会启动引擎或保存新记录。
- 返回 `source`（运行与体系标识、方案、方法、基组、版本、电荷、多重度、SCF 步数、原件 SHA-256）、`energy_eh,periodic,cell,units,atoms,max_force,max_atoms,net_force,net_norm,warnings,preview_id,expires_in`。`cell` 为 Å 行向量或空列表，`atoms` 逐行 `index,element,xyz,force,norm`，1 起编号，计算坐标 Å，笛卡尔力与力模 Eh/bohr。xTB 力取负梯度，CP2K 取原子力。最大模精确并列全列，合力逐轴 `fsum`，模取 `hypot`。
- `download` 在原请求上追加 `preview_id`。600 秒内重验项目、方案、记录与原件，返回 `MolWeave-forces.zip`，含剔除票据和有效期的 `forces.json`、逐原子 CSV、计算几何 XYZ、四视图 SVG、固定可选 VMD 脚本、说明、软件引文、许可、`manifest.json` 和 `SHA256SUMS`。`source.structure_sha256` 对应原项目 XYZ，`manifest.geometry_sha256` 对应独立包 XYZ。显示比例与筛选均不影响导出。参数错误 422，证据不全、改动或过期 409。保留旧报告和原有项目数据。

## 0.48.0 · 输入晶胞周期近邻

`POST /api/projects/{pid}/periodic-neighbors/` 下两项同源只读操作，均须会话令牌，严格 JSON ≤ 4096 字节。项目、计划及存档文件在每次请求中从本机复核，不接收坐标、文件路径、图或命令。不要求已选方案或 CP2K，不写入结果和项目报告。

- `preview` 要求 `{"system_id":"s1","plan_id":null,"updated_at":"…","center":1,"element":null,"cutoffs":[2.3,2.5,4]}`。计划与更新时间取当前项目，所有字段必传。仅完整三维 POSCAR、显式 P1 CIF、全周期扩展 XYZ。输入编号从 1 起，元素为 null 或本结构的规范符号，半径为 1–3 个严格递增的正数，最大 50 Å。
- 返回 `source{system_id,format,atom_count,source_sha256,structure_sha256}, center, element, cutoffs, cell, origin, shells, images, warnings, preview_id, expires_in`。`cell` 以行列出晶格，`origin` 是包含中心的晶胞起点相对中心的位移，按左闭右开取胞。`images` 项为 `id,atom,element,shift,delta,distance`。平移为相对原坐标的整数 h,k,l。仅排除中心零平移，按距离、原编号、h、k、l 升序，id 从 1 起。`shells` 每档含 `cutoff,count,atom_count,self_count,shifted_count`，依次记录半径、前 count 行的总数、不同原编号数、非零自身像数和非零平移数。
- 几何约定同 [ASE 邻居位移定义](https://docs.ase-lib.org/ase/neighborlist.html)，长度单位 Å。以精确二进有理数合成 `D = r_j − r_i + shift @ cell`，逆晶格列范数限定全体可行整数平移。仅枚举边界外扩以保护浮点舍入，最终以 `hypot` 的双精度值 ≤ 半径判定。输入上限 2000 原子，分量绝对值 ≤ 10 万 Å，公共二进分母 ≤ 2²⁵⁶，体积 ≥ 10⁻⁵ Å³，无穷范数条件数 ≤ 10⁴，格位和平移各分量绝对值 ≤ 10⁶。逾 30 万候选或 4096 命中直接拒绝，不截断。无效条件或不支持返回 422，原件冲突或预览已失效返回 409。
- `download` 重交相同参数加 `preview_id`，10 分钟内有效。返回 `MolWeave-periodic-neighbors.zip`，含去票据的 `neighbors.json`、清洁的完整 `cell.xyz`、`images.csv`、`shells.csv`、各档中心相对 `shell-N.xyz` 及静态 `shell-N.svg`、说明、软件引文、许可、清单和 SHA-256。清单的 `commit` 仅在存在可读且匹配版本和来源的构建信息时提供，否则为 null。原文本仅留摘要。旧轨迹近邻、原帧能量及 CP2K 归档不改格式。

## 0.47.0 · 原帧几何量与单点能

在 0.45 的 `POST /api/projects/{pid}/frame/energies/` 下增加三项只读操作。原 `list`、`preview` 与 `download` 保持原格式。所有新操作沿用 24 KiB 限制、同源令牌、最多 64 条所选记录、同一帧每列仅一条。均重新读取原始帧和父子记录、作业与输出，核对方案、原帧坐标摘要和能量预览。不接受客户端坐标、任意路径或能量，不修改项目。

- `geometry` 使用旧 `download` 请求体（含 `preview_id`）并增加 `metric`。可用 `{"atoms":[1,2,3,9]}`，2、3、4 个不同原子依次对应距离（Å）、夹角和有符号二面角（°）。也可用 `{"center":1,"element":"O","cutoffs":[2.98,3.22]}`，指定 1–3 个严格递增正数，最大 10⁶ Å。仅按未舍入的非周期距离 ≤ 截断计数，排中心。原子、原帧和原条均从 1 编号。
- 返回 `elements,metric,axes,rows,warnings,preview_id,geometry_id,expires_in`。`rows` 与能量预览按原帧号升序一一对应。每行含 `frame,position,values`，无原条时 `position=null`。`values` 与 `axes` 同序，未定义为 `null`，不改变原列零点。近邻按各截断的计数、最近距离排列，另给出 `candidates,nearest_atom,nearest_distance,reference_frame,shells`。候选包括截断外，等距取最小编号。每档 `members` 给出编号和距离，`entered,left` 相对上一条已选帧，首行无参照为 `null`。
- `geometry/download` 复交同一请求并加 `geometry_id`，下载 `kind=original-frame-geometry` 的 ZIP，含 `energies.json`、`geometry.json`、`geometry.csv`、每轴 SVG、说明、署名与 SHA-256 清单，近邻另含 `members.csv` 与 `candidates.csv`。`geometry/svg` 在此基础上再给从 0 起的 `axis`，单独下载对应图。两级预览各自有效 600 秒，下载时两者均须有效。条件错误返回 422，过期、选集或原件不符返回 409，须回到所选单点核对。

## 0.46.0 · 单独带入一个查文来源

- `POST /api/projects/{pid}/literature/restore` 只接受当前 `plan_id,updated_at,index,source`。`index` 是 `search_history` 原数组的 0 起序号。只读本项目同方案的 `online` 记录，重建原有请求与所选一路的请求逐项核对。返回四个定位字段及 `options,removed_options,warnings`。`options` 只含有序词组、单元素 `sources`、具体日期、页码、每页上限和适用的刊号、国内不确定日期、通用 OpenAlex 期刊限制。脱离原方案、原请求不完整或无法等价复现时返回 409。禁止执行保存的 URL。
- `/literature/preview` 与 `/literature` 支持可选严格整数 `wait_seconds`，缺省 10。只有明确选一个入口时可设 30。它属于本地预览和历史记录，不进入上游参数。普通档单次连接或读取最多 8 秒，延长档依剩余预算。各入口调度、限速、请求和读取共用一个截止时刻。同上游串行，遇限流或拒绝访问时停止该上游。查刊、DOI、追引、AI 各自独立。
- 重新预览或成功单独带入会使本项目上次查文预览失效。每次明确提交先核对项目、方案、请求、访问方式和预算并消费单次许可。每项目同时最多一批查文，网络等待不占写锁。返回后重新核对项目快照和待接收状态，拒绝迟到或重复写入。
- 每路 `providers[].status` 为 `ok,partial,empty,timeout,rate_limited,auth_error,error,skipped` 之一。`skipped` 表示未请求，`reason=local_timeout` 表示本机排队用尽预算。`count` 为各入口保留条数，不可相加替代 `returned` 或 `added`。回读旧历史时不补写时间、状态、凭据或授权。

## 0.45.0 · 同源原帧气相单点复核

沿用 `schema_version=1`。`/api/bootstrap` 的 `projects[]` 可含 `method,basis,frame_summary`。来源提示仅取自索引，含 `source,source_project_id,source_run_id,system_id,frame,position`，无摘要时为 null。打开和对照时再核验原件。

以下均为 `POST /api/projects/{pid}/frame/energies/` 下的同源本机只读请求，请求体至多 24 KiB。父项定位同 `/frame/preview`，不传 `frame`。构型组用 `group_sha256`，轨迹用 `source_run_id`，均带 `source,system_id,plan_id,updated_at`。不接受路径、坐标、名称、引擎设置或数值。

- `list` 返回 `source,candidates,warnings`。候选仅从本机索引筛出有同源快照、当前有效方案与成功记录的子项目，用 `project_id,run_id,sha256` 区分。候选不提供能量。直接 SDF 按原组核对，可保留先从未选方案的组另建、之后才在父项选方案的情况。轨迹必须属于当前方案和指定的唯一运行。
- `preview` 另带 `selections:[{project_id,run_id,sha256}]`，1–64 条。禁止重复项目及同帧同方法多选。重新回放父项未对齐原帧、子项来源和单点原件。只取 `xtb-gfn2`、中性 `pbe0-svp` 或 `li-pbe0-svp` 的气相整体系电子能。0.45 新运行额外在事件记录 `point_binding`，关联子项、来源、方案、运行与输出文件索引。兼容 0.44 原有凭据，不写回。每种方法核对独立版本和参数。返回 `source,methods,rows,warnings,eh_to_kj_mol,preview_id,expires_in` 等。单帧不给相对量。空列为 null。
- `download` 按原序复传，另带 `preview_id`。10 分钟内可重复只读下载，每次重新核验。返回 `MolWeave-frame-energies.zip`，含 `energies.csv`、`energies.json`、`README.txt`、清单、校验及软件署名。仅列所选记录，不含 XYZ、项目名、输入或日志正文。保留原项目报告格式、单锂批次对照及引擎授权边界。

## 0.44.0 · 从已存原帧独立建项

以下两个接口只接收带同源会话令牌的 POST JSON，请求上限 16 KiB。只读父项目。来源必须是本机已有的 SDF 构型组或当前方案下可回放的非周期原始轨迹。不能提交坐标、路径、连接表、批内号或引擎命令。

- `/api/projects/{pid}/frame/preview` 接收 `source,system_id,plan_id,updated_at,frame`。`source=sdf` 另传 `group_sha256`，限 `s1`，未选方案时传 `plan_id=null`。`source=trajectory` 另传 `source_run_id`，适用有无测量的成功统计。`frame` 从 1 起，对应组内次序或归档原轨迹次序。两种标识互斥。返回 `preview_id,expires_in,xyz,origin`，有效 600 秒，同一项目再次预览会撤销前票。
- `/api/projects/{pid}/frame/project` 原样复传定位字段，另传 `preview_id,xyz_sha256,name,direction,charge,multiplicity,confirmed=true`。名称 1–128 字，方向 1–1200 字。已知电子态不能改，未知须补整数并通过新建时的电子数检查。单次票据绑定父项目、方案、修订和原帧。重新核对输入、原文、映射、统计、已存在的测量或来源凭据。在独立临时目录生成单帧结构和来源文件，发布前再次重读来源。成功返回普通新项目，未选方案，不复制结果或授权。
- `origin.schema=molweave.original-frame.v1`。`source_sha256` 对应多帧 XYZ，`xyz_sha256` 对应新项目 `systems[0].text` 即 `structures/frame/selected.xyz`。格式为 ASCII、LF、固定注释、单位 Å，保留位置数字。仅直接构型组或具备原 SDF 标记的轨迹可带 `sdf`，含 `position,group_frame,graph,file_sha256,record_sha256,graph_sha256,group_sha256` 等。`frame_origin` 另存最终 `selected_charge,selected_multiplicity,origin_sha256`，与 `structures/frame/origin.json`、建项事件、报告清单对应。重开核对此子项目留存文件，不读取父项目。
- 新增轨迹事件 `trajectory_binding` 关联结构、电子态、原始轨迹与结果，旧记录按原版本实际证据复核。原未就绪的 xTB 方案可按已存原件提取几何，限无计划输入且可复核其未就绪状态。已就绪方案不能缺少相应的 xTB 输入。原计算、批次、单锂、扭转扫描、近邻等入口独立。

## 0.43.0 · 同一 SDF 按编号核对多构型

沿用 0.41 的文件大小、隔离解析、同源令牌和 `POST /api/molfile/preview`。单条 `select` 不变。`GET /api/sdf-example` 在本机提供三个显式氢乙醇初猜。以下 POST 使用严格 JSON，不接收路径、脚本或客户端计算的键图。

1. `/api/molfile/group` 传 `kind="sdf"`、`data_base64`、`file_sha256`、`preview_id` 和 `positions`（2–100 个互异整数，原文件从 1 起，坏条占号）。按选中顺序从首帧逐号核对原子与形式电荷、价态和立体标记、键端点与键级及方向。每帧至少 2 个原子。返回 `group_id`、`expires_in`、`frames[{frame,position,xyz}]` 和 `receipt`。`xyz` 均带末尾 LF，直接拼接。只读，文件与顺序变更须重验。
2. `/api/molfile/project` 传原 `kind,data_base64,file_sha256,positions`、`group_id`、`receipt.xyz_sha256` 的值作为 `xyz_sha256`，另传 `name,direction,charge,multiplicity,confirmed=true`。票据仅在当前服务内有效，最多 600 秒，一次建项。重读原字节和图后以首帧建独立 `s1`，电荷、多重度由用户填整数，不继承分片、溶剂、结果或授权。返回新项目。过期、错配或繁忙时返回 409，记录不支持时返回 422。
3. 新项目的 `sdf_group` 保存 `receipt` 和 `group_sha256`。核对单方法为 `molweave-sdf-group-v1`，含转换版本、原文件摘要、原记录数、逐帧编号、原条号、CTAB 版本、各条与 XYZ 摘要、整组 XYZ 摘要及原序显式图。对键排序的紧凑 UTF-8 JSON 求 SHA-256，图摘要使用 `graph`，项目绑定使用 `project,system,receipt,charge,multiplicity`。结构文件存于 `structures/sdf/{frames.xyz,frames.csv,mapping.json}`，不保存原 SDF 的属性与标题。
4. `/api/projects/{pid}/trajectory/sdf` 传 `plan_id,system_id="s1",group_sha256,updated_at,confirmed=true`，可选 `measurements` 同 `/trajectory`。服务从项目原件核对并取整组，统计后沿用 `source="trajectory"` 的选帧入口。`sdf_group_sha256` 和 `sdf_positions` 仅出现在有证据的统计及所选批次中。批内按 `indices` 顺序取子集，原预算和另行授权不变。普通 XYZ、旧项目与旧导出均不补写来源。

## 0.42.0 · 本机常用期刊和单次等待档

沿用同源令牌和 `POST /api/projects/{pid}/journals/` 的 4,096 字节严格 JSON。均传当前 `plan_id`。查刊与查文章独立。旧调用省略以下选项时原样返回。

- `local`、`preview`、`lookup`、`crossref/preview`、`crossref/lookup` 可传 `with_favorites:true`。后四者另可传整数 `wait_seconds`，默认 10，可选 30。预览与确认绑定两项，启用任一时预览会返回两项。通常档连接与读取各最多 8 秒，弱网档按剩余 30 秒总预算。Crossref 排队计入总预算。上游 URL、凭据边界、单次授权与 `cancel` 不变。改档须重新预览，拒绝超时结果，不自动重试。
- 仅开启 `with_favorites` 时，查刊结果额外返回 `favorites={result_id,expires_in:600,options:[{row_id,issn,reason}]}`。每个选项对应原行与一个明确给出的有效 ISSN。非空 `reason` 阻止保存。每项目仅保留最近一次查刊的资格，服务最多暂存 32 组。受项目、方案和修改版本约束。保存后该选项失效。
- `favorites/list` 只传 `plan_id`。`favorites/add` 另传 `revision,result_id,row_id,issn`，`favorites/remove` 另传 `revision,issn`。均返回 `{revision,limit:24,items}`，每项只含 `issn,display_name,source,editions,saved_on,version`，新保存的在前。来源为 `local`、`crossref` 或 `openalex`。版别只接受 Crossref 明示的 `print`、`electronic` 或二者，空列表表示未注明。日期按本机 YYYY-MM-DD。保存禁止自填元数据或传密钥。标识过期、同号冲突、满额、版本冲突均返回 409，须重新读取或查刊。文件损坏、版本未知或不可写返回 503，保留原件。
- 同一本机数据根共用 `journal-favorites.json`。读写校验字段、版本、大小、摘要和普通文件身份，原子替换。服务不把文件路径、查询、凭据或项目内容写入常用项，不导入项目模型。摘要只用于一致性检查，不能认证来源。保存与移除不发外部请求、不改变查文草稿或项目。

## 0.41.0 · 建项前只读选择三维 MOL 或 SDF

`POST /api/molfile/preview` 和 `POST /api/molfile/select` 仅接受同源回环与本次 `X-MolWeave-Token`，严格 JSON，最多 5,600,000 字节。不接收路径、文件名、密钥、查询串或项目字段。每份 1 至 4,194,304 原始字节、最多 65,536 行。以下两步均不保存项目或原件，不启动计算、外部渲染或网络服务。

1. 预览提交 `{kind,data_base64}`，`kind` 为 `mol` 或 `sdf`。`data_base64` 是原始字节的标准 Base64，带必要填充，无前缀或空白。响应含 `kind,file_sha256,file_bytes,record_count,method,rdkit_version`，另有 `records,valid_count,preview_id,expires_in`。方法为 `molweave-ctab-xyz-v1`。MOL 单条，SDF 最多 100 条。记录按文件顺序编号，保留失败项。
2. 每行含 `position,valid,record_sha256`。不可用时仅另含固定中文 `error`。可用时另含 `version,atom_count,bond_count,fragment_count,hydrogen_count,formula,formal_charge,xyz_sha256,warnings`。只接收普通 V2000/V3000 显式原子和键表，每条不超过 512 个原子和 1,024 条键。电荷仅是文件标记之和。
3. 选条重发相同文件与格式，另加 `preview_id,file_sha256,position,record_sha256,xyz_sha256`。`position` 为从 1 开始的严格整数。重验文件、所选原条和整行元数据后返回 `{xyz,receipt}`。`receipt` 含预览的前六个字段、所选 `record`、`software,version,source,units`。`units=angstrom`，`receipt.version` 是软件版本，`record.version` 是结构表版本。三项小写 SHA-256 分别对应原文件、去掉分隔行的原始条目、原坐标文本与固定安全注释生成的 XYZ（LF 含末尾换行）。标题、标签和 SD 属性不转出。
4. 会话内最多 32 份预览，仅保留摘要和校验所需的版本信息，600 秒内可按同一文件另选一条。重启或摘要不符需重新预览。只读凭证不适用于其他操作。每次最多一个隔离解析进程，15 秒超时。忙或预览不符 409，超出文件字节上限 413，输入或所选记录不合法 422，进程失败或超时 503。工作台手动新增独立 XYZ 草稿，电子态、分片留空，最多 8 套体系。后续仍用原 `/api/projects`，不向项目附加原文件、来源 JSON 或预览凭证。

## 0.40.0 · 独立的 Crossref 查刊与撤销

沿用 0.35.0 同源 `POST /api/projects/{pid}/journals/`、会话令牌、当前方案及 4096 字节严格 JSON 上限。原 `local`、`preview`、`lookup` 的格式不变。新增以下后缀。

| 路径 | 字段 | 行为 |
|---|---|---|
| `crossref/preview` | `plan_id,name` | 只读本机预览。单个公开短刊名或校验合格的 ISSN。返回 `kind=journals`、原 `name`、`sources=["crossref"]`、单项 `queries`、`warnings,local_suggestion,preview_id,expires_in`。 |
| `crossref/lookup` | 上述原字段及 `preview_id,consent:true` | 核对项目快照、方案、原词和请求后使用一次。只准向 `api.crossref.org` 匿名 GET 一次。任何密钥和 OpenAlex 开关字段均拒收。 |
| `cancel` | `plan_id,preview_id` | 撤销本项目这张待用查刊票据，成功返回 `{"cancelled":true}`。过期或错误范围不能撤销其他预览。已送出的请求无法撤回。 |

两种查刊授权各自绑定来源，共用项目内的查刊预览位置。查本机或重新预览时旧查刊票据失效，时限 600 秒。禁止自动跟随重定向、重试、换源或把授权带入文章检索。候选和选择不写入查刊历史。

按名称请求 `/journals?query=…&rows=8`，只读 `journal-list` 首批。按刊号请求 `/journals/{标准刊号}`，须为 `journal` 且 `ISSN` 明列该号。沿用目录结果基本字段，`source=crossref`。预览与结果中的 `local_suggestion` 是精确匹配本机目录的 `name,english_name,issns` 或 null，仅供另填。`rows[].id` 为本次原返回位置 `CR-1` 至 `CR-8`。`match` 区分 `title,related,issn`，`issn_types` 按号列明 `print,electronic` 或空列表。`catalog_matches` 提供本机条目、`title_match` 和 `shared_issns`，并列冲突见 `warnings`。不推断 ISSN-L，不凭版本标签补号，不把冲突刊号分给任一刊。只能主动选择一个可用号码带入检索草稿。

## 0.39.0 · 从一个已核扫描点创建独立项目

- 沿用 0.38 的同源 POST、2 KiB 和严格字段限制。`/api/projects/{pid}/torsion/point/preview` 只接收 `{plan_id:"rdkit-conformers",run_id,position,result_preview_id}`，最后一项来自本次 `torsion/result`，`position` 为整数 1–12。完整复验来源代表、键图、十二点输入和结果、曲线与摘要。仅完整成功可用。返回 `{plan_id,run_id,position,preview_id,expires_in,name,direction,xyz,origin,warnings}`，不请求引擎。
- 同前缀 `create` 收 `{plan_id,run_id,position,preview_id,confirmed:true}`，`cancel` 省略 `confirmed`。十分钟一次性确认，绑定项目版本、方案、扫描、点号及来源。新选点、再次打开结果或撤回使旧建项票失效。确认时复核，临时目录校验完成后才发布。返回新项目，`selected_plan_id=null`，不继承执行或检索状态。后续只读本地 `torsion_origin`、建项事件和起点文件，无跨项目回查。
- 手选 `xtb-gfn2`，按原 `xtb/relax` 接口从 `structure` 起步或从同链标准末态 `relaxed` 精修。预览增加 `torsion_origin_sha256`。成功时才把 `torsion_change` 和 `results/<run_id>/xtb-relax/torsion/change.json` 关联到实际运行，GET、继续计算和导出时重核。本轮同参数末减初，角度折回 [−180°,180°)，不可靠的角或变化给 `null` 及原因。普通 XYZ 批次不关联。`xtb/frequencies` 保持独立授权。报告 `manifest.json` 另记 `torsion_point_count` 与 `torsion_change_count`，不增加原扫描批次数。旧项目不补写快照。

## 0.38.0 · 一条 RDKit 代表的刚性扭转扫描

- 全部 POST `/api/projects/{pid}/torsion/…`，回环同源令牌，严格 JSON ≤2048 字节，不接受路径、脚本、坐标、自由参数或重复键。`options` 接收 `{plan_id:"rdkit-conformers",source_run_id,rank}`，按原图和代表文件重建可用 `axes`，每组含 `atoms=[A,B,C,D]`、`initial_deg`、`fixed_atoms`、`rotating_atoms`。原子、代表与点号均从 1 开始，RDKit ID 保留原值。
- `preview` 另传 `atoms`。按 B → C 右手方向固定 B 侧，把 C 侧从原代表刚性转至 −180°…+150° 每 30° 一点。轴上原子不动，以导出的十位小数 Å 几何复量，无法完成全部点则拒绝。返回 `source_xyz`、`frames`（含 `position,target_deg,actual_deg,xyz,xyz_sha256,input_json`）、引擎可用性、预算、`preview_id`。同项目新选或新预览作废旧执行票。
- `inputs` 在预览请求上加 `preview_id` 下载输入 ZIP，`run` 再加 `consent:true` 单次授权，绑定来源、几何、项目和解释器。返回 Job 及 `torsion_batch_id`，`cancel` 只收 `{plan_id,job_id}`。独立单点使用 `batch_source="torsion"` 和 `torsion_position`，不放宽旧 `frame_index`。每点 60 秒、整批 300 秒，首次失败或取消即停止。项目写锁与其他任务共用。
- `torsion_batches` 按追加顺序保存，旧项目可无此字段。`result` 接收 `{plan_id,run_id}`，离线复核原代表、分组、输入、逐点日志与结果，返回表与新预览票。`download` 复核该票和同一批次后下载结果 ZIP。只有 12 个点完整成功才提供相对能、并列最低点和曲线。报告记录 `torsion_batch_count`，文件独立存放在 `torsion/<run_id>/`，不混入普通 xTB 批次、松弛来源、AI 或论文核验。

## 0.37.0 · 本机逐条导入题录

- `POST /api/projects/{pid}/literature/import/preview` 沿用 `plan_id,text,source,format`，逐条模式传 `review_items:true`。输入上限 200 万字符、500 条，含跳过项。实际识别格式为 `ris/endnote/noteexpress/refworks/bibtex/csl-json/gb-journal` 之一。首次省略 `selected_indices`，预览全部可选项。按选集重新预览时传 1–500 个不重复的原始序号，严格整数，从 1 开始。拒绝空集、跳过项、越界及失效方案。
- `items` 按原顺序列出 `index,number,start_line,end_line,accepted,warnings`、允许的书目字段、`source,document_type,metadata_incomplete` 和 `status,existing,duplicate_of`。原序号独立于原文编号、筛选位置和页码。`status` 取 `add/merge/skip`，仅作单条提示，`duplicate_of` 指原批首次匹配的序号。按实际选集在项目副本执行同一去重流程后返回 `selected_indices,accepted,exportable,added,merged,blocked`。`total,skipped` 始终针对原批，`exportable` 是原选项字段完整数，不承诺合并后可导出的篇数。`unavailable_ids` 仅列会从可导出普通书目中移除的本项目标识，供界面核对未保存的勾选。若影响勾选、`blocked` 非空或无可选记录，禁止合并。
- `POST /api/projects/{pid}/literature/import` 重传原字段及 `review_items:true,selected_indices,preview_id,consent:true`。按原序处理，一次授权只对应本项目、方案、版本、输入与该选集，十分钟内有效。再次逐条预览取代该项目上一张逐条预览凭据。确认时在项目锁内重建并比对，成功才保存普通候选。编辑、过期、重放或跨项目请求需重新预览。
- `search_history` 的 `kind=import,review_items=true` 只记所选的来源、格式、时间、`returned,added,merged,total` 及提示。`total` 在历史中是项目累计篇数。原文、未选、跳过和授权均不归档。普通书目与严格文献仍需分别保存。省略 `review_items` 的旧版导入行为保持，CSL-JSON 与期刊引用仍须预览和单次确认，旧凭据不能用于逐条模式。

## 0.36.0 · CP2K 七点体积扫描

- 当前项目 `/api/projects/{pid}/cp2k/volume/` 下的接口均为 POST，沿用本机令牌、同源校验和项目锁。仅支持已选 `cp2k-pbe` 或 `cp2k-pbe-d3` 的单一三维中性非金属、非磁性、整数占据体相小晶胞。各点体积 (0, 1000] Å³、原子数 1–32、参考 k 网格乘积 ≤512。显式层、真空、孤立模型或任一点沿 13 组低指数晶面法向出现 ≥6 Å 周期投影空隙时拒绝。各实验授权独立。
- `preview {plan_id}` 返回 `experiment="volume"`、`preview_id`、`ready`、`detail`、`warnings`、`volume_a3`、`k_mesh`、`timeout=2100`、`point_timeout=300`、`decks`、各输入摘要及 `points`。a–g 的 `volume_percent` 为 94,96,98,100,102,104,106，`scale` 为三轴及笛卡尔坐标倍率。按参考晶胞确定整数网格，逐点记实际 `spacing_inv_a`、`nominal_points`。d 与原单点输入逐字节一致。
- `inputs {plan_id,preview_id}` 下载 `MolWeave-volume-inputs.zip`。`run` 另须 `consent=true`，消费一次性票据，配置及输入变化需重新预览。`cancel {plan_id,job_id}` 只能取消本项目本实验当前任务。单点最多 300 秒，串行执行，异常即停止。`volume_runs` 单独存储并计入配额，不进入常规报告、主要结果和 AI。旧项目无该字段时视为空。
- `result {plan_id,run_id}` 重新读取文件并核验，返回 `snapshot_id` 与各点 `energy_eh_printed`、`relative_mev_per_atom`、`max_force_ev_a`、`max_force_atom`（1 起）等。七点均成功才有 `minimum_ids`、`fit`、`central_fit`。估计不可用时 `valid=false` 并有 `reason`，体积和曲率模量均为空。`download` 另带本次 `snapshot_id`，再核对原始数据与快照。成功结果附 `report.html`、`volume.svg`，诊断不生成成功图或估计。
- `import/preview` 和 `import/save` 仅收 `application/zip` 原始字节与 `X-Grid-Plan`。保存再加 `X-Grid-Preview` 和 `X-Grid-Consent: true`。仅接收原生 `cp2k-volume-results` 成功包，起始版本 0.36.0，压缩与展开各 ≤80 MiB，至多 43 个白名单文件。禁止任意路径、可执行附件与跨实验导入。重建输入，解析完整日志，复算数值与图表，核对原包、项目、计划与授权。外部记录附 `origin`，重新下载为 `MolWeave-volume-review.zip`，不接受二次导入。实空间四点与 k 点原有上限仍各 48 MiB。

## 0.35.0 · 按刊名找 ISSN 与期刊检索

同源本机 `POST /api/projects/{pid}/journals/`，使用工作台会话令牌，严格 JSON 对象最多 4096 字节。只读，要求当前 `plan_id`，禁止额外字段。手填 `name` 最多 120 字，去掉外侧空白，不得是链接、联系方式、密钥或控制串。

| 路径后缀 | 请求与约束 | 响应 |
|---|---|---|
| `local` | `{plan_id,name}`，空串列全部本机 64 刊，也接受中英文刊名、别名、一个 ISSN | 目录候选 |
| `preview` | `{plan_id,name,use_openalex_key?}`，只允许公开短刊名，布尔开关默认 false，不收密钥 | `kind="journals"`、刊名、来源、固定请求预览、访问方式、提示、`preview_id` 和 `expires_in=600` |
| `lookup` | 原预览请求另加 `preview_id,consent:true`。仅显式启用密钥时还须提供 `openalex_api_key` | 一次性查刊，返回目录候选或安全错误 |

调用 `local` 或重新预览会撤销本项目旧查刊票据。授权绑定项目快照、方案、名字、锁定请求和访问方式。只访问 `GET https://api.openalex.org/sources`，参数固定为 `filter=type:journal`、`search=<name>`、`per_page=10` 和 `select=id,display_name,alternate_titles,abbreviated_title,type,issn,issn_l,host_organization_name,country_code,is_oa`。禁止重试、切换来源与跟随重定向。取消等待后丢弃返回，已发出的请求无法撤回。目录不参加文章去重、证据或项目历史。

目录结果含 `kind,source,name,total,received,skipped,rows,warnings`。`source` 为 `local` 或 `openalex`，总数未知时为 null。每行提供 `id,display_name,aliases,matched_alias,issns,issn_l,publisher,country_code,is_oa,warnings`。只能手动取 `issns` 中一个校验合格的号码。ISSN-L、别名和首项均不能自动决定检索条件。

文章仍走 `/literature/preview` 与 `/literature`。`journal_issn` 仅支持 `crossref,doaj,openalex` 的非空子集。布尔 `openalex_journals_only` 默认 false，显式 true 时须选通用 `openalex`，对其他来源无效。任一限定启用时，通用 OpenAlex 的 `filter` 追加 `primary_location.source.type:journal,type:article|review`，指定刊号另追加 `primary_location.source.issn:XXXX-XXXX`。响应需按原始类型、主来源和所列具体号码再次核对，不以其他位置、ISSN-L 或用户条件补值。`providers` 按顺序统计 `rejected_journal_type` 和 `rejected_issn`，同一条不重复归因。选项随文章检索凭证、历史、来源与报告保留。旧记录缺少开关视为 false。查文章、恢复条件及翻页均不继承任何查刊授权。

## 0.34.0 · RDKit 代表构象的 Gaussian 09 交接与回读

仅同源本机 `POST /api/projects/{pid}/conformer-g09/`，需会话令牌和严格 JSON，无执行入口。Q 与 0.33 的记录选择相同，字段为 `{plan_id:"rdkit-conformers",source_run_id,ranks:[2,1]}`，1–4 个已核互异代表，保留顺序。H 为 `{plan_id,run_id}`，指独立外部核对记录。拒绝重复键、额外选项、路径、文件名、脚本和外部凭据。

| 操作 | 请求与返回 |
| --- | --- |
| `preview` | Q。重读原构象及审计，返回本组 `batch_id`、来源摘要、精确题行与路由、逐帧 `xyz` 和 `gjf`、十分钟有效的 `preview_id`。同项目新预览替换旧授权。 |
| `inputs` | Q 加 `preview_id`。重建并下载 `conformer-g09-inputs` ZIP。无副作用。 |
| `check` | D 为 Q 加 `preview_id` 和 `logs`。每帧一份原始文件标准 Base64 字符串，按文件选择顺序组成数组。每份原文 1 字节至 2 MiB，无文件名。按题行重新配对，完整一致才返回原帧数据、`log_index`、原件 SHA-256、最大坐标分量差（Å）、SCF 轮次、电子能与可用相对值、`check_id`。只读，不存日志。 |
| `save` | D 加 `check_id` 和 `consent:true`。原字节再次提交本机核验，单次确认。返回更新后的完整项目。重复同组相同原件拒绝。 |
| `result` | H。离线重建此组输入、精简证据、数值与派生文件，返回详情及下载用 `preview_id`。 |
| `download` | H 加下载用 `preview_id`。重验后下载 `conformer-g09-review` ZIP。 |

`check` / `save` 请求上限 12 MiB，其余 2048 字节。票据绑定项目、方案、版本、原件、顺序和使用目的。日志每个文件独立核对。受控固定路由 `#P SP PBE1PBE/6-31G(d,p) SCF=Tight Int=UltraFine NoSymm 5D`，原姿态 `Input orientation` 六位小数 Å。仅外部一致性核对，不能认证真实执行。保存至 `p.gaussian_batches` 及 `conformer-g09/{run_id}/`，含逐帧格式化核验资料与原件摘要，无文件名或原文。报告 `manifest.json.gaussian_batch_count` 单独计数。旧项目缺省空列表。单帧 `relative_kj_mol=null`，多帧按本批最小电子能归零并由 Eh 乘 2625.49964。与 `p.results`、`p.conformer_batches`、一般导入和 AI 保持独立。

## 0.33.0 · 从同轮 RDKit 代表做固定几何单点

仅 `rdkit-conformers`，不改已选方案。接口均为同源 `POST /api/projects/{pid}/conformer-pbe0/` 后接下表操作名，带会话令牌。正文仅接受严格 JSON 对象，最多 2048 字节。拒绝重复键、额外字段、路径、坐标、程序选项、查询参数或外部凭据。Q 为 `{plan_id,source_run_id,ranks}`，ranks 是 1–4 个互异的原代表序号，保留请求顺序。H 为 `{plan_id,run_id}`，指定已保存的复算批次。

| 操作 | 本机请求和返回 |
| --- | --- |
| `preview` | Q。核验来源与准入，返回按批内号排列的 `frames`、完整 `xyz`、`input_json`、引擎配置状态、说明、预算和 `preview_id`。同项目新预览撤销原执行预览。 |
| `inputs` | Q 加 `preview_id`。重新核对后返回输入 ZIP，不消耗运行确认。 |
| `run` | Q 加 `preview_id` 与 `consent:true`。核对项目、来源、顺序和引擎配置，单次确认 600 秒过期。返回含 `conformer_batch_id` 的 Job，按原 `GET /api/jobs/{id}` 轮询。 |
| `cancel` | `{plan_id,job_id}`。只可中止本项目尚未进入最终核对的对应任务。已取消任务结束后 Job 为 `failed`，已存诊断状态为 `cancelled`。 |
| `result` | H。离线重建输入、逐帧核对已保存输出并重算派生表和图，返回记录、逐帧结果和下载用 `preview_id`。 |
| `download` | H 加下载用 `preview_id`。重新核对后返回结果或诊断 ZIP，不允许将此票据用于执行。 |

- `conformer_source` 核对历史 XYZ、SDF、审计和 `source_digest`，包括部分完成筛查中通过校验的代表。缺摘要的早期运行仍可按原用途读取，不允许据此复算。`compute.conformer_pbe0_input`、`run_conformer_pbe0`、`verify_conformer_pbe0` 仅接收后端重建的一帧。相同组成、原子序、显式 0/1、无分片、全氢单分子，含 C 和 H，只限 H/C/N/O/F，原子 ≤24、重原子 ≤12、电子 ≤80。气相 PySCF 2.15.0，RKS PBE0/def2-SVP，网格 3，SCF 容差 1e-10、最多 80 轮，单线程串行每帧最多 300 秒。
- `p.conformer_batches` 单独索引，`conformer-pbe0/{run_id}/` 保存逐帧输入和输出、来源、批次 JSON、CSV 及适用的 SVG。报告同时核对并收录。原 `results`、xTB、文献与 AI 解读不继承复算数据。仅成功且至少两帧时，MMFF94s 和 PBE0 各按本次选集分别归零，折算系数为 4.184 与 2625.49964。其余情形两列相对值均为 null。核对摘要和日志无法认证外部机器或保证理论精度。

## 0.32.0 · 题名初筛和独立阅读顺序

以下均为 `POST /api/projects/{pid}/reading` 下的同源 JSON 请求。上限 16 KiB，须传 `plan_id`，禁止额外字段、重复键、查询串或调用方鉴权头。与 `/assistant`、检索和计算的票据分离，项目 schema、日期口径、严格引用、一般书目和下载格式不变。

| 子路径 | 输入与返回 |
| --- | --- |
| 根路径 | `terms` 可省或空，此时采用公开建议词。用户自填最多 8 条，每条 1–64 字。返回 `terms, suggestions, rows, warnings, snapshot_id`。按当前方案一般文库的原序，若已校补则只见副本。每项 `reference_id, status, hits, reason, ai_eligible, ai_reason, source`。状态为 `matched`、`review`、`missed`。仅本机核对。 |
| `/preview` | `snapshot_id, reference_ids`，顺序指定 2–6 个不同的可用原件。返回 `preview_id, provider, endpoint, model, local, options, messages, warnings, items`。`items` 用 `reference_id, source, label, title` 供本机对照。只有 `{model,messages,...options}` 为待发送正文。 |
| `/order` | 重交同一预览的输入、`preview_id, consent:true` 和可选的本次 `api_key`。复核项目版本、方案、可见题录摘要、来源、勾选顺序、指定服务与消息。只接受一次完整排列，如 `{"order":["L2","L1"]}`。结果不保存、不导出、不自动重试。 |
| `/cancel` | `preview_id`，废弃当前对应票据，返回 `{"cancelled":true}`。不能收回已提交请求，丢弃迟到结果。 |

- 同项目重新初筛后旧快照作废。新预览替换旧票据，有效期 600 秒，确认消费一次。撤销、重启、超期、冲突或重放时需重新预览，项目数据改变时需重新初筛。请求失败不自动换服务。初筛选词、勾选、确认和模型回复不写入项目。
- `molweave.literature.reading.public_title` 核对原始候选与同一 DOI 已存在线版本，限 1–32 份。超过 400 字、有歧义或不安全的题名、内置与已核记录、导入、校补和复用不能外发。模型输入只用固定任务、按内置方案映射的公开 `topic` 与 `titles:[{label,title}]`。代号按提交顺序从 `L1` 起。只可返回所有原代号各一次，丢弃任意附加内容。

## 0.31.0 · 本机已存来源校补

以下均为 `POST /api/projects/{pid}/curation` 下的同源 JSON 操作。只读本项目已存数据，不触发检索。手工校补、独立的在线双源对照与复用继续支持原请求。

| 后缀 | 输入与结果 |
| --- | --- |
| `/stored` | 仅 `plan_id,reference_id`，限当前方案可校补且有 DOI 的原始未核实候选。返回 `reference_id,doi,original,options,warnings,snapshot_id,expires_in`。按 `source_records` 原序检查前 32 项，`index` 从 1 起，保留原号。每项含 `index,source,mode,searched_at,fields,differences,date_precision,usable,warnings`。可安全对照但资料不够的版本仅供查看。单次比对上限 256 KiB，内存中最多暂留 48 份比对，含在线双源比对。 |
| `/preview` | 在原 `plan_id,reference_id,fields,basis` 上同时传 `snapshot_id,source_index`，不得混用在线 `comparison_id`。逐键传齐 `CitationFields` 全部 14 项，含显式空值和按署名顺序的作者数组。保留原 DOI。服务只接受所指的可用来源，生成普通副本预览，列出手工改动与对选集的影响。 |
| `/save` | 同一请求加 `confirmed:true,preview_id`。来源快照与本次预览各 600 秒内有效，绑定项目、方案、修订时间、原题录及全部来源，保存时再次检查。更换来源或修改字段、依据后必须重新预览。副本不自动入选，原条目从普通勾选中移除，严格选集与原题录不变。 |
| `/remove` | 按副本 `reference_id` 与原确认流程撤回。再次带入会生成不同的副本标识，避免旧操作影响新副本。 |

`curation.stored_source` 保留 `index,source,mode,searched_at,fields` 和 `source_sha256,changed_fields`。摘要为前五项按键排序、无多余空白、非 ASCII 原样 UTF-8 JSON 的 SHA-256。修改项依次对照带入值与最终字段，空数组表示两者一致。摘要不认证外部来源。保存版本可跨重启独立核对，后续检索不会重写底稿。只有明确勾选的普通副本才随报告导出。跨项目复用不复制校补依据或对照快照。

## 0.30.0 · 谁引用了它

固定同源 JSON `POST /api/projects/{pid}/literature/citing`，以下均带当前 `plan_id`，使用会话令牌。常规正文 4 KiB，不接收 URL 参数、认证请求头或未知字段。只读，不修改项目、报告、AI 输入或检索历史。

| 后缀 | 请求与结果 |
| --- | --- |
| `/preview` | `doi,date_from,date_to,work_type,page,limit` 及可选布尔 `use_openalex_key`。日期 YYYY-MM-DD，1800–2099 含起止日。类型 `article/review/all`，页码 1–10，每页 1–20。返回规范 DOI、条件、`queries` 两步预览、`warnings`、授权方式、`preview_id,expires_in`。预览不收密钥。 |
| 前缀本身 | 同上参数、`preview_id,consent:true` 和仅自选时填写的 `openalex_api_key`。按项目版本、计划、参数和访问方式核验，600 秒一次有效。OpenAlex `GET /works/doi:{doi}` 核原工作，再按 `cites:{W编号}`、日期、可选类型、`publication_date:desc` 和页信息取一页。只用固定 HTTPS 主机。失败不重试、不降级。 |
| `/example` | 只传计划。返回 `demo=true` 的合成演示，不可补录或重开。 |
| `/restore` | 另传 `text`，单份真实 JSON 原文 ≤128 KiB，请求 ≤256 KiB。仅本机校验，重建同一页。支持 0.30.0、0.31.0、0.32.0、0.33.0、0.34.0、0.35.0、0.36.0、0.37.0、0.38.0、0.39.0、0.40.0、0.41.0、0.42.0、0.43.0、0.44.0、0.45.0、0.46.0、0.47.0、0.48.0、0.49.0、0.50.0、0.51.0、0.52.0、0.53.0、0.54.0、0.55.0、0.56.0、0.57.0、0.58.0、0.59.0、0.60.0、0.61.0、0.62.0、0.63.0、0.64.0、0.65.0、0.66.0、0.67.0、0.68.0、0.69.0、0.70.0、0.71.0、0.72.0、0.73.0、0.74.0、0.75.0、0.76.0、0.77.0、0.78.0、0.79.0、0.80.0、0.81.0、0.82.0、0.83.0、0.84.0、0.85.0、0.86.0、0.87.0、0.88.0、0.89.0、0.90.0、0.91.0、0.92.0、0.93.0、0.94.0、0.95.0、0.96.0、0.97.0、0.98.0、0.99.0、0.100.0、0.101.0、0.102.0、0.103.0、0.104.0、0.105.0、0.106.0、0.107.0、0.108.0、0.109.0、0.110.0、0.111.0、0.112.0、0.113.0、0.114.0、0.115.0、0.116.0、0.117.0、0.118.0、0.119.0、0.120.0、0.121.0、0.122.0、0.123.0、0.124.0、0.125.0、0.126.0、0.127.0、0.128.0、0.129.0、0.130.0，保留生成时版本与摘要。拒绝其他版本、错来源、重复键、摘要不符、条目或选择矛盾。 |

`citing-works` 清单 `schema_version=1`。`software,queried_at,source,demo`、源 `doi,work_id`、查询条件、`total`（可空）、`provided,counts,items,warnings` 与 `snapshot_sha256,selected_dois`。摘要覆盖除摘要本身与选中数组以外的完整对象，按键排序、无额外空白的 UTF-8 JSON 取 SHA-256，不能认证来源。原页内顺序从 1 起。每项仅 `index,status,reason,work_id,doi,title,journal,date,work_type`。`verified/pending/skipped` 计数按行互斥，只有非演示的 `verified` 可选入 1–8 个不同 DOI 另行补录。空选也可保存清单。该结果不授予原文、SCIE、分区或方法证据。

## 0.29.0 · 已计算构型出图

- 同源 `POST /api/projects/{pid}/geometry/preview`，限 2048 字节严格 JSON，示例 `{"plan_id":"rdkit-conformers","source":"rdkit","source_run_id":"012345abcdef","rank":2,"renderer":"local"}`。从本项目明确的运行号取一条已核验、已收敛的代表，`rank` 为 1 起序号，限 1–24。无隐式末次选择。旧记录可依据结果表核对数量。
- `source="xtb-relax"` 时不传 `rank` 或传 null，`plan_id` 为当前 `xtb-gfn2` 或由 RDKit 批次继续松弛的 `rdkit-conformers`。复核原始作业、已接受轨迹、标准或精细收敛判据及末帧，不能用未收敛末点或替换为输入几何。
- `renderer` 明确选 `local`、`pymol` 或 `vmd`。响应含 `preview_id, expires_in, ready, detail, renderer, xyz, atoms, bonds, geometry, warnings`。本机核对，不运行外部引擎。`geometry` 含来源、运行时间、体系、代表或步号、电子态、方法、能量及单位、适用时的相对势能或最大力、选中 XYZ 摘要。
- 同目录 `/geometry/run` 在原请求上加 `preview_id` 和 `consent:true`。十分钟单次凭据绑定项目版本、方案、来源、原件及渲染配置。每项目写锁内复核，异步任务含独立 `geometry_id`，外部程序另行授权、限时 120 秒，禁止附带脚本、路径或场。原 `/run` 的 VMD 和 PyMOL 继续用于输入几何。
- 成功才追加 `geometry_views`，每项含 `run_id, recorded_at, renderer, version, geometry, warnings, analysis, evidence_sha256`。不增加科学计算结果数。文件与图的 `run_id` 为出图号，`geometry_source, source_run_id` 对应原结果。常规 ZIP 按 `results/<出图号>/geometry/` 保留坐标、脚本、表格、图与来源 JSON，`manifest.json` 另计 `geometry_view_count`。重启查看、下载或导出时按原件复核，无需已安装原渲染器。摘要用于一致性检查，不能鉴定第三方来源。

## 0.28.0 · 多问题规划

- 对已保存项目使用本机同源 `POST /api/projects/{pid}/questions/preview`。请求 `{"questions":["氢键相互作用能","振动光谱与红外频率"]}`。2–4 个单行问题，去首尾空白后各 1–1200 字，忽略空白不能重复。UTF-8 JSON 上限 64 KiB。拒绝重复键、未声明字段、路径及凭据等非题文。只处理普通非生物物化和无害材料，编辑器仅应按分号、问号或换行生成待核初稿。
- `workflow.original_input` 只带原名称、原始体系和介质等新建输入。`workflow.prepare` 在内存重新准备结构。`chemistry.plan_questions` 逐题以当前版本调用与普通单题一致的 `chemistry.project_plans`，原方向只用于范围核对。响应含 `systems, rows, warnings, preview_id, expires_in`。每个 `rows[]` 含 `id`（q1–q4）、`direction, plans, notes, next_step, related, public_terms`。`related` 列其他首选方案 ID 相同的问题号，`public_terms` 最多 12 项，来自方案关键词和离线词表等义项。`ready` 沿用计划准备条件，未查询引擎、执行任务或核验论文。
- 同目录 `download` 在原请求上加 `preview_id`。重新核对，返回 `MolWeave-research-plan.zip`，内含 `index.html`、`plan.json`、`SHA256SUMS`、许可与软件署名。简报按允许字段构建，含所填题文，无原项目名、原始结构文本、旧方向、日志或论文。与常规项目报告独立。
- `create` 在下载请求上加 `question_id` 和 `confirmed:true`，可选 `plan_id`，省略或 null 则不选方案。先核对预览再重建单题，按常规建项和可选的本机选择流程生成独立项目，全部成功后一次性保存。返回与普通建项相同的项目对象，源项目、旧档和任何授权均不转移。票据仅在本次进程内有效十分钟，绑定项目版本、输入、重建结构与方案。下载不消耗，建项时一次性消费。过期、重用或更改内容返回 409，重新预览。预览不持久化，页面临时题组不写入项目。

## 0.27.0 · CP2K k 点采样

- 工作台在 `/api/projects/{pid}/cp2k/kpoints/` 下使用 POST。只接受当前已选且就绪的 `cp2k-pbe` 或 `cp2k-pbe-d3`。限 1–32 原子、体积 (0,1000] Å³、三维中性单重态小晶胞，同 0.19 的非磁性、整数占据和输入边界。`preview` 仅传 `{plan_id}`。服务端用原结构和规范主输入重建三档，每组仅一次授权，参数和路径不能由客户端覆盖。
- 响应含 `experiment="kpoints"`、`points`、`decks`（a/b/c 输入文本，只在预览返回）、`ready`、`detail`、`warnings`、`preview_id`。`points` 依次含 `id, cutoff_ry, rel_cutoff_ry, target_spacing_inv_a, spacing_inv_a, k_mesh, nominal_points`。按 `chemistry.periodic.mesh` 将倒格矢模长除以 0.40、0.32、0.24 Å⁻¹ 分别向上取整，间距在确定格数后舍入到 12 位小数。重复网格或单档乘积超过 512 即拒绝。顶层 `k_mesh` 为默认中档。固定 500/60 Ry。`inputs` 加 `preview_id` 可离线取 ZIP。`run` 再加 `consent:true`，逐次核对计划、项目、输入及程序数据摘要。三档串行，单档 300 秒、合计 900 秒。`cancel` 传 `{plan_id,job_id}`。
- 项目 `kpoint_runs` 可缺省。与 `grid_runs` 共用任务锁和项目配额，目录、票据和历史独立。`result` 传 `{plan_id,run_id}`，验证收据及原件并重建汇总，返回 `status,points,comparisons,run_id,created_at,snapshot_id` 等，档位行含状态及可用原始数。仅完整成功时按 a→b、b→c、a→c 给 `parameter="KPOINTS"`、`delta_mev_per_atom,max_force_delta_ev_a,element,atom`。失效或不一致拒绝复用。`download` 再传 `snapshot_id` 取独立 ZIP。一般报告与 AI 不混入实验。
- `import/preview`、`import/save` 沿用 0.20 的二进制请求头、限制和单次确认。只接受 0.27.0、0.28.0、0.29.0、0.30.0、0.31.0、0.32.0、0.33.0、0.34.0、0.35.0、0.36.0、0.37.0、0.38.0、0.39.0、0.40.0、0.41.0、0.42.0、0.43.0、0.44.0、0.45.0、0.46.0、0.47.0、0.48.0、0.49.0、0.50.0、0.51.0、0.52.0、0.53.0、0.54.0、0.55.0、0.56.0、0.57.0、0.58.0、0.59.0、0.60.0、0.61.0、0.62.0、0.63.0、0.64.0、0.65.0、0.66.0、0.67.0、0.68.0、0.69.0、0.70.0、0.71.0、0.72.0、0.73.0、0.74.0、0.75.0、0.76.0、0.77.0、0.78.0、0.79.0、0.80.0、0.81.0、0.82.0、0.83.0、0.84.0、0.85.0、0.86.0、0.87.0、0.88.0、0.89.0、0.90.0、0.91.0、0.92.0、0.93.0、0.94.0、0.95.0、0.96.0、0.97.0、0.98.0、0.99.0、0.100.0、0.101.0、0.102.0、0.103.0、0.104.0、0.105.0、0.106.0、0.107.0、0.108.0、0.109.0、0.110.0、0.111.0、0.112.0、0.113.0、0.114.0、0.115.0、0.116.0、0.117.0、0.118.0、0.119.0、0.120.0、0.121.0、0.122.0、0.123.0、0.124.0、0.125.0、0.126.0、0.127.0、0.128.0、0.129.0 或 0.130.0 原生成功的 `cp2k-kpoints-results`。逐档重建输入、复算日志。`List of Kpoints` 声明须与坐标表行数相符，核对每个格点坐标及倒反对的权重覆盖。校验 `kpoints.json`、数值与附件。重启可再验。`cp2k-kpoints-review` 含外部 `origin` 且不能再导入。与 `cp2k-grid-*` 严格分离，旧四点包覆盖 0.19.0 到 0.53.0、0.54.0 的完整版本序列。

## 0.26.0 · 本机期刊引用文本

- `GET /api/bootstrap` 增加 `journal_example`（虚构中英文引用，只作练习）。`POST /api/projects/{pid}/literature/import/preview` 接收 `{plan_id,source,format,text}`。来源 `auto|import`，格式 `auto|gb-journal`，上限 200 万字符、500 条含跳过项。客户端先解码文件。数组及损坏 JSON 留在原 CSL-JSON 严格校验路径，原有标记式格式保持原流程。
- 仅在本机解析部分明确的 `[J]`、`[J/OL]`。返回 `preview_id,plan_id,source,format,request_sha256,total,accepted,skipped,added,exportable,warnings,items`。`source=import`，`format=gb-journal`。`items` 包含所有条目，各有 `number`（原数字字符串或空串）、`start_line,end_line`（从 1 起，含末行）、`accepted,warnings`，以及 `title,journal,authors,year,volume,issue,pages,article_number,doi,metadata_incomplete`。跳过项仅给行号、编号与原因，元数据留空。无法区分页码或文章号的单个数字保留前导零、只在本条预览给改写示例，未核实不填入任何字段。`exportable` 按合并前的完整接纳项计，`added` 在项目副本上按实际规则去重预演。两者都不授予勾选或核验。
- `POST /api/projects/{pid}/literature/import` 传相同正文和选项，另加 `preview_id,consent:true`。凭据仅绑定当前项目、方案、版本状态和本次预览，有效期 600 秒，一次使用。零接纳不可提交。与当前方案内置或人工核过的题录重复时保留原记录，其余按原 DOI 和书目信息合并。历史只存来源、条数、汇总提示等，不存粘贴原文和票据。普通书目选集、严格文献和候选继续分开。
- 预览中可手选至多 8 个不同的明确 DOI，复制或带入原 `/literature/doi/preview` 流程。保留本机原文对照，不传原文、不沿用授权。补录单独确认。原文核验及两套分区标准不变。

## 0.25.0 · 原子连线上的差分密度

- `POST /api/projects/{pid}/pyscf/difference/line` 沿用现有会话、同源验证和 ≤4096 字节 JSON 限制。正文仅含 `{"plan_id":"pbe0-svp","run_id":"<12位小写十六进制>","system_id":"s1","a":2,"b":4}`。1 起严格整数，两个原子不同，可反向、可同片段。参数不合规 422，超限 413，缺记录、跨项目、过期或源证据不一致 409。只读已选 `hf-sto3g`、`pbe0-svp` 或 `li-cp-pbe0-svp` 的完整差分作业，无额外授权、联网、SCF 或项目写入。
- 响应复用切片的作业 ID、原序原子、方法、基组、分片、单位、65³ 网格几何和摘要。另含 `a,b,distance_angstrom,points`。`points` 共 201 行，含端点，字段 `index,distance_angstrom,xyz_angstrom,value,nearest`。将原作业全精度坐标在 Å 下等分 200 段并换算为 bohr，用 `compute.verify_density_difference(...,line=(a,b))` 复核同一证据与原场并返回 `line_values`。数值为 χᵀ ΔD χ，ΔD 为体系密度矩阵减各 ghost 片段的全簇基组密度矩阵，单位 e/bohr³。
- `nearest` 只作对照，含 `indices,xyz_angstrom,value,offset_angstrom`。各轴取 `1 + floor((x − origin) / step + 0.5)`，偏移为三维欧氏距离（Å）。滑动在本机读数组，另存前重核当前请求。
- 报告按每次运行的最近跨片段 H→O 或 Li→O，在 `derived/<run_id>/density-line/` 写 `line.json`、CSV、PNG、SVG，纳入 `SHA256SUMS`。`manifest.json` 的 `pyscf_line_count` 统计导出时派生的曲线，项目原件、旧 ZIP 和原 `results/` 布局不变。

## 0.24.0 · 单锂簇两片段反平衡校正

- 新计划 `li-cp-pbe0-svp`，任务 `pyscf-li-cp`，只用 PySCF。单一非周期 XYZ 主体系或复合物 s1，+1 单重态、气相、无已有分片，4–24 原子及至多 80 个偶数电子。A 为唯一 Li⁺（+1，1），B 为其余全部水或饱和醚（0，1）。原序 1 起，`plan.cp_fragments` 两项含 `label,atoms,charge,multiplicity,electrons`。筛查范围见[示例](MANUAL.md#计算单锂簇相互作用能)。`li-pbe0-svp` 和中性水路线独立保留。
- 在 `/select` 后，`POST /api/projects/{pid}/pyscf/li-cp/preview` 只收 `{"plan_id":"li-cp-pbe0-svp"}`。返回单锂整簇预览同类字段，另含 `cp_fragments, scf_count=5, timeout=600`。无引擎 `ready=false`。`/pyscf/li-cp/run` 只收同一 `plan_id`、`preview_id`、独立 `confirm_fragments=true` 与 `consent=true`，均为严格布尔。两条 POST 限 4 KiB JSON，不收重复键、额外参数或密钥。仅当前项目、选择、输入和执行条件匹配的一次预览可提交。拒绝经 `/run` 或 `/pyscf/li/run` 发起。作业沿用 `/api/jobs/{jid}`。
- `compute.li_cp_input(project, plan)` 以原 XYZ、几何、方案和两个片段生成任务，落在 `inputs/li-cp-pbe0-svp/s1-pyscf-job.json`。RKS PBE0/def2-SVP，单线程，3 级积分格，每步 SCF 阈值 10⁻¹⁰、至多 80 轮。完整成功要求 `system,fragment_1,ghost_1,fragment_2,ghost_2` 同一固定几何并各自收敛。A、B 自有基组与全簇基组分别作参照。结果字段 `interaction_kj_mol, interaction_cp_kj_mol, bsse_kj_mol` 为未校正、CP、CP 减未校正。保留每步 `energy_eh` 与 `eh_to_kj_mol`。
- 沿用下节 `/pyscf/difference` 只读切片与核验，另含 `cp_fragments`。推荐层靠近最近的 Li–O 中点。差分证据 `molweave.li-cp-density.v1` 绑定原任务、矩阵、65³ CUBE 与另两份 49³ 预览。全簇基组上用 AB 减 A 和 B。报告附 `fields/s1-difference/cp-energies.csv` 和推荐层。原单点对照、外部导入、批量轨迹、AI 结果解释不接收此作业。
- `/review` 只对新题录接受本路线的 `li_counterpoise=true` 人工确认和 `RKS PBE0`、`def2-SVP`。不从题名、整簇声明、既有水簇或基础文献推导资格，日期、SCIE、分区和原文证据独立重核。

## 0.23.0 · 固定几何差分电子密度

- 沿用单次授权 `POST /api/projects/{pid}/run`，`{"engine":"pyscf","plan_id":"pbe0-svp","consent":true}`。气相中性单重态水分片仅 `pbe0-svp` 的 2–8 水及 `hf-sto3g` 的两水。单线程 300 秒内做整簇、逐片自身基组和逐片全簇基组 SCF。复用同次 `system` 与 `ghost_i`，双精度矩阵相减后采样 65³ 差分场。原 `cube_fields` 中 49³ 总密度、HOMO 预览及独立外部 Cube 导入不变。
- 已核对结果的 `density_difference` 含 `grid, unit, fragment_count, basis_functions, origin_bohr, step_bohr, bohr_angstrom, margin_bohr, trace_delta, cube_sha256, evidence_sha256`。额外原件 `results/<rid>/output/s1-pyscf-difference.{cube,json}`。图表在 `results/<rid>/fields/s1-difference/`。`events[].difference_sha256` 绑定本项目、原输入、结构、方案、记录、文件索引及静态图。更换项目或方案、旧无场记录与残缺原件均不接受。原项目和旧 ZIP 不补写。
- 只读 `POST /api/projects/{pid}/pyscf/difference` 需同源会话，JSON ≤ 4096 字节，必填 `plan_id, run_id, system_id`，其中 `system_id="s1"`。可选 `axis` 为 `x|y|z`，只在指定轴时接受整数 `index` 1–65。不传轴或层时自动按最近跨片 H、O 及 H 所属片的 O 选推荐截面。非法参数 422，过大 413，缺场、错配或原件校验失败 409。仅由本机索引读取文件，不接受客户端网格、路径、密钥、查询串或执行参数。
- `compute.verify_density_difference(project, plan, *, system_id, files)` 在无引擎环境重建作业输入、重叠矩阵与全场，检查记录、轨道基组、单点收敛、摘要和正负值。服务返回 `plan_id, run_id, system_id, method, basis, grid, fragment_count, trace_delta, unit, cube_sha256, input_sha256, axis, axes, index, coordinate_angstrom, origin_angstrom, step_angstrom, atoms, minimum, maximum, values, slice_min, slice_max, software`。`atoms` 给出 `index, element, fragment, xyz_angstrom`。全场极值含 `indices, value, xyz_angstrom`。坐标 Å，Δρ 为 e/bohr³，Tr(ΔD S) 为 e。各轴从 1 起，法向 X、Y、Z 的 `axes` 分别为 YZ、XZ、XY。`values[v-1][u-1]` 中 u 向右、v 向上。
- 交互图表只在本机生成，下载前重验本层。报告保留推荐层，`difference.vmd` 仅供手动使用。切片不会启动引擎、写入项目或调用 AI。核对只能发现不一致，不能认证执行环境或证明成键、迁移路径、强度或机理。详见[水簇示例](MANUAL.md#查看水簇差分电子密度)。

## 0.22.0 · 在浏览器比对追溯清单

不增加服务端路由，不上传文件。`web/assets/trace-files.js` 暴露四个入口，浏览器仅在当前界面保留源数据。原件格式见下节“单篇参考文献追溯”，操作见[使用步骤](MANUAL.md#离线比对参考文献)。

| 调用 | 数据与限制 |
| --- | --- |
| `await readTraces(files)` | 一次选择 1–4 个 UTF-8 `.json` 原件，每份 1 字节至 2 MiB，总计不超过 8 MiB。按原始字节计算 SHA-256。任何一份不合法或父 DOI 重复则整组拒绝 |
| `traceExample()` | 同一解析逻辑产生的两篇合成示例，标记 `example=true`，不能转补录 |
| `traceSelection(view, ids)` | 仅接受本次核对创建的只读对象和独立的 DOI 集合。按首次出现顺序返回 0–8 个可查 DOI。空集不能补录，转交后必须独立预览和授权 |
| `traceReport(view, ids)` | 本机生成 `MolWeave-reference-comparison.json`。不携带文件名、题名、刊名、原始提示、项目或凭据。该派生文件不可再当作单篇清单导入 |

- `trace-compare.js` 的 `compareTraces(texts)` 只接受 0.21.0、0.22.0、0.23.0、0.24.0、0.25.0、0.26.0、0.27.0、0.28.0、0.29.0、0.30.0、0.31.0、0.32.0、0.33.0、0.34.0、0.35.0、0.36.0、0.37.0、0.38.0、0.39.0、0.40.0、0.41.0、0.42.0、0.43.0、0.44.0、0.45.0、0.46.0、0.47.0、0.48.0、0.49.0、0.50.0、0.51.0、0.52.0、0.53.0、0.54.0、0.55.0、0.56.0、0.57.0、0.58.0、0.59.0、0.60.0、0.61.0、0.62.0、0.63.0、0.64.0、0.65.0、0.66.0、0.67.0、0.68.0、0.69.0、0.70.0、0.71.0、0.72.0、0.73.0、0.74.0、0.75.0、0.76.0、0.77.0、0.78.0、0.79.0、0.80.0、0.81.0、0.82.0、0.83.0、0.84.0、0.85.0、0.86.0、0.87.0、0.88.0、0.89.0、0.90.0、0.91.0、0.92.0、0.93.0、0.94.0、0.95.0、0.96.0、0.97.0、0.98.0、0.99.0、0.100.0、0.101.0、0.102.0、0.103.0、0.104.0、0.105.0、0.106.0、0.107.0、0.108.0、0.109.0、0.110.0、0.111.0、0.112.0、0.113.0、0.114.0、0.115.0、0.116.0、0.117.0、0.118.0、0.119.0、0.120.0、0.121.0、0.122.0、0.123.0、0.124.0、0.125.0、0.126.0、0.127.0、0.128.0、0.129.0 或 0.130.0 工作台的 `reference-trace` 下载格式，含原 `selected`。拒绝重复键、未知字段、嵌套超限、来源或软件信息异常、无效时间、非规范 DOI、不安全文本、编号或计数矛盾和选择错配。在本机重建提示。来源元数据及摘要不代表真实性验证。
- 内存 `view.sources` 保持输入顺序，`view.rows` 按规范 DOI 的首次出现顺序合并 `unique` 和 `duplicate`，各 `hits` 指向**从 0 起**的数组位置 `source` 和从 1 起的原编号 `index`。`view.original` 为原选并集，不截断。超过 8 个不同原选时，保留全部供查看，本次选择初始化为空。
- 导出 `kind=reference-comparison`，`schema_version=1`，含 `software, created_at, example, notes, sources, references, selected`。**导出编号均从 1 起**。`sources[]` 记录 `source, provider, doi, queried_at, software_version, sha256`（合成示例为 null）、原始列表状态与统计、原勾选 `selected:[{index,doi}]` 和不可比对的 `excluded:[{index,status}]`。`references[]` 逐 DOI 列出 `parent_count` 和 `hits:[{source,index,status,duplicate_of}]`，重复原编号仍展示，每个父 DOI 仅计一次。顶层 `selected` 是当前所选 DOI 字符串数组。显示筛选不改变导出范围。
- 网格结果兼容 0.19.0 至 0.22.0 的四点原生成功包。既有项目、追溯、授权、题录和分区规则保留。

## 0.21.0 · 单篇参考文献追溯

两个同源、带工作台令牌的 POST 使用 `/api/projects/{pid}/literature/trace` 前缀，JSON 正文不超过 4 KiB。只读已选方案，拒绝额外字段、重复键、URL 查询参数、密钥和自定义服务地址。请求失败不重试，不切换来源。

| 路径 | 请求与结果 |
| --- | --- |
| `/preview` | `{plan_id,doi}` 只做本地校验。返回 `kind=trace`、`source=crossref`、规范 `doi`、唯一的 `query`、`warnings` 和 10 分钟单次 `preview_id` |
| 前缀本身 | `{plan_id,doi,preview_id,consent:true}`。复核同一项目版本、方案、规范 DOI 与预览，再向 `https://api.crossref.org/works/{doi}` 发一次 GET。失败同样消耗授权。只接受与父 DOI 一致的单条 work。响应为下述只读清单 |

- `kind=reference-trace`、`schema_version=1`、`source=crossref`、`queried_at`（UTC）、`software`（名称、作者、版本、来源及许可）、父 `doi` 和 `warnings`。`declared` 为对方声明的参考文献数，缺失、无效或两项声明冲突时为 null。`list_status` 取 `provided/empty/unavailable/invalid`，`provided` 为上游实际提供的数组长度，未获得数组时为 0。请结合状态解读，不能据此推定论文无引用。
- `references` 只处理原序前 `limit=1000` 条，`truncated` 为超过上限数。每行 `index` 从 1 起，`status` 为 `unique/duplicate/self/missing/invalid`。`duplicate_of` 仅在重复时标首个编号，其余为 null。规范 `doi`、`title`、`journal`、`year` 均为字符串，不可用时为空。`counts` 按五个互斥状态统计已处理行，总数等于 `provided - truncated`。服务端不返回上游原文、作者和外链。
- 浏览器按原序附加 `selected:[{index,doi}]` 生成独立 JSON 下载，最多 8 个 `unique` 项。筛选、选择、清空和下载均在本机完成。列表和票据不写入项目、检索历史、AI 或报告。只有明确转交后才进入原 `/literature/doi/preview` 和 `/literature/doi` 流程，单独确认查询来源及本次访问方式。原补录去重及证据口径不变。
- 本版及前两版 CP2K 原生四点成功包沿用下节核验协议。禁止重复导入派生包。

## 0.20.0 · CP2K 四点结果离线核验

两个专用同源 POST 路由相对于 `/api/projects/{pid}/cp2k/grid/`，均使用 `X-MolWeave-Token`、`X-Grid-Plan: cp2k-pbe` 或 `cp2k-pbe-d3` 及 `Content-Type: application/zip`。正文为同一个原始 ZIP 的完整字节，有明确长度，不用 multipart、Base64、文件名、URL 参数或路径。普通单点日志及下节六个 JSON 路由无变更。

| 路由 | 操作及返回 |
| --- | --- |
| `import/preview` | 不保存。返回当前 `source` 各字段、`system_name`、重建的成功摘要 `status,message,warnings,points,comparisons`、`origin` 与 `preview_id`。无新记录编号，不探测引擎 |
| `import/save` | 用户确认后再发同一包，补 `X-Grid-Preview` 和 `X-Grid-Consent: true`。10 分钟单次票据绑定当前项目内容、方案和原包摘要。重验后原子保存，返回 `run_id,plan_id,origin`。刷新项目，按新增记录单独复核 |

- 只接收 0.19.0、0.20.0、0.21.0、0.22.0、0.23.0、0.24.0、0.25.0、0.26.0、0.27.0、0.28.0、0.29.0、0.30.0、0.31.0、0.32.0、0.33.0、0.34.0、0.35.0、0.36.0、0.37.0、0.38.0、0.39.0、0.40.0、0.41.0、0.42.0、0.43.0、0.44.0、0.45.0、0.46.0、0.47.0、0.48.0、0.49.0、0.50.0、0.51.0、0.52.0、0.53.0、0.54.0、0.55.0、0.56.0、0.57.0、0.58.0、0.59.0、0.60.0、0.61.0、0.62.0、0.63.0、0.64.0、0.65.0、0.66.0、0.67.0、0.68.0、0.69.0、0.70.0、0.71.0、0.72.0、0.73.0、0.74.0、0.75.0、0.76.0、0.77.0、0.78.0、0.79.0、0.80.0、0.81.0、0.82.0、0.83.0、0.84.0、0.85.0、0.86.0、0.87.0、0.88.0、0.89.0、0.90.0、0.91.0、0.92.0、0.93.0、0.94.0、0.95.0、0.96.0、0.97.0、0.98.0、0.99.0、0.100.0、0.101.0、0.102.0、0.103.0、0.104.0、0.105.0、0.106.0、0.107.0、0.108.0、0.109.0、0.110.0、0.111.0、0.112.0、0.113.0、0.114.0、0.115.0、0.116.0、0.117.0、0.118.0、0.119.0、0.120.0、0.121.0、0.122.0、0.123.0、0.124.0、0.125.0、0.126.0、0.127.0、0.128.0、0.129.0 或 0.130.0 的 `cp2k-grid-results` 完整成功原包。压缩和展开分别 ≤ 48 MiB，至多 32 个固定成员。逐点日志 ≤ 10 MiB、标准错误 ≤ 1 MiB，其余单件 ≤ 256 KiB。拒绝歧义目录、重复、链接、越界与不完整数据。并发上传只收一份，读入最多 30 秒。校验票据、权限、格式、大小、内容或来源冲突分别按场景返回 403、409、413、415、422。
- 重建全部输入、逐点日志证据、数值文件、图和说明，核查文件清单和校验和。仅规范输入、已核验日志、重算表和来源收据进入独立事务，原始 ZIP 不落盘。原包不含 POSCAR/CIF，原始结构文本 SHA-256 不同会提示，四份规范输入仍须逐字节一致。内容一致性不能证明身份和外部执行。用户操作与边界见 [换机复核](MANUAL.md#换机复核四点结果)。
- 仅外部记录的 `grid_runs[]` 和 `result` 增 `origin`，含 `kind=external,archive_sha256,archive_version,run_version,run_id,created_at,cp2k_version,source_sha256`。其中 `origin.run_id,origin.created_at` 属于原批次，顶层两项属于本地记录。拒绝同项目同原包或同原批次重复保存。重启、`result` 和 `download` 均不沿用旧授权。读取和下载都重核原件。派生包 `MolWeave-grid-review.zip` 的 `manifest.json` 标 `kind=cp2k-grid-review`，与 `summary.json` 均保留 `origin`，禁止循环导入。
- 三维晶格轴仅由 `&SUBSYS / &CELL` 的唯一 A、B、C 行定义。含硼或碳的旧失败批次只保留原有失败证据。

## 0.19.0 · CP2K 网格敏感性

路由均为本机同源 `POST /api/projects/{pid}/cp2k/grid/{action}`，需当前会话令牌和不超过 4 KiB 的 UTF-8 JSON。禁止查询参数、额外字段、重复字段、密钥、路径、脚本和自定义计算选项。`plan_id` 仅接受当前已就绪的 `cp2k-pbe` 或 `cp2k-pbe-d3`。所有请求均含此字段。

| action | 额外请求字段 | 响应或效果 |
| --- | --- | --- |
| `preview` | 无 | 只读核对已保存的原始结构、晶胞、单点输入和四份新输入，返回 `preview_id,points,atom_count,cell,k_mesh,source_sha256,inputs_sha256,ready,detail,warnings` 等 |
| `inputs` | `preview_id` | 不消费运行授权。返回 `MolWeave-grid-inputs.zip`，无引擎可用。清单状态 `not_run` |
| `run` | `preview_id,consent:true` | 逐次确认，绑定项目修订、预览和程序数据指纹，消费授权，返回 Job。用 `GET /api/jobs/{id}` 轮询 |
| `cancel` | `job_id` | 仅可取消本项目本方案的排队或运行中网格任务。等清理完成，Job 以 `failed` 结束，批次标 `cancelled` |
| `result` | `run_id` | 重建输入、核验清单、按日志重算各表，返回 `snapshot_id,status,points,comparisons,message,warnings` 等，无需引擎 |
| `download` | `run_id,snapshot_id` | 再核对原件及预览，返回 `MolWeave-grid-results.zip`。失败或取消仅含可核验的诊断与原件 |

- 限一个中性单重态、非磁性、非金属、固定整数占据的三维体相 POSCAR 或 CIF，`primary` 或 `bulk`，1–32 原子，体积 ≤ 1000 Å³，初始 k 网格积 ≤ 512。执行需配置 CP2K 程序及数据目录。串行四个独立 ENERGY_FORCE，每点 ≤ 300 秒，总计 ≤ 1200 秒。共享项目任务锁和文件数、体积配额。一次实验至少预留 32 个文件及 48 MiB 的配额。
- `points` 的 `id,cutoff_ry,rel_cutoff_ry` 按 a 500/60、b 650/60、c 500/80、d 650/80 排列。结果另含 `status,energy_eh,energy_eh_printed,scf_steps,message`。复核小量应使用日志的十进制能量。仅 `status=success` 有完整 `comparisons`，依次 a→b、c→d、a→c、b→d。`delta_mev_per_atom` 为后减前，`max_force_delta_ev_a` 为同序原子逐一计算三分量向量差后的最大二范数，`atom,element` 指示首个最大值，编号从 1 开始。
- 可选 `project.grid_runs` 只公开 `id,plan_id,status,created_at` 记录索引，新到旧。核验以 result 为准。每批文件位于独立事务目录，不进入主 `results/files`、AI、常规 ZIP 或普通日志导入。确认重置后移除，旧项目无需迁移。独立 ZIP 保留软件署名、许可与 SHA256SUMS，成功时附全表及 `comparison.svg`，输入和日志分享前需复核隐私。
- 预览及下载快照有效期 10 分钟，绑定项目和方案。过期、重启、改动或原件不符需重新核对（409）。未确认执行 403，参数或类型错误 422。详细条件见 [README](MANUAL.md#cp2k-网格敏感性)。

## 0.18.0 · 文献核对清单

- 本机同源带会话令牌 `POST /api/projects/{pid}/references/checklist`，严格 JSON `{"plan_id":"binding-wb97xd"}`。只读当前方案及已保存的正式筛选/勾选，返回 `snapshot_id, as_of, window_start, plan, saved_filter, software, summary, notes, rows`。无题录返回空列表。不得传查询参数、密钥、未保存选集或重复 JSON 键，正文最多 4 KiB。
- 服务器按本机同一日期重算 `workflow.reference_state`，将各行分别提交 `matching_references` 核对 JCR JIF Q1/Q2、中科院大类 1/2 区及已保存档位。`eligible.{jcr,cas,saved}` 为这三项，`selected` 表示存盘的严格勾选，过期仍保留标记。普通独立题录以 `ordinary_only` 标识，均不参与严格筛选。校补副本与原始题录只计原始条目。`summary` 中 `total,jcr,cas,both,saved,selected,selected_valid,selected_invalid` 均按题录计数，`issues` 各缺项可重叠。
- `POST /api/projects/{pid}/references/checklist/download` 接收同一 `plan_id`、`snapshot_id` 及 `format`（`csv` 或 `json`）。附件 `MolWeave-checklist.csv` 或 `MolWeave-checklist.json` 包含整份清单，按白名单重建，去掉本机内部编号、私人核对自由文本和受信表原始来源。CSV 带 UTF-8 BOM，保护公式前缀。服务仅保留最近 128 个清单的短期摘要，10 分钟内可分别下载。重启、跨日、变更来源或选择后 409，空清单下载 404。无联网、计算或隐式 AI。与单次执行授权、严格和普通勾选、既有报告和文库文件分离。

## 0.17.0 · 单个原始帧的近邻结构

`POST /api/projects/{pid}/neighbors/structure` 只接受本机同源、带会话令牌的 UTF-8 JSON 对象，上限 4 KiB。沿用下节近邻 `/preview` 的全部请求字段及其 `preview_id`，再加 `frame`、`cutoff_index` 和可选 `focus_atom`。帧号和本次 `cutoffs` 的序号均为从 1 开始的整数。焦点可省略或为 null，否则须为当前元素的候选编号，可在截断外。中心自身、重复字段、文本、路径、授权和额外参数均拒绝。参数非法返回 422，预览或来源不再匹配返回 409。

- 返回本次请求字段及 `previous_frame,cutoff,center_element,center_xyz,candidate_count,count,previous_count,entered,left,retained,limit,omitted,atoms,warnings`。`center_xyz` 和 `atoms[].xyz` 为所选原始帧的 X、Y、Z（Å）。只按需返回这一帧绘制的点，不缓存坐标。`atoms[]` 还含 `atom,distance,previous_distance,status`。距离为该帧原子到该帧中心的三维距离，取未舍入值，与所选截断按 ≤ 比较。
- 首帧仅 `initial` 和 `outside`，前帧号、前帧计数与距离、进出和保持数均为 null。其他帧用 `entered,left,retained,outside` 区分进入、离开、仍在内、两帧均在外。计数含未绘候选，`limit=48`，`omitted` 是省略候选数。保留指定候选和最近者，其余按进出、在内、在外依次取近者。结果按本帧距离、编号排序。
- 浏览器由用户明确查看、换帧或定位时读取。只在本机旋转，按当前视角下载 PNG 或 SVG 前用相同条件重验本接口。版本、软件来源取工作台启动信息。项目、参数、帧、焦点或图像已改变时不得复用迟到的结果。没有新计算授权、项目写入、图像上传或预读。原统计 ZIP 和常规项目报告不新增结构视图数据。

## 0.16.0 · 已存非周期 XYZ 的距离近邻

`/api/projects/{pid}/neighbors` 下三个同源 POST 沿用会话令牌，仅收至多 4 KiB 的 JSON。没有项目写入、网络、引擎、AI、自动选帧或授权继承。独立读取用户指定的成功 `trajectory` 原件、关联体系和结果记录。使用原始坐标，保留原有每帧 2–20000 个原子、2–2000 帧、累计至多 25 万位置、16 MiB 的限制。

- `/preview` 需要 `plan_id,run_id,system_id,trajectory_sha256,center,element,cutoffs`。摘要取该次 `results/{run_id}/trajectory/trajectory.xyz` 的文件清单。中心编号从 1 起。实际存在的元素（区分大小写）排除中心后须有候选。1–3 个递增截断，0 < 值 ≤ 1000000 Å，按双精度距离 ≤ 截断纳入。仅与示例的原始摘要和体系匹配时可手动采用 `xtb_trajectory_example.neighbors`。
- 返回原选项、`preview_id,center_element,atom_count,candidate_count,frame_count,frames,summaries,warnings`。每个原帧有 `frame,nearest_atom,nearest_distance,counts,changed`。最近者包括截断外的候选，精确等距按最小编号。各截断的 `changed` 比较相邻原帧的成员集合，首帧为 false。每个汇总有 `cutoff,mean_count,min_count,max_count,empty_frames,changes,same_count_changes,histogram`。直方图按出现过的计数列出 `count,frames,fraction`，分母为全部原始帧。
- `/page` 加传 `preview_id,section,offset`。偏移从 0 起，每页最多 50 行。选择 `atoms` 不传帧，按编号给出 `atom,occurrences,fractions`。选择 `frame` 须加传 1 起原帧号 `frame`，给出 `atom,distance,inside`，按距离再按编号排序。两者都保留全部候选，返回 `run_id,preview_id,section,frame,offset,total,rows`。
- `/download` 在原统计参数上加传 `preview_id`。返回 `neighbors.zip`，内含 `frames.csv,atoms.csv,members.csv,histogram.csv,neighbors.json,README.txt,source.json,manifest.json,SHA256SUMS`、许可、来源与软件引用。仅包含原件摘要、体系和运行编号、统计与定义，不含原始注释、坐标、项目名称、文献、路径或令牌。清单的 `kind` 为 `neighbors`。
- 只读句柄与当前项目版本、运行、输入选项和文件摘要绑定。工作台仅保留最近 4 次统计，10 分钟后失效，分页和下载复核文件，跨项目、改参、原件变更或重启后须重新统计。无效选择返回 422，失效或来源冲突返回 409。统计不写入报告。仅已满足 GFN2-xTB 选帧条件的轨迹可由用户把原帧号带入原批次编辑器，仍须按原条件另行预览和同意。

## 0.15.0 · 本机中英检索词

两个回环接口独立于项目与检索授权。沿用工作台同源、会话令牌及禁止缓存规则。无查询串、外部凭据、结构、模型或联网调用，不签发检索票据。

- `GET /api/terms` 无请求体，返回 `{version:"1",entries:[{id,zh,en,group,aliases}],warnings}`。用户主动打开时读取随包公开词表，浏览器按分组、中文、英文和别名过滤。
- `POST /api/terms/suggest` 仅接收 UTF-8 JSON 对象，如 `{"terms":["有机化学","羰基 氧化加成"]}`，至多 16 KiB。按原检索规则检查 1–12 个非空公开词，每项 1–96 字。额外字段、重复键和非法词均整批拒绝，错误不回显输入。
- 返回 `{version:"1",rows:[{index,reason,suggestions:[{kind,text,ids}]}],warnings}`。从零计数，行数、顺序和重行与提交一致。无建议时给出原因。仅对整行词条或明列词对给建议，`text` 必须能按 `ids` 顺序从同一语言的词表字段以空格拼出。上例第一行保留，第二行可选 `carbonyl oxidative addition`。词表或建议结构损坏时返回 503，仍可手动编辑。
- `equivalent` 可替换对应一行或追加，`related` 和查词表选项只可追加。用户查看差异后逐项决定，可撤销最近一次改词。打开助手即清除编辑器的旧预览、确认与一次性密钥。改词和撤销沿用手工编辑的失效规则，不更改来源、刊号、日期或其他筛选。仍须按实际项目、方案和来源重新预览及授权。助手不写历史、报告或文献证据。

## 0.14.0 · 已存原帧与单锂 PBE0 的只读对照

沿用回环、同源、令牌和严格 JSON。以下均为 POST，前缀 `/api/projects/{pid}/xtb/li`。共用 `plan_id="xtb-gfn2"` 和 `run_id`（原项目内的批次号）。项目 ID 为 32 位小写十六进制，运行号为 12 位。所有操作仅核对用户所指项目与本机文件，无跨项目写入、计算、AI、联网或证据继承。

- `/draft` 另收 `source_index`（1–2000 的原始轨迹帧号）。返回 `project`（可交 `/api/projects` 的新草稿）、`plan_id="li-pbe0-svp"`、两侧帧号 `source_index` 和 `frame_index`、`run_id`、`source_run_id`、`xyz`、`sha256` 和 `warnings`。规范帧头与全精度坐标取自回放的批次。创建、选方案、计算预览和授权沿用 0.13 流程。
- `/runs` 另收 `project_id`。仅在显式选择该独立项目后请求。返回目标项目编号、名称、版本、原批次号、`warnings` 和 `runs`，逐项仅有 `run_id`、`recorded_at`、`energy_eh` 与 `source_sha256`。不代选或推断对应帧。
- `/preview` 另收 `pairs`，2–8 项 `{source_index,project_id,run_id}`，各列分别互异，行内运行号属于该 PBE0 项目。`batches.replay` 回查完整成功的 `batch_source="trajectory"` 批次、原始轨迹与来源凭证，`lithium.verify_project` 回查 PBE0 原件、输入和结果。仅对通过单锂条件且实际任务一致的项目，用 `ensemble.compare_li_frames(batch, points)` 核对原序坐标、排除歧义并按批内顺序输出。逐分量上限 `5.01e-9 Å`。两列按完全相同的选集分别减本列最低总能，再乘 `2625.49964` 换为 kJ/mol。返回 `rows`、`matched_count`、`frame_count`、`xtb_zero_source_index`、`pbe0_zero_source_index`、设置与来源、限制，另附所选项目摘要 `projects`、原项目及批次和轨迹编号、`preview_id`。
- `/download` 在预览请求原文上加 `preview_id`、`confirmed=true`。10 分钟内一次，绑定选择顺序、项目修订及复核结果。重验后以 `application/zip` 返回 `ensemble.li_comparison_files` 的三项 `comparison.csv`、`comparison.json`、`README.txt` 及 `manifest.json`、`SHA256SUMS`、许可和软件署名。包内不含项目名、坐标、原文、文献、密钥或票据。缺少确认返回 403，格式错误 422，原件缺失、来源变化、未收敛、重复或不匹配返回 409。

## 0.13.0 · 单锂含氧簇气相整簇单点

- `chemistry.propose_plans(project)` 的普通列表及顺序不变。创建新项目时，服务仅在 `chemistry.li_pbe0_plan(project)` 准入后追加 `li-pbe0-svp`，任务 `pyscf-sp`，唯一计算引擎 `pyscf`。单份显式 XYZ、s1 主体或复合物、无周期/分片/介质，1 Li、至少 1 O、仅 Li/H/C/O，2–24 原子，显式 +1、单重态，2–80 偶数电子。检查原件、连通性、近接触与最近 Li–O 1.50–3.00 Å。旧项目可经 `/fork` 或已收敛 `/xtb/relax/structure` 取草稿另建，既不升级原计划也不继承授权。原件摘要可跨报告对照，不自动建立来源声明。
- 下列 POST 路径均相对于 `/api/projects/{pid}`。`/select` 生成 `inputs/li-pbe0-svp/s1-pyscf-job.json`。`/pyscf/li/preview` 只接受 `{"plan_id":"li-pbe0-svp"}`。返回 `preview_id`、`ready`（仅表示解释器已配置）、项目与体系、原始 `xyz`、`source_sha256`、`geometry_sha256`、`input_sha256`、原子与电子数、电荷、自旋、RKS PBE0/def2-SVP、`grid_level=3`、`conv_tol=1e-10`、`max_cycle=80`、`threads=1`、`timeout=300` 及限制。未配置 PySCF 仍可预览与导出。
- `/pyscf/li/run` 仅收 `plan_id`、本次 `preview_id`、布尔 `consent=true`。10 分钟内单次有效，绑定项目、选择、版本时间与预览内容，排队后再核。通用 `/run` 禁止在这条方案直接启动计算。外部日志、Cube、多帧导入及 AI 结果解读不适用。方案解读仍按原有白名单与逐次预览。独立外部渲染沿用原授权。
- `compute.li_pbe0_input(project,plan) -> bytes` 重建任务。`compute.run_calculation(project,plan,out_dir,engine="pyscf",inputs=[],timeout=300)` 仅执行整簇。每条记录在 `results/<run_id>/output/` 保留 `snapshot.json`、`s1-pyscf-job.json`、`s1-pyscf-result.json`、可用日志、成功原始数值及可选哈希绑定的网格。`compute.verify_li_pbe0(project,plan,job=bytes,raw=bytes,log=bytes)` 对照原始收敛日志和数值，不启动引擎。成功 `energy_eh` 为单点总能，`steps` 只有整簇一步。失败仅诊断。项目读取、报告与网格复用核对记录和原件。
- 内置 PBE0 论文仅列为相关方法候选，不能提升为单锂簇证据。其他可核验新题录的 `/review` 必须另外显式声明 `li_gas_single_point=true`，实际方法 `RKS PBE0`，基组 `def2-SVP`。原有全文与题录核实、滚动窗口、SCIE 及两套分区各自的证据规则不变。两篇基础方法出处不自动导入正式文库。

## 0.12.0 · 国内期刊日期候选

`POST /api/projects/{id}/literature/preview` 和 `POST /api/projects/{id}/literature` 增加可选的严格布尔字段 `include_partial_dates`，缺省为 `false`。以如下请求预览，用户确认后才可把相同条件、预览返回的 `preview_id` 和 `online=true, consent=true` 发给确认端点。每张预览只用一次，切换选项、改页、改日期或修改项目都须重新预览。

```json
{
  "plan_id": "binding-wb97xd",
  "terms": ["carbonyl oxidative addition", "有机化学"],
  "sources": ["cn_crossref"],
  "date_from": "2025-01-01",
  "date_to": "2026-12-24",
  "page": 1,
  "limit": 6,
  "include_partial_dates": true
}
```

- 选择 `cnjournals`、`cn_crossref`、`cn_doaj` 中至少一项才能开启。允许混合检索，选项只传国内适配器，通用来源照旧。单刊 `journal_issn` 仍只支持通用 Crossref 和 DOAJ。DOI 补录、校补、导入和旧固定查询无此选项。预览本身不联网。该字段不进入上游地址、参数或关键词，不触发扩期、翻译、重试或连续请求。
- 仅对本页已返回的合格题录比较公历闭区间。默认要求整年、整月或当日完全包含。开启时另保留年、月对应区间部分相交的候选。缺失、非法、无交集或有更早发表记录证明不可能符合的条目不保留。OpenAlex 疑似占位的 1 月 1 日沿用按年处理。核对规则见 [国内来源](molweave/cnjournals/README.md)。
- 国内检索的预览和 `search_history[]` 保留布尔值，旧档缺字段按关闭处理。成功或明确空页时 `providers[].date_stats` 中的 `checked` 为通过其余条件且有有效日期的原始条数，`excluded` 为其中按日期淘汰的条数，`partial` 为仅因选项开启而保留的边界条数，均在该来源本页去重前计算。超时、限流、未请求等用 `status` 和 `message` 表明，不用 0 代替缺失统计。原有 `imprecise_dates` 包含整年或整月完全命中的低精度题录。来源状态 `partial` 也可能来自缺作者等问题。
- 开启后各国内来源的 `source_records[].date` 保留原精度，`date_match` 记录 `precision`（`year`、`month`、`day`）、原精度对应的首尾日 `start`、`end`、本次检索的 `date_from`、`date_to` 和是否仅部分相交的 `partial`。这些日期区间用于检索复核，不写回题录日期。不同来源和不同区间的标记独立保留。报告见 `metadata/searches.json`、候选和普通书目的 JSON。
- 选项不授权勾选文献。低精度日期不通过原文复核与严格时间窗，不增加 SCIE、JCR JIF、中科院大类、方法或主张证据。RIS / ENW 保持原年字段，CSL-JSON 的 `issued.date-parts` 保留已知日期精度，不补全。旧选集、归档和软件许可沿用原规则。

## 0.11.0 · CSL-JSON 题录交换

工作台和服务使用 UTF-8。已保存的旧项目直接读取，已导出的 ZIP 继续按原快照提供。严格文献、普通书目和完整候选各自按原规则筛选。CSL-JSON 不参与软件引文或 AI 证据。不会因导入题录发起联网。

### 本地导入

`GET /api/bootstrap` 增加 `csl_example`，是含两条中英文合成题录的 JSON 字符串。以下为同源调用示例。沿用应用的回环地址和本次令牌，`post` 表示工作台自己的 JSON 请求。项目须先保存方案。两次调用之间须展示预览，等待用户确认。

```js
const url = "/api/projects/" + project.id + "/literature/import"
const body = {
  plan_id: project.selected_plan_id,
  source: "import",
  format: "csl-json",
  text: bootstrap.csl_example
}
const preview = await post(url + "/preview", body)
if (await userConfirmed(preview)) {
  await post(url, {...body, preview_id: preview.preview_id, consent: true})
}
```

- `POST /literature/import/preview` 只读。CSL-JSON 支持 `source=import|auto` 和 `format=csl-json|auto`。仅接受正文文本，不接收文件路径、附件或密钥。根数组 1–500 条，文本最多 200 万字符。见[字段映射与损失](molweave/bibliography/README.md#csl-json-子集)。
- 返回 `preview_id, plan_id, source, format, request_sha256, total, accepted, skipped, added, exportable, warnings, items`。总数为接纳加跳过，可入普通书目数按接纳的原始条目统计，新增数按项目合并去重后估计。`items` 最多 5 条，含题名、刊名、年份、作者与 DOI。`request_sha256` 为 `[source,format,text]` 按 UTF-8 JSON、非 ASCII 原样及两空格缩进编码的摘要，使用提交的枚举值。令牌仅存于本机内存，绑定项目、版本、方案、输入及预览结果，有效期 600 秒，执行时消费一次。
- `POST /literature/import` 确认后按 DOI 或公开书目信息合并并返回项目。`search_history` 保留来源、格式、收到数 `received`、接纳数 `returned`、跳过数 `skipped`、新增数 `added` 和警示。保留能明确核对的结构化署名 `csl_authors`，其他来源仅导出原姓名字符串。不保存原始数组、原始编号、任意链接或导入者声称的分区及审核属性。原有标签、BibTeX 等格式保持原请求，不使用 CSL 令牌。

### 已保存文库

`GET /api/projects/{pid}/{kind}.csl.json` 使用以下固定名称。返回 UTF-8 非空数组，类型为 `application/vnd.citationstyles.csl+json`。无可导出题录返回 404。严格筛选失效时须重新核对，其他文库仍可独立下载。

| kind | 取数与边界 |
| --- | --- |
| references | 已选严格文献。按当前方案、滚动日期、SCIE、方法和已选的 JCR JIF 或中科院大类分别重验 |
| bibliography | 已勾选保存的普通书目与校补副本，可无 DOI，不自动纳入严格证据 |
| candidates | 当前方案所有待核候选中符合现有题录完整性检查的条目，可与普通书目重合，不含单独人工副本 |

`POST /api/projects/{pid}/export` 的 `files` 保持原 EndNote 协议。`csl_files` 单列各非空组的 `kind, path, label, url`。报告 ZIP 内为 `{kind}/{kind}.csl.json`，`manifest.json` 的 `csl_counts` 记录实际导出条数。完整候选数可小于清单中的 `candidate_count`。快照的独立下载地址为 `/api/projects/{pid}/exports/{key}/{kind}.csl.json`，只读该归档的固定成员，单文件上限 16 MiB，超限时使用完整 ZIP。旧快照缺项返回 404，不混用当前项目的书目。

## 0.10.0 · 从已有多帧记录选择原帧做气相单点

保持现有导入、XYZ 全帧批次、RDKit 代表构象和刚性距离接口。`GET /api/bootstrap` 额外返回 `xtb_trajectory_example`，格式同 `trajectory_example`。聚醚锂三帧原文来自 `xtb_batch_example`，预设测量为 Li24 到 O2、O5 和 O8 的距离。演示仅移动锂离子。

| 路由 | 约定 |
| --- | --- |
| `POST /api/projects/{pid}/trajectory` | 同 0.9。当前方案为 `xtb-gfn2` 时，随原文额外保留 `source.json`，把本项目、原始运行、输入指纹、电荷、多重度和统计摘要关联。旧项目可用原有记录复核，不改写原始材料 |
| `POST /api/projects/{pid}/xtb/preview` | 仅提交下方四个字段，选择一条本项目唯一、已成功保存的 `trajectory`。不得附加文本、路径、测量结果或扫描参数。原帧号为 1 起的 2–8 个互异整数，保留指定次序 |
| `POST /api/projects/{pid}/xtb/run` | 在同一请求上加入 `preview_id`、`consent:true`。同一预览仅用于一次执行，绑定项目版本、方案、来源、选帧和计算输入。授权与出队时分别重建。配置改变或预览失效需重新确认 |

```js
const selection = {
  plan_id: "xtb-gfn2",
  source: "trajectory",
  source_run_id: trajectory.run_id,
  indices: [3, 1, 2]
}
```

- 须为当前已就绪的单体系 s1，非周期非生物普通分子或显式有限簇，原始输入和已保存的 xTB 任务、总电荷和单重态均须吻合。复用 `ensemble.prepare_xtb_frames(project, text=raw, source="trajectory", indices=...)`。全轨迹限 2–2000 帧、25 万个原子位置和 16 MiB，逐帧核对格式、元素与电子态说明。所选帧每帧 2–256 个原子，总计最多 1024 个位置，最小间距 0.50 Å。需人工核实原子身份、电子态和周期边界展开。仅用原始 XYZ，不读取对齐结果，不插值或优化。
- 预览含 `source_run_id`、`indices`、`available_count`、`frame_count`、`source_sha256`（原文）、`origin_sha256`（来源核对记录）、`sha256`（所选规范输入）和 `preview_frames`。将字符串数组按顺序无分隔拼接即为可下载的所选 XYZ，不含原始注释。无引擎时 `ready=false` 仍可预览和下载。原测量按所选顺序投影到 `selected_measurements`，每项含 `kind, atoms, elements, label, unit, series`。没有测量则为空数组，未定义的单元为 null。
- 复用 600 秒串行 xTB 作业。结果 `source=engine="xtb-batch"` 且 `batch_source="trajectory"`。由 `source_run_id` 回查原始导入记录。每项 `frames[].frame_index` 表示批内帧，`source_index` 表示原始帧，均从 1 开始。任一失败则保留逐帧状态和可核查数据，不给批次排序、相对能或最低点。
- ZIP 的 `results/<批次编号>/xtb-batch/` 内含 `input/snapshot.json`、`input/frames.xyz`、`records/frames.json`、`records/trajectory.json` 和 `records/trajectory-comparison.csv`。对照表每行对应一个批内帧，依次记录批次与原始运行编号、两套帧号、状态、总能 Eh、相对能 kJ/mol、最大原子力 Eh/bohr 和原有几何测量。列名结尾 A 表示 Å、deg 表示度，未定义留空。原文仍在来源记录的 `trajectory/trajectory.xyz`。`manifest.json` 用 `xtb_trajectory_batch_count` 统计此类批次。
- 报告和下游再次从已核对的原始轨迹重建所选输入，核对批次顺序、快照、逐帧计算、表格及记录。仅完整成功时可另行选择批次的 `frame_index` 预览松弛。解读只可独立预览和授权受控汇总，含方法、状态、帧数、电子能跨度、全批最大原子力、单位和限制。不含原文、逐帧数据、机构或个人信息、结构、测量、标识或论文证据。

## 0.9.0 · 多帧 XYZ 原子测量

`POST /api/projects/{pid}/trajectory` 沿用同源会话和 JSON 正文。先选择有对应结构的分析方案。仅接受非周期普通分子、团簇和非生物聚合物等结构的本地几何统计。不得用作晶胞最小镜像、宏观时间序列或电子结构计算。不向引擎、联网服务或 AI 发送坐标。原有 `xtb-alpb` 方案仍拒绝外部导入。

| 字段 | 含义 |
| --- | --- |
| `system_id` | 必需。当前所选方案中的已准备体系，例如 `s1` |
| `text` | 必需。完整 UTF-8 四列 XYZ 原文，Å，须先展开周期边界，2–2000 帧，不超过 16 MiB 和 25 万个原子位置。逐帧核对原子数与元素顺序 |
| `plan_id` | 新界面回传当前方案，失配返回 409。旧请求可省略 |
| `measurements` | 可选，省略或 `[]` 保持 0.8.1 的行为，显式 null 无效。最多 6 个对象，每项只允许 `atoms`，按帧内从 1 起的原子序号给出 2、3 或 4 个严格整数 |

同项不得重复原子，跨项不得重复相同顺序或整组反向的选择。非法输入返回 422，本次不保存部分结果。目录、命令、原子标签、单位、数值及图表均不能由客户端指定。使用已有的 `GET /api/bootstrap` 所返回的 `trajectory_example`，在水二聚体项目选 `pbe0-svp` 后，本地确认界面可按下例组装正文（`example` 指该示例对象）。不自动填入测量或发出请求。

```js
const body = {
  system_id: example.system_id,
  plan_id: "pbe0-svp",
  text: example.text,
  measurements: [{atoms: [1, 4]}, {atoms: [2, 1, 3]}, {atoms: [3, 1, 4, 5]}]
}
```

- 服务调用 `ensemble.analyze_trajectory(project, plan, out_dir, *, system_id="s1", text, measurements=None)`，保留现有结构统计和原文。非空选择用原始坐标测量，先于 Kabsch 对齐。距离按欧氏范数，夹角 ABC 的顶点为 B。有符号二面角 ABCD 的轴为 B→C，按右手规则从 BA 的垂直投影转至 CD 的垂直投影，范围 −180° 至 +180°，两端等价。退化阈值和图中断线规则见 [Ensemble](molweave/ensemble/README.md)。
- 成功返回更新后的项目。新增记录 `source` 和 `engine` 均为 `trajectory`。非空选择时多出 `trajectory_sha256`（原文 UTF-8 字节摘要）、`frame_count` 和按选择顺序排列的 `measurements`。每项保留 `atoms, elements, label, kind, unit, series, valid_count, undefined_count, minimum, maximum, mean`。`kind` 为 `distance`（Å）、`angle` 或 `dihedral`（°）。`series[0]` 对应第 1 帧，未定义为 null，始终保留帧位。仅距离与夹角的有效帧有等权范围与均值。二面角或全未定义项的三个汇总字段为 null。步骤完成不保证每项都有有效读数。
- 每次使用独立的 `results/<run_id>/trajectory/`。原文为 `trajectory.xyz`，新表为 `<system_id>-trajectory-measurements.csv`，列为 `frame,measurement,kind,atoms,elements,value,unit,defined`。先帧后项，二者均从 1 起，编号与元素各用空格分隔。未定义留空且 `defined=0`。每图最多 3 项，PNG 与 SVG 沿用表的文件名主体，第二图追加 `-2`。
- 导出先检查原始文件摘要，调用 `ensemble.measure_trajectory(project, plan, *, system_id, text, measurements)` 从原始坐标复算，核对摘要统计、所有读数和逐帧 CSV，并检查对应图件是否齐全，不一致返回 409。HTML 和 Markdown 列出所选原子、单位、有效及未定义帧数、读数和图，超过 12 帧时表内摘录首尾各 4 帧，CSV 及 JSON 始终包含全序列。`manifest.json` 的 `trajectory_count` 统计所有多帧导入记录，`trajectory_measurement_count` 汇总所选测量项数。旧记录没有测量字段，重开或导出时不推测历史选择。

## 0.8.1 · OpenAlex 单次授权

所有路径相对 `/api/projects/{pid}`，均用原同源 JSON POST 协议。保留 0.1–0.8.0 的项目、历史和匿名调用，不迁移旧项目。未选 OpenAlex 的操作不需要密钥。

| 本机预览 | 单次确认 | 允许使用 OpenAlex 密钥的来源 |
| --- | --- | --- |
| `/literature/preview` | `/literature` | `openalex`、`cnjournals`。两个入口共用上游，混选的其他请求仍独立 |
| `/literature/doi/preview` | `/literature/doi` | 仅 `source="openalex"` 的本批 DOI |
| `/curation/compare/preview` | `/curation/compare` | 固定双源中的 OpenAlex 一侧，Crossref 不带密钥 |

- 预览和确认的原有参数外，可提交严格布尔值 `use_openalex_key`，省略为 false。预览禁止提交 `openalex_api_key`，连 null 也不接收。预览顶层返回 `use_openalex_key`、按本次选择顺序列出的 `openalex_sources` 和访问提示。预览不联网，查询参数、URL 和 DOI 列表不含授权头。一次性预览绑定操作、项目、修订、方案、检索内容与访问方式。
- 确认须携带同一选择、`preview_id`、`consent:true`，普通检索同时要求 `online:true`。只在已预览自有密钥时填写 `openalex_api_key`。原值须为 8–256 个 ASCII 字符，完整匹配 `[A-Za-z0-9._~+/-]+={0,2}`。匿名模式兼容省略、null 或空串。参数不符返回 422，未授权返回 403，已消费或不匹配的预览返回 409。旧客户端只传 online 和 consent 的窄接口仍仅查询 Crossref。
- `literature.search_literature`、`literature.lookup_dois` 和 `cnjournals.search` 新增仅关键字参数 `openalex_api_key: str | None = None`。`literature.validate_openalex_key(value: str) -> None` 抛出固定格式的 ValueError。只在请求固定 HTTPS 主机 `api.openalex.org` 时按 [OpenAlex 认证说明](https://help.openalex.org/api/authentication/) 加入 `Authorization: Bearer` 头，不跟随重定向。其他入口、AI 和后续请求不得沿用。凭据不从环境读取，不在错误、历史、比对缓存、报告或导出中回显。工作台只保存公开的检索参数、题录和状态，不保存授权选择。
- 各来源状态保留在 `search_history[].providers[]`。OpenAlex 401/403 标为 `auth_error`，429 标为 `rate_limited`，可解析的 Retry-After 转为 `retry_after_seconds` 和带 UTC 时区的 `retry_at`。无可靠等待时间时仅提示稍后重试。双源对照沿用临时结果的 `warnings` 和 `source_status`。同上游被拒或限流后不再尝试该批余下请求，不切换凭据或代查其他入口。其他已授权来源可独立返回，文献核验与分区规则不变。

## 0.8.0 · 软件引用和 ALPB 介质对照

保留 0.1–0.7 的项目版本和已存计划。新安装包携带原始 LICENSE、NOTICE、README.md 和 CITATION.cff。导出旧项目时，`metadata/project.json.version` 仍取建项版本，`exported_by_version` 与软件署名取实际导出版本。

### 本机软件引文

- `GET /api/bootstrap` 在已有字段外返回 `software_citation`，包含 `version,zh,en,license_url,downloads`。后者将 `ris,enw,bib,cff` 分别映射到同源的 `GET /api/software/{ext}`。四个文件名依次为 `MolWeave.ris`、`MolWeave.enw`、`MolWeave.bib`、`CITATION.cff`，以 UTF-8 下载。不需建项，不读取用户资料，不接收文件路径或远端链接。
- `literature.software.credit_lines() -> dict[str,str]` 返回 zh/en 两行。`citation_files() -> dict[str,bytes]` 仅输出 RIS、ENW、BibTeX 三个固定文件。`attribution.software_files()` 合并根 CFF 的原始字节与 ATTRIBUTION.txt。CFF 按 [1.2.0 规范](https://github.com/citation-file-format/citation-file-format/blob/main/schema-guide.md#license-url) 使用集体作者 MolWeave contributors 和项目许可链接 `license-url`。不声明标准 SPDX 许可、日期或 DOI。
- 项目报告的 `software/` 包含以上五项，路径记录于 `manifest.json` 的 `software_citation_files`。即使没有选论文也提供。三个研究书目集合、参考文献计数、两种分区、AI 和用户核对记录均与软件署名分开，下载引文不能改变项目。

### 选择及授权

`chemistry.xtb_alpb_example()` 追加为第 15 个示例“聚醚锂与乙腈溶剂对照”。创建项目时传入示例的 name、direction、solvent 和 systems。选 `xtb-alpb` 后，准备好的项目仅生成 `inputs/xtb-alpb/s1-xtb-{gas,alpb}-job.json`，此时不调用解释器。启动配置沿用 `MOLWEAVE_XTB_PYTHON`。能力状态见 `capabilities["xtb-alpb"]`。无法启动时仍可生成和预览输入。

| 操作 | 参数与返回 |
| --- | --- |
| `GET /api/bootstrap` | `alpb_solvents` 与 `chemistry.alpb_solvents()` 返回一致的英文代码到中文名的映射。仅支持 water、acetonitrile、methanol、ethanol、acetone、dmso、thf、toluene。 |
| `POST /api/projects/{pid}/xtb/alpb/preview` | 以下 JSON 示例。返回预览与 `preview_id`。限与所选方案相符的小写英文代码。 |
| `POST /api/projects/{pid}/xtb/alpb/run` | 原参数加 `preview_id` 和布尔 `consent=true`，返回 Job。通过既有 `GET /api/jobs/{id}` 轮询，完成后重读项目。 |

```json
{"plan_id":"xtb-alpb","solvent":"acetonitrile"}
```

- 预览含 `plan_id,system_id,system_name,atom_count,charge,multiplicity,method,basis,solvent,solvent_zh,convention,purpose,assumptions,warnings,ready`，另有规范 XYZ 原文 `xyz`、其 UTF-8 摘要 `sha256`、用户 s1 输入原文摘要 `source_sha256`、两个复算文件摘要 `input_sha256.gas` 和 `input_sha256.alpb`。数值设置为 `media=["gas","alpb"],point_count=2,timeout=600,accuracy=0.1,max_iter=250,electronic_temperature_k=300`。两次自洽独立、串行且共用 600 秒。电子温度仅用于占据。
- 采用已有回环、同源与令牌校验。确认凭证绑定操作、项目、修订、方案、输入和设置，600 秒内一次有效，排队后复核。禁止从普通 `/run`、批次、轨迹、外来日志、松弛或频率入口复用配对、混传路径或更改几何。原始结构的 VMD 或 PyMOL 出图仍需独立授权。
- `chemistry.alpb_xtb_plan(project) -> dict` 重建并核对计划。唯一 engine 与 task 为 `xtb-alpb`，`solvent_model="ALPB"`，`convention="gsolv"`。一份已准备好的有限非周期 s1，2–256 个原子，闭壳层基态单重态，总电荷 −6 至 +6。两侧比较固定组成、电子态、原子顺序、原始坐标和取向下的模型总能。命名介质遵循 tblite 0.8.0 的等体积 gsolv 约定。不替换溶剂，不以气相回退。刚性旋转可能使 ALPB 数值略变，不自动旋转、平均或加算，不能赋予末位差异物理含义。

### 计算、结果与重启

- `compute.write_alpb_inputs(project,plan,out_dir)` 输出两个固定 job。`compute.run_xtb_alpb(project,plan,out_dir,*,timeout=600)` 输出 files、warnings 和有序的 gas、alpb 两个结果。每个单点 engine 为 `xtb`，`medium` 区分两侧，只有后者指定 solvent 和 convention。气相失败时保留第二侧未执行说明，不在失败侧填充测量值。
- `ensemble.compare_alpb(project,plan,out_dir,*,results)` 返回 files、warnings、figures 和一个结果。结果 `engine=source=plan_id="xtb-alpb"`，含 `gas,alpb` 各侧状态、energy_eh、max_force_eh_bohr、max_force_atom、atomic_charges_e、force_vectors_au。两侧成功时 `complete=true`，`delta_eh,delta_kj_mol` 为 ALPB 减气相。任一侧失败时 `status="failed",complete=false`，差值为 null，仅保存可核对的单点、两份 CSV 和诊断，无对照图。差值不代表实验自由能、溶解度、结合或反应机理。
- 每次保留独立 `results/{rid}/xtb-alpb/`。共同几何与预览快照存于 `input/{geometry.xyz,snapshot.json}`。快照附 plan、project_id、run_id、version、started_at，不保存授权。两侧在 `output/` 用 `s1-xtb-{gas,alpb}` 前缀保存复算参数、实际日志、原始数值和记录。比较表和逐原子表放在 `comparison/`，文件名为 `s1-xtb-alpb-{comparison,atoms}.csv`，成功时另有 PNG、SVG。原始记录和对照结果分别进入 `records/{points.json,comparison.json}`，`manifest.xtb_alpb_count` 统计所有配对含失败。
- 导出和解读前重读已登记文件、摘要及单点顺序。完整配对以 `compute.verify_xtb_alpb(project,plan,*,results,jobs,logs,raw_outputs)` 离线复核，最后三项为保留原换行的 UTF-8 字符串列表。重启后不要求引擎可用。只有两侧均成功并复核通过才接受 `/assistant/preview` 的 `plan_id,run_id,include_system=false`。单次独立同意后仅传送固定几何、有符号能差与单位、方法、介质、约定、状态和限制。排除个人输入、题录、逐原子数据、总能与文件信息。

## 0.7.0 · 刚性片段间距离序列和单刊精确检索

以下 POST 接口相对 `/api/projects/{pid}`。使用原有同源校验和会话令牌。预览仅在本机生成，执行时服务重新构造请求，凭证绑定项目、版本、方案与预览内容，600 秒内限用一次。后续计算、联网检索或解读需要各自预览并确认。旧项目、普通 XYZ 批次、RDKit 复算与国内目录入口保持原协议。

### 从显式分片生成 GFN2-xTB 批次

对 `/xtb/preview` 发送如下示例。不能混传 `text`、`indices`、`source_run_id`、路径或新的片段定义。

```json
{
  "plan_id": "xtb-gfn2",
  "source": "distance",
  "scan": {"anchor_a": 1, "anchor_b": 4, "start_angstrom": 2.6, "stop_angstrom": 3.8, "count": 7}
}
```

- 单份已准备的 s1 普通 XYZ，气相、非周期、非共价、闭壳层总单重态。原 `systems[0].fragments` 中两组非空、互斥、覆盖 1..N。锚原子用全局序号，A 属于第 1 组、B 属于第 2 组。固定第 1 组，第 2 组从原结构沿 A→B 单位向量平移目标距离与原锚距之差。每帧独立生成并检查几何。1 ≤ 起点 < 终点 ≤ 20 Å，等间距且含端点，步长至少 0.01 Å。3–8 帧、2–256 原子、总计不超过 1024 个原子位置，批次时限 600 秒。
- 预览在旧字段上增加 `scan,fragments,initial_distance_angstrom,distances_angstrom,preview_frames`。末两项分别为实测锚距数组与规范 XYZ 文本数组，顺序对应 `indices=[1..count]`。`source_sha256` 取原 XYZ，`sha256` 取全部规范帧串接后的 UTF-8 字节。向 `/xtb/run` 发送原请求并添加 `preview_id,consent:true`。排队后再次检查起点与生成帧。
- 归档 `results/{rid}/xtb-batch/` 包括 `input/{original.xyz,snapshot.json,frames.xyz}`、逐帧 `output/`、`records/{frames.json,distance.json}` 原始单点与比较记录及 `comparison/` 图表与 CSV。结果沿用 `engine=source="xtb-batch"`，增加 `batch_source="distance"`、`scan,initial_distance_angstrom,distances_angstrom,source_sha256` 和 `frames[i].distance_angstrom`。清单 `xtb_distance_count` 是 `xtb_batch_count` 中的距离批次数，包含失败记录。失败仅列可核实的单帧结果，无完整排名或曲线。
- 完整批次可按 `/xtb/relax/preview` 的 `source="batch"` 指定 `source_run_id,frame_index`，解除刚性与锚距限制。导出或复用前离线复核原结构、分片、参数、规范帧和计算记录。AI 预览仅可接收已核查的完整成功摘要，禁传体系信息、锚点、距离列表、逐帧信息和文献。采样点不构成反应路径，不能据此断定平衡距离、势垒、结合能或自由能。

### 可选单刊 ISSN

`/literature/preview` 与 `/literature` 的可选字段 `journal_issn` 为一个刊号，接受 ASCII 8 位或带短横的 4-4 格式，末位可用 X 或 x。校验位必须正确，拒绝全零和空字符串。0.7 的 `crossref`、`doaj` 从 0.35 起也可与通用 `openalex` 组合。预览如 `{"plan_id":"xtb-gfn2","sources":["crossref","doaj"],"terms":["hydrogen bond"],"journal_issn":"24701343","page":2,"limit":5}`。服务规范化为 `2470-1343`，不改写关键词。不兼容来源须用户重选，不能自动删除、切源或降级为全文检索。

- 规范号进入预览、各项 `queries` 及一次凭证。Crossref 在原 `filter` 增加 `issn:2470-1343`，DOAJ 在原查询前增加 `bibjson.journal.issns:"2470-1343" AND `。日期、上限和页码沿用 0.6。发送预览中核对过的词和条件，附 `preview_id,online:true,consent:true`。不自动续页。
- 只接受原始题录真实列出该号的结果，不从查询条件回填文章 ISSN。保留各版本刊号及来源。缺失、冲突、无效或未命中时计入 `providers[].rejected_issn`。限定查询在 `search_history`、来源记录、普通书目和报告中保留检索出处，恢复条件不恢复授权。无此字段的历史记录按未限定处理。文章来源、国内归属、SCIE、JCR 和中科院分区分别核对。

## 0.6.0 · 精细松弛和指定页检索

以下接口相对 `/api/projects/{pid}`，沿用同源 POST、会话令牌及预览凭证。每次运行或联网都需要独立预览和确认。修改请求参数、项目版本或方案会使原预览失效。默认离线。

### 松弛参数和来源

`/xtb/relax/preview` 接收 `{plan_id,source,source_run_id?,frame_index?,precision?,max_steps?}`。两档均为有限气相、非周期、闭壳层单重态，所有原子可移动。核对电子收敛与最大原子力向量模长。精细档还须通过谐振核验的模型准入。实际力阈值、电子精度、可用次数、时限和起点坐标均由服务确定。

| precision | 原子数 | max_steps | accuracy | force_threshold_eh_bohr | max_evaluations |
| --- | --- | --- | --- | --- | --- |
| `standard`（缺省） | 2–96 | 1–120，默认 80 | 0.1 | 0.0005 | 2 × 步数上限 + 1，最多 241 |
| `tight` | 2–32 | 1–240，默认 200 | 0.0001 | 0.00001 | 2 × 步数上限 + 1，最多 481 |

- 原 `source="structure"`、`"batch"` 的归属和选帧规则沿用 0.4，两者都支持选档。位移草稿独立创建项目、选定 `xtb-gfn2` 后，以 `structure` 起步。
- `source="relaxed"` 仅允许 `precision="tight"`。必填 `source_run_id` 指向本项目、当前主方案的一次成功标准松弛，不传帧号。仅追溯一层松弛。若原任务从批次起步，继续复核该批次及原始输入。拒绝嵌套续算、其他结果、未达到标准阈值的末点及来源缺失。父记录及其快照须分别通过来源限制，再校验原始请求、计划、坐标、摘要、日志、梯度及终止状态。0.4 和 0.5 记录无新字段，完整校验旧数值后按标准处理，不以实际受力大小推断档位。
- 预览增加 `precision,accuracy`。续算的 `sha256` 和 `source_sha256` 等于标准末态 `relaxed_sha256`，`source_index,frame_index` 均为空。时限固定 600 秒。原请求加 `preview_id,consent:true` 提交到 `/xtb/relax/run`，返回独立 Job。重新计算起点处的能量和梯度，能量差以本次起点为参照。禁止继承旧授权。
- `chemistry.relax_xtb_plan(project, *, precision="standard")` 生成子计划。`ensemble.prepare_relaxation` 的 `relaxed` 参数只接受已验真父记录，同时用 `text` 传其末态。`compute.run_xtb_relaxation` 增加同名精度参数，服务显式传步数、评估次数和超时。新快照含版本，结果与原始记录含档位及 accuracy，保留 `start_source,source_run_id` 和输入摘要。电子或几何未收敛时没有可复用末态。
- 两档成功结果均可按 0.5 协议另行核验频率。预览、结果和所选振型元数据增加 `source_precision,source_force_threshold_eh_bohr`。频率计算仍以 accuracy = 0.0001 和独立中心上限 0.0005 Eh/bohr 复核。AI 解读只允许已复核的汇总字段。导出重新验证成功任务。清单的 `xtb_tight_count` 包括全部精细任务，`xtb_refinement_count` 仅计从标准末态续算的任务，两者均计入失败。

### 检索与复用

`/literature/preview`、`/literature` 沿用可编辑关键词检索，另接收整数 `page`（1–10，省略为 1）。整数 `limit`（1–50，默认 15）按每源每页计。第 2 页起，Crossref 和国内 Crossref 入口传 `offset=(page-1)*limit`，OpenAlex、DOAJ 和对应国内入口传 `page`。不抓前页。工作台的 Europe PMC 仅支持首页，混选时高于第一页返回 422，须手动改选后重新预览。DOI 查询、本机导入和内置推荐不接受页码。

预览含 `page,limit,queries` 及每个请求的目的地和参数。联网凭证绑定页码、来源、检索词、日期、上限和完整请求。每次只授权该页，不在失败时补抓或更换来源。复用同方案的 `search_history` 仅在本机填入已保存的完整条件，旧记录无页码按 1，缺其他必要条件不可直接复用。禁用历史 URL、凭证及自动联网。新在线记录含 `plan_id,page,limit,returned,added,total,providers,warnings`，保留跨页来源，重复出现不提高核验等级。增量为零时区分已合并和无可加入题录。报告列页码和上限，原始参数及来源状态见 `metadata/searches.json`。

## 0.5.0 · 松弛后频率核验、方案保护与 DOAJ

以下路径相对 `/api/projects/{pid}`，均为同源 POST 请求。预览在本机完成。预览凭证一次有效，最长十分钟，绑定用途、项目、保存版本、已选方案和实际参数。计算、联网与仅生成草稿的授权分别处理。不得上传路径、命令行、任意振型或替代末态。

### 从已收敛的有限气相分子或团簇核验局部曲率

当前方案必须是 `xtb-gfn2` 或 `rdkit-conformers`。唯一来源是用户指定的本机 `xtb-relax` 成功记录，包含电子与几何双收敛、经核验的初始结构、来源批次（如有）、完整梯度日志与末态 XYZ。可读 0.4.0 存档。限制为单体系 s1、2–32 个支持的原子、非周期、气相、闭壳层基态单重态。每次请求重新校验所属项目、当前方案与实际文件。

| 请求 | 输入与输出 |
| --- | --- |
| `/xtb/frequencies/preview` | `{plan_id,source_run_id}` 指向松弛记录。返回 `preview_id,ready,source_run_id,system_id,system_name,xyz,sha256,atom_count,charge,multiplicity,method,basis,purpose,assumptions,warnings,steps_angstrom,max_evaluations,timeout,max_force_eh_bohr,force_threshold_eh_bohr`，包含原松弛末态最大力。 |
| `/xtb/frequencies/run` | 原请求加 `preview_id,consent:true`，返回 Job。排队后重核。只启动内置独立 worker，通过已配置的 tblite 0.8.0 计算。 |
| `/xtb/frequencies/mode` | `{plan_id,run_id,mode_index}` 指向成功频率核验及从 1 起的振型编号。返回 `mode_index,frequency_cm1,check_frequency_cm1,delta_cm1,uncertain,xyz,trajectory_xyz,image_base64,caption,analysis,warnings`。PNG 是纯 base64，XYZ 是 21 帧位移示意。 |
| `/xtb/frequencies/download` | 同上。只返回所选模式的 ZIP，包含 `mode.json,geometry.xyz,mode.xyz,mode.vmd`、图文、方向表、许可与校验表。 |
| `/xtb/frequencies/displace/preview` | 同一振型请求加整数 `sign` 为 1 或 −1。返回模式、相位、最大位移 0.1 Å、`xyz,sha256,geometry_sha256,charge,multiplicity,warnings,preview_id`。 |
| `/xtb/frequencies/displace` | 同一方向请求加 `preview_id,confirmed:true`，返回已核对的位移和 `system_name,project`。project 是待编辑的 NewProject，不自动新建、覆盖、松弛或授权。 |

- `chemistry.frequency_xtb_plan(project)` 生成独立子步骤 `xtb-frequencies`。中心最大原子力上限 0.0005 Eh/bohr。以 ±0.005 和 ±0.010 Å 作两组中心差分。一次中心评估加 12N 次位移，共 25–385 次，600 秒。天然元素标准原子量，投影 5 或 6 个刚体自由度。退化、近线性难以区分、力超限或未完整通过时不发布频率表。简并或换序时不能假设相同序号对应同一运动。
- `compute.run_xtb_frequencies(project,plan,out_dir,*,xyz,max_evaluations,timeout=600)` 返回标准产物及原始结果。成功时 `modes` 按有符号波数升序排列，每项含 `index,frequency_cm1,check_frequency_cm1,delta_cm1,uncertain,displacements`。负值代表虚频。方向为质量反加权的笛卡尔 Nx3 向量，最大原子模长为 1。主值绝对值小于 100 cm⁻¹ 计低频。任一步长低频、两值异号或含零、绝对差超过 max(5 cm⁻¹, 主值绝对值的 1%) 均标记待复核。
- `ensemble.summarize_frequencies(project,plan,out_dir,*,xyz,result)` 产生摘要、CSV、图和警告。工作台追加 `engine=source=calculation_plan_id="xtb-frequencies"`，保留主方案及之前所有结果。摘要保留波数和差值，省略逐原子方向，增加 `source_run_id,source_max_force_eh_bohr,mode_count,negative_count,low_count,uncertain_count`。失败时各计数为空，`modes=[]`。可用 `render_frequency_mode(...,mode_index=...)` 与 `displace_frequency_mode(project,plan,*,xyz,result,mode_index,sign)` 生成只读产物。
- 每次归档到 `results/<run_id>/xtb-frequencies/` 下的 `input/geometry.xyz`、`input/snapshot.json`、`output/`、`records/frequencies.json` 和 `analysis/`。成功时包含原始梯度、双步长 Hessian、`modes.csv` 和 `mode-vectors.csv`。主 ZIP 的 manifest 增加 `xtb_frequencies_count`。复查和成功记录导出时由 `compute.verify_xtb_relaxation` 与 `compute.verify_xtb_frequencies` 重放存档，不启动外部引擎。
- AI 结果预览和发送前分别重核。仅限 `include_system=false`，只传经验证的计数、中心最大原子力和固定方法与局限。不带入逐模波数、原子、向量、标识、路径、猜测或文献。频率、振型和位移均不自动解释为极小值、过渡态、反应路径、速率、自由能或光谱强度。

### 保护已有选择

- `/select/preview {plan_id}` 以目标方案返回 `plan_id,current_plan_id,requires_confirmation,counts,warnings,preview_id`。计数包括 `results,files,selected_literature,selected_bibliography,searches,reviews,curated`，files 不含结构原件。确认重置之前无写入。
- `/select {plan_id}` 初选或重复选择当前方案无需凭证。切换方案如已有计算、结果文件、文献勾选、检索导入或核对记录，必须加 `preview_id,confirmed:true`。缺少预览返回 409，未确认返回 403。切换重置结果、检索、核对和勾选，保留项目分区表与按方案独立的普通副本。
- `/fork {plan_id}` 返回 `plan_id,project,warnings`。只读 NewProject 草稿含名称、原始体系输入、研究方向和溶剂。用户核对后通过 `POST /api/projects` 创建独立项目，重新确认目标方案。无笔记、题录、授权、核验、分区或结果迁移。

### DOAJ 来源与国内期刊目录

可选 sources 扩展至 1–7 个，新增 `doaj` 和 `cn_doaj`。默认仍为 Crossref 和 Europe PMC。两入口共用 DOAJ 文章端点、请求预算与去重归属，仅按用户选择与精确预览发送。保留独立 `sources,source_records` 与共用 `upstreams`。不会因为重复、开放获取或目录命中自动核准分区、SCIE、作者、研究质量或原文方法。

国内目录在 `/api/bootstrap` 的 cnjournals 中提供 `aliases,issns,languages` 以供本机过滤。期刊语种与文章语种分别保存。国内 `cnjournals.preview_doaj(terms,date_from,date_to,limit)` 和 `search_doaj` 按真实 ISSN 限定，结果在本机再核实刊名、日期和目录匹配。通用与国内接口均沿用 `/literature/preview` 和 `/literature` 的独立确认。普通题录与严格证据继续分别选择和导出。

## 0.4.0 · 局部松弛与普通书目

路径相对 `/api/projects/{pid}`，本节均用 POST。沿用同源、令牌与当前方案校验。每次预览只在本机核对数据，返回的 `preview_id` 绑定用途、项目、版本、方案和预览内容，十分钟一次有效。确认时重验。修改输入、切换项目或保存后须重新预览。计算和联网分别要求 `consent=true`，普通书目本机写入使用 `confirmed=true`。不接受程序、目录、任意 URL 或用户回传的计算记录作为来源。

### GFN2-xTB 气相局部几何松弛

| 请求 | 输入和行为 |
| --- | --- |
| `/xtb/relax/preview` | `{plan_id,source:"structure",max_steps:80}` 从已准备的 xtb-gfn2 单体系起步。若 `source:"batch"`，另须 `source_run_id,frame_index`，从当前方案完整成功的 xTB 批次取指定帧，帧号从 1 开始，不能与原代表构象序号混用。 |
| `/xtb/relax/run` | 原参数加 `preview_id,consent`，返回 Job。拒绝改动的来源、重复授权和引擎未就绪。 |
| `/xtb/relax/structure` | `{plan_id,run_id}`，仅已核验收敛结果返回 `{xyz,sha256,charge,multiplicity,system_name,warnings,project}`。project 为 NewProject 草稿，核对后另行创建，不覆盖原项目。 |

1. `chemistry.relax_xtb_plan(project)` 给出独立子方案，`ensemble.prepare_relaxation(project, *, source, batch, text, frame_index)` 校验起点。限 2–96 个原子、有限气相分子或簇、闭壳层单重态。前端只传来源标识。服务复核批次快照、帧表、原始 XYZ 或 RDKit 代表构象文件和摘要。
2. 预览含 `ready,plan_id,source,source_run_id,source_index,frame_index,system_id,system_name,atom_count,charge,multiplicity,xyz,sha256,source_sha256,method,basis,purpose,assumptions,warnings,max_steps,max_evaluations,timeout,force_threshold_eh_bohr`。最大接受步数 1–120，默认 80，评估上限 `2 * max_steps + 1`，包含初始点和回溯试探，时限 600 秒。
3. `results` 追加 `engine=source=calculation_plan_id="xtb-relax"`，保留原 plan_id。电子自洽成功且最大原子力模长 ≤ 0.0005 Eh/bohr 才能报告几何收敛。分别给出 `electronic_converged,geometry_converged,termination,steps,evaluations`，可用时给出 `initial_energy_eh,final_energy_eh,delta_kj_mol,max_force_eh_bohr,history`。终止原因包括 converged、step_limit、evaluation_limit、timeout、electronic_failure 和 failed。未收敛不解读为终态，不推断极小值。
4. `results/<run_id>/xtb-relax/` 保存 `input/start.xyz` 与 `input/snapshot.json`、引擎输入和逐行输出、`records/relaxation.json`、可用的 `analysis/trajectory.xyz` 与 `trajectory.csv` 及图。仅成功有 `analysis/relaxed.xyz` 和对应摘要，有可用未收敛点时另存诊断用 last.xyz。manifest 记录 xtb_relax_count。详见[计算](molweave/compute/README.md)和[轨迹](molweave/ensemble/README.md)。
5. `/assistant/preview` 与 `/assistant` 对此类 run_id 均重新校验归档和数值，要求 `include_system=false`。发送范围限方法、单位、局限和已核物理量摘要，不带原项目资料、坐标、轨迹、日志、标识符或其他步骤的证据。仍须独立预览和授权。

### DOI 查找、校补与复用

`/literature/doi/preview` 和 `/literature/doi` 新增可选 `source`，默认 crossref，可指定 openalex，每次 1–8 个 DOI。来源变动后重新授权。保留可用的 `source_records` 和 `metadata_differences`。双源对照是另一项逐条操作，不自动补全或重排作者。

| 请求 | 输入和行为 |
| --- | --- |
| `/curation/compare/preview` | `{plan_id,reference_id}`，只允许本方案可校补且有 DOI 的未核候选。返回 DOI、两个来源、查询目标和提示。 |
| `/curation/compare` | 原参数加 `preview_id,consent`，只发该 DOI。返回 `comparison_id,original,options,differences,warnings,compared_at,source_status`。各 option 分列 source、record 或 null、warning。结果暂存内存十分钟，绑定原条目和项目版本。 |
| `/curation/preview` | `{plan_id,fields,basis,reference_id?,comparison_id?}`，无 reference_id 为手工新增，有则校补指定候选。comparison_id 可选，仅用于附带本次真实对照。返回 `record,warnings,preview_id`。 |
| `/curation/save` | 原参数加 `preview_id,confirmed`。保留原题录和原始字段，新增独立普通副本。 |
| `/curation/remove` | `{plan_id,reference_id,confirmed}`，仅撤回当前普通副本及其勾选。 |
| `/curation/reuse/list` | `{plan_id,source_project_id}`，从另一项目当前方案只读列出 `records,warnings`，仅返回可安全复用的普通题录。 |
| `/curation/reuse/preview` | 上述参数加 `ids`，限列表中 1–50 个不重复的 bib- 标识，返回所选副本及预览凭证。 |
| `/curation/reuse` | 同一选择加 `preview_id,confirmed`，重读核对后保存，不写原项目。 |

- fields 必填 `title,authors,journal,date`，作者按原文顺序逐人列出。日期精度为年、月或日。另可提供 `doi,volume,issue,pages,article_number,issn,document_type,language,keywords,classifications`。basis 写明核对依据，禁止代填核验等级。遇重复、原件变化或过期时拒写。
- 写入返回更新后的项目。新增 `curated` 中的副本独立标识为 bib- 加 20 个十六进制字符，`curation.kind` 为 manual、corrected 或 reused。每方案上限 500 条且 12 MiB。切换方案时内部按方案保留普通副本，其他方案内容不进入当前响应与导出。旧项目缺字段视为空。
- 复用只复制公开题录、来源、关键词和分类，不复制原项目名称、标识、路径、个人说明、分区、对照附件或核验结论。校补取消原候选在普通选集的勾选，副本需另行通过 `/bibliography` 选择。仅选中的副本及其核对依据进入报告和 `bibliography/records.json`。正式参考文献、待核候选和普通书目继续分开，不提升证据等级。

## 0.3.0 · 多构型、文献和结果解读

下表路径均相对 `/api/projects/{pid}`。沿用 0.2 的同源与令牌要求。除查询状态外均用 POST。预览只在本机生成，没有计算、联网或改写项目。执行凭证绑定入口、项目、当前方案、最近保存时间和实际预览内容，10 分钟有效且只能消费一次。各类授权不可互换。确认失败或修改输入请重新预览。

| 路径 | 请求与返回 |
| --- | --- |
| `/xtb/preview` | `{plan_id:"xtb-gfn2",source:"xyz",text}` 或 `{plan_id:"rdkit-conformers",source:"rdkit",source_run_id,indices?}` → BatchPreview |
| `/xtb/run` | 原请求原值加 `preview_id,consent:true` → Job。用 `GET /api/jobs/{id}` 查询，终态均应重新加载项目 |
| `/literature/doi/preview` | `{plan_id,dois}` → 规范去重后的 dois、sources、queries、warnings、preview_id |
| `/literature/doi` | `{plan_id,dois,preview_id,consent:true}`，dois 取预览返回值 → Project。只查 Crossref 的 DOI 端点 |
| `/assistant/preview` | 原字段加可选 `run_id`。实算模式另返回 `mode:"result",run_id,result_summary` 与确切的 messages |
| `/assistant` | 原请求加相同的 `run_id` 并使用该次预览的凭证，单次确认后返回解读。服务端剥离绑定编号，不把编号作为消息发送 |

### 多帧单点协议

`GET /api/bootstrap` 返回 `xtb_batch_example` 字符串。用“二甘醇二甲醚与锂离子”创建项目，选择 `xtb-gfn2`，将字符串原样用于 `text`。丁烷示例选 `rdkit-conformers`，在本机 RDKit 任务结束后使用其结果的 12 位十六进制 `run_id` 作为 `source_run_id`，例如 `indices:[2,1]`。后台只从该轮登记的 `s1-conformers.xyz` 读取坐标并验证文件摘要、归属和代表数。旧记录回读 values 中的“代表构象数”。部分采样只允许复算已保留且可核对的代表。

1. `chemistry.batch_xtb_plan(project) -> dict` 复核单个 s1 非周期体系，生成 GFN2-xTB 气相固定几何子计划，不切换原方案。仅限显式电荷、单重态及已准备的合格结构。
2. `ensemble.prepare_xtb_frames(project, *, text, source="xyz", indices=None) -> dict` 产生规范的 frames、indices、frame_count、available_count、atom_count 和 warnings。输入普通 XYZ 限 100 万字符、2–8 帧、每帧 2–256 原子，合计最多 1024 个原子位置。坐标使用 Å，元素序列必须和 s1 相同。RDKit 代表序号从 1 开始，按请求顺序选择 2–8 个不同序号，省略时取预算内前几项。相同元素的身份须人工检查。
3. 预览省略 frames，另含 plan_id、source、source_run_id、system_id、system_name、method、basis、purpose、assumptions、total_atoms、charge、multiplicity、timeout、ready、sha256、source_sha256 和 preview_id。SHA-256 分别绑定规范帧串和原始来源。ready 仅说明已配置程序。无引擎可预览，运行时拒绝。
4. `compute.run_xtb_batch(project, plan, out_dir, *, frames, timeout=600) -> dict` 对每帧再校验，按序隔离执行，共用计算时限。每帧返回带 frame_index 的单点结果，失败保留原因。任务排队期间持有项目写锁。
5. `ensemble.compare_xtb(project, plan, out_dir, *, frames, results, indices, source) -> dict` 核对实际单点和原帧，生成表图与一条汇总结果。每帧含 frame_index、source_index、status、energy_eh、relative_kj_mol、max_force_eh_bohr。仅全部成功时给出本批最低帧与相对能。任一帧不可用则 Job 和汇总均标 failed，完整保留可用的单帧数据。
6. 项目追加 `engine=source="xtb-batch"` 的结果。plan_id 保留原选择，calculation_plan_id 为 xtb-gfn2，另存 batch_source、source_run_id、indices、input_sha256、complete、frame_count、success_count、lowest_frame、spread_kj_mol 和 frames。原始 RDKit 结果及其文献保留且分开解释。单帧仍使用既有 `/run`。

项目与报告中每批使用独立 `results/{run_id}/xtb-batch/`。input/ 内 snapshot.json 含 run_id、started_at、preview（无凭证）、plan，frames.xyz 为实际计算几何，仅上传方式有 original.xyz。output/ 保存逐帧计算产物。records/frames.json 保存逐帧完整记录。comparison/ 含 CSV，全批成功时另有比较图、最低能输入 XYZ、正交视图与测量表。manifest.json 另含 xtb_batch_count 与 xtb_frame_count。

### 检索入口与解读权限

- 在线检索 sources 可从 crossref、europe_pmc、openalex、cnjournals、cn_crossref 中选 1–5 个。默认仍为前两个。国内入口分别限定 OpenAlex 和 Crossref 的 ISSN。整行刊名或 ISSN 作为 terms 的一项。`cnjournals.preview_crossref(terms,date_from,date_to,limit)` 与 `search_crossref` 分别负责本机预览和限定查询。不得自动切换入口，多入口记录同一上游时保留溯源。
- `literature.preview_dois(dois)` 校验 1–8 个 DOI 或规范链接。`literature.lookup_dois(project, plan, *, dois, online=False, as_of=None)` 只在明确授权后传 online=True。历史类型 kind=doi，保留规范 dois、queries、providers 与空 terms。补录不限年份，候选和普通书目均不能绕过正式核验。
- `assistant.preview(project, plan, *, include_system=False, run_id=None)` 无编号时解读方案。有编号时要求是当前方案的一条可复核的成功本机 xtb、xtb-batch 或 pyscf 记录。仅从受控字段构建结果摘要，批次必须完整。RDKit 复算不套用原方案文献。确切数字由服务依据本机记录提供，模型只作定性解读。不能改写结果、触发工具、增加证据或保存凭据。
- 可选 xTB 安装助手由用户在便携目录单独启动，下载、安装和启用步骤见 README。没有 Web 安装、任意解释器或文件路径接口。自有解释器通过本机环境变量配置。

## 0.2.0 · 本机接口与授权

所有网络和外部计算默认关闭。仅在回环地址使用，POST 请求必须通过会话令牌和来源核验。浏览器应使用同源请求，向本机 API 提交 `X-MolWeave-Token` 及 JSON（仅四点 ZIP 核验使用二进制正文），不能发送空来源 `Origin: null`。下表路径均相对 `/api/projects/{pid}`。所有选择、检索、导入和执行操作限当前方案，切换方案会重置关联数据。

| 操作 | 请求与返回 |
| --- | --- |
| GET /api/bootstrap（绝对路径） | 另含 `capabilities.xtb`、`assistant`、国内期刊目录 `cnjournals` 和 `attribution`。软件来源与许可可从根路径 `/notice`、`/license` 读取纯文本 |
| POST /literature/preview | `{plan_id,terms?,sources?,date_from?,date_to?,limit?}` → 本地建议词、实际检索式、日期和 `preview_id` |
| POST /literature | 传回 `plan_id`、`terms`、`sources`、`date_from`、`date_to`、`limit`、`preview_id` 和 `online:true, consent:true` → 更新后的 Project |
| POST /literature/import | `{plan_id,text,source?,format?}` → Project。仅接收本机解码后的题录文本 |
| POST /bibliography | `{plan_id,ids}` → Project。保存普通书目，空数组清空。最多 5000 条，不能重复 |
| GET /bibliography.ris 或 .enw | 仅导出 `selected_bibliography_ids` 对应的有效普通书目 |
| GET /candidates.csv、.ris 或 .enw | CSV 为当前全部待核实记录，另两种仅为可导出的待核实候选 |
| POST /assistant/preview | `{plan_id,include_system:false}` → provider、endpoint、model、local、messages、options、evidence_ids、warnings 和 preview_id |
| POST /assistant | `{plan_id,include_system,preview_id,consent:true,api_key?}` → explanation、terms、warnings 和可选 evidence_ids。密钥仅限本次 |
| POST /run | `{plan_id:"xtb-gfn2",engine:"xtb",consent:true}` → 原有 Job，仍由 `GET /api/jobs/{id}` 查询 |

检索和模型解读分别绑定当前项目、方案、版本与预览内容，预览凭证仅在当前服务进程内有效 10 分钟。执行时重新生成并核对实际请求，每个凭证只允许提交一次。无授权返回 403，过期或内容变化返回 409，参数错误返回 422。请求失败也需重新预览和明确确认。旧版只含 `online:true, consent:true` 的兼容请求限原有 Crossref 受控词单源。新客户端使用完整预览协议。

### 文献来源、追溯与导出

- `literature.preview_search(project,plan,*,terms=None,sources=None,date_from=None,date_to=None,limit=15,as_of=None)` 无网络请求。terms 为 1 至 12 个词，每项 1 至 96 字符。sources 从 crossref、europe_pmc、openalex、cnjournals 中不重复地选择，默认前两个。日期为 YYYY-MM-DD，默认近两年，全部年份起点 1000-01-01。每来源最多 1 至 50 条。
- `literature.search_literature(project,plan,*,online=False,as_of=None,terms=None,sources=None,date_from=None,date_to=None,limit=15)` 返回带 warnings 和 search_info 的列表。国内期刊通过 `cnjournals.catalog()` 提供离线目录，`cnjournals.preview(terms,date_from,date_to,limit)` 构造查询，`cnjournals.search(terms,date_from,date_to,limit)` 限定期刊范围。国内专查与 OpenAlex 通用检索使用同一元数据服务。
- `bibliography.parse(text,*,source="auto",format="auto")` 返回 records、warnings、format、source。source 支持 auto、cnki、wanfang、vip、import，format 支持 auto、ris、endnote、noteexpress、refworks、bibtex。每次最多 200 万字符或 500 条。原始题录核心字段为 title、authors、journal、year，另可有 date、doi、issns、language、country、domestic、document_type、source_url 和 source_id。来源链接均是数据。
- `literature.normalize_references(records,plan,*,source,rankings=None,as_of=None)` 规范化本地记录。`literature.merge_references(refs)` 合并同一方案中的重复题录，`apply_rankings` 重算独立的分区与核验资格。DOI 优先。无 DOI 时谨慎匹配题名、作者、载体和年份，不合并不同 DOI。来源变更影响题录时撤销失效的原文核对。记录保留 sources、source_records、searched_at、search_terms、candidate_exportable、bibliography_exportable。国内数据库标识不能推断期刊国别。
- Project.search_history 按追加顺序记录 kind（online 或 import）、time、terms、sources、queries、added、total、returned、providers 与 warnings。检索含日期和 limit，导入含 format。保存标准化题录和查询记录，不保留上传的书目原文件。
- 使用 `export_endnote`、`export_bibliography`、`export_candidates` 三个独立函数输出，各接受 `(references,out_dir)`。正式引用限所选近两年、SCIE、已核实及对应 JCR Q1/Q2 或中科院大类 1/2 的条目。普通阅读清单可包括历史、低分区、无分区、无 DOI 记录。报告 ZIP 分别使用 references/、bibliography/、candidates/，后者仅有 CSV 和 JSON。另存 metadata/searches.json、LICENSE、NOTICE 和含 attribution 的 manifest.json。

### 独立模型解读

`assistant.capabilities()` 仅在本机读取配置。无自定义设置时提供 DeepSeek 官方 deepseek-flash 单次密钥入口。自定义兼容服务须同时明确配置 MOLWEAVE_AI_BASE_URL 与 MOLWEAVE_AI_MODEL，按需配置 MOLWEAVE_AI_API_KEY。目标只支持 HTTPS 或本机 HTTP。配置不完整时不回退至官方入口。

`assistant.preview(project,plan,*,include_system=False)` 仅取方案和核验过的内置证据摘要。附带体系名称与方向是独立选项。禁止附加原始结构、分区表、用户题录或日志。经用户本次授权后，`assistant.advise(preview,*,api_key=None,timeout=45)` 验证结构化回复并限制证据 ID 来自预览。拒绝工具调用，建议词不自动触发检索。凭据与回复不写项目、报告或日志。

### GFN2-xTB 示例

载入“二甘醇二甲醚与锂离子”，创建项目，选择 `xtb-gfn2`。`chemistry.xtb_ready(project)` 判断电子态、元素、规模及固定几何等条件。就绪时 `compute.write_xtb_inputs(project,plan,out_dir)` 生成 XYZ、JSON 和说明，不启动模拟器。设置独立 tblite 0.8.0 环境的 MOLWEAVE_XTB_PYTHON，授权后调用 `compute.run_calculation(project,plan,out_dir,engine="xtb",inputs=[],timeout=300)`。

结果含 energy_eh、gradient_eh_bohr、force_vectors_au、atomic_charges_e、可选 fragment_charges_e、收敛记录和逐原子表。24 原子示例为 +1 单重态，力与梯度互为相反数。没有参照时不产生结合能。图文和原始文件沿用原报告协议。

---

# MW-001 共享契约 v1 · 机理谱 MolWeave

本文件即并行开发基线。Python 3.11/3.12，UTF-8，标准 JSON（不含 NaN/Infinity），以 Å 为坐标单位。各岗只写自己的目录、tests/同名目录及 .local/岗位名/。请直接在对应包 __init__.py 导出下列函数。必需参数按下列顺序位置传递，可选参数以关键字传递。跨包仅通过本契约衔接，不依赖其他岗的内部实现。输入只读，返回新对象。用户输入错误抛 ValueError(中文提示)，不可用能力抛 RuntimeError(中文提示)，可恢复的问题用 warnings: list[str]。不在 import 时运行任务。只有 Lead 操作 Git。共用 .venv/bin/python，Lead 安装 rdkit/numpy/pillow/pytest/ruff/fastapi/uvicorn/httpx，别的依赖请写本模块 requirements.txt，可在 .local/岗位名/ 单独建环境；PySCF 由计算岗自建 .local/compute/ 环境并说明接入方式。

## 项目 Project

```json
{"id":"32位小写hex","name":"水二聚体","direction":"氢键结合能及几何频率","solvent":"","systems":[{"id":"s1","name":"二聚体","role":"complex","format":"xyz","text":"6\nwater dimer\nO 0 0 0\nH 0.9572 0 0\nH -0.239 0.927 0\nO 2.9 0 0\nH 3.486 0.757 0\nH 3.486 -0.757 0","charge":0,"multiplicity":1,"fragments":[[1,2,3],[4,5,6]]}],"structures":[],"plans":[],"selected_plan_id":null,"literature":[],"selected_literature_ids":[],"results":[],"figures":[],"files":[],"warnings":[]}
```

- systems 由用户提供，1–8 个，Lead 赋 id=s1,s2…，format=xyz|smiles，role=primary|complex|fragment|reactant|product|ts|reference。fragments 可省略，若提供为原子序号的分组，1 起算。direction 自由文本，solvent 可为空。仅普通非生物小分子和材料物化，默认离线。无额外授权不得联网或执行外部程序。
- structures 与 systems 按顺序一一对应。Structure = {id,name,role,charge,multiplicity,fragments,xyz,atoms:[{element:"O",x:0.0,y:0.0,z:0.0}],bonds:[[1,2,1.0]],formula:"H2O",warnings:[]}；id 等于 system.id，bonds 原子序号也从 1 起算，无 fragments 用 []。SMILES 生成初猜须标明来源和局限。
- 文件写入 Lead 提供的独立、已创建的 out_dir: pathlib.Path，文件路径均为相对此目录的 POSIX 串，禁止绝对路径、..、符号链接。File = {path:"s1.xyz",label:"二聚体坐标",kind:"xyz",system_id:"s1"}，system_id 可省。Lead 复制并加前缀、id、url。每个子模块的输出字典可增加字段，必需字段保持兼容。

## 结构与图像岗 · molweave/visual/

- prepare_structure(system: dict) -> dict 返回 Structure。严格校验 XYZ、SMILES，限制大小，电荷/自旋校验。勿静默改 XYZ，禁止受控范围外工作流。
- render_structure(structure: dict, out_dir: Path) -> dict 返回 {"files":[File],"figures":[Figure],"warnings":[]}。至少 XYZ、PNG 和可用的结构/可视化文件（如 SDF、PDB、VMD 脚本）。Figure = {path:"s1.png",title:"…",caption:"…",analysis:"…",system_id:"s1"}，path 同时在 files 内。结合可测几何给出解析并区分初猜与计算结论。
- render_results(project: dict, plan: dict, results: list[dict], out_dir: Path) -> dict 同上，针对实测结果，无图可空。若支持执行 VMD，另提供 run_vmd(structure: dict, out_dir: Path, *, executable: Path, timeout: int = 120) -> dict 同上，由 Lead 明确授权后调用。

## 科学方案岗 · molweave/chemistry/

- propose_plans(project: dict) -> list[dict]。project 已含 structures。Plan = {id:"…",title:"…",direction:"…",summary:"…",method:"…",basis:"…",cost:"低",rationale:"…",tradeoffs:["…"],steps:["…"],warnings:[],keywords:["hydrogen bond"],system_ids:["s1"],ready:true,engines:["gaussian","pyscf"]}。id 为稳定 ASCII 标识。给出可比较方案（含局限/适用性/缺少几何等），不完整时 ready=false，warnings 说明。engines 只列可真实执行相同方法的引擎，水二聚体请至少含一项可用 PySCF 的低成本 HF/STO-3G 固定几何单点教学对照（含片段时做差，非定量，id=hf-sto3g），其余更高质量方案独立列出。direction 可用规范方向名，keywords 为文献检索词。
- write_gaussian_inputs(project: dict, plan: dict, out_dir: Path) -> dict 返回 {"files":[File],"warnings":[]}。仅为已选择且支持 Gaussian 的方案写文件，不执行。kind="gjf" 标记主输入。多步骤时给可理解的顺序和使用说明。

## 文献岗 · molweave/literature/

- search_literature(project: dict, plan: dict, *, online: bool = False) -> list[dict]。内置离线可核查资料，在线仅明确勾选时使用固定公开文献库，禁止发送结构、用户文本、标识、密钥，用方案中的受控术语。Reference = {id:"…",title:"…",authors:["…"],journal:"…",year:2025,doi:"…",url:"…",quartile:"Q1",quartile_source:"…",verified:false,relevance:"…",evidence:"…"}。缺失串用空串或 unknown，verified 仅为已核实题录、日期、分区体系年份及方法关联均符合要求。清楚标示不完整的证据。id 在一次选择中唯一。
- export_endnote(references: list[dict], out_dir: Path) -> dict 返回 {"files":[File],"warnings":[]}，写 UTF-8 RIS、ENW。Lead 传入用户勾选且 verified 的条目；空列表时不假造题录。

## 计算岗 · molweave/compute/

- capabilities() -> dict 返回 {"pyscf":{"available":true,"detail":"…"},"gaussian":{"available":false,"detail":"…"}}。默认不得启动任何外部程序探测。反馈配置键给 Lead，程序路径仅来自服务器本地管理员预设，不接受浏览器路径、命令或额外参数。
- run_calculation(project: dict, plan: dict, out_dir: Path, *, engine: str, inputs: list[Path], timeout: int = 300) -> dict。engine=pyscf|gaussian，inputs 是已由科学岗生成的 .gjf 的绝对路径列表（PySCF 可为空）。只在用户逐次明确许可后调用。无需自行建网络服务。PySCF 水二聚体采用上面的 hf-sto3g，对无片段单体可只做单点。拒绝不匹配方法和不安全的输入。外部调用无 shell，工作目录隔离、限时、限资源、失败说清。
- parse_gaussian_log(text: str, *, system_id: str = "s1") -> dict，返回一个 Result，不联网、不运行程序。Result = {engine:"gaussian",system_id:"s1",status:"success",method:"…",basis:"…",summary:"…",values:[{label:"总能",value:-75.0,unit:"Eh"}],warnings:[]}。status=success|partial|failed，values 中 value 为数值。支持附加字段如 frequencies、xyz 等，向图像岗说明。run_calculation 返回 {"results":[Result],"files":[File],"warnings":[]}。不得将不完整或解析失败的结果标作成功。

## 前端岗 · web/

在 web/index.html、本地 CSS、JS 和本地资源中实现实际工作台，根路径 /，静态资源放 /assets/… 对应 web/assets/…，无需 npm 即可使用，不访问 CDN。安全策略只允许同源脚本和网络、内联样式、本地及 data/blob 图片，禁内联脚本、eval 和事件属性，按纯文本展示用户及文献数据。API 均为同源 JSON，所有 POST 带 Content-Type: application/json 和 X-MolWeave-Token: 从 bootstrap 读取的 token。错误 HTTP 4xx/5xx，{"error":"面向用户的错误"}。接口如下，{id} 替换为项目 id。

- GET /api/bootstrap → {version,token,examples:[{name,direction,solvent,systems,description}],projects:[{id,name,direction,updated_at,selected_plan_id}],capabilities:{pyscf:{available,detail},gaussian:{available,detail},vmd:{available,detail}}}。首例为本文水二聚体，其他含光谱、溶剂、反应示例。示例选择后可编辑。时间 ISO 8601。
- POST /api/projects {name,direction,solvent,systems} → Project，输入不含 id。解析并预览、生成候选方案，分析修改后的输入新建项目。GET /api/projects/{id} → Project。项目有 updated_at，files 每项另有 id,url，figures 另有 url。直接使用 url 获取图片及下载。
- POST /api/projects/{id}/select {plan_id} → Project，确认一个方案并生成文件、离线推荐、清空此前方案关联的选择及结果。0.5 起受保护的数据需先预览并确认重置。ready=false 仅供规划。选定后再做其余操作。
- POST /api/projects/{id}/literature {online:true,consent:true} → Project，在线扩展，逐次明示授权，仅传受控方法词。POST /api/projects/{id}/references {ids:["…"]} → Project 保存勾选，允许 []，只可选择 verified=true。
- POST /api/projects/{id}/import {system_id:"s1",text:"Gaussian 输出日志文本"} → Project，前端读取本机 log/out 文本，最多 10 MiB。不接受文件路径。
- POST /api/projects/{id}/run {engine:"pyscf",consent:true} → Job。engine=pyscf|gaussian|vmd，一次一确认，禁止自动运行，需引擎 available 且为计划 engines 成员（vmd 除外）。GET /api/jobs/{job_id} → Job = {id,project_id,status:"queued"|"running"|"success"|"failed",message:"…"}。结束后重新 GET 项目；任务期间该项目写操作返回 409。
- POST /api/projects/{id}/export {} → {url,filename}，随后用 url 下载 ZIP。当文献或结果为空也允许导出带明确标注的资料包，需先选择方案。无需以收费服务或第三方登录为前提。

## 集成演示和交付

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from molweave import visual, chemistry, literature, compute

p = dict(
    name="水",
    direction="几何与频率",
    solvent="",
    systems=[
        dict(
            id="s1",
            name="水",
            role="primary",
            format="smiles",
            text="O",
            charge=0,
            multiplicity=1,
            fragments=[],
        )
    ],
)
p["structures"] = [visual.prepare_structure(s) for s in p["systems"]]
p["plans"] = chemistry.propose_plans(p)
plan = next(item for item in p["plans"] if item["ready"] and "gaussian" in item["engines"])
p["selected_plan_id"] = plan["id"]
p["literature"] = literature.search_literature(p, plan)
with TemporaryDirectory() as tmp:
    info = chemistry.write_gaussian_inputs(p, plan, Path(tmp))
    print(info["files"], compute.capabilities())
```

Lead 维护 molweave/ 下除上述四包以外的代码、根目录说明/依赖、本地服务器、示例、任务与报告，统一运行 python -m molweave，默认仅 127.0.0.1:8765。数据默认 ~/.molweave，可用 MOLWEAVE_HOME 设置。每个项目独立目录、project.json 和 files/，报告为快照，含输入、结构图、方案、文献证据、实测来源与限制、文件校验值。跨平台打包岗保留 packaging/、tests/platform/。本地测试从项目根目录使用 .venv/bin/python -m pytest tests/岗位名。请将有必要的额外字段、配置名和接入注意事项写在模块 README.md，Lead 在集成时对照。

## v1.1 · 范围更新（优先于上文，全岗即按此接入）

1. **方案先行**。不限小分子，覆盖氢键/吸附、反应/TS/IRC、电子与光谱、构象热力学、自由基/电荷、配位及过渡金属、多分子簇、聚合物/大体系、周期表面及生物大分子的常规非操作性物化分析。拒绝高风险生物及危险化学流程。system.format 扩展为 description|xyz|smiles|pdb|cif|poscar，text 为描述或原文件文本。role 增加 surface|adsorbate|bulk|polymer|macromolecule。charge、multiplicity 可为 null 表示未知。文字体系可只用 name、direction、systems:[{name,role:"primary",format:"description",text:"体系说明",charge:null,multiplicity:null}]。Lead 直接跳过 description，不调 visual。structures 仅含成功解析的几何，按 id 对应，可能为空或仅部分。缺几何、晶胞、自旋或超规模时必须允许比较/选择/导出规划，不可宣称可运行。
2. **结构岗**负责 PDB、CIF、POSCAR 至少 POSCAR 完整可用。周期 Structure 加 periodic:true, cell:[[ax,ay,az],[bx,by,bz],[cx,cy,cz]]（Å，行向量），atoms 笛卡尔坐标，保留来源及限制。若不支持则明确 ValueError，Lead 可回退为仅规划。非周期可无 cell。
3. **科学岗**对无几何也生成方案。ready 意义改为“能生成相应输入或运行”，false 仍允许选、检索和出包，仅不可生成引擎输入或运行。另由科学岗提供 write_periodic_inputs(project: dict, plan: dict, out_dir: Path) -> dict，同 write_gaussian_inputs 格式；至少一条可交付周期方案（推荐 CP2K，engines:["cp2k"]，仅导出不启动）。不同引擎按计划声明，不合条件请解释缺口。计划方向由科学岗判定。计算岗仅接可执行 Gaussian、PySCF，检查条件。水二聚体接口仍按上文。
4. **文献岗**新增 import_rankings(text: str, *, scheme: str) -> list[dict]，scheme="jcr"|"cas"。受信本地 UTF-8 CSV，固定表头 journal,issn,year,category,rank,source（journal、issn 至少一个，year 分区年份，category 学科或大类，rank 对应 Q1/Q2/Q3/Q4 或 1/2/3/4，source 出处，界面按此提供模板）。返回含 scheme、year、category、rank、source、journal、issn 的表行。Lead 在项目存储 rankings:{"jcr":[],"cas":[]}，按 scheme 分开覆盖。search_literature 从 project["rankings"] 读取并匹配，题录 Reference 增加 rankings:{"jcr":[{year,category,rank,source,...}],"cas":[...]}、eligible:{"jcr":true,"cas":false}。rank 统一字符串 "Q1" 或 "1" 等。eligible 各自综合核实时间、SCI、文章方法、分区，有效仅 1/2 区。verified 为两者之一 eligible，未核实绝不可混入。请另导出 apply_rankings(references: list[dict], rankings: dict) -> list[dict] 在原有已检索结果上重算，不联网。区分公开核验、用户受信表和未核实。导出保留证据。
5. **前端岗、Lead**新增 POST /api/projects/{id}/rankings {scheme:"jcr"|"cas",text:"…CSV…",trusted:true} → Project，仅本项目保存、重新匹配，text 空串允许清除该体系，清空选中文献。响应以 ranking_counts:{jcr:0,cas:0} 代替整表。展示两个独立筛选及版本/学科/来源，增加未核实候选查看。POST …/references 改为 {ids:[…],scheme:"jcr"|"cas",ranks:["Q1","Q2"]}，中科院 ranks 用 ["1","2"]；后端按该体系 eligible 和所选区验证。Project 返回 reference_filter:{scheme,ranks}，默认 jcr Q1+Q2；ZIP 仅导出已确认筛选选择。**允许选择 ready=false 方案**，可提示后续补结构新建项目。默认支持文字体系，不限小分子。提供 POSCAR 周期例、PDB 和大体系规划例。计划为 CP2K 仅下载输入。所有选项请阅读此更新。

### v1.1 分区证据细则

中科院大类分区版本年份不得晚于 2025，2026 年文章按明确注明版本的历史表参考，不以其他榜单替代。JCR 的 JIF Quartile 与 SCIE 收录独立核验，ESCI 不可充当 SCIE。文献岗负责逐项验证后返回 eligible，并在引用中写出收录证据。前端和报告均提示历史版本。依据 [中科院公告](https://nssc.ac.cn/library/dtxx/202604/t20260409_8183275.html)、[JCR 口径](https://supportcenter.clarivate.com/s/article/Journal-Citation-Reports-Quartile-rankings-and-other-metrics?language=en_US)、[统一排名说明](https://clarivate.com/academia-government/blog/journal-citation-reports-2024-simplifying-journal-evaluation/)。

## v1.2 · 周期计算与开放 DFT（优先于之前版本）

- 周期岗仅写 molweave/solid/、tests/solid/、.local/solid/。模块导出 capabilities() -> {"cp2k":{"available":bool,"detail":str}}，从 MOLWEAVE_CP2K_EXE 与 MOLWEAVE_CP2K_DATA 读取本地配置。run_calculation(project: dict, plan: dict, out_dir: Path, *, engine: str = "cp2k", inputs: list[Path], timeout: int = 300) -> dict 和 parse_cp2k_log(text: str, *, system_id: str = "s1") -> dict，输入输出同计算岗。Lead 将科学岗 write_periodic_inputs 生成的 .inp 主输入绝对路径列表传给周期岗，周期岗按所选方案重新生成核验，不接受用户路径、命令等。Result 可含 force_vectors_au (N×3)、scf_history_eh (数值列表)。图像岗可接入。程序未配置或未许可时只能生成文件、导入日志。
- 前端与 Lead 在 bootstrap.capabilities 及 /run 加 cp2k，仍需逐次勾选同意、方案 ready 且 engines 含 cp2k。POST …/import 接受 {system_id,text,engine:"cp2k"|"gaussian"}，省略 engine 时默认 gaussian。报告明确标注来源、外部日志程序与实际方法。可选在 /run 附 plan_id，服务核对有无跨标签页更换计划。
- 科学岗和计算岗新增 id=pbe0-svp，method="PBE0"，basis="def2-SVP"，engines 含 "pyscf" 的气相固定几何 DFT 路线。规模、元素、片段电子态严格对应计算实现，片段相互作用能应使用实际 CP 或说明具体处理方式，明确基组与色散局限。未核实 Gaussian 09 兼容性时仅列 PySCF。已有 hf-sto3g 只作教学对照，完整保留。

### 导出便利接口

POST …/export 返回 {url, filename, files:[{url,label,path}]}，files 为同一快照内的 RIS 和 ENW 单独下载链接，无已核实且已选择的文献时为空列表。分区 CSV 可追加三列 index,index_source,jif（索引证据和 JIF 数据不混用）。

### v1.3 · Cube 截面

结构图像岗已提供 render_cube。Lead 接入 POST /api/projects/{id}/cube {system_id:"s1",text:"Gaussian Cube 原文",quantity:"orbital"|"density",slice_index:null} → Project。需先选择方案，本地解析单个数据集，文件上限 16 MiB。slice_index 可空表示自动选取，正整数表示 1 起算的第几张 xy 切片。导入后保留原文、切片图、CSV 与说明，不计作本机成功计算。前端岗可在“计算与导入”提供单独入口。

## v1.4 · RDKit 构象筛查与多帧 XYZ 统计

- Ensemble 岗写 molweave/ensemble/、tests/ensemble/、.local/ensemble/，使用便携版已有依赖。导出 rdkit_ready(system: dict) -> bool，仅检查 project.systems[0] 是否符合预筛条件，默认不计算。科学岗在单一受支持、中性闭壳层、连通、无未指定手性的主族有机 SMILES 构象路线中调用它，另检查存在已成功准备的三维结构。丁烷示例优先提供 plan.id="rdkit-conformers"，method="ETKDGv3 + MMFF94s"，basis="分子力场，无轨道基组"，engines=["rdkit"]，以实际构象与力场检索词衔接文献岗。无质量保证的结果应保留局限。
- ensemble.run_calculation(project: dict, plan: dict, out_dir: Path, *, engine: str = "rdkit", inputs: list[Path], timeout: int = 300) -> dict，Lead 传 inputs=[]。POST …/run {engine:"rdkit",plan_id:"rdkit-conformers",consent:true}，常规 Job。前端以 bootstrap.capabilities.rdkit 显示，无需用户配置路径，仍需本次勾选。仅执行有上限的构象采样与最小化，记录算法、随机种子、收敛、重复去除、势能单位和代表构象，不能声称是 DFT、自由能、平衡布居或动力学。失败不能当成功。
- POST /api/projects/{id}/trajectory {system_id:"s1",text:"多帧 XYZ 原文"} → Project，选择方案后，在“计算与导入”中提供可选入口。仅匹配已有非周期普通分子、聚合物或材料结构，非生物工作流。允许 ready=false 的规划，仍须有可匹配的结构，需用户输入解缠且编号一致的帧。UTF-8，文件上限 16 MiB。仅本机统计，不调用外部程序。Lead 原样另存 trajectory.xyz，Ensemble 只需写分析产物，含可用时的 VMD 脚本（同目录引用 trajectory.xyz）。Lead 调用 ensemble.analyze_trajectory(project: dict, plan: dict, out_dir: Path, *, system_id: str = "s1", text: str) -> dict。GET /api/bootstrap 另有 trajectory_example:{name,system_id,text,description}，为水二聚体示例的手工几何变化，仅用于演示多帧上传，须明确不是分子动力学模拟。可提供下载或按文件导入。
- 两接口统一返回 {files:[File],figures:[Figure],results:[Result],warnings:[str]}，Lead 通过 Bundle.collect 直接接文件、图、图解，不额外调用 visual.render_results。Result 必填 engine="rdkit"|"trajectory"、system_id、status、method、basis、summary、warnings、values:[{label:str,value:int|float,unit:str}]。RDKit 建议含筛选后构象数、最低势能与相对能差，trajectory 含帧数、对齐 RMSD 与回转半径等，并说明单位、权重、参照、周期边界和抽样局限。不得按未知帧间隔推断速率。Lead 追加 source、run_id、plan_id、recorded_at。严禁读写任意路径。
- 科学与文献岗按总负责人反馈补充聚合物玻璃化、NBO/QTAIM/NCI、反应速率和同位素效应、界面润湿、RDF、pKa、氧化还原、激发发光、离子输运等常见方向，未覆盖时提示需明确具体观测量，分区和实际方法证据独立判定。

便携版含内置 RDKit，bootstrap.capabilities.rdkit.available 在正常安装时为 true。平台自检请仅对 gaussian、pyscf、cp2k、vmd 检查外部程序均未配置，并在所需模块中加入 ensemble。其他默认离线条件不变。

## v1.5 · 选配 PyMOL 渲染

- 前端在本机软件中按 bootstrap.capabilities.pymol.{available,detail} 提供单独可选的 PyMOL 入口。POST …/run {engine:"pymol",plan_id,consent:true}，需要逐次勾选，走 Job。VMD 与 PyMOL 均以**项目输入或 SMILES 初猜几何**为渲染对象，界面及图注须明确。若本方案有此体系的成功 PySCF 记录，PyMOL 还渲染其最近一次同体系原始预览网格。外部手工上传的网格不传入程序。Lead 另为能核实原子顺序的成功计算后几何附可下载的 VMD 脚本。
- Lead 只读取本机环境 MOLWEAVE_PYMOL_PYTHON，检查静态路径、授权及项目文件归属。视觉岗从 molweave.visual 导出 run_pymol(structure: dict, out_dir: Path, *, executable: Path, timeout: int = 120, fields: dict[str,Path] | None = None) -> dict，同 run_vmd 返回。fields 只有 density 和/或 orbital 映射至已校验的本机 Cube 路径，无场传 None。只允许固定隔离 worker 及重新生成的结构，不向程序转交任意参数、脚本或外部输入。图注注明初始几何、阈值、单位、符号、网格局限。缺少许可的 VMD 不自动试跑，PyMOL 也只提供可选独立连接，便携版不安装。

## v1.6 · 用户核对原文（前端、文献、Lead 即按此对齐）

- POST /api/projects/{id}/review {reference_id,plan_id,doi,source_url,method,basis,locator,relevance,confirmed:true} → Project。均为必填字符串，confirmed 为单独勾选的布尔值，声明已人工核对题录、原文和对应步骤。source_url 为 HTTPS 原文链接，locator 为页码/章节/图表号，method、basis 为文中实际方法与基组（不适用时说明具体表示），relevance 为与所选计划的关系和差异。仅对有完整日期与题录的未核实候选提供，不能修改内置已核实的原文证据。需显示“用户核对原文”来源及内容，独立于分区受信表的来源，不能由点击直接通过。允许 POST …/unreview {reference_id,plan_id} 撤回手工证据。
- 文献岗导出 literature.review_reference(reference: dict, plan: dict, review: dict) -> dict，review 为以上完整请求字典；返回带原有字段的新 Reference，附 user_review:{source_url,method,basis,locator,relevance,...}、coverage:"user_review"、明确“用户核对原文”的 article_evidence / relevance 和对照字段。校验一致的 plan_id、reference_id、doi、网址、安全文本、完整题录、日期在近两年窗口、明确声明和非空实质说明。不能覆盖内置已核实方法证据，保留原题录和原始关联证据。Lead 会再对列表调用 apply_rankings，缺 SCIE 或分区的记录即使核对原文也不得 eligible，不要求先导入分区表。export_endnote 的 notes 保留人工依据和来源。
- Lead 保存原始候选副本、人工证据、核对时间，更新后清除相应勾选并重算。仅同一方案及同一 DOI 的相同题录可沿用，替换方案时清除。报告逐项标明，用户链接不由后台访问。前端折叠入口放在候选项，可按 ref.user_review 识别来源/撤回。review 表单禁止用户手填或修改 record id、doi、plan_id，不提供收录或分区豁免选项。

## v1.7 · 外部 Gaussian 对照图

- 前端在 Gaussian 日志导入确认处增加默认未勾选的“仅作外部对照图”复选框，随 POST …/import {engine:"gaussian",system_id,text,comparison:true} 发送。省略 comparison 或 false 维持原流程。CP2K 不提供。勾选代表该日志独立对照，即使与所选方法相同也不计入本方案。若服务器返回 422，显示具体原因，不自动降级。
- 必须实际解析成功，有原子序列完全相符的非周期分子结构、相符且非空的电荷与多重度、可辨认的日志方法和基组及可绘制实测量。未收敛、错配或缺测直接拒绝。Lead 仍记录 source="import"、parser_status="success"、status="partial"、association="comparison"、comparison=true，方法和基组采用原日志值。结果标题、图题和图注明示“外部对照·非所选方案”。Web 按 result.comparison 提示，图题图注由后端附加，不能替换方案或其文献。报告独立列示。
- 视觉岗保持现有 render_results 接口。Lead 给绘图函数提供独立的实测副本与实际日志方法、基组，图件与文件元数据添加 comparison=true。前端切换引擎或结束本次导入后须清空勾选。

## v1.8 · 工作台实例与数据目录

标准入口 `python -m molweave` 与桌面启动器在监听端口、打开浏览器之前独占已解析的本地数据目录，直到服务关闭且后台任务结束。同一目录已有服务时，后启动的进程提示并退出。不同目录可并行。Unix 使用目录描述符的非阻塞独占锁，Windows 使用全局命名互斥量。目录内不创建或读取锁文件，正常停止和崩溃后均由系统释放。启动器的 `--check` 不启动服务、不占用数据目录。仅限单机本地文件系统。直接嵌入 `create_app` 仅用于受控测试，不能部署为多进程服务。
