$ErrorActionPreference = 'Stop'
$usecases = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$scripts = @(Get-ChildItem -LiteralPath $usecases -Filter Start-Local.ps1 -File -Recurse)
foreach ($file in $scripts) {
    $tokens = $null
    $errors = $null
    [void][System.Management.Automation.Language.Parser]::ParseFile($file.FullName, [ref]$tokens, [ref]$errors)
    if ($errors.Count -ne 0) { throw "Parse failed: $($file.FullName): $errors" }
}
$manifest = Get-Content -LiteralPath (Join-Path $usecases 'local_workflow\manifest.json') -Raw | ConvertFrom-Json
$expected = @($manifest.entries | Where-Object { -not $_.existing })
if ($scripts.Count -ne $expected.Count) { throw "Expected $($expected.Count) branch-supported launchers; found $($scripts.Count)." }
foreach ($entry in $expected) {
    if (-not (Test-Path -LiteralPath (Join-Path $usecases "$($entry.path)\Start-Local.ps1") -PathType Leaf)) {
        throw "Missing supported launcher: $($entry.path)"
    }
}

# Mock only the executable dispatch; the real generated client resolves its included helper.
function Get-Command {
    param($Name, $CommandType, $ErrorAction)
    [pscustomobject]@{ Source = 'Invoke-WorkflowTestPython' }
}
function Invoke-WorkflowTestPython {
    $global:WorkflowTestArguments = @($args)
    $global:LASTEXITCODE = 0
}
$launcher = Join-Path $usecases '40-agent-factory\40-aifactory-agent\Start-Local.ps1'
try {
    & $launcher
    $arguments = $global:WorkflowTestArguments
    if ($arguments[$arguments.IndexOf('--action') + 1] -ne 'Check') { throw 'Default is not Check.' }
    if ($arguments -contains '--allow-azure' -or $arguments -contains '--allow-install' -or $arguments -contains '--allow-write') {
        throw 'Default invocation enabled a side effect.'
    }
    & $launcher -Action Start -AllowAzure -AllowWrite -ConfigFile 'C:\approved path\config.json' -Port 9876
    $arguments = $global:WorkflowTestArguments
    foreach ($value in @('--allow-azure', '--allow-write', 'C:\approved path\config.json', '9876', 'factory-agent')) {
        if ($arguments -notcontains $value) { throw "Missing or split argument: $value" }
    }
    if ($arguments -contains '--allow-install') { throw 'Start unexpectedly enabled package installation.' }
    & $launcher -Action Stop -AllowWrite
    if ($global:WorkflowTestArguments -contains '--allow-azure') { throw 'Stop unnecessarily requests Azure.' }
    Write-Output "Parsed $($scripts.Count) launchers; default/Start/Stop argument forwarding passed with mocked dispatch."
}
finally {
    Remove-Variable WorkflowTestArguments -Scope Global -ErrorAction SilentlyContinue
}
