"""Application-owned executor. One writer per project, bounded queue across projects."""

import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

from . import (
    batches,
    conformer_pbe0,
    frequencies,
    frontier,
    geometry,
    grid,
    lithium,
    media,
    metal_pair,
    neutral_cp,
    relaxation,
    site_grid_local,
    solvation,
    torsion,
    torsion_followup,
    workflow,
    xtb_pbe0,
)
from .models import AlpbRun, BatchRun, FrequencyRun, LithiumRun, RelaxRun
from .storage import Conflict, Missing, check_id, uid


class Jobs:
    def __init__(self, store):
        self.store = store
        self.lock = threading.Lock()
        self.busy = set()
        self.searches = set()
        self.items = {}
        self.grids = {}
        self.batches = {}
        self.path_stop = None
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="simulation")

    def close(self):
        with self.lock:
            if self.path_stop is not None:
                self.path_stop.set()
            for batch in (*self.grids.values(), *self.batches.values()):
                batch.cancel()
        self.pool.shutdown(wait=True, cancel_futures=True)

    def submit_path(self, stop, run):
        """Share the local single worker without attaching a path to any project."""

        def execute():
            try:
                run()
            finally:
                with self.lock:
                    self.path_stop = None

        with self.lock:
            if self.path_stop is not None or any(
                j["status"] in {"queued", "running"} for j in self.items.values()
            ):
                raise Conflict("本机仍有计算任务，请待完成或取消后再准备能量路径。")
            self.pool.submit(execute)
            self.path_stop = stop

    def pbe0_active(self, pid, query):
        with self.lock:
            for jid, task in self.batches.items():
                if (
                    isinstance(task, xtb_pbe0.Task)
                    and self.items[jid]["project_id"] == pid
                    and task.matches(query)
                ):
                    return task.progress(self.items[jid].copy())
        return None

    def cancel_pbe0(self, pid, query):
        with self.lock:
            task = self.batches.get(query.job_id)
            if (
                not isinstance(task, xtb_pbe0.Task)
                or self.items[query.job_id]["project_id"] != pid
                or not task.matches(query)
                or task.id != query.batch_id
                or not task.cancel()
            ):
                raise Conflict("当前记录没有可取消的两点复核，或已进入保存。")
            return {"cancelled": True}

    def metal_active(self, pid):
        with self.lock:
            for key, task in self.batches.items():
                if isinstance(task, metal_pair.Task) and self.items[key]["project_id"] == pid:
                    return task.progress(self.items[key].copy())
        return None

    def cancel_metal(self, pid, query):
        with self.lock:
            task = self.batches.get(query.job_id)
            item = self.items.get(query.job_id)
            if (
                not isinstance(task, metal_pair.Task)
                or not item
                or item["project_id"] != pid
                or task.id != query.run_id
                or task.updated_at != query.updated_at
                or query.plan_id != "metal-dft"
                or not task.cancel()
            ):
                raise Conflict("当前项目没有可取消的这次两态试算，或已进入保存。")
            return task.progress(item.copy())

    def site_status(self, pid, query):
        """Only expose the job for exactly this original run and ordered pair."""
        with self.lock:
            for jid, batch in self.batches.items():
                if isinstance(batch, site_grid_local.Batch) and self.items[jid]["project_id"] == pid:
                    active = batch.progress(self.items[jid].copy()) if batch.query == query else None
                    return True, active
            return False, None

    @contextmanager
    def reading_sites(self, pid):
        # A local site job owns a private subdirectory and makes no edits to the
        # single-point originals. Allow only read-only previews to reconnect.
        busy, _ = self.site_status(pid, None)
        if busy:
            project = self.store.load(pid)
            torsion_followup.verify_project(self.store, project)
            yield project
        else:
            with self.writing(pid) as project:
                yield project

    def cancel_site_grid(self, pid, query):
        with self.lock:
            batch = self.batches.get(query.job_id)
            item = self.items.get(query.job_id)
            if (
                not isinstance(batch, site_grid_local.Batch)
                or not item
                or item["project_id"] != pid
                or batch.query.plan_id != query.plan_id
                or batch.query.run_id != query.run_id
                or not batch.cancel()
            ):
                raise Conflict("本项目没有可取消的这次位点网格任务，或已进入最终保存。")
            return batch.progress(item.copy())

    def cancel_grid(self, pid, query):
        with self.lock:
            batch = self.grids.get(query.job_id)
            item = self.items.get(query.job_id)
            if (
                not batch
                or not item
                or item["project_id"] != pid
                or query.plan_id != batch.query.plan_id
                or query.scope != batch.query.scope
                or not batch.cancel()
            ):
                raise Conflict("未找到此项目可取消的 CP2K 批次，或已进入最终核验。")
            label = "体积扫描" if query.scope == "volume" else "网格实验"
            item["message"] = f"正在取消{label}，等待清理并保存可核验的诊断"
            return item.copy()

    def cancel_frontier(self, pid, query, field):
        with self.lock:
            task = self.batches.get(query.job_id)
            item = self.items.get(query.job_id)
            if (
                not isinstance(task, frontier.Task)
                or task.field is not field
                or not item
                or item["project_id"] != pid
                or task.query.plan_id != query.plan_id
                or not task.cancel()
            ):
                raise Conflict(f"未找到当前项目可取消的{field.label}计算，或已进入保存阶段。")
            item["message"] = f"正在取消{field.label}，等待清理"
            return item.copy()

    def cancel_neutral(self, pid, query):
        with self.lock:
            task = self.batches.get(query.job_id)
            item = self.items.get(query.job_id)
            if (
                not isinstance(task, neutral_cp.Task)
                or not item
                or item["project_id"] != pid
                or task.query.plan_id != query.plan_id
                or not task.cancel()
            ):
                raise Conflict("未找到当前项目可取消的双中性片段任务，或已进入最终核验。")
            item["message"] = "正在取消双中性片段反平衡，等待清理"
            return {"cancelled": True}

    def cancel_media(self, pid, query):
        with self.lock:
            batch = self.batches.get(query.job_id)
            item = self.items.get(query.job_id)
            if (
                not isinstance(batch, media.Batch)
                or not item
                or item["project_id"] != pid
                or batch.query.plan_id != query.plan_id
                or not batch.cancel()
            ):
                raise Conflict("未找到当前项目可取消的多介质批次，或已进入最终核验。")
            item["message"] = "正在取消多介质对照，等待清理并保存诊断"
            return item.copy()

    def cancel_conformer(self, pid, query, *, scan=False):
        with self.lock:
            batch = self.batches.get(query.job_id)
            item = self.items.get(query.job_id)
            if (
                not batch
                or not item
                or item["project_id"] != pid
                or isinstance(batch, torsion.Scan) != scan
                or isinstance(
                    batch,
                    (
                        media.Batch,
                        frontier.Task,
                        neutral_cp.Task,
                        site_grid_local.Batch,
                        metal_pair.Task,
                        xtb_pbe0.Task,
                    ),
                )
                or batch.query.plan_id != query.plan_id
                or not batch.cancel()
            ):
                raise Conflict("未找到当前项目可取消的构象复算，或任务已进入最终核验。")
            item["message"] = (
                "正在取消扫描，等待清理并保存诊断" if scan else "正在取消复算，等待清理并保存诊断"
            )
            return item.copy()

    def claim(self, pid):
        check_id(pid)
        with self.lock:
            if pid in self.busy:
                raise Conflict("此项目正执行任务，请等待完成后再操作")
            self.busy.add(pid)

    def release(self, pid):
        with self.lock:
            self.busy.discard(pid)

    @contextmanager
    def searching(self, pid):
        """Reserve a single topic lookup, leaving unrelated project edits available."""
        check_id(pid)
        with self.lock:
            if pid in self.searches:
                raise Conflict("此项目的文章检索尚未结束，请等待本次结果。")
            self.searches.add(pid)
        try:
            yield
        finally:
            with self.lock:
                self.searches.remove(pid)

    @contextmanager
    def writing(self, pid):
        self.claim(pid)
        try:
            p = self.store.load(pid)
            torsion_followup.verify_project(self.store, p)
            yield p
        finally:
            self.release(pid)

    def get(self, key):
        with self.lock:
            if key not in self.items:
                raise Missing("未找到任务，重启服务后请直接检查项目结果")
            item = self.items[key].copy()
            batch = self.batches.get(key)
            if isinstance(batch, (site_grid_local.Batch, metal_pair.Task, xtb_pbe0.Task)):
                return batch.progress(item)
            if isinstance(batch, torsion.Scan) and batch.position and not batch.stopped():
                item["message"] = f"扭转扫描 · 第 {batch.position}/12 点 · 正在计算或核验"
            if isinstance(batch, frontier.Task) and batch.position and not batch.stopped():
                basis = "def2-SVP" if batch.position <= 5 else "def2-TZVP"
                item["message"] = (
                    f"换基组复算 · {basis} · 第 {batch.position}/10 个单点 · 正在计算或核验"
                )
            if isinstance(batch, neutral_cp.Task) and batch.position and not batch.stopped():
                item["message"] = f"双中性片段反平衡 · 第 {batch.position}/5 个单点 · 正在计算或核验"
            if isinstance(batch, media.Batch) and batch.position and not batch.stopped():
                total = 1 + len(batch.query.solvents)
                item["message"] = f"多介质对照 · 第 {batch.position}/{total} 点 · 正在计算或核验"
            return item

    def submit(self, pid, request, *, previews=None):
        self.claim(pid)
        jid = uid()
        peer = None
        try:
            if isinstance(request, xtb_pbe0.Run) and request.other.project_id != pid:
                # Non-blocking even for reverse submissions. Hold both until publication.
                self.claim(request.other.project_id)
                peer = request.other.project_id
            p = self.store.load(pid)
            torsion_followup.verify_project(self.store, p)
            if isinstance(request, geometry.Run):
                request = geometry.authorize(self.store, p, request, previews)
            elif isinstance(request, torsion.Run):
                request = torsion.authorize(self.store, p, request, previews)
            elif isinstance(request, frontier.Run):
                request = frontier.authorize(self.store, p, request, previews)
            elif isinstance(request, media.Run):
                request = media.authorize(self.store, p, request, previews)
            elif isinstance(request, conformer_pbe0.Run):
                request = conformer_pbe0.authorize(self.store, p, request, previews)
            elif isinstance(request, xtb_pbe0.Run):
                request = xtb_pbe0.authorize(self.store, p, request, previews)
            elif isinstance(request, metal_pair.Run):
                request = metal_pair.authorize(self.store, p, request, previews)
            elif isinstance(request, site_grid_local.Run):
                request = site_grid_local.authorize(self.store, p, request, previews)
            elif isinstance(request, grid.Run):
                request = grid.authorize(self.store, p, request, previews)
            elif isinstance(request, neutral_cp.Run):
                request = neutral_cp.authorize(self.store, p, request, previews)
            elif isinstance(request, LithiumRun):
                request = lithium.authorize(self.store, p, request, previews)
            elif isinstance(request, AlpbRun):
                request = solvation.authorize(self.store, p, request, previews)
            elif isinstance(request, BatchRun):
                request = batches.authorize(self.store, p, request, previews)
            elif isinstance(request, RelaxRun):
                request = relaxation.authorize(self.store, p, request, previews)
            elif isinstance(request, FrequencyRun):
                request = frequencies.authorize(self.store, p, request, previews)
            else:
                workflow.authorize(p, request)
            with self.lock:
                if (
                    sum(j["status"] in {"queued", "running"} for j in self.items.values())
                    + (self.path_stop is not None)
                    >= 4
                ):
                    raise Conflict("本地计算队列已满，请稍后再试")
                if len(self.items) >= 128:
                    oldest = next(
                        k for k, v in self.items.items() if v["status"] in {"success", "failed"}
                    )
                    del self.items[oldest]
                self.items[jid] = {
                    "id": jid,
                    "project_id": pid,
                    "status": "queued",
                    "message": "等待执行",
                }
                if isinstance(request, geometry.Drawing):
                    self.items[jid]["geometry_id"] = request.id
                if isinstance(request, xtb_pbe0.Task):
                    self.batches[jid] = request
                    self.items[jid]["xtb_pbe0_run_id"] = request.id
                elif isinstance(request, metal_pair.Task):
                    self.batches[jid] = request
                    self.items[jid]["metal_run_id"] = request.id
                elif isinstance(request, site_grid_local.Batch):
                    self.batches[jid] = request
                    self.items[jid]["site_grid_run_id"] = request.id
                elif isinstance(request, grid.Experiment):
                    self.grids[jid] = request
                if isinstance(request, conformer_pbe0.Batch):
                    self.batches[jid] = request
                    tag = {
                        neutral_cp.Task: "neutral_cp_run_id",
                        media.Batch: "media_run_id",
                        torsion.Scan: "torsion_batch_id",
                    }.get(type(request), "conformer_batch_id")
                    self.items[jid][
                        request.field.tag if isinstance(request, frontier.Task) else tag
                    ] = request.id
            self.pool.submit(self.execute, jid, p, request)
        except Exception:
            with self.lock:
                self.items.pop(jid, None)
                self.grids.pop(jid, None)
                self.batches.pop(jid, None)
            if peer is not None:
                self.release(peer)
            self.release(pid)
            raise
        return self.get(jid)

    def execute(self, jid, p, request):
        with self.lock:
            self.items[jid].update(status="running", message="正在本机执行")
        status, message = "failed", "本机任务异常，未能完整保存结果"
        try:
            runner = {
                geometry.Drawing: geometry.run,
                conformer_pbe0.Batch: conformer_pbe0.run,
                torsion.Scan: torsion.run,
                media.Batch: media.run,
                frontier.Task: frontier.run,
                grid.Experiment: grid.run,
                site_grid_local.Batch: site_grid_local.run,
                metal_pair.Task: metal_pair.run,
                xtb_pbe0.Task: xtb_pbe0.run,
                neutral_cp.Task: neutral_cp.run,
                lithium.Single: lithium.run,
                solvation.Pair: solvation.run,
                batches.Batch: batches.run,
                relaxation.Relaxation: relaxation.run,
                frequencies.Frequencies: frequencies.run,
            }.get(type(request), workflow.run)
            if runner(self.store, p, request):
                status, message = "success", "任务完成，文件和结果已保存"
            elif isinstance(request, (site_grid_local.Batch, metal_pair.Task, xtb_pbe0.Task)):
                message = request.message
            elif isinstance(request, neutral_cp.Task):
                message = p["results"][-1]["summary"]
            elif isinstance(request, media.Batch):
                reason = "已取消" if request.stopped() else "未完整成功"
                message = f"多介质对照{reason}。已保存诊断，不提供本批差值。"
            elif isinstance(request, conformer_pbe0.Batch):
                reason = "已取消" if request.stopped() else "未完整成功"
                label = "扭转扫描" if isinstance(request, torsion.Scan) else "构象复算"
                message = f"{label}{reason}。已保存诊断，不提供相对能或排序。"
            elif isinstance(request, grid.Experiment):
                reason = "已取消" if request.stop.is_set() else "未完整成功"
                label = "体积扫描" if request.query.scope == "volume" else "网格实验"
                message = f"{label}{reason}，请在计算页核对本批次的诊断。"
            elif isinstance(request, solvation.Pair):
                message = "配对未完整收敛。已保存单点诊断，不提供两侧差值。"
            elif isinstance(request, relaxation.Relaxation):
                message = "松弛未收敛，已保存可用步骤和终止原因。请查看结果。"
            elif isinstance(request, frequencies.Frequencies):
                message = "频率核验未完成，已保存诊断。请查看中心残余力与终止原因。"
            else:
                message = "计算未完整成功，请查看项目中的输出和警告"
        except (ValueError, RuntimeError, Conflict) as e:
            message = str(e)[:500]
        finally:
            with self.lock:
                self.busy.discard(p["id"])
                if isinstance(request, xtb_pbe0.Task):
                    self.busy.discard(request.selection.other.project_id)
                self.grids.pop(jid, None)
                self.batches.pop(jid, None)
                self.items[jid].update(status=status, message=message)
                if isinstance(request, site_grid_local.Batch):
                    request.progress(self.items[jid])
