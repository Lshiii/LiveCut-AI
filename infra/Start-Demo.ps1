#Requires -Version 5.1
[CmdletBinding()]
param(
    [string]$Port = $env:LIVECUT_DEMO_HOST_PORT,
    [switch]$NoBrowser
)

$ErrorActionPreference = 'Stop'
if (-not $Port) { $Port = '18180' }
if ($Port -cnotmatch '\A[0-9]{1,5}\z' -or [int]$Port -lt 1 -or [int]$Port -gt 65535) {
    throw 'Choose a port from 1 to 65535.'
}
$Port = ([int]$Port).ToString()

$checksums = @{}
foreach ($line in Get-Content -LiteralPath (Join-Path $PSScriptRoot 'SHA256SUMS')) {
    if ($line -cnotmatch '\A([a-f0-9]{64})  ([A-Za-z0-9_.-]+)\z' -or $checksums.ContainsKey($Matches[2])) {
        throw 'SHA256SUMS has an invalid or duplicate entry.'
    }
    $checksums[$Matches[2]] = $Matches[1]
}

function Assert-BundleFile([string]$Name) {
    $actual = (Get-FileHash -LiteralPath (Join-Path $PSScriptRoot $Name) -Algorithm SHA256).Hash
    if (-not $checksums.ContainsKey($Name) -or $actual.ToLowerInvariant() -cne $checksums[$Name]) {
        throw "Checksum mismatch for $Name. Extract a fresh copy of the demo package."
    }
}

Assert-BundleFile 'build.json'
Assert-BundleFile 'compose.json'
$build = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'build.json') -Raw | ConvertFrom-Json
if ($build.platform -cne 'linux/amd64' -or $build.source_commit -cnotmatch '\A[a-f0-9]{40}\z' -or
    $build.image -cne "livecut-ai-demo:git-$($build.source_commit)" -or
    $build.image_id -cnotmatch '\Asha256:[a-f0-9]{64}\z') {
    throw 'Invalid build.json in the demo package.'
}

$docker = (Get-Command docker -CommandType Application | Select-Object -First 1).Source
$engine = & $docker info --format '{{.OSType}}/{{.Architecture}}'
if ($LASTEXITCODE -ne 0 -or $engine -cnotin @('linux/x86_64', 'linux/amd64')) {
    throw 'Start an x64 Docker engine in Linux container mode.'
}

$loaded = & $docker image ls --no-trunc --format '{{.ID}}' $build.image
if ($LASTEXITCODE -ne 0) { throw 'Docker could not check the demo image.' }
if ($loaded -and $loaded -cne $build.image_id) {
    throw 'This demo tag already points to a different image. Use a fresh Docker environment for this package.'
}
if (-not $loaded) {
    $archive = 'livecut-demo-image.tar.gz'
    Assert-BundleFile $archive
    & $docker image load --input (Join-Path $PSScriptRoot $archive)
    if ($LASTEXITCODE -ne 0) { throw 'Docker could not load the demo image.' }
}
$identity = & $docker image inspect --format '{{.Id}} {{.Os}}/{{.Architecture}}' $build.image
if ($LASTEXITCODE -ne 0 -or $identity -cne "$($build.image_id) linux/amd64") {
    throw 'The loaded demo image does not match build.json.'
}

$compose = @('compose', '--project-directory', $PSScriptRoot, '-f', (Join-Path $PSScriptRoot 'compose.json'))
$previousPort = $env:LIVECUT_DEMO_HOST_PORT
try {
    $env:LIVECUT_DEMO_HOST_PORT = $Port
    & $docker @compose up --no-build --wait --wait-timeout 150
    if ($LASTEXITCODE -ne 0) { throw 'The demo did not become ready. Check the Docker Compose logs.' }
    $ready = & $docker @compose exec -T demo cat /tmp/livecut-demo-ready
    if ($LASTEXITCODE -ne 0 -or $ready -isnot [string] -or
        $ready -cnotmatch '\A/\?job=[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}\z') {
        throw 'The running demo did not return a valid prepared job URL.'
    }
    $url = "http://127.0.0.1:${Port}$ready"
    Write-Output "Open the demo: $url"
    if (-not $NoBrowser) {
        try { Start-Process $url } catch { Write-Warning 'Open the URL above in your browser.' }
    }
} finally {
    $env:LIVECUT_DEMO_HOST_PORT = $previousPort
}
