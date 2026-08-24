param(
    [Parameter(Mandatory = $true)][string]$CredentialDir,
    [string]$RuntimeConfig = (Join-Path (Split-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) -Parent) ".local\ws63\runtime.json"),
    [string]$IamEndpoint = $env:IAM_ENDPOINT,
    [switch]$RunCommands,
    [string]$EvidenceRoot = (Join-Path (Split-Path (Split-Path (Split-Path $PSScriptRoot -Parent) -Parent) -Parent) ".local\ws63\evidence\cloud")
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

function Resolve-RequiredFile([string]$Path, [string]$Label) {
    $resolved = Resolve-Path -LiteralPath $Path -ErrorAction SilentlyContinue
    if (-not $resolved -or -not (Test-Path -LiteralPath $resolved.ProviderPath -PathType Leaf)) {
        throw "$Label not found: $Path"
    }
    $resolved.ProviderPath
}

function Read-FieldMap([string]$Path) {
    $fields = @{}
    foreach ($line in Get-Content -LiteralPath $Path -Encoding UTF8) {
        $match = [Regex]::Match([string]$line, '^\s*([^:=：]+)\s*[:=：]\s*(.*?)\s*$')
        if ($match.Success) {
            $fields[$match.Groups[1].Value.Trim()] = $match.Groups[2].Value.Trim()
        }
    }
    $fields
}

function Read-Projects([string]$Path) {
    $projects = @()
    $current = [ordered]@{}
    foreach ($line in Get-Content -LiteralPath $Path -Encoding UTF8) {
        $match = [Regex]::Match([string]$line, '^\s*([^:=：]+)\s*[:=：]\s*(.*?)\s*$')
        if (-not $match.Success) { continue }
        $name = $match.Groups[1].Value.Trim()
        $current[$name] = $match.Groups[2].Value.Trim()
        if ($name -eq "项目ID") {
            $projects += [pscustomobject]$current
            $current = [ordered]@{}
        }
    }
    $projects
}

function Get-RequiredField([hashtable]$Fields, [string]$Name, [string]$Source) {
    $value = [string]$Fields[$Name]
    if ([string]::IsNullOrWhiteSpace($value)) { throw "$Source is missing field: $Name" }
    $value
}

function Invoke-IotdaRequest([string]$Method, [string]$Path, [object]$Body = $null) {
    $parameters = @{
        Uri = $script:IotdaEndpoint + $Path
        Method = $Method
        Headers = $script:IotdaHeaders
        ContentType = "application/json"
    }
    if ($null -ne $Body) { $parameters.Body = $Body | ConvertTo-Json -Depth 10 -Compress }
    Invoke-RestMethod @parameters
}

function Invoke-DeviceCommand([string]$Name, [hashtable]$Arguments) {
    $body = [ordered]@{ command_name = $Name; paras = $Arguments }
    $response = Invoke-IotdaRequest "POST" $script:CommandPath $body
    $deviceResponse = $response.response
    $errorProperty = if ($deviceResponse.paras) { $deviceResponse.paras.PSObject.Properties["error_code"] } else { $null }
    [pscustomobject]@{
        command = $Name
        result_code = [int]$deviceResponse.result_code
        error_code = if ($errorProperty) { [string]$errorProperty.Value } else { "" }
    }
}

function Get-ReportedProperties([object]$Shadow, [string]$ServiceId) {
    $services = @()
    foreach ($name in @("shadow", "device_shadow", "services")) {
        $property = $Shadow.PSObject.Properties[$name]
        if ($null -eq $property) { continue }
        $value = $property.Value
        if ($null -ne $value -and $value.PSObject.Properties["services"]) {
            $services += @($value.services)
        } else {
            $services += @($value)
        }
    }
    foreach ($service in $services) {
        if ($null -eq $service -or [string]$service.service_id -cne $ServiceId) { continue }
        if ($service.reported -and $service.reported.PSObject.Properties["properties"]) {
            return $service.reported.properties
        }
        if ($service.reported) { return $service.reported }
        if ($service.properties) { return $service.properties }
    }
    $null
}

$runId = "{0}-{1}" -f ([DateTimeOffset]::Now.ToString("yyyyMMdd-HHmmss")), ([Guid]::NewGuid().ToString("N").Substring(0, 8))
$evidenceDir = Join-Path $EvidenceRoot $runId
New-Item -ItemType Directory -Path $evidenceDir -Force | Out-Null
$resultPath = Join-Path $evidenceDir "result.json"
$result = [ordered]@{
    schema_version = "1.0"
    run_id = $runId
    started_at = [DateTimeOffset]::Now.ToString("o")
    finished_at = $null
    result = "STARTED"
    mode = if ($RunCommands) { "COMMAND_SEQUENCE" } else { "READ_ONLY" }
    product_api_ok = $false
    commands = @()
    shadow_service_present = $false
    reported = $null
    message = $null
}

try {
    $credentialPath = Resolve-Path -LiteralPath $CredentialDir -ErrorAction SilentlyContinue
    if (-not $credentialPath -or -not (Test-Path -LiteralPath $credentialPath.ProviderPath -PathType Container)) {
        throw "Huawei credential directory not found: $CredentialDir"
    }
    $httpFields = Read-FieldMap (Resolve-RequiredFile (Join-Path $credentialPath.ProviderPath "HTTP连接信息.txt") "HTTP connection file")
    $mqttFields = Read-FieldMap (Resolve-RequiredFile (Join-Path $credentialPath.ProviderPath "MQTT连接信息.txt") "MQTT connection file")
    $projects = @(Read-Projects (Resolve-RequiredFile (Join-Path $credentialPath.ProviderPath "项目ID.txt") "Project ID file"))
    $runtime = Get-Content -LiteralPath (Resolve-RequiredFile $RuntimeConfig "Runtime config") -Raw -Encoding UTF8 | ConvertFrom-Json

    $script:IotdaEndpoint = (Get-RequiredField $httpFields "接入地址" "HTTP connection file").TrimEnd('/')
    if ($script:IotdaEndpoint -notmatch '^https://') { throw "IoTDA endpoint must use HTTPS." }
    $regionMatch = [Regex]::Match($script:IotdaEndpoint, '(cn-[a-z]+-\d+)')
    if (-not $regionMatch.Success) { throw "Cannot derive Huawei region from IoTDA endpoint." }
    $regionLabels = @{ "cn-north-4" = "华北-北京四"; "cn-east-3" = "华东-上海一"; "cn-east-5" = "华东-青岛"; "cn-southwest-2" = "西南-贵阳一" }
    $region = $regionMatch.Groups[1].Value
    $regionLabel = [string]$regionLabels[$region]
    $project = $projects | Where-Object { [string]$_.所属区域 -in @($region, $regionLabel) } | Select-Object -First 1
    if ($null -eq $project -or [string]::IsNullOrWhiteSpace([string]$project.项目ID)) {
        throw "No project ID matches IoTDA region $region."
    }
    $projectId = [string]$project.项目ID
    $deviceId = [string]$runtime.iotda.device_id
    $serviceId = [string]$runtime.iotda.service_id
    if ([string]::IsNullOrWhiteSpace($deviceId) -or [string]::IsNullOrWhiteSpace($serviceId)) {
        throw "Runtime config is missing IoTDA device_id or service_id."
    }

    if ([string]::IsNullOrWhiteSpace($IamEndpoint)) { $IamEndpoint = "https://iam.myhuaweicloud.com" }
    $authBody = [ordered]@{
        auth = [ordered]@{
            identity = [ordered]@{
                methods = @("password")
                password = [ordered]@{
                    user = [ordered]@{
                        name = Get-RequiredField $httpFields "IAM用户名" "HTTP connection file"
                        password = Get-RequiredField $httpFields "IAM密码" "HTTP connection file"
                        domain = [ordered]@{ name = Get-RequiredField $httpFields "IAM账号名" "HTTP connection file" }
                    }
                }
            }
            scope = [ordered]@{ project = [ordered]@{ id = $projectId } }
        }
    }
    $tokenResponse = Invoke-WebRequest -Uri ($IamEndpoint.TrimEnd('/') + "/v3/auth/tokens") -Method POST `
        -ContentType "application/json" -Body ($authBody | ConvertTo-Json -Depth 10 -Compress)
    $token = @($tokenResponse.Headers["X-Subject-Token"])[0]
    if ([string]::IsNullOrWhiteSpace($token)) { throw "IAM token response did not include X-Subject-Token." }
    $script:IotdaHeaders = @{
        "X-Auth-Token" = $token
        "Instance-Id" = Get-RequiredField $mqttFields "iInstanceId" "MQTT connection file"
    }
    $encodedDeviceId = [Uri]::EscapeDataString($deviceId)
    $basePath = "/v5/iot/$projectId/devices/$encodedDeviceId"
    $script:CommandPath = "$basePath/commands"

    [void](Invoke-IotdaRequest "GET" "/v5/iot/$projectId/products?limit=1")
    $result.product_api_ok = $true

    if ($RunCommands) {
        $sequence = @(
            @{ Name = "set_control_mode"; Args = @{ mode = "AUTO" }; Code = 0; Error = "" },
            @{ Name = "set_light"; Args = @{ power = "ON" }; Code = 1; Error = "MODE_CONFLICT" },
            @{ Name = "set_control_mode"; Args = @{ mode = "REMOTE" }; Code = 0; Error = "" },
            @{ Name = "set_light"; Args = @{ power = "ON" }; Code = 0; Error = "" },
            @{ Name = "set_light"; Args = @{ power = "OFF" }; Code = 0; Error = "" },
            @{ Name = "set_control_mode"; Args = @{ mode = "AUTO" }; Code = 0; Error = "" }
        )
        $commandResults = @()
        foreach ($expected in $sequence) {
            $actual = Invoke-DeviceCommand $expected.Name $expected.Args
            if ($actual.result_code -ne $expected.Code -or
                ($expected.Error -and $actual.error_code -cne $expected.Error)) {
                throw "Unexpected device response for $($expected.Name): result_code=$($actual.result_code), error_code=$($actual.error_code)"
            }
            $commandResults += $actual
            Write-Host ("[cloud command] {0}: result_code={1}; error_code={2}" -f $actual.command, $actual.result_code, $actual.error_code)
            Start-Sleep -Seconds 1
        }
        $result.commands = $commandResults
    }

    $shadow = Invoke-IotdaRequest "GET" "$basePath/shadow"
    $reported = Get-ReportedProperties $shadow $serviceId
    $result.shadow_service_present = $null -ne $reported
    $result.reported = $reported
    if (-not $result.shadow_service_present) { throw "IoTDA shadow does not contain service '$serviceId'." }
    $result.result = "SUCCESS"
    $result.message = "IoTDA management API and device shadow verified."
    Write-Host ("[cloud verify] mode={0}; product_api=ok; shadow_service={1}" -f $result.mode, $serviceId)
} catch {
    $result.result = "FAILED"
    $result.message = $_.Exception.Message
    Write-Host "[cloud verify failed] $($_.Exception.Message)" -ForegroundColor Red
    exit 50
} finally {
    $result.finished_at = [DateTimeOffset]::Now.ToString("o")
    [IO.File]::WriteAllText($resultPath, ($result | ConvertTo-Json -Depth 10), [Text.UTF8Encoding]::new($false))
    Write-Host "[cloud evidence] $evidenceDir"
}
