# Run from the repository root with the isolated submission backend initialized.
# Build without cloud credentials. Plan and release use temporary credentials.
param(
  [Parameter(Mandatory)][ValidateSet('Build','Plan','Release')][string]$Operation,
  [string]$Plan,
  [string]$ApprovedHash
)
$ErrorActionPreference = 'Stop'
function Assert-SiteCommand { if ($LASTEXITCODE) { throw "Site command failed ($LASTEXITCODE)" } }
if ($Operation -eq 'Build') {
  if ($env:AWS_ACCESS_KEY_ID -or $env:AWS_SECRET_ACCESS_KEY) { throw 'Use a credential-free build process.' }
  Push-Location frontend
  try {
    npm.cmd run lint
    Assert-SiteCommand
    npm.cmd run build -- --mode live
    Assert-SiteCommand
    Copy-Item -LiteralPath public/mark.svg -Destination dist/
  } finally { Pop-Location }
}
$dist = (Resolve-Path 'frontend/dist').Path
$files = Get-ChildItem -LiteralPath $dist -File -Recurse
$js = ($files | Where-Object Extension -eq '.js' | Get-Content -Raw) -join ''
if (!$js.Contains('/oauth2/authorize') -or !$js.Contains('/images/upload-url') -or
  $js -cmatch 'indexedDB|idb-keyval|browser-local|Local demo|(?:AKIA|ASIA)[0-9A-Z]{16}|BEGIN PRIVATE KEY') {
  throw 'Production client verification failed'
}
if ($Operation -eq 'Build') { return }
if (![IO.Path]::IsPathRooted($Plan) -or !$env:AWS_SESSION_TOKEN) { throw 'Provide an absolute saved plan path and temporary credentials.' }
$caller = aws sts get-caller-identity --query Arn --output text
Assert-SiteCommand
if ($caller -notlike 'arn:aws:sts::184375956977:assumed-role/PixelFlowTemporaryAdmin/*') {throw 'Unexpected deployer'}
if ($Operation -eq 'Plan') {
  if (Test-Path -LiteralPath $Plan) {throw 'Plan already exists'}
  terraform -chdir=infra/submission plan -no-color -input=false "-out=$Plan"
  Assert-SiteCommand
  (Get-FileHash -LiteralPath $Plan).Hash
  return
}
if ((Get-FileHash -LiteralPath $Plan).Hash -ne $ApprovedHash) {throw 'Unapproved plan'}
$review = terraform -chdir=infra/submission show -json $Plan | ConvertFrom-Json -AsHashtable
Assert-SiteCommand
$assets = @($review.planned_values.root_module.resources | Where-Object type -eq aws_s3_object)
if ($assets.Count -ne $files.Count) { throw 'Build file count changed' }
foreach ($asset in $assets) {
  $path = Join-Path $dist $asset.values.key
  if ((Get-FileHash -LiteralPath $path).Hash -ne $asset.values.source_hash) {throw 'Planned asset changed'}
}
terraform -chdir=infra/submission apply -input=false -no-color $Plan
Assert-SiteCommand
$url = terraform -chdir=infra/submission output -raw public_url
Assert-SiteCommand
if ($url -ne 'https://pixelflow-dev-web-ae8b2ae7e6ad.s3.ap-south-1.amazonaws.com/index.html') {throw 'Unexpected origin'}
foreach ($asset in $assets) {
  $target = [uri]::new([uri]$url,[string]$asset.values.key)
  $response = Invoke-WebRequest -Uri $target -MaximumRedirection 0 -TimeoutSec 20
  $hash = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($response.RawContentStream.ToArray()))
  if ($hash -ne $asset.values.source_hash) {throw "Published object hash mismatch for $target"}
}
"Verified $($assets.Count) objects at $url"
