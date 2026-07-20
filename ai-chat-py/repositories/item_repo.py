"""商品仓储（repositories 层）。

与数据访问层其它仓储同理：把"商品数据怎么存"封装起来。
本项目用进程内字典（dict）做 mock 存储——简单、够用、重启即清空。
真实项目可换成数据库（SQLAlchemy / Redis 等），对外方法（create/get/list）保持不变。
"""
from __future__ import annotations

from typing import List, Optional

from models.schemas import Item


class ItemRepository:
    """商品仓储：以 id 为键的内存字典存储。"""

    def __init__(self) -> None:
        # dict[int, Item]：用商品 id 做主键，O(1) 查找。
        # 注意：因为是单例（见 core/deps），不同请求会共享这个字典，所以 POST 创建后能 GET 到。
        self._items: dict[int, Item] = {}

    def create(self, item: Item) -> Item:
        """新增/覆盖一个商品（以 id 为键存入）。"""
        self._items[item.id] = item
        return item

    def get(self, item_id: int) -> Optional[Item]:
        """按 id 查找商品；不存在返回 None。"""
        return self._items.get(item_id)

    def list(self) -> List[Item]:
        """返回全部商品（返回副本，避免外部修改内部状态）。"""
        return list(self._items.values())
