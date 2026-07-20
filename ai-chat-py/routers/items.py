"""商品路由（routers 层）：CRUD 演示 pydantic 校验 + 业务异常 + 仓储依赖注入。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException

from core.deps import get_item_repo
from core.exceptions import BusinessError
from core.logging import log
from models.schemas import Item, ItemCreated
from repositories.item_repo import ItemRepository

router = APIRouter(prefix="/items", tags=["items"])


@router.post("", response_model=ItemCreated)
async def create_item(item: Item, repo: ItemRepository = Depends(get_item_repo)):
    """创建商品。

    - item: Item：请求体（pydantic 已校验 id>0、name 非空、price>0）。
    - repo = Depends(get_item_repo)：拿到商品仓储单例，从而跨请求保留已创建数据。
    - 业务规则：id 已存在则抛 BusinessError（-> 被全局异常处理器转成 400 JSON）。
    """
    if repo.get(item.id):
        # 用统一业务异常表达"校验不通过"，状态码/响应格式由 core.exceptions 统一管理
        raise BusinessError(f"商品 ID {item.id} 已存在")
    repo.create(item)
    log.info("item.created", id=item.id, name=item.name)
    # 用 ItemCreated 模型返回（请求/响应模型分离；这里字段一致，未来可扩展）
    return ItemCreated(**item.model_dump())


@router.get("", response_model=list[Item])
async def list_items(repo: ItemRepository = Depends(get_item_repo)):
    """列出全部商品（演示 GET 集合 + 仓储读取）。"""
    return repo.list()
