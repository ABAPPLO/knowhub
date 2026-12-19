FROM python:3.12-slim

WORKDIR /app

# 依赖与源码（src 布局；pip 安装即含 migrations SQL）
COPY pyproject.toml README.md ./
COPY src ./src
COPY docker/fake_sidecar.py ./docker/fake_sidecar.py
RUN pip install --no-cache-dir .

# 上传原件目录（compose 挂卷 /data/files）
ENV KNOWHUB_FILES_DIR=/data/files \
    PYTHONUNBUFFERED=1
RUN mkdir -p /data/files

EXPOSE 8000

# 默认启动 app；测试栈以 command 覆盖启动假端点 sidecar
CMD ["python", "-m", "knowhub.app.main"]
