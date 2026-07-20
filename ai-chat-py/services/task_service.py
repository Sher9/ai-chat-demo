"""任务服务（services 层）：后台任务的"状态机 + 进度"。

配合 FastAPI 的 BackgroundTasks 使用：
- 路由在返回响应后，把 run() 作为一个后台任务交给 FastAPI 去执行。
- run() 会"分阶段"推进 task 的 status / progress，模拟一个耗时处理过程。
- 客户端可以拿 task_id 去另一个接口轮询，读到进度从 pending -> running -> done。

为什么用内存 dict 存任务？
- 演示项目无需持久化；且本服务是单例（core/deps），后台任务和轮询接口共享同一份字典，才能读到彼此的更新。
- 真实项目会把任务状态存到 Redis/数据库，并配合真正的 worker（Celery / ARQ）执行。
"""
from __future__ import annotations

import asyncio
import uuid

from models.schemas import TaskInfo


class TaskService:
    """后台任务注册表与进度管理器。"""

    def __init__(self) -> None:
        # task_id -> TaskInfo 的内存存储；单例共享，确保后台更新对轮询接口可见。
        self._tasks: dict[str, TaskInfo] = {}

    def create(self, name: str) -> TaskInfo:
        """创建一个 pending 状态的任务并返回其快照。"""
        task_id = uuid.uuid4().hex[:8]  # 取前 8 位十六进制，短小好读
        info = TaskInfo(task_id=task_id, name=name, status="pending", progress=0, result=None)
        self._tasks[task_id] = info
        return info

    def get(self, task_id: str) -> TaskInfo | None:
        """按 id 取任务快照；不存在返回 None。"""
        return self._tasks.get(task_id)

    async def run(self, task_id: str, steps: int = 5) -> None:
        """后台执行：分 steps 步推进进度，每步 sleep 模拟处理耗时。

        这是被 BackgroundTasks 异步调用的函数；它直接修改内存里的 TaskInfo 对象，
        外部轮询接口读到的是同一个对象，因此能看到 progress 一步步增长。
        """
        info = self._tasks.get(task_id)
        if info is None:
            return  # 任务不存在则静默退出（防御性编程）
        info.status = "running"
        for i in range(1, steps + 1):
            await asyncio.sleep(0.2)           # 模拟一步处理的耗时（真实场景是真正的工作，如 PDF 解析）
            info.progress = int(i / steps * 100)  # 进度按步数线性推进：20%, 40%, ... 100%
        info.status = "done"
        info.result = f"后台处理完成，共 {steps} 步"
