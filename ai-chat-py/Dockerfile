# 后端镜像：官方 Python 精简镜像 + FastAPI + uvicorn
FROM python:3.12-slim

# 设置工作目录
WORKDIR /app

# 先复制依赖清单，利用 Docker 构建缓存（仅当 requirements.txt 变化时才重装依赖）
COPY requirements.txt .

# 安装依赖（--no-cache-dir 避免缓存占用镜像空间）
RUN pip install --no-cache-dir -r requirements.txt

# 复制应用源码（venv / .env 等已在 .dockerignore 排除）
COPY . .

# 暴露端口（与 uvicorn 监听端口一致）
EXPOSE 8000

# 生产启动：关闭热重载，监听所有网卡
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
