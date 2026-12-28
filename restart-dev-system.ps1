<#
  restart-dev-system.ps1
  ======================================================================
  资本市场风险协同监管与可信安全评测工具 —— 彻底清理旧进程 + 重启开发系统
  ----------------------------------------------------------------------
  用法（必须管理员权限）:
    方式一: 右键本文件 -> "使用 PowerShell 运行"
    方式二: 以管理员身份打开 PowerShell, 然后执行:
              cd "C:\Users\a\Desktop\资本市场风险协同监管与可信安全评测工具"
              .\restart-dev-system.ps1

  本脚本会做什么:
    1. 停止所有本项目相关的旧/重复进程 (重复的 MySQL、残留的 node/python)
    2. 释放 8001 / 8002 端口
    3. 启动一个干净的 MySQL 实例 (端口 3306)
    4. 调用 start.ps1 启动后端 (8002) 与前端 (8001)

  本脚本不会做什么 (有意跳过):
    - Neo4j (端口 7687/7474): 运行正常, 由 Neo4j Desktop 管理, 不重启
    - PostgreSQL (服务 postgresql-x64-16): 本项目代码未使用, 不重启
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
$scriptDir    = Split-Path -Parent $MyInvocation.MyCommand.Path
$mysqldPath   = "C:\Program Files\MySQL\MySQL Server 8.4\bin\mysqld.exe"
$mysqlDatadir = "C:\Users\a\mysql_data"

# 用于识别"本项目进程"的命令行关键字 (覆盖两个副本目录与后端启动命令)
$projectMarkers = @("资本市场风险协同监管", "windeye", "uvicorn", "main:app")

Write-Host ""
Write-Host "=== 开发系统 彻底清理 + 重启 ===" -ForegroundColor Cyan
Write-Host "脚本目录: $scriptDir" -ForegroundColor DarkGray
Write-Host ""

# ---------- 3. 停止旧的 MySQL 进程 (含重复实例) ----------
Write-Host "[1/5] 清理旧 MySQL 进程 ..." -ForegroundColor Yellow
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

# ---------- 4. 停止项目相关的 node / python 进程 ----------
Write-Host "[2/5] 清理项目相关的 node / python 进程 ..." -ForegroundColor Yellow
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

# ---------- 5. 释放 8001 / 8002 端口 ----------
Write-Host "[3/5] 释放 8001 / 8002 端口 ..." -ForegroundColor Yellow
foreach ($port in @(8001, 8002)) {
    $conns = Get-NetTCPConnection -LocalPort $port -ErrorAction SilentlyContinue |
        Where-Object { $_.OwningProcess -and $_.OwningProcess -ne 0 }
    if ($conns) {
        foreach ($c in ($conns | Select-Object -ExpandProperty OwningProcess -Unique)) {
            Write-Host "    端口 $port 被 PID $c 占用, 停止 ..." -ForegroundColor Yellow
            Stop-Process -Id $c -Force -ErrorAction SilentlyContinue
        }
    } else {
        Write-Host "    端口 $port 空闲" -ForegroundColor Gray
    }
}

# ---------- 6. 启动干净的 MySQL ----------
Write-Host "[4/5] 启动干净的 MySQL 实例 ..." -ForegroundColor Yellow
# 兜底: 确认 3306 已释放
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

# ---------- 7. 报告未改动的依赖 ----------
Write-Host "[5/5] 依赖状态检查 (以下有意不重启) ..." -ForegroundColor Yellow
$neo = Get-NetTCPConnection -State Listen -LocalPort 7687 -ErrorAction SilentlyContinue | Select-Object -First 1
if ($neo) { Write-Host "    Neo4j        已在 7687 运行 (PID $($neo.OwningProcess)), 由 Neo4j Desktop 管理, 未改动" -ForegroundColor Green }
else      { Write-Host "    Neo4j        未运行 (如需启动请在 Neo4j Desktop 中点击 Start)" -ForegroundColor DarkYellow }
$pg = Get-NetTCPConnection -State Listen -LocalPort 5432 -ErrorAction SilentlyContinue | Select-Object -First 1
if ($pg) { Write-Host "    PostgreSQL   已在 5432 运行 (服务 postgresql-x64-16), 本项目未使用, 未改动" -ForegroundColor Green }
else      { Write-Host "    PostgreSQL   未运行 (本项目不使用, 可忽略)" -ForegroundColor DarkGray }

Write-Host ""
Write-Host "=== 清理完成, 调用 start-dev-system.ps1 启动后端 + 前端 ===" -ForegroundColor Cyan
$launcher = Join-Path $scriptDir "start-dev-system.ps1"
if (Test-Path $launcher) {
    & $launcher
} else {
    Write-Host "    [错误] 找不到启动脚本: $launcher" -ForegroundColor Red
    exit 1
}
