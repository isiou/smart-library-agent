# ==============================================================
# AI 图书馆智能系统 — 校园内网部署脚本 (Windows)
# 用法: .\deploy.ps1 [-Mode prod|dev]
# ==============================================================
param(
    [ValidateSet("prod", "dev")]
    [string]$Mode = "prod"
)

$ErrorActionPreference = "Stop"
$RootDir = $PSScriptRoot
$BackendDir = Join-Path $RootDir "backend"
$FrontendDir = Join-Path $RootDir "frontend"
$VenvDir = Join-Path $RootDir ".venv"
$VenvPython = Join-Path $VenvDir "Scripts" "python.exe"

Write-Host "=== AI 图书馆系统 — 校园内网部署 ===" -ForegroundColor Cyan
Write-Host "模式: $Mode"
Write-Host ""

# 1. 检查 Python
try {
    $pyVer = & python --version 2>&1
    Write-Host "[OK] Python: $pyVer"
} catch {
    Write-Host "[错误] 未找到 Python，请先安装 Python 3.12+" -ForegroundColor Red
    exit 1
}

# 2. 检查 Ollama
$ollama = Get-Command ollama -ErrorAction SilentlyContinue
if (-not $ollama) {
    Write-Host "[错误] 未找到 Ollama，请先安装: https://ollama.com" -ForegroundColor Red
    exit 1
}
Write-Host "[OK] Ollama 已就绪"

# 3. 创建虚拟环境
if (-not (Test-Path $VenvDir)) {
    Write-Host "[信息] 创建虚拟环境..."
    & python -m venv $VenvDir
}
Write-Host "[OK] 虚拟环境: $VenvDir"

# 4. 安装依赖
Write-Host "[信息] 安装后端依赖..."
& $VenvPython -m pip install -r "$BackendDir\requirements.txt" -q
Write-Host "[OK] 后端依赖安装完成"

# 5. 前端构建 (生产模式)
if ($Mode -eq "prod") {
    Write-Host "[信息] 安装前端依赖..."
    Push-Location $FrontendDir
    & npm install --silent
    Write-Host "[信息] 构建前端..."
    & npm run build
    Pop-Location
    Write-Host "[OK] 前端构建完成: frontend\dist\"
}

# 6. 创建数据目录
$null = New-Item -ItemType Directory -Force -Path (Join-Path $BackendDir "data")
$null = New-Item -ItemType Directory -Force -Path (Join-Path $BackendDir "uploads")
Write-Host "[OK] 数据目录就绪"

# 7. 检查配置
if (-not (Test-Path "$BackendDir\.env")) {
    Write-Host "[警告] 未找到 backend\.env 文件！" -ForegroundColor Yellow
    Write-Host "  请复制 backend\.env.example 为 backend\.env 并修改生产环境配置。"
    Write-Host "  特别注意修改 SECRET_KEY！"
    Write-Host ""
}

# 8. 拉取模型
Write-Host "[信息] 检查 Ollama 模型..."
$models = @(
    $env:CHAT_MODEL,
    $env:EMBEDDING_MODEL
)
foreach ($model in $models) {
    if ($model) {
        $installed = & ollama list 2>&1 | Select-String $model
        if (-not $installed) {
            Write-Host "  正在拉取 $model ..."
            & ollama pull $model
        } else {
            Write-Host "  [OK] $model 已存在"
        }
    }
}

# 9. 初始化数据库
Write-Host "[信息] 初始化数据库..."
& $VenvPython "$BackendDir\seed_data.py"
Write-Host "[OK] 数据库初始化完成"

# 10. 启动
Write-Host ""
Write-Host "=== 启动服务 ===" -ForegroundColor Cyan
if ($Mode -eq "dev") {
    $env:RELOAD = "true"
    & $VenvPython "$BackendDir\run.py"
} else {
    $workers = if ($env:WORKERS) { $env:WORKERS } else { "4" }
    $port = if ($env:PORT) { $env:PORT } else { "8000" }
    $hostAddr = if ($env:HOST) { $env:HOST } else { "0.0.0.0" }
    Write-Host "生产模式: ${workers} workers, port ${port}"
    & $VenvPython -m uvicorn app.main:app --host $hostAddr --port $port --workers $workers --log-level info
}
