param([switch]$Discord, [switch]$ApiOnly, [switch]$Qwen, [switch]$Remote, [switch]$Web, [string]$LoraAdapter)
$ErrorActionPreference = 'Stop'
Push-Location $PSScriptRoot
$api = $null
$media = $null
$llama = $null
$streamlit = $null
$tunnel = $null

function Wait-Local($Uri, $Process) {
    for ($attempt = 0; $attempt -lt 60; $attempt++) {
        if ($Process.HasExited) { throw "Local process exited. Check .local/startup." }
        try { Invoke-RestMethod $Uri -TimeoutSec 2 | Out-Null; return }
        catch { Start-Sleep -Seconds 1 }
    }
    throw "Timed out waiting for $Uri"
}

try {
    if ($LoraAdapter) {
        if (!$Qwen) { throw 'A GGUF adapter requires -Qwen.' }
        $LoraAdapter = (Resolve-Path -LiteralPath $LoraAdapter).Path
        if ($LoraAdapter -match ',' -or [IO.Path]::GetExtension($LoraAdapter) -ne '.gguf') {
            throw 'Use a single .gguf adapter file with a comma-free path.'
        }
        $adapterFile = [IO.File]::OpenRead($LoraAdapter)
        try {
            $header = New-Object byte[] 4
            if ($adapterFile.Read($header, 0, 4) -ne 4 -or [Text.Encoding]::ASCII.GetString($header) -ne 'GGUF') {
                throw 'The adapter does not have a GGUF header.'
            }
        } finally {
            $adapterFile.Dispose()
        }
    }
    if (!(Test-Path .env)) { throw 'Create .env using .env.example.' }
    $env:PYTHONPATH = Join-Path $PWD 'src'
    $env:HF_HUB_OFFLINE = '1'
    $env:TRANSFORMERS_OFFLINE = '1'
    $env:LANGSMITH_TRACING = 'false'
    $env:MLFLOW_ALLOW_FILE_STORE = "true"
    $python = (Resolve-Path .local/run-env/Scripts/python.exe).Path
    & $python -m dotenv -f .env run -- $python -m maintidoc.security
    if ($LASTEXITCODE) { throw 'Set MAINTIDOC_IDENTITIES in .env.' }
    if (Get-NetTCPConnection -State Listen -LocalPort 8765 -ErrorAction SilentlyContinue) {
        throw 'Port 8765 is already in use.'
    }
    docker compose up -d --pull never --wait
    if ($LASTEXITCODE) { throw 'PostgreSQL did not start.' }
    & $python -m dotenv -f .env run -- $python -m maintidoc migrate
    if ($LASTEXITCODE) { throw 'Database migration failed.' }
    New-Item -ItemType Directory -Force .local/startup | Out-Null
    if ($Qwen) {
        function LocalSetting($name) {
            return node --env-file=.env -p "process.env.$name"
        }
        $engine = LocalSetting 'MAINTIDOC_LLAMA_SERVER'
        $model = LocalSetting 'MAINTIDOC_QWEN_MODEL'
        $projector = LocalSetting 'MAINTIDOC_QWEN_MMPROJ'
        foreach ($path in @($engine, $model, $projector)) {
            if (!$path -or !(Test-Path -LiteralPath $path)) { throw 'Set the three local llama.cpp/Qwen paths in .env.' }
        }
        if (Get-NetTCPConnection -State Listen -LocalPort 8781 -ErrorAction SilentlyContinue) { throw 'Port 8781 is already in use.' }
        $llamaArgs = @('-m', ('"' + $model + '"'), '--mmproj', ('"' + $projector + '"'),
            '--host','127.0.0.1','--port','8781','-c','4096','-np','1','-ngl','99','--alias','qwen-local','--offline')
        if ($LoraAdapter) { $llamaArgs += @('--lora', ('"' + $LoraAdapter + '"')) }
        $llama = Start-Process -FilePath $engine -ArgumentList $llamaArgs -PassThru -WindowStyle Hidden -RedirectStandardOutput .local/startup/llama.out.log -RedirectStandardError .local/startup/llama.err.log
        Wait-Local 'http://127.0.0.1:8781/health' $llama
        $env:MAINTIDOC_LLM_BASE_URL = 'http://127.0.0.1:8781/v1'
        $env:MAINTIDOC_LLM_MODEL = 'qwen-local'
        $env:MAINTIDOC_LLM_MAX_TOKENS = '384'
        $env:MAINTIDOC_LLM_API_KEY = ''
        $env:MAINTIDOC_VISION_BASE_URL = $env:MAINTIDOC_LLM_BASE_URL
        $env:MAINTIDOC_VISION_MODEL = $env:MAINTIDOC_LLM_MODEL
        Write-Host 'Explicit Qwen mode is active for this run.'
    }
    if ($Remote) { $env:MAINTIDOC_REMOTE_HOSTS = '*.trycloudflare.com' }
    $api = Start-Process -FilePath $python -ArgumentList '-m','uvicorn','maintidoc.web:app','--host','127.0.0.1','--port','8765','--ws-max-size','31457280','--env-file','.env' -PassThru -WindowStyle Hidden -RedirectStandardOutput .local/startup/api.out.log -RedirectStandardError .local/startup/api.err.log
    Wait-Local 'http://127.0.0.1:8765/health' $api
    if ($Discord -or $Web -or $Remote) {
        $mediaPython = node --env-file=.env -p 'process.env.MAINTIDOC_MEDIA_PYTHON'
        if (!(Test-Path -LiteralPath $mediaPython)) { throw 'Configure MAINTIDOC_MEDIA_PYTHON in .env.' }
        if (Get-NetTCPConnection -State Listen -LocalPort 8780 -ErrorAction SilentlyContinue) { throw 'Port 8780 is already in use.' }
        $media = Start-Process -FilePath $mediaPython -ArgumentList '-m','uvicorn','media:app','--app-dir','scripts/discord','--host','127.0.0.1','--port','8780','--env-file','.env' -PassThru -WindowStyle Hidden -RedirectStandardOutput .local/startup/media.out.log -RedirectStandardError .local/startup/media.err.log
        Wait-Local 'http://127.0.0.1:8780/health' $media
    }
    if ($Remote) {
        $cloudflared = Get-Command cloudflared.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source
        if (!$cloudflared) { $cloudflared = (Resolve-Path .local/tunnel/cloudflared.exe).Path }
        $tunnel = Start-Process -FilePath $cloudflared -ArgumentList 'tunnel','--url','http://127.0.0.1:8765','--no-autoupdate' -PassThru -WindowStyle Hidden -RedirectStandardOutput .local/startup/tunnel.out.log -RedirectStandardError .local/startup/tunnel.err.log
        for ($attempt = 0; $attempt -lt 35; $attempt++) {
            if ($tunnel.HasExited) { throw 'Cloudflare Tunnel exited. See .local/startup/tunnel.err.log.' }
            $match = Select-String -Path .local/startup/tunnel.err.log -Pattern 'https://[a-z0-9-]+\.trycloudflare\.com' | Select-Object -First 1
            if ($match) { Write-Host ('Remote workspace ' + $match.Matches[0].Value + '/app'); break }
            Start-Sleep -Seconds 1
        }
    }
    Write-Host 'Local workspace http://127.0.0.1:8765/app'
    $streamlitArgs = @('-m','streamlit','run','scripts/streamlit_app.py','--server.address','127.0.0.1',
        '--server.port','8501','--server.headless','true','--browser.gatherUsageStats','false')
    if ($Discord) {
        if (!$ApiOnly) {
            $streamlit = Start-Process -FilePath $python -ArgumentList $streamlitArgs -PassThru -WindowStyle Hidden -RedirectStandardOutput .local/startup/streamlit.out.log -RedirectStandardError .local/startup/streamlit.err.log
            Wait-Local 'http://127.0.0.1:8501/_stcore/health' $streamlit
        }
        & node --use-system-ca scripts/discord/bot.mjs
    } elseif ($ApiOnly) {
        Write-Host 'MaintiDoc API available on http://127.0.0.1:8765.'
        while (!$api.HasExited) { Start-Sleep -Seconds 1 }
    } else {
        & $python @streamlitArgs
    }
    if ($LASTEXITCODE) { throw 'MaintiDoc exited with an error.' }
} finally {
    foreach ($process in @($tunnel, $media, $streamlit, $api, $llama)) {
        if ($process -and !$process.HasExited) {
            Get-CimInstance Win32_Process -Filter "ParentProcessId=$($process.Id)" |
                ForEach-Object { Stop-Process -Id $_.ProcessId -ErrorAction SilentlyContinue }
            Stop-Process -Id $process.Id -ErrorAction SilentlyContinue
        }
    }
    Pop-Location
}
