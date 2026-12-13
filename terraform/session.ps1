# Dot-source from terraform/ in PowerShell 7. All private files stay outside the repository.
param(
    [Parameter(Mandatory)][string]$ProfileName,
    [Parameter(Mandatory)][ValidatePattern('^\d{12}$')][string]$ExpectedAccount,
    [string]$Region = 'ap-south-1',
    [ValidatePattern('^[a-z][a-z0-9]{0,11}$')][string]$EnvironmentName = 'dev'
)

$env:AWS_PROFILE = $ProfileName
$env:AWS_REGION = $Region
$env:AWS_DEFAULT_REGION = $Region
$actualAccount = aws sts get-caller-identity --query Account --output text --region $Region --no-cli-pager
if ($LASTEXITCODE -ne 0 -or $actualAccount -ne $ExpectedAccount) {
    throw 'AWS sign-in failed or the caller is in a different account. Stop before planning.'
}

$env:TF_VAR_expected_account_id = $ExpectedAccount
$env:TF_VAR_aws_region = $Region
$env:TF_VAR_environment = $EnvironmentName
$privateDir = Join-Path $env:LOCALAPPDATA "PixelFlow\$EnvironmentName"
New-Item -ItemType Directory -Force -Path $privateDir | Out-Null
$env:TF_DATA_DIR = Join-Path $privateDir 'terraform-data'
$state = Join-Path $privateDir 'terraform.tfstate'
$planPath = Join-Path $privateDir 'review.tfplan'
terraform "-chdir=$PSScriptRoot" init -input=false "-backend-config=path=$state"
if ($LASTEXITCODE -ne 0) { throw 'Terraform initialization failed.' }
Write-Output "Verified $ProfileName in $Region, account ending $($ExpectedAccount.Substring(8))."
