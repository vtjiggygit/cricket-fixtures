# Starts the cricket score service (server.py on 127.0.0.1:5210) if it isn't already answering. Meant for the
# "CricketScores-App" scheduled task with a repeating 5-minute trigger, so it doubles as a supervisor - same shape
# as start_news_lite.ps1. Caddy fronts it at https://cricket.vtjiggy.duckdns.org/api/.

$RepoRoot = $PSScriptRoot
$Port = 5210
$LogFile = Join-Path $RepoRoot "supervisor.log"
"$(Get-Date -Format s) invoked" | Out-File -FilePath $LogFile -Append

# The port is the guard (see start_news_lite.ps1: a process check alone once started hundreds of copies).
function Test-Answering([int]$Port) {
    foreach ($attempt in 1..3) {
        $client = New-Object Net.Sockets.TcpClient
        try { if ($client.ConnectAsync("127.0.0.1", $Port).Wait(3000)) { return $true } } catch {} finally { $client.Close() }
        Start-Sleep -Seconds 2
    }
    return $false
}
if (Test-Answering $Port) {
    "$(Get-Date -Format s) already running (answering on $Port)" | Out-File -FilePath $LogFile -Append
    exit 0
}

$PythonW = "C:\Users\vtjig\AppData\Local\Programs\Python\Python312\pythonw.exe"
$env:CRICKET_HOST = "127.0.0.1"
$env:CRICKET_PORT = "$Port"
"$(Get-Date -Format s) starting $PythonW server.py" | Out-File -FilePath $LogFile -Append
try {
    $proc = Start-Process -FilePath $PythonW `
        -ArgumentList @("-u", "server.py") `
        -WorkingDirectory $RepoRoot -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $RepoRoot "server_stdout.log") `
        -RedirectStandardError (Join-Path $RepoRoot "server_stderr.log")
    "$(Get-Date -Format s) Start-Process returned PID $($proc.Id)" | Out-File -FilePath $LogFile -Append
} catch {
    "$(Get-Date -Format s) Start-Process THREW: $($_.Exception.Message)" | Out-File -FilePath $LogFile -Append
}
