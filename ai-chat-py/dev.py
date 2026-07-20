"""本地开发启动脚本。

直接用 `venv\Scripts\python.exe dev.py` 即可启动服务（等价于 `uvicorn main:app --reload`）。
为什么单独留一个 dev.py？
- 对初学者更直观：双击/运行一个 .py 就能起服务，不用记 uvicorn 命令。
- 把启动参数（host/port/reload）集中写在这里，方便改动。

注意：用 uvicorn.run("main:app", ...) 这种"字符串导入"方式时，运行目录必须是项目根目录，
且 main.py 及其依赖包都在该目录可导入路径下（本项目正是这样组织的）。
"""
import uvicorn

if __name__ == "__main__":
    # "main:app" 表示：导入 main 模块，取其名为 app 的 FastAPI 实例
    uvicorn.run(
        "main:app",
        host="0.0.0.0",   # 监听所有网卡（局域网/容器内能访问）；纯本机可用 "127.0.0.1"
        port=8000,         # 端口
        reload=True,       # 开发热重载：代码改动后自动重启，省去手动重启
    )
