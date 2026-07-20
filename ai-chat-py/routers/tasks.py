"""任务路由（routers 层）：BackgroundTasks 后台任务 + 轮询状态。

演示 FastAPI 的后台任务机制：
- 接口立即返回 task_id（不等任务跑完）。
- 真正耗时的工作通过 BackgroundTasks 在"响应发送之后"于后台执行。
- 客户端用另一个 GET 接口按 task_id 轮询，读取 progress / status。
"""
from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends

from core.deps import get_task_service
from core.exceptions import NotFoundError
from core.logging import log
from models.schemas import TaskInfo
from services.task_service import TaskService

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.post("", response_model=TaskInfo)
async def create_task(
    background: BackgroundTasks,
    svc: TaskService = Depends(get_task_service),
):
    """创建任务并立即返回；真正的处理放到后台执行。"""
    # 先登记一个 pending 任务，拿到它的快照（含 task_id）
    info = svc.create("后台文档处理任务")
    # BackgroundTasks.add_task：把 svc.run 注册为后台任务。
    # FastAPI 会在 HTTP 响应返回给客户端之后，再调用 svc.run(info.task_id)。
    # 因为是同一个单例 svc，后台更新的是内存里那个 TaskInfo，轮询接口能读到。
    background.add_task(svc.run, info.task_id)
    log.info("task.created", task_id=info.task_id)
    # 立即把"刚创建"的快照返回，客户端据此去轮询 /tasks/{task_id}
    return info


@router.get("/{task_id}", response_model=TaskInfo)
async def get_task(task_id: str, svc: TaskService = Depends(get_task_service)):
    """按 task_id 查询任务进度（供客户端轮询）。"""
    info = svc.get(task_id)
    if info is None:
        # 任务不存在 -> 统一 404 业务异常
        raise NotFoundError(f"任务 {task_id} 不存在")
    return info
