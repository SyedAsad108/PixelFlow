# Dot-source after session.ps1. Read only the outputs needed by the worker.
if (-not $env:TF_DATA_DIR -or -not $env:TF_VAR_expected_account_id) {
    throw 'Run terraform/session.ps1 for the intended environment first.'
}
$deployment = terraform "-chdir=$PSScriptRoot" output -json | ConvertFrom-Json
if ($LASTEXITCODE -ne 0 -or !$deployment.input_bucket.value -or
    !$deployment.output_bucket.value -or !$deployment.queue_url.value -or
    !$deployment.dynamodb_table.value -or !$deployment.dlq_url.value -or
    $deployment.region.value -ne $env:TF_VAR_aws_region) {
    throw 'Terraform outputs are missing or the deployed region differs from this session.'
}
$env:AWS_REGION = $deployment.region.value
$env:INPUT_BUCKET = $deployment.input_bucket.value
$env:OUTPUT_BUCKET = $deployment.output_bucket.value
$env:QUEUE_URL = $deployment.queue_url.value
$env:DLQ_URL = $deployment.dlq_url.value
$env:DYNAMODB_TABLE = $deployment.dynamodb_table.value
Write-Output "Loaded the local worker configuration for $env:AWS_REGION."
