# =============================================================
# 停止常驻服务：读取 forever.pids 停止 MySQL/后端/前端
# 用法: powershell -ExecutionPolicy Bypass -File .\deploy\windows\stop-forever.ps1
# =============================================================
$ErrorActionPreference = "Continue"

$deployDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$pidFile   = Join-Path $deployDir "forever.pids"

if (-not (Test-Path $pidFile)) {
    Write-Host "未找到 $pidFile（可能从未用 start-forever.ps1 启动过）" -ForegroundColor Yellow
}

# 按 PID 文件停止
if (Test-Path $pidFile) {
    foreach ($line in Get-Content $pidFile) {
        if ($line -match '^(\w+)=(\d+)$') {
            $name = $Matches[1]; $pid = [int]$Matches[2]
            $proc = Get-Process -Id $pid -ErrorAction SilentlyContinue
            if ($proc) {
                Stop-Process -Id $pid -Force -ErrorAction SilentlyContinue
                Write-Host "[$name] PID $pid 已停止" -ForegroundColor Green
            } else {
                Write-Host "[$name] PID $pid 已不在运行" -ForegroundColor DarkGray
            }
        }
    }
    Remove-Item $pidFile -Force
}

# 兜底：按端口清理残留（避免 --reload 孤儿子进程等）
foreach ($entry in @(@(8001, "前端"), @(8002, "后端"), @(3306, "MySQL"))) {
    $port = $entry[0]; $label = $entry[1]
    $conns = Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue
    foreach ($c in $conns) {
        $proc = Get-Process -Id $c.OwningProcess -ErrorAction SilentlyContinue
        if ($proc -and ($proc.ProcessName -match 'node|python|mysqld')) {
            Stop-Process -Id $c.OwningProcess -Force -ErrorAction SilentlyContinue
            Write-Host "[$label] 端口 $port 残留 PID $($c.OwningProcess) 已清理" -ForegroundColor Yellow
        }
    }
}

Write-Host "=== 常驻服务已停止 ===" -ForegroundColor Cyan
