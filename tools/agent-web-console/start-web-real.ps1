# start-web-real.ps1 - 一键拉起 Web 原型「真实模式」链路
#   fixture Gateway -> Product Agent(8790) -> CORS 代理(8791)
# 用法（仓库根目录）:
#   powershell -ExecutionPolicy Bypass -File .\tools\agent-web-console\start-web-real.ps1
# 前提: 已生成部署 Token（.local/agent-web-token.txt）；Agent 构建产物存在（agent\build\bin\agent.exe）。
[CmdletBinding()]
param()
$ErrorActionPreference = "Stop"
$root = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent   # repo root
$py = (Get-Command python).Source
$agentExe = Join-Path $root "agent\build\bin\agent.exe"
$stdx = "D:\CangjieMagic\libs\cangjie-stdx-windows-x64-1.0.0.1\windows_x86_64_llvm\dynamic\stdx"
$tokenFile = Join-Path $root ".local\agent-web-token.txt"
if (-not (Test-Path $tokenFile)) { throw "token 文件不存在: $tokenFile" }
$token = (Get-Content $tokenFile -Raw).Trim()

# 1) fixture gateway（随机端口）
$ready = Join-Path $root ".local\real-fixture-ready.json"
Remove-Item $ready -ErrorAction SilentlyContinue
$fixture = Start-Process -FilePath $py -ArgumentList @((Join-Path $root "agent\tests\fixture_gateway.py"), "--ready-file", $ready, "--proxy-capture-file", (Join-Path $root ".local\real-fixture-proxy.txt")) -WindowStyle Hidden -PassThru
$info = $null
for ($i = 0; $i -lt 150; $i++) { if ($fixture.HasExited) { throw "fixture exited early" }; if (Test-Path $ready) { try { $info = Get-Content $ready -Raw | ConvertFrom-Json; if ($info.gateway_port) { break } } catch {} }; Start-Sleep -Milliseconds 100 }
if (-not $info) { throw "fixture not ready" }
$gwPort = [int]$info.gateway_port

# 2) Product Agent
$oldPath = $env:PATH
$env:PATH = "$stdx;$oldPath"
$env:JBG_GATEWAY_BASE_URL = "http://127.0.0.1:$gwPort"
$env:GATEWAY_API_TOKEN = "fixture-sentinel-token"
$env:JBG_AGENT_API_TOKEN = $token
$env:JBG_AGENT_PORT = "8790"
$agent = Start-Process -FilePath $agentExe -ArgumentList @("--serve") -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $root ".local\real-agent.out") -RedirectStandardError (Join-Path $root ".local\real-agent.err")
$healthy = $false
for ($i = 0; $i -lt 150; $i++) { if ($agent.HasExited) { throw "agent exited early" }; $r = & curl.exe --noproxy '*' -s -m 1 "http://127.0.0.1:8790/health" 2>$null; if ($r -match '"ok":true') { $healthy = $true; break }; Start-Sleep -Milliseconds 100 }
if (-not $healthy) { throw "agent not healthy" }

# 3) CORS 代理
$proxy = Start-Process -FilePath $py -ArgumentList @((Join-Path $PSScriptRoot "cors_proxy.py"), "--listen-port", "8791", "--upstream", "http://127.0.0.1:8790") -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $root ".local\real-proxy.out") -RedirectStandardError (Join-Path $root ".local\real-proxy.err")
Start-Sleep -Seconds 2
$env:PATH = $oldPath
$enc = [Uri]::EscapeDataString($token)
$html = (Join-Path $PSScriptRoot "index.html").Replace(" ", "%20")
$url = "file:///$html" + "?base=http%3A%2F%2F127.0.0.1%3A8791&token=$enc&demo=0"
Write-Host "链路上线：fixture=$gwPort agent=8790 proxy=8791"
Write-Host "真实模式页面 URL（已含 token，请勿外发）:"
Write-Host $url
Write-Host "PID: fixture=$($fixture.Id) agent=$($agent.Id) proxy=$($proxy.Id)"
