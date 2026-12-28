<#
  start-dev-system.ps1
  ======================================================================
  资本市场风险协同监管与可信安全评测工具 —— 一键完整启动脚本
  （整合原 restart-dev-system.ps1 的清理逻辑 + start.ps1 的启动逻辑）

  用法（建议管理员权限）:
     cd "C:\Users\a\Desktop\资本市场风险协同监管与可信安全评测工具"
     .\start-dev-system.ps1

  本脚本会做什么:
    1. 清理本项目残留进程（重复的 mysqld、残留 node / python / uvicorn）
    2. 释放 8001 / 8002 端口
    3. 确保 MySQL (3306) 运行；检查 Neo4j (7687) 是否在线
    4. 新窗口启动后端  (http://localhost:8002)
    5. 新窗口启动前端  (http://localhost:8001)

  本脚本不会做什么 (有意跳过):
    - Neo4j (端口 7687): 由 Neo4j Desktop 管理, 仅做状态检查, 不重启
    - PostgreSQL: 本项目代码未使用, 不处理
#>

$ErrorActionPreference = "Continue"

# ---------- 1. 校验管理员权限 ----------
function Test-Admin {
    $identity  = [Security.Principal.WindowsIdentity]::GetCurrent()
    $principal = New-Object Security.Principal.WindowsPrincipal($identity)
    return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}
if (-not (Test-Admin)) {
    Write-Host "[错误] 需要管理员权限。请右键本脚本 -> 使用 PowerShell 运行, 或以管理员身份打开 PowerShell 后执行。" -ForegroundColor Red
    exit 1
}

# ---------- 2. 路径配置 ----------
$root          = Split-Path -Parent $MyInvocation.MyCommand.Path
$backendDir    = Join-Path $root "backend"
$frontendDir   = Join-Path $root "frontend"
$backendPort   = 8002
$frontendPort  = 8001
$mysqldPath    = "C:\Program Files\MySQL\MySQL Server 8.4\bin\mysqld.exe"
$mysqlDatadir  = "C:\Users\a\mysql_data"

# 用于识别"本项目进程"的命令行关键字
$projectMarkers = @("资本市场风险协同监管", "windeye", "uvicorn", "main:app")

# 系统显示名（用码点拼写, 避免旧版 PowerShell 读取脚本时的编码问题）
$systemName = -join (@(
    0x8D44, 0x672C, 0x5E02, 0x573A, 0x98CE, 0x9669, 0x4F20, 0x5BFC, 0x4E0E,
    0x534F, 0x540C, 0x6CBB, 0x7406, 0x76D1, 0x7BA1, 0x7CFB, 0x7EDF
) | ForEach-Object { [char]$_ })

Write-Host ""
Write-Host "=== $systemName 一键完整启动 ===" -ForegroundColor Cyan
Write-Host "脚本目录: $root" -ForegroundColor DarkGray
Write-Host ""

# ---------- 3. 工具函数 ----------
function Stop-PortProcess {
    param(
        [Parameter(Mandatory = $true)][int]$Port,
        [Parameter(Mandatory = $true)][string]$Label
    )

    $connections = Get-NetTCPConnection -LocalPort $Port -ErrorAction SilentlyContinue |
        Where-Object { $_.OwningProcess -and $_.OwningProcess -ne 0 }

    if (-not $connections) {
        Write-Host "    [$Label] 端口 $Port 空闲" -ForegroundColor Gray
        return
    }

    $processIds = $connections | Select-Object -ExpandProperty OwningProcess -Unique
    foreach ($processId in $processIds) {
        $process = Get-Process -Id $processId -ErrorAction SilentlyContinue
        if (-not $process) { continue }
        Write-Host "    [$Label] 端口 $Port 被 $($process.ProcessName) (PID $processId) 占用, 停止 ..." -ForegroundColor Yellow
        Stop-Process -Id $processId -Force -ErrorAction SilentlyContinue
    }
    Start-Sleep -Seconds 1
}

function Start-PowerShellWindow {
    param(
        [Parameter(Mandatory = $true)][string]$Title,
        [Parameter(Mandatory = $true)][string]$WorkingDirectory,
        [Parameter(Mandatory = $true)][string]$Command
    )

    Start-Process powershell.exe -WorkingDirectory $WorkingDirectory -ArgumentList @(
        "-NoExit",
        "-ExecutionPolicy", "Bypass",
        "-Command",
        "`$Host.UI.RawUI.WindowTitle = '$Title'; $Command"
    )
}

# ---------- 4. 目录校验 ----------
if (-not (Test-Path -LiteralPath $backendDir -PathType Container)) {
    Write-Host "[错误] 后端目录不存在: $backendDir" -ForegroundColor Red
    exit 1
}
if (-not (Test-Path -LiteralPath $frontendDir -PathType Container)) {
    Write-Host "[错误] 前端目录不存在: $frontendDir" -ForegroundColor Red
    exit 1
}

# ---------- 5. 清理残留进程 ----------
Write-Host "[1/6] 清理旧 MySQL 进程 (重复实例) ..." -ForegroundColor Yellow
$mysqlProcs = Get-CimInstance Win32_Process -Filter "Name='mysqld.exe'" |
    Where-Object { $_.CommandLine -like "*mysql_data*" }
if ($mysqlProcs) {
    foreach ($p in $mysqlProcs) {
        Write-Host "    停止 mysqld.exe (PID $($p.ProcessId))" -ForegroundColor Yellow
        Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
    }
} else {
    Write-Host "    未发现运行中的 mysqld" -ForegroundColor Gray
}
Start-Sleep -Seconds 2

Write-Host "[2/6] 清理项目相关的 node / python 进程 ..." -ForegroundColor Yellow
$targets = Get-CimInstance Win32_Process |
    Where-Object { $_.Name -in @("node.exe", "python.exe", "pythonw.exe") }
$killed  = 0
$skipped = 0
foreach ($p in $targets) {
    $matched = $false
    foreach ($m in $projectMarkers) {
        if ($p.CommandLine -and $p.CommandLine -like "*$m*") { $matched = $true; break }
    }
    if ($matched) {
        $short = $p.CommandLine
        if ($short.Length -gt 90) { $short = $short.Substring(0, 90) + "..." }
        Write-Host "    停止 $($p.Name) (PID $($p.ProcessId)): $short" -ForegroundColor Yellow
        Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
        $killed++
    } elseif ($p.Name -eq "node.exe") {
        Write-Host "    [跳过] node.exe (PID $($p.ProcessId)) 非本项目进程, 保留不动" -ForegroundColor DarkGray
        $skipped++
    }
}
Write-Host "    (停止 $killed 个, 跳过 $skipped 个非项目 node 进程)" -ForegroundColor Gray
Start-Sleep -Seconds 1

# ---------- 6. 释放 8001 / 8002 ----------
Write-Host "[3/6] 释放 8001 / 8002 端口 ..." -ForegroundColor Yellow
Stop-PortProcess -Port $backendPort  -Label "后端"
Stop-PortProcess -Port $frontendPort -Label "前端"

# ---------- 7. 启动 MySQL ----------
Write-Host "[4/6] 启动干净的 MySQL 实例 ..." -ForegroundColor Yellow
$still = Get-NetTCPConnection -State Listen -LocalPort 3306 -ErrorAction SilentlyContinue | Select-Object -First 1
if ($still) {
    Write-Host "    端口 3306 仍被 PID $($still.OwningProcess) 占用, 强制停止 ..." -ForegroundColor Yellow
    Stop-Process -Id $still.OwningProcess -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 2
}
if (-not (Test-Path $mysqldPath)) {
    Write-Host "    [错误] 找不到 mysqld: $mysqldPath" -ForegroundColor Red
    exit 1
}
if (-not (Test-Path $mysqlDatadir)) {
    Write-Host "    [错误] MySQL 数据目录不存在: $mysqlDatadir" -ForegroundColor Red
    exit 1
}
Start-Process -FilePath $mysqldPath -ArgumentList "--datadir=`"$mysqlDatadir`" --port=3306" -WindowStyle Hidden
Write-Host "    等待 MySQL 就绪 (端口 3306) ..." -ForegroundColor Gray
$ready = $false
for ($i = 0; $i -lt 40; $i++) {
    Start-Sleep -Seconds 1
    if (Get-NetTCPConnection -State Listen -LocalPort 3306 -ErrorAction SilentlyContinue) {
        $ready = $true
        break
    }
}
if ($ready) { Write-Host "    MySQL 已就绪" -ForegroundColor Green }
else        { Write-Host "    [警告] MySQL 40 秒内未就绪, 请稍后手动检查端口 3306" -ForegroundColor Yellow }

# ---------- 8. Neo4j 状态检查（不重启） ----------
Write-Host "[5/6] 依赖状态检查 ..." -ForegroundColor Yellow
$neo = Get-NetTCPConnection -State Listen -LocalPort 7687 -ErrorAction SilentlyContinue | Select-Object -First 1
if ($neo) {
    Write-Host "    Neo4j        已在 7687 运行 (PID $($neo.OwningProcess)), 由 Neo4j Desktop 管理, 未改动" -ForegroundColor Green
} else {
    Write-Host "    Neo4j        未运行 (如需启动请在 Neo4j Desktop 中点击 Start)" -ForegroundColor DarkYellow
}

# ---------- 9. 启动后端 (8002) ----------
Write-Host "[6/6] 启动后端 (端口 $backendPort) ..." -ForegroundColor Green
$venvPython = Join-Path $backendDir "venv\Scripts\python.exe"
if (Test-Path -LiteralPath $venvPython -PathType Leaf) {
    $pythonCommand = "& '$venvPython'"
} elseif (Get-Command python -ErrorAction SilentlyContinue) {
    $pythonCommand = "python"
} elseif (Get-Command py -ErrorAction SilentlyContinue) {
    $pythonCommand = "py"
} else {
    Write-Host "    [错误] 未找到 Python。请先创建 backend\venv 或安装 Python。" -ForegroundColor Red
    exit 1
}

$backendCommand = @(
    "Write-Host 'Backend: http://localhost:$backendPort' -ForegroundColor Green;"
    "$pythonCommand -m uvicorn main:app --host 0.0.0.0 --port $backendPort --reload"
) -join " "
Start-PowerShellWindow -Title "$systemName Backend" -WorkingDirectory $backendDir -Command $backendCommand

# ---------- 10. 启动前端 (8001) ----------
Write-Host "        启动前端 (端口 $frontendPort) ..." -ForegroundColor Green
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    Write-Host "    [错误] 未找到 npm。请安装 Node.js 20+ 并在 frontend 目录执行 npm install。" -ForegroundColor Red
    exit 1
}
if (-not (Test-Path -LiteralPath (Join-Path $frontendDir "node_modules") -PathType Container)) {
    Write-Host "    提示: frontend\node_modules 不存在, 如启动失败请先在 frontend 目录执行 npm install" -ForegroundColor Yellow
}

$frontendCommand = @(
    ('$env:PORT = ''{0}'';' -f $frontendPort)
    ('$env:WINDEYE_API_TARGET = ''http://127.0.0.1:{0}'';' -f $backendPort)
    "Write-Host 'Frontend: http://localhost:$frontendPort' -ForegroundColor Green;"
    "npm run dev"
) -join " "
Start-PowerShellWindow -Title "$systemName Frontend" -WorkingDirectory $frontendDir -Command $frontendCommand

# ---------- 11. 小结 ----------
Start-Sleep -Seconds 2
Write-Host ""
Write-Host "=== 启动完成 ===" -ForegroundColor Cyan
Write-Host "前端:      http://localhost:$frontendPort" -ForegroundColor Cyan
Write-Host "后端:      http://localhost:$backendPort" -ForegroundColor Cyan
Write-Host "API 文档:  http://localhost:$backendPort/docs" -ForegroundColor Cyan
Write-Host ""
Write-Host "后端与前端分别在独立 PowerShell 窗口中运行; 关闭窗口即停止对应服务。" -ForegroundColor DarkGray
