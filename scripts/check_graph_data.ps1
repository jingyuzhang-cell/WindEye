$sw = [diagnostics.stopwatch]::StartNew()
try {
  $r = Invoke-WebRequest -Uri 'http://10.0.226.101:8001/api/v1/graph/data' -UseBasicParsing -TimeoutSec 60 -ErrorAction Stop
  $sw.Stop()
  Write-Output "STATUS: $($r.StatusCode)"
  $body = $r.Content
  if ($body -ne $null) { Write-Output "LENGTH: $($body.Length)"; $s = $body; if ($s.Length -gt 1000) { $s = $s.Substring(0,1000) }; Write-Output 'SAMPLE:'; Write-Output $s }
  Write-Output ("TIME_MS: {0}" -f $sw.ElapsedMilliseconds)
} catch { Write-Output ("ERROR: {0}" -f $_.Exception.Message) }
