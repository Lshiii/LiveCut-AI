param(
    [string]$EnvFile = '.env.java',
    [string]$JavaUrl = 'http://127.0.0.1:8080',
    [string]$WorkerId = 'worker-local',
    [string]$JobId = '',
    [string]$ReuseAsrJob = '',
    [ValidateSet('', 'poll', 'kafka')]
    [string]$DispatchMode = '',
    [string]$KafkaBootstrapServers = '',
    [ValidateRange(10, 3600)]
    [double]$ReconcileSeconds = 60,
    [ValidateSet('', 'MEDIA', 'ASR', 'SEGMENT', 'TIMELINE', 'EXPORT_CLIP', 'CAPTION_PROOFREAD', 'ANCHOR_CLIP', 'AGENT_VISUAL', 'AGENT_VISUAL_FOCUS', 'AGENT_EVIDENCE', 'VISUAL_ROUGH_CUT')]
    [string]$StageType = '',
    [ValidateScript({ -not [double]::IsNaN($_) -and -not [double]::IsInfinity($_) -and $_ -ge 0 -and $_ -le 3600 })]
    [double]$RegistrationWaitSeconds = 45,
    [ValidateScript({ -not [double]::IsNaN($_) -and -not [double]::IsInfinity($_) -and $_ -ge 0 -and $_ -le 3600 })]
    [double]$ReconnectWaitSeconds = 180,
    [switch]$Once,
    [switch]$CachedAnswerReplayOnly,
    [switch]$MinimalDependencies,
    [switch]$CheckText
)
$ErrorActionPreference = 'Stop'
if ($CheckText) {
    $workerParameters = @($PSBoundParameters.Keys | Where-Object { $_ -notin @('CheckText', 'EnvFile') })
    if ($args.Count -gt 0 -or $workerParameters.Count -gt 0) { throw '-CheckText only accepts -EnvFile.' }
}
if ($CachedAnswerReplayOnly -and ($ReuseAsrJob -or ($StageType -and $StageType -ne 'AGENT_EVIDENCE'))) {
    throw 'Cached answer replay only supports AGENT_EVIDENCE and cannot submit or reuse ASR.'
}
if ($ReuseAsrJob -and (-not $Once -or $StageType -ne 'ASR' -or -not $JobId)) {
    throw 'ASR reuse requires -JobId, -StageType ASR and -Once.'
}
$repoRoot = Split-Path -Parent $PSScriptRoot
$configPath = if ([IO.Path]::IsPathRooted($EnvFile)) { $EnvFile } else { Join-Path $repoRoot $EnvFile }
if (-not (Test-Path -LiteralPath $configPath -PathType Leaf)) { throw 'Missing private Worker configuration; see docs/09-Python计算Worker.md.' }
$original = @{}
try {
    foreach ($entry in [IO.File]::ReadAllLines($configPath)) {
        if ([string]::IsNullOrWhiteSpace($entry) -or $entry.TrimStart().StartsWith('#')) { continue }
        if ($entry -notmatch '^(LIVECUT_[A-Z0-9_]+)=(.*)$') { throw 'Only LIVECUT_ environment entries are accepted.' }
        $entryName, $entryValue = $Matches[1], $Matches[2]
        if ($original.ContainsKey($entryName)) { throw 'Duplicate environment variable.' }
        $original[$entryName] = [Environment]::GetEnvironmentVariable($entryName, 'Process')
        [Environment]::SetEnvironmentVariable($entryName, $entryValue, 'Process')
    }
    if ($CheckText) {
        # --no-sync does not control uv's Python interpreter downloads.
        $original['UV_PYTHON_DOWNLOADS'] = [Environment]::GetEnvironmentVariable('UV_PYTHON_DOWNLOADS', 'Process')
        [Environment]::SetEnvironmentVariable('UV_PYTHON_DOWNLOADS', 'never', 'Process')
        Push-Location $repoRoot
        try {
            & uv run --frozen --no-sync python -m livecut check-text
            if ($LASTEXITCODE -ne 0) { throw "Text model check exited with code $LASTEXITCODE." }
        } finally { Pop-Location }
        return
    }
    $storage = if ($env:LIVECUT_STORAGE_ROOT) { $env:LIVECUT_STORAGE_ROOT } else { '../storage' }
    if (-not [IO.Path]::IsPathRooted($storage)) { $storage = [IO.Path]::GetFullPath((Join-Path (Join-Path $repoRoot 'backend-java') $storage)) }
    $selectedDispatch = if ($DispatchMode) { $DispatchMode } elseif ($env:LIVECUT_DISPATCH_MODE) { $env:LIVECUT_DISPATCH_MODE } else { 'poll' }
    if ($selectedDispatch -notin @('poll', 'kafka')) { throw 'Invalid dispatch mode; use poll or kafka.' }
    if ($selectedDispatch -eq 'kafka' -and $Once) { throw 'Kafka dispatch is continuous; omit -Once.' }
    $dependencyArgs = if ($MinimalDependencies) { @('run', '--no-dev') } else { @('run', '--extra', 'ocr') }
    if ($selectedDispatch -eq 'kafka') { $dependencyArgs += @('--extra', 'kafka') }
    # Use the Python module entry point, as the link-import launcher does.
    $launchArgs = $dependencyArgs + @('python', '-m', 'livecut', 'worker', '--dispatch-mode', $selectedDispatch, '--java-url', $JavaUrl,
        '--worker-id', $WorkerId, '--storage-root', $storage,
        '--journal-dir', (Join-Path $repoRoot "data/worker-journals/$WorkerId"),
        '--registration-wait-seconds', $RegistrationWaitSeconds.ToString([Globalization.CultureInfo]::InvariantCulture),
        '--reconnect-wait-seconds', $ReconnectWaitSeconds.ToString([Globalization.CultureInfo]::InvariantCulture))
    if ($selectedDispatch -eq 'kafka') {
        if ($PSBoundParameters.ContainsKey('ReconcileSeconds')) { $launchArgs += @('--reconcile-seconds', $ReconcileSeconds.ToString([Globalization.CultureInfo]::InvariantCulture)) }
        if ($KafkaBootstrapServers) { $launchArgs += @('--kafka-bootstrap-servers', $KafkaBootstrapServers) }
    }
    if ($WorkerId -notmatch '^[A-Za-z0-9_-]{1,100}$') { throw 'Invalid worker identifier.' }
    if ($StageType) { $launchArgs += @('--stage-type', $StageType) }
    if ($JobId) { $launchArgs += @('--job-id', $JobId) }
    if ($ReuseAsrJob) { $launchArgs += @('--reuse-asr-job', $ReuseAsrJob) }
    if ($Once) { $launchArgs += '--once' }
    if ($CachedAnswerReplayOnly) { $launchArgs += '--cached-answer-replay-only' }
    Push-Location $repoRoot
    try {
        & uv @launchArgs
        if ($LASTEXITCODE -ne 0) { throw "Worker exited with code $LASTEXITCODE." }
    } finally { Pop-Location }
} finally {
    foreach ($entryName in $original.Keys) {
        $previous = $original[$entryName]
        if ($null -eq $previous) { $previous = [NullString]::Value }
        [Environment]::SetEnvironmentVariable($entryName, $previous, 'Process')
    }
}
