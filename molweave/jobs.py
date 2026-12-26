"""Application-owned executor. One writer per project, bounded queue across projects."""

import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

from . import batches, frequencies, lithium, relaxation, solvation, workflow
from .models import AlpbRun, BatchRun, FrequencyRun, LithiumRun, RelaxRun
from .storage import Conflict, Missing, check_id, uid


class Jobs:
    def __init__(self, store):
        self.store = store
        self.lock = threading.Lock()
        self.busy = set()
        self.items = {}
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="simulation")

    def close(self):
        self.pool.shutdown(wait=True, cancel_futures=True)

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
    def writing(self, pid):
        self.claim(pid)
        try:
            yield self.store.load(pid)
        finally:
            self.release(pid)

    def get(self, key):
        with self.lock:
            if key not in self.items:
                raise Missing("未找到任务，重启服务后请直接检查项目结果")
            return self.items[key].copy()

    def submit(self, pid, request, *, previews=None):
        self.claim(pid)
        jid = uid()
        try:
            p = self.store.load(pid)
            if isinstance(request, LithiumRun):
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
                if sum(j["status"] in {"queued", "running"} for j in self.items.values()) >= 4:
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
            self.pool.submit(self.execute, jid, p, request)
        except Exception:
            with self.lock:
                self.items.pop(jid, None)
            self.release(pid)
            raise
        return self.get(jid)

    def execute(self, jid, p, request):
        with self.lock:
            self.items[jid].update(status="running", message="正在本机执行")
        status, message = "failed", "本机任务异常，未能完整保存结果"
        try:
            runner = {
                lithium.Single: lithium.run,
                solvation.Pair: solvation.run,
                batches.Batch: batches.run,
                relaxation.Relaxation: relaxation.run,
                frequencies.Frequencies: frequencies.run,
            }.get(type(request), workflow.run)
            if runner(self.store, p, request):
                status, message = "success", "任务完成，文件和结果已保存"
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
                self.items[jid].update(status=status, message=message)
