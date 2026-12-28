# =============================================================
# 注册开机自启计划任务（登录时自动运行 start-forever.ps1）
# 需要【管理员】权限运行：
#   右键 PowerShell → 以管理员身份运行 →
#   powershell -ExecutionPolicy Bypass -File .\deploy\windows\install-autostart.ps1
# 卸载: schtasks /Delete /TN "WindeyeDevStart" /F
# =============================================================
$ErrorActionPreference = "Stop"

$deployDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$startScript = Join-Path $deployDir "start-forever.ps1"

if (-not (Test-Path $startScript)) {
    throw "未找到 $startScript"
}

# 当前用户身份运行的登录任务（无需存储密码）
$action = "powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$startScript`""
schtasks /Create /TN "WindeyeDevStart" /TR $action /SC ONLOGON /RL LIMITED /F
if ($LASTEXITCODE -eq 0) {
    Write-Host "开机自启任务已注册：WindeyeDevStart（用户登录时自动启动前后端）" -ForegroundColor Green
    schtasks /Query /TN "WindeyeDevStart"
} else {
    Write-Host "注册失败（退出码 $LASTEXITCODE）。请以管理员身份运行本脚本。" -ForegroundColor Red
}
