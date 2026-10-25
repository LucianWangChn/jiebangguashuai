[CmdletBinding()]
param(
  [Parameter(Mandatory = $true)] [string]$HdcPath,
  [Parameter(Mandatory = $true)] [string]$Target,
  [Parameter(Mandatory = $true)] [string]$HapPath,
  [int]$FirstPart = 0,
  [int]$PartCount = 50,
  [switch]$Reset,
  [switch]$Finalize
)

$ErrorActionPreference = 'Stop'
$resolvedHdc = (Resolve-Path -LiteralPath $HdcPath).Path
$resolvedHap = (Resolve-Path -LiteralPath $HapPath).Path
$chunkBytes = 72KB # Base64 expands to 96 KB, the proven-safe HDC part size for this tablet.
$tag = 'jbg-hap-install'
$remoteBase = "/data/local/tmp/$tag"
$remoteB64 = "$remoteBase.b64"
$remoteHap = "$remoteBase.hap"
$tempRoot = Join-Path ([System.IO.Path]::GetTempPath()) "$tag-$PID"
$completed = $false

function Invoke-Hdc {
  param([Parameter(ValueFromRemainingArguments = $true)][string[]]$Arguments)
  $output = & $resolvedHdc -t $Target @Arguments 2>&1 | Out-String
  if ($LASTEXITCODE -ne 0) { throw "HDC failed: $output" }
  return $output
}

try {
  if ($FirstPart -lt 0 -or $PartCount -le 0) { throw 'Invalid part range.' }
  New-Item -ItemType Directory -Path $tempRoot | Out-Null
  if ($Reset) { Invoke-Hdc shell "rm -f $remoteBase.part.* $remoteB64 $remoteHap" | Out-Null }

  $source = [System.IO.File]::OpenRead($resolvedHap)
  try {
    $source.Position = [long]$FirstPart * $chunkBytes
    $buffer = New-Object byte[] $chunkBytes
    $index = $FirstPart
    $sentCount = 0
    while ($sentCount -lt $PartCount -and ($read = $source.Read($buffer, 0, $buffer.Length)) -gt 0) {
      $localPiece = Join-Path $tempRoot ("part-{0:D5}.b64" -f $index)
      [System.IO.File]::WriteAllText($localPiece, [Convert]::ToBase64String($buffer, 0, $read), [System.Text.Encoding]::ASCII)
      $remotePiece = "$remoteBase.part.$('{0:D5}' -f $index)"
      $sent = Invoke-Hdc file send $localPiece $remotePiece
      if ($sent -notmatch 'FileTransfer finish') { throw "HDC did not confirm part $index transfer: $sent" }
      $index++
      $sentCount++
    }
    Write-Host "BATCH_TRANSFER_SUCCESS first=$FirstPart count=$sentCount next=$index" -ForegroundColor Green
  } finally {
    $source.Dispose()
  }

  if (-not $Finalize) { return }
  $remoteSize = Invoke-Hdc shell "cat $remoteBase.part.* > $remoteB64 && base64 -d $remoteB64 > $remoteHap && wc -c < $remoteHap"
  $expectedSize = (Get-Item -LiteralPath $resolvedHap).Length
  if ([long]$remoteSize.Trim() -ne $expectedSize) { throw "Remote HAP size mismatch: expected $expectedSize, got $($remoteSize.Trim())" }
  $install = Invoke-Hdc shell "bm install -r -w 180 -p $remoteHap"
  if ($install -notmatch '(?i)success') { throw "Bundle manager did not confirm installation: $install" }
  Invoke-Hdc shell 'aa force-stop com.xingshan.jiebangguashuai' | Out-Null
  Invoke-Hdc shell 'aa start -b com.xingshan.jiebangguashuai -a EntryAbility' | Out-Null
  $completed = $true
  Write-Host "TABLET_INSTALL_SUCCESS size=$expectedSize" -ForegroundColor Green
} finally {
  if (Test-Path -LiteralPath $tempRoot) { Remove-Item -LiteralPath $tempRoot -Recurse -Force }
  if ($completed) { try { Invoke-Hdc shell "rm -f $remoteBase.part.* $remoteB64 $remoteHap" | Out-Null } catch {} }
}
