#!/bin/bash
# ==============================================================
# AI 图书馆智能系统 — 校园内网部署脚本 (Linux)
# 用法: sudo bash deploy.sh [prod|dev]
# ==============================================================
set -e

MODE="${1:-prod}"
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
PROJECT_DIR="$(dirname "$SCRIPT_DIR")"
VENV_DIR="$PROJECT_DIR/.venv"
DATA_DIR="$SCRIPT_DIR/data"

echo "=== AI 图书馆系统 — 校园内网部署 ==="
echo "模式: $MODE"
echo ""

# 1. 检查 Python
if ! command -v python3 &>/dev/null; then
    echo "[错误] 未找到 python3，请先安装 Python 3.12+"
    exit 1
fi
PYTHON=$(command -v python3)
echo "[OK] Python: $($PYTHON --version)"

# 2. 检查 / 安装 Ollama
if ! command -v ollama &>/dev/null; then
    echo "[信息] 正在安装 Ollama..."
    curl -fsSL https://ollama.com/install.sh | sh
fi
echo "[OK] Ollama 已就绪"

# 3. 创建虚拟环境
if [ ! -d "$VENV_DIR" ]; then
    echo "[信息] 创建虚拟环境..."
    $PYTHON -m venv "$VENV_DIR"
fi
echo "[OK] 虚拟环境: $VENV_DIR"

# 4. 安装依赖
echo "[信息] 安装 Python 依赖..."
"$VENV_DIR/bin/pip" install -r "$SCRIPT_DIR/requirements.txt" -q
echo "[OK] 依赖安装完成"

# 5. 创建数据目录
mkdir -p "$DATA_DIR"
mkdir -p "$SCRIPT_DIR/uploads"
echo "[OK] 数据目录: $DATA_DIR"

# 6. 拉取模型（如果本地没有）
echo "[信息] 检查 Ollama 模型..."
for model in "$CHAT_MODEL" "$EMBEDDING_MODEL"; do
    if ! ollama list | grep -q "$model"; then
        echo "  正在拉取 $model ..."
        ollama pull "$model"
    else
        echo "  [OK] $model 已存在"
    fi
done

# 7. 初始化数据库
echo "[信息] 初始化数据库..."
"$VENV_DIR/bin/python" "$SCRIPT_DIR/seed_data.py"
echo "[OK] 数据库初始化完成"

# 8. 设置环境变量
if [ ! -f "$SCRIPT_DIR/.env" ] && [ -f "$SCRIPT_DIR/.env.example" ]; then
    echo "[警告] 未找到 .env 文件，将使用默认配置。"
    echo "  请复制 .env.example 为 .env 并修改生产环境配置："
    echo "  cp $SCRIPT_DIR/.env.example $SCRIPT_DIR/.env"
    echo ""
    echo "  特别注意修改 SECRET_KEY！"
fi

# 导出环境变量
if [ -f "$SCRIPT_DIR/.env" ]; then
    set -a
    source "$SCRIPT_DIR/.env"
    set +a
fi

# 9. 启动服务
echo ""
echo "=== 启动服务 ==="
if [ "$MODE" = "dev" ]; then
    export RELOAD=true
    "$VENV_DIR/bin/python" "$SCRIPT_DIR/run.py"
else
    # 生产模式：使用 uvicorn 多 worker
    WORKERS="${WORKERS:-4}"
    echo "生产模式: ${WORKERS} workers, port ${PORT:-8000}"
    "$VENV_DIR/bin/python" -m uvicorn app.main:app \
        --host "${HOST:-0.0.0.0}" \
        --port "${PORT:-8000}" \
        --workers "$WORKERS" \
        --log-level info
fi
