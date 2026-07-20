"""基础路由（routers 层）。

路由层（router）只做"HTTP 协议相关"的事：
- 解析路径/查询参数、反序列化请求体（交给 pydantic 模型）。
- 调用 service 层完成业务。
- 把结果包成响应（或交给 FastAPI 自动序列化）。
路由层里**不应该**写业务逻辑、不该直接碰数据访问。

本文件演示 4 类最基础的接口：
1. GET /              —— 健康检查 / 欢迎页
2. GET /hello/{name} —— 路径参数
3. GET /user         —— 查询参数（带默认值）
4. GET /me           —— 依赖注入的"鉴权"演示（必须带 x-user-id 头）
"""
from __future__ import annotations

from fastapi import APIRouter, Depends

from core.deps import User, get_current_user
from core.logging import log

# APIRouter：把一组相关的路由组织在一起，最后在 main.py 用 include_router 挂到 app。
# tags=["basic"] 只是给 Swagger 文档分组用，方便阅读。
router = APIRouter(tags=["basic"])


@router.get("/")
def root():
    """健康检查 / 首页。无参数、无依赖，直接返回欢迎信息。"""
    log.info("root.hit")
    return {
        "msg": "欢迎使用 FastAPI + LLM 聊天综合演示",
        "status": "success",
        "layers": ["routers", "services", "repositories", "models"],
    }


@router.get("/health")
def health():
    """健康检查端点（供 Docker / 负载均衡探活使用）。"""
    return {"status": "ok"}


@router.get("/hello/{name}")
def hello(name: str):
    """路径参数演示：{name} 会由 FastAPI 自动从 URL 提取并校验为 str。"""
    return {"message": f"你好 {name}"}


@router.get("/user")
def user(age: int = 0):
    """查询参数演示：?age=18。带默认值 0，所以不传也不会 422。"""
    return {"user_age": age}


@router.get("/me")
def me(user: User = Depends(get_current_user)):
    """依赖注入 + 鉴权演示。

    关键点：`user: User = Depends(get_current_user)` 表示：
    FastAPI 在处理本请求前，先调用 get_current_user(request)；
    它要么返回一个 User（注入到本函数参数），要么抛出 UnauthorizedError（-> 401）。
    所以"鉴权"被抽离成一个可复用的依赖，任何接口加一行声明就能获得登录保护。
    """
    return {"id": user.id, "name": user.name, "roles": user.roles}
