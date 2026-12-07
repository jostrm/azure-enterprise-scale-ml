function Get-KongRenderedConfig {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory=$true)][string]$ConfigPath,
        [Parameter(Mandatory=$true)][AllowEmptyString()][string]$ApimGatewayHost,
        [Parameter(Mandatory=$true)][AllowEmptyString()][string]$KongConsumerApiKey
    )

    $ErrorActionPreference = 'Stop'
    if ($ApimGatewayHost.Length -gt 253 -or $ApimGatewayHost -notmatch '\A(?=.{1,253}\z)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\z') {
        throw 'APIM gateway must be a DNS hostname without protocol, port or path.'
    }
    if ([string]::IsNullOrWhiteSpace($KongConsumerApiKey) -or $KongConsumerApiKey.Length -gt 512 -or $KongConsumerApiKey -match '[\x00-\x20\x7f]' -or $KongConsumerApiKey -match '\A\$(?:\([^)]+\)|\{[^}]+\})\z') {
        throw 'Kong key must contain 1-512 non-whitespace, non-control characters.'
    }
    $config = Get-Content -LiteralPath $ConfigPath -Raw
    $placeholders = [regex]::Matches($config, '\$\{[^}]+\}') | ForEach-Object { $_.Value }
    if ($placeholders.Count -ne 2 -or '${APIM_GATEWAY_HOST}' -notin $placeholders -or '${KONG_CONSUMER_API_KEY}' -notin $placeholders) {
        throw 'Kong template must contain exactly the two supported placeholders.'
    }
    # JSON strings are valid YAML scalars and cannot inject new YAML structure.
    $hostScalar = ConvertTo-Json -InputObject $ApimGatewayHost -Compress
    $keyScalar = ConvertTo-Json -InputObject $KongConsumerApiKey -Compress
    return [regex]::Replace($config, '(?<quote>["'']?)\$\{(?<name>[^}]+)\}\k<quote>', {
        param($match)
        if ($match.Groups['name'].Value -eq 'APIM_GATEWAY_HOST') { return $hostScalar }
        return $keyScalar
    })
}
