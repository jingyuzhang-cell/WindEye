# =============================================================
# 常驻启动脚本：脱离 VS Code 终端独立运行
# 用法（管理员 PowerShell 或普通 PowerShell 均可）:
#     powershell -ExecutionPolicy Bypass -File .\deploy\windows\start-forever.ps1
# 说明:
#   - 用 Start-Process 以隐藏窗口方式启动 MySQL/后端/前端，
#     进程不依附任何 VS Code 终端，远程连接断开也不会停。
#   - 进程 PID 写入 forever.pids，日志写入 logs\ 目录。
#   - 停止请运行 stop-forever.ps1。
# =============================================================
$ErrorActionPreference = "Continue"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path   # deploy\windows
$root = Split-Path -Parent (Split-Path -Parent $root)     # 项目根

$deployDir = Join-Path $root "deploy\windows"
$logDir    = Join-Path $deployDir "logs"
$pidFile   = Join-Path $deployDir "forever.pids"
New-Item -ItemType Directory -Path $logDir -Force | Out-Null

$mysqldPath = "C:\Program Files\MySQL\MySQL Server 8.4\bin\mysqld.exe"
$mysqlData  = "C:\Users\a\mysql_data"
$pythonPath = Join-Path $root "backend\venv\Scripts\python.exe"
$backendDir = Join-Path $root "backend"
$frontendDir = Join-Path $root "frontend"

function Test-Port([int]$Port) {
    return $null -ne (Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue | Select-Object -First 1)
}

Write-Host "=== 常驻启动（脱离 VS Code 终端）===" -ForegroundColor Cyan
Write-Host "项目根: $root"

# ── 1. MySQL ──────────────────────────────────────────────
if (Test-Port 3306) {
    Write-Host "[MySQL] 3306 已在运行，跳过" -ForegroundColor Green
} elseif (Test-Path $mysqldPath) {
    Write-Host "[MySQL] 启动中（datadir=$mysqlData）..." -ForegroundColor Yellow
    $p = Start-Process -FilePath $mysqldPath `
        -ArgumentList "--datadir=$mysqlData --port=3306" `
        -WindowStyle Hidden -PassThru
    Add-Content -Path $pidFile -Value "mysql=$($p.Id)"
    Write-Host "[MySQL] 已启动 PID $($p.Id)（首次初始化需 10~20 秒）" -ForegroundColor Green
} else {
    Write-Host "[MySQL] 未找到 $mysqldPath" -ForegroundColor Red
}

# ── 2. 后端 8002 ──────────────────────────────────────────
if (Test-Port 8002) {
    Write-Host "[后端] 8002 已在运行，跳过" -ForegroundColor Green
} else {
    Write-Host "[后端] 启动中（uvicorn, 无 reload）..." -ForegroundColor Yellow
    $args = "-m uvicorn main:app --app-dir `"$backendDir`" --host 0.0.0.0 --port 8002 --no-access-log"
    $p = Start-Process -FilePath $pythonPath `
        -ArgumentList $args `
        -WorkingDirectory $backendDir `
        -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $logDir "backend.out.log") `
        -RedirectStandardError (Join-Path $logDir "backend.err.log") `
        -PassThru
    Add-Content -Path $pidFile -Value "backend=$($p.Id)"
    Write-Host "[后端] 已启动 PID $($p.Id)（首次加载约 60 秒）" -ForegroundColor Green
}

# ── 3. 前端 8001 ──────────────────────────────────────────
if (Test-Port 8001) {
    Write-Host "[前端] 8001 已在运行，跳过" -ForegroundColor Green
} else {
    Write-Host "[前端] 启动中（umi dev, 首次编译 1~2 分钟）..." -ForegroundColor Yellow
    $npm = (Get-Command npm.cmd -ErrorAction SilentlyContinue).Source
    if (-not $npm) { $npm = (Get-Command npm -ErrorAction SilentlyContinue).Source }
    $p = Start-Process -FilePath $npm `
        -ArgumentList "run start:dev" `
        -WorkingDirectory $frontendDir `
        -WindowStyle Hidden `
        -RedirectStandardOutput (Join-Path $logDir "frontend.out.log") `
        -RedirectStandardError (Join-Path $logDir "frontend.err.log") `
        -PassThru
    Add-Content -Path $pidFile -Value "frontend=$($p.Id)"
    Write-Host "[前端] 已启动 PID $($p.Id)" -ForegroundColor Green
}

# ── 4. 健康检查 ───────────────────────────────────────────
Write-Host "`n等待 90 秒后做健康检查..." -ForegroundColor DarkGray
Start-Sleep -Seconds 90
foreach ($entry in 8001, 8002, 3306) {
    if (Test-Port $entry) {
        Write-Host "  端口 $entry : 已监听" -ForegroundColor Green
    } else {
        Write-Host "  端口 $entry : 尚未就绪（查看 logs\ 目录日志）" -ForegroundColor Yellow
    }
}
Write-Host "`n日志目录: $logDir" -ForegroundColor DarkGray
Write-Host "PID 记录: $pidFile" -ForegroundColor DarkGray
Write-Host "=== 启动完成。VS Code 断开不影响运行 ===" -ForegroundColor Cyan
