"""Explicit, local CLI configuration and bounded child processes."""

import os
import signal
import subprocess
import time
from pathlib import Path

from ._common import MAX_LOG

_KEYS = {
    "gaussian": "MOLWEAVE_GAUSSIAN_EXE",
    "pyscf": "MOLWEAVE_PYSCF_PYTHON",
    "xtb": "MOLWEAVE_XTB_PYTHON",
}
_WORKERS = {
    "pyscf": "_worker.py",
    "pyscf-path-pbe0": "_conformer_worker.py",
    "pyscf-xtb-pbe0": "_conformer_worker.py",
    "pyscf-conformer": "_conformer_worker.py",
    "pyscf-neutral-cp": "_neutral_worker.py",
    "pyscf-metal-pair": "_metal_worker.py",
    "pyscf-li-basis": "_li_basis_worker.py",
    "pyscf-frontier": "_frontier_worker.py",
    "pyscf-esp": "_esp_worker.py",
    "gemmi-it92": "_it92_worker.py",
    "xtb": "_xtb_worker.py",
    "xtb-alpb": "_alpb_worker.py",
    "xtb-relax": "_opt_worker.py",
    "xtb-neb": "_neb_worker.py",
    "xtb-descent": "_neb_worker.py",
    "xtb-frequencies": "_freq_worker.py",
    "xtb-peak": "_freq_worker.py",
}
_WINDOWS = os.name == "nt"


def _executable(engine):
    return configured_executable(os.environ.get(_KEYS[engine], ""))


def configured_executable(raw):
    path = Path(raw)
    if not raw or not path.is_absolute() or raw.startswith(("//", "\\\\")):
        return None
    if _WINDOWS and (path.suffix.lower() != ".exe" or path.stem.lower() in ("g09w", "g16w")):
        return None
    # Do not resolve Python symlinks; that would bypass its virtual environment.
    if path.is_file() and os.access(path, os.X_OK):
        return path
    return None


def capabilities() -> dict:
    result = {}
    for engine, key in _KEYS.items():
        present = _executable(engine) is not None
        detail = (
            "已指定命令行程序，未启动探测，须授权后验证运行环境。"
            if present
            else f"未找到有效的本地可执行文件，请管理员设置 {key}。"
        )
        if engine == "gaussian":
            detail += "需本地许可，可单独导出输入或导入日志。"
        elif engine == "xtb":
            detail += "需安装 tblite 0.8.0 的 Python。支持 GFN2-xTB 气相单点、独立的气相与 ALPB 对照、力、部分电荷、实验性局部几何松弛、谐振频率核验和独立授权的构象能量路径、峰顶曲率、两侧松弛与末态频率核对，可独立导出输入。"
        else:
            detail += "需要安装 PySCF 的 Python，支持气相 HF/STO-3G 和 PBE0/def2-SVP 单点。双中性片段反平衡和单锂换基组复算另需 PySCF 2.15.0，后者含 def2-TZVP。六水合铁(II) 两态试算和路径三点 PBE0/6-31G(d,p) 也需 2.15.0，各自独立授权。"
        result[engine] = {"available": present, "detail": detail}
    return result


def executable(engine):
    exe = _executable(engine)
    if exe is None:
        raise RuntimeError(capabilities()[engine]["detail"])
    return exe


def _environment(work, engine):
    inherit = ["PATH", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE"]
    if engine == "gaussian":
        inherit += [
            "g09root",
            "g16root",
            "GAUSS_EXEDIR",
            "GAUSS_ARCHDIR",
            "GAUSS_BSDDIR",
            "GAUSS_LEXEDIR",
            "GAUSS_LIBDIR",
            "LD_LIBRARY_PATH",
            "DYLD_LIBRARY_PATH",
        ]
    env = {key: os.environ[key] for key in inherit if key in os.environ}
    for key in ("HOME", "USERPROFILE", "TMPDIR", "TEMP", "TMP", "PYSCF_TMPDIR", "GAUSS_SCRDIR"):
        env[key] = str(work)
    for key in (
        "OMP_NUM_THREADS",
        "MKL_NUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "VECLIB_MAXIMUM_THREADS",
        "NUMEXPR_NUM_THREADS",
        "BLIS_NUM_THREADS",
    ):
        env[key] = "1"
    env.update({"PYSCF_MAX_MEMORY": "512", "PYSCF_DISABLE_EVAL": "1", "LC_ALL": "C"})
    if engine in (
        "xtb",
        "xtb-relax",
        "xtb-frequencies",
        "xtb-alpb",
        "xtb-neb",
        "xtb-peak",
        "xtb-descent",
    ):
        env["OMP_THREAD_LIMIT"] = "1"
    if engine in ("pyscf-xtb-pbe0", "pyscf-path-pbe0"):
        env["OMP_THREAD_LIMIT"] = "1"
    if engine == "pyscf-metal-pair":
        env.update(PYSCF_MAX_MEMORY="1152", OMP_THREAD_LIMIT="1")
    if engine == "pyscf-li-basis":
        env["PYSCF_MAX_MEMORY"] = "1024"
    return env


def _stop(process):
    if _WINDOWS:
        # Gaussian can have active links when its driver has not yet exited.
        killer = Path(os.environ["SYSTEMROOT"]) / "System32" / "taskkill.exe"
        try:
            subprocess.run(
                [str(killer), "/PID", str(process.pid), "/T", "/F"],
                check=False,
                shell=False,
                timeout=5,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
        if process.poll() is None:
            process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.wait(timeout=5)


def _capture(path, limit):
    if not path.is_file() or path.is_symlink():
        return b""
    with path.open("rb") as fp:
        return fp.read(limit + 1)


def execute(engine, exe, work, deadline, *, cancelled=None):
    """Return bounded raw output, diagnostics and a nonempty message on failure."""
    if cancelled is not None and cancelled():
        return b"", b"", "任务已取消，未启动本项。"
    if time.monotonic() >= deadline:
        return b"", b"", "本批次超过时限，未启动本项。"
    stdout = work / "stdout.txt"
    stderr = work / "stderr.txt"
    native = work / "output.log"
    command = [str(exe)]
    use_stdin = engine == "gaussian" and not _WINDOWS
    if engine in _WORKERS:
        command += ["-I", "-B", "-u", str(Path(__file__).with_name(_WORKERS[engine]).absolute())]
        if engine in ("pyscf-xtb-pbe0", "pyscf-path-pbe0"):
            command.append(engine.removeprefix("pyscf-"))
        if engine == "xtb-descent":
            command.append("path-descent")
        if engine == "xtb-peak":
            command.append("peak-probes")
    elif _WINDOWS:
        command += ["input.gjf", "output.log"]
    failure = ""
    with (
        open(work / "input.gjf" if use_stdin else os.devnull, "rb") as inp,
        stdout.open("xb") as out,
        stderr.open("xb") as err,
    ):
        try:
            process = subprocess.Popen(
                command,
                cwd=work,
                env=_environment(work, engine),
                shell=False,
                stdin=inp,
                stdout=out,
                stderr=err,
                start_new_session=not _WINDOWS,
                creationflags=subprocess.CREATE_NO_WINDOW if _WINDOWS else 0,
            )
        except OSError as exc:
            raise RuntimeError("本地程序启动失败，请检查可执行文件和运行环境。") from exc
        try:
            while process.poll() is None:
                if cancelled is not None and cancelled():
                    failure = "任务已取消，已中止本项。"
                    break
                if time.monotonic() >= deadline:
                    failure = "任务运行超时，已中止。"
                    break
                if any(p.exists() and p.stat().st_size > MAX_LOG for p in (stdout, stderr, native)):
                    failure = "程序输出超过日志上限，已中止。"
                    break
                time.sleep(0.05)
        finally:
            if process.returncode is None:
                _stop(process)
    log = _capture(stdout, MAX_LOG)
    diag = _capture(stderr, MAX_LOG)
    if engine == "gaussian" and _WINDOWS and native.exists():
        diag = log + diag
        log = _capture(native, MAX_LOG)
    if max(len(log), len(diag)) > MAX_LOG:
        failure = "输出超过 16 MiB，保留截断日志，计算不可采信。"
    if process.returncode and not failure:
        failure = f"程序异常退出（代码 {process.returncode}），请核查诊断日志。"
        if engine == "gemmi-it92":
            failure = {
                b"IT92_VERSION": "请在独立 Python 安装 Gemmi 0.7.5，再重新预览。",
                b"IT92_ELEMENT": "Gemmi 没有该元素的中性 IT92 参数。可保留几何结果。",
            }.get(diag.strip(), "本机 Gemmi 未能完成 IT92 计算。请检查独立环境。")
        elif engine in (
            "xtb",
            "xtb-relax",
            "xtb-frequencies",
            "xtb-alpb",
            "xtb-neb",
            "xtb-peak",
            "xtb-descent",
        ):
            messages = {
                b"XTB_SCC_NOT_CONVERGED": "GFN2-xTB 电荷自洽迭代未收敛，未采纳数值。",
                b"TBLITE_VERSION_MISMATCH": "tblite 版本不匹配，请配置 0.8.0。",
                b"TBLITE_INSTALLATION_ERROR": "无法加载 tblite 或依赖库，请检查独立 Python 环境和磁盘权限。",
                b"TBLITE_CALCULATION_ERROR": "GFN2-xTB 计算失败，请核查几何、电荷和计算环境。",
                b"TBLITE_ALPB_ERROR": "无法启用指定的 ALPB 介质，已停止计算。",
            }
            failure = messages.get(diag.strip(), failure)
        elif b"SCF_NOT_CONVERGED" in diag:
            failure = "SCF 未收敛，未采纳数值。"
        elif b"NEUTRAL_CP_PYSCF_VERSION" in diag:
            failure = "双中性片段反平衡需要 PySCF 2.15.0，请核对独立引擎环境。"
        elif b"LI_BASIS_PYSCF_VERSION" in diag:
            failure = "换基组复算需要 PySCF 2.15.0，请核对独立引擎环境。"
        elif b"FRONTIER_PYSCF_VERSION" in diag:
            failure = "前线轨道对照需要 PySCF 2.15.0，请核对独立引擎环境。"
        elif b"ESP_PYSCF_VERSION" in diag:
            failure = "分子表面静电势需要 PySCF 2.15.0，请核对独立引擎环境。"
        elif b"CONFORMER_PYSCF_VERSION" in diag:
            failure = "代表构象复算需要 PySCF 2.15.0，请核对独立引擎环境。"
        elif b"CP_PYSCF_VERSION_MISMATCH" in diag:
            failure = "差分电子密度需要 PySCF 2.15.0，请核对独立引擎环境。"
        elif b"No module named 'pyscf'" in diag:
            failure = "指定的 Python 未安装 PySCF，请检查计算环境。"
    return log[:MAX_LOG], diag[:MAX_LOG], failure
