# 第三方组件与来源

[MolWeave](https://github.com/JuuWaii/molweave) 自有代码适用根目录 `LICENSE` 和 `NOTICE` 的非商业署名要求。第三方组件各有许可。应用源码 ZIP 含安装脚本与锁文件，用户确认后由 PyPI 原站安装完整轮子。以下裁剪仅用于四个便携 ZIP。发布前请检查目标平台适用的许可及随附通知。

## 核对本包

- `BUILD.json` 列出本包的目标、版本、Git 提交及实际输入的下载地址和 SHA-256。源码安装的候选输入见 `lock.json`。这些摘要对应原始上游归档。
- `MANIFEST.json` 对应解压后的每个文件（清单本身除外）。依赖位于 Windows 的 `runtime/Lib/site-packages` 或其余平台的 `runtime/lib/python3.11/site-packages`。保留各发行版 `*.dist-info/METADATA` 和 `licenses/`，裁剪或调整过的安装记录已重建。不要将便携版中的子集作为完整 Python 发行版或通用库复用。
- 运行时来自 [Astral python-build-standalone 20261215](https://github.com/astral-sh/python-build-standalone/releases/tag/20261215)，保留 CPython 的 `LICENSE.txt` 和发行标签所附 `licenses/LICENSE*`。该集合包含上游可选组件的通知，不能据此推断所有可选库都已装入。去除 pip、ensurepip、开发工具和链接。
- [PyPI](https://pypi.org/) 上的 FastAPI、Pydantic、pydantic-core、annotated-doc、annotated-types、typing-inspection、AnyIO、h11 采用 MIT，Starlette、Uvicorn、Click 和 idna 采用 BSD-3-Clause，typing-extensions 采用 PSF-2.0，OpenTelemetry API 采用 Apache-2.0。NumPy 和 Pillow 各自还带有平台相关的本机组件。见 NumPy 的 `licenses/LICENSE.txt`、其他子目录通知（含适用平台的 OpenBLAS、编译器运行库及其例外条款）和 Pillow 的 `licenses/LICENSE`（含图像、压缩与字体库）。请按实际安装版本查阅这些随附原文。
- Windows 使用系统的 [Microsoft Visual C++ x64 v14 运行库](https://learn.microsoft.com/cpp/windows/latest-supported-vc-redist)。依据[微软的再分发说明](https://learn.microsoft.com/cpp/windows/redistributing-visual-cpp-files)，便携 ZIP 不携带 VCRUNTIME、MSVCP。NumPy 和 RDKit 两个 Windows 轮子的本机模块已由打包程序恢复对系统 `msvcp140.dll` 的导入名。其余平台无此调整。

## RDKit

[RDKit 2026.09.3](https://github.com/rdkit/rdkit/tree/Release_2026_09_3) 的核心 BSD 许可保留在 `rdkit/license.txt`，PyPI 包装工具的单独许可在 `rdkit-*.dist-info/licenses/LICENSE.md`。仅保留本应用导入的模块、动态库及原始 Telex-Regular 字体，字体的版权和 SIL Open Font License 见 `rdkit/Data/Fonts/telex_font_license.txt`。排除[授权不明确的 Amadeus](https://github.com/rdkit/rdkit/blob/Release_2026_09_3/Data/Fonts/amadeus_font_license.txt)、其他字体、绘图扩展及其 Cairo 依赖、额外数据集、脚本和示例。

下列依赖另在 `licenses/` 补充上游通知。版本来源为 RDKit 源码构建配置及轮子中可辨识的依赖名，未据此断言各平台使用了完全一样的构建参数。

- [Boost](https://www.boost.org/LICENSE_1_0.txt) 采用 Boost Software License 1.0。
- [RingDecomposerLib v1.1.3_rdkit](https://github.com/rareylab/RingDecomposerLib/tree/v1.1.3_rdkit)、[coordgenlibs v3.0.2](https://github.com/schrodinger/coordgenlibs/tree/v3.0.2)、[chemdraw v1.0.14](https://github.com/Glysade/chemdraw/tree/v1.0.14) 见各自 BSD 许可。chemdraw 是读写格式的开源库。
- [maeparser v1.3.3](https://github.com/schrodinger/maeparser/tree/v1.3.3) 和 [InChI v1.07.3](https://github.com/IUPAC-InChI/InChI/releases/tag/v1.07.3) 见各自 MIT 许可。

Gaussian、CP2K、PySCF、VMD、PyMOL、tblite 与模型服务均未打入 ZIP。可选计算和连接外部服务需单独配置、授权并遵循相应条件。CI 的测试环境只用于验证。

## 可选安装助手

四个便携 ZIP 只含助手源码与 `XTB-LOCK.txt`，不含 tblite、micromamba 或相应环境。下载与启用分开确认，只有选定安装或修复时才会从原站取回文件。请先核对 [tblite 0.8.0](https://pypi.org/project/tblite/0.8.0/) 及[上游项目](https://github.com/tblite/tblite)的许可与使用条件，保留原有通知。

- Linux x86_64 和 macOS Apple 芯片从 PyPI 文件站取回 tblite、NumPy、cffi 和 pycparser 的固定 wheel。助手只向私有 Python 3.11 虚拟环境展开已审核的包内容，不调用系统 pip。
- Windows x64 和 Linux ARM64 从 [conda-forge](https://anaconda.org/conda-forge/tblite-python) 下载锁定的软件包与 [micromamba](https://anaconda.org/conda-forge/micromamba) 2.10.0-1。工具本身按平台固定 SHA-256。助手校验下载结果后，使用本地显式清单离线安装，禁用链接脚本、快捷方式和全局配置，复核安装记录。核对用户环境时可查看 `conda-meta`。
- 助手不修改系统 Python、命令行启动配置或应用项目。安装好的环境不可直接随软件转发。更新上游或变更发行方式时需单独复核各组件许可与校验值。
