# Upload a rendered configuration and its allowlisted logging plugin together.
param(
    [Parameter(Mandatory=$true)][string]$ResourceGroupName,
    [Parameter(Mandatory=$true)][string]$StorageAccountName,
    [Parameter(Mandatory=$true)][string]$SubscriptionId,
    [string]$KongConfigPath = "$PSScriptRoot\..\kong.yaml",
    [string]$FileShareName = "kong-config",
    [Parameter(Mandatory=$true)][string]$ApimGatewayHost,
    [string]$KongConsumerApiKey = $env:KONG_CONSUMER_API_KEY
)

$ErrorActionPreference = 'Stop'
. "$PSScriptRoot\render-kong-config.ps1"
$config = Get-KongRenderedConfig -ConfigPath $KongConfigPath -ApimGatewayHost $ApimGatewayHost -KongConsumerApiKey $KongConsumerApiKey
$pluginRoot = Join-Path $PSScriptRoot '..\plugins\aifactory-finops'
foreach ($file in @('handler.lua', 'schema.lua')) {
    if (-not (Test-Path -LiteralPath (Join-Path $pluginRoot $file) -PathType Leaf)) {
        throw 'Kong metadata logging plugin is missing.'
    }
}

$workDirectory = Join-Path (Get-Location) ('.kong-upload-' + [guid]::NewGuid().ToString('N'))
$previousStorageKey = $env:AZURE_STORAGE_KEY
try {
    New-Item -ItemType Directory -Path $workDirectory | Out-Null
    if (-not $IsWindows) { & chmod 700 $workDirectory }
    $renderedPath = Join-Path $workDirectory 'kong.yaml'
    [System.IO.File]::WriteAllText($renderedPath, $config, [System.Text.UTF8Encoding]::new($false))
    if (-not $IsWindows) { & chmod 600 $renderedPath }

    $env:AZURE_STORAGE_KEY = az storage account keys list --subscription $SubscriptionId --resource-group $ResourceGroupName --account-name $StorageAccountName --query '[0].value' -o tsv --only-show-errors
    if ($LASTEXITCODE -ne 0 -or -not $env:AZURE_STORAGE_KEY) { throw 'Unable to retrieve configuration storage credential.' }
    foreach ($directory in @('kong', 'kong/plugins', 'kong/plugins/aifactory-finops')) {
        az storage directory create --share-name $FileShareName --name $directory --account-name $StorageAccountName --output none --only-show-errors
        if ($LASTEXITCODE -ne 0) { throw 'Unable to prepare Kong plugin directory.' }
    }
    foreach ($file in @('handler.lua', 'schema.lua')) {
        az storage file upload --share-name $FileShareName --source (Join-Path $pluginRoot $file) --path "kong/plugins/aifactory-finops/$file" --account-name $StorageAccountName --overwrite --output none --only-show-errors
        if ($LASTEXITCODE -ne 0) { throw 'Unable to upload Kong metadata plugin.' }
    }
    az storage file upload --share-name $FileShareName --source $renderedPath --path 'kong.yaml' --account-name $StorageAccountName --overwrite --output none --only-show-errors
    if ($LASTEXITCODE -ne 0) { throw 'Unable to upload rendered Kong configuration.' }
    Write-Host 'Kong configuration and metadata plugin uploaded. Runtime loading and ingestion still require verification.'
} finally {
    $env:AZURE_STORAGE_KEY = $previousStorageKey
    if (Test-Path -LiteralPath $workDirectory) {
        Remove-Item -LiteralPath $workDirectory -Recurse -Force
    }
}
