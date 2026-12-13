# PixelFlow live deployment demonstration

**Rehearsal guide only.** Use the Phase 9B workflow on protected main after independent approvals and a green CI run. Do not rerun the older combined workflow at `5b75abe`. All resources here are in Mumbai except global IAM, GitHub and billing. The private approval sheet supplies the target account and exact ARNs. Never paste credentials, presigned URLs or full raw task definitions into GitHub.

## 1. Start with evidence that costs nothing

Run at the repository root in PowerShell 7 using the project environment. Generate synthetic valid JPEGs with JPEG comment segments, including a 4,000 by 4,000 image at exactly 25 MiB.

```powershell
$py = '.\.venv\Scripts\python.exe'
& $py scripts/boundary_images.py
& $py -m pytest -v tests/api/test_limits.py tests/unit/test_release.py
& $py -m worker artifacts/boundary/exact.jpg artifacts/boundary/proof.jpg
& $py -m worker artifacts/boundary/over.jpg artifacts/boundary/rejected.jpg
```

Use a fresh output filename on repeat. Expect a 300 × 300 JPEG, then exit 1 and BYTE_LIMIT without a second output. The API accepts descriptors up to 26,214,400 bytes. The extra byte fails with HTTP 413. A descriptor alone cannot establish decoded dimensions or file integrity. Show the worker tests for pixel overflow, invalid bytes and direct object writes. The browser demo uses local storage. It is separate from the live S3 path.

## 2. Establish trust before activation

**Release hold.** Main currently requires a pull request and a passing GitHub Actions check. In the solo repository the minimum PR review count is zero. The deployment workflow is disabled separately, the activation flag is false and the environment prevents the owner from approving their own deployment. Keep these controls in place until an independent reviewer is available. Before any live operation require one PR approval and designate the second reviewer for the environment.

1. Review [CI](../.github/workflows/ci.yml), [dispatch](../.github/workflows/deploy.yml), [session limits](../scripts/session_policy.py), [release script](../scripts/release_worker.py) and [federation](../terraform/github.tf). Get approval to publish the local changes. Under **Settings → Rules → Rulesets**, protect main. Require PR review and the CI required job, block force pushes and deletion, and restrict bypass. Require review of workflow and IAM changes.
2. Under **Settings → Environments**, inspect `worker-production`. Verify **Deployment branches and tags → Selected branches and tags → Branch → main**. Add no tags. Replace the owner-only placeholder with the independent required reviewer. Keep self-review and administrator bypass disabled. A repository variable cannot substitute for these protections. Stop if a qualified second reviewer or effective rules are unavailable.
3. Under that environment's secrets, set `WORKER_ACCOUNT_ID` to the verified account number only. Never configure access keys. Confirm the exact immutable GitHub subject, audience and ref in the private policy. Have the operator provision **only** the separately approved IAM scope and verify the provider, role, trust and inline permissions. Do not run a general Terraform apply. Keep deployments disabled until reviewed.
4. Confirm a green push run for the exact reviewed commit. Only with explicit release authorization, use **Actions → Release worker → Enable workflow**. In **Settings → Secrets and variables → Actions → Variables** set `WORKER_RELEASE_ENABLED` to `true` only for the supervised window. Set it back to `false` and disable the workflow immediately after. Leave the role and environment unused between demos or separately approve withdrawal of access.

```powershell
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $true
$repo = 'SyedAsad108/PixelFlow'
$env:AWS_PROFILE = 'default'
$env:AWS_REGION = 'ap-south-1'
$env:AWS_PAGER = ''
$account = Read-Host 'Expected account from approval sheet'
if ($account -notmatch '^\d{12}$' -or (aws sts get-caller-identity --query Account --output text) -ne $account) { throw 'Wrong account' }
$cluster = 'pixelflow-dev'
$service = 'pixelflow-dev-worker'
$resource = "service/$cluster/$service"
$sha = gh api "repos/$repo/commits/main" --jq .sha
gh api "repos/$repo/actions/oidc/customization/sub"
gh api "repos/$repo/branches/main" --jq .protected
gh api "repos/$repo/environments/worker-production" --jq '.protection_rules'
gh api "repos/$repo/environments/worker-production/deployment-branch-policies"
gh run list -R $repo --workflow ci.yml --commit $sha --event push
aws iam get-open-id-connect-provider --open-id-connect-provider-arn "arn:aws:iam::${account}:oidc-provider/token.actions.githubusercontent.com"
aws iam get-role --role-name "$service-release" --query Role.AssumeRolePolicyDocument
aws iam get-role-policy --role-name "$service-release" --policy-name publish-and-roll-worker --query PolicyDocument
aws ecr describe-repositories --repository-names $service --query 'repositories[0].[imageTagMutability,imageScanningConfiguration]'
function Get-PixelService {
  (aws ecs describe-services --cluster $cluster --services $service --output json | ConvertFrom-Json).services[0]
}
$before = Get-PixelService
$previous = $before.taskDefinition.Split(':')[-1]
$before | Select-Object status,desiredCount,runningCount,pendingCount,taskDefinition
aws application-autoscaling describe-scalable-targets --service-namespace ecs --resource-ids $resource --query 'ScalableTargets[0].[MinCapacity,MaxCapacity]'
aws application-autoscaling describe-scaling-policies --service-namespace ecs --resource-id $resource --query 'length(ScalingPolicies)'
aws budgets describe-budget --region us-east-1 --account-id $account --budget-name pixelflow-dev-monthly --query 'Budget.[BudgetLimit,CalculatedSpend]'
```

Expect a protected main, main-only rules, required reviewer, correct immutable subject prefix and IAM role. ECR must be IMMUTABLE with scan-on-push. Starting baseline is ACTIVE revision 2, zero desired, running and pending, bounds 0/0 and zero scaling policies. Stop on drift or insufficient budget. Confirm the main queue has no unrelated work. Freeze other operators and Terraform changes.

## 3. Publish only after approval 2

For each operation open **Actions → Release worker → Run workflow**, select **main**, paste the full reviewed SHA, choose the single operation and supply only its listed fields. The reviewer must compare all inputs against the approved SHA, digest and revisions in the run event before choosing **Review deployments → worker-production → Approve and deploy**. Save the run link and the job summary. The commands below are equivalent to the UI dispatch. Use one method once per approval.

```powershell
gh workflow run deploy.yml -R $repo --ref main -f commit=$sha -f operation=publish
gh run list -R $repo --workflow deploy.yml --limit 5
$run = Read-Host 'Run ID from the approved dispatch'
gh run watch $run -R $repo --exit-status
```

The protected job requests a short-lived session. Check the authentication step and successful STS account guard. As the operator, inspect CloudTrail Event history in Mumbai, and us-east-1 if necessary, for `AssumeRoleWithWebIdentity` and session `pixelflow-<run ID>`. Do not download or show a JWT. Record the **config digest** from the release build and the separate **manifest digest** from the push. A CI build from another runner can differ. Never substitute its hash.

```powershell
$config = Read-Host 'Scanned configuration digest from publish job, including sha256 prefix'
$digest = Read-Host 'ECR manifest digest from publish job, including sha256 prefix'
$image = (aws ecr batch-get-image --repository-name $service --image-ids "imageTag=$sha" --output json | ConvertFrom-Json).images[0]
if ($image.imageId.imageDigest -ne $digest -or ($image.imageManifest | ConvertFrom-Json).config.digest -ne $config) { throw 'Digest mismatch' }
aws ecr describe-image-scan-findings --repository-name $service --image-id "imageDigest=$digest" --query '[imageScanStatus.status,imageScanFindings.findingSeverityCounts]'
```

Wait for COMPLETE. Stop for High or Critical findings, unavailable evidence or a tag mismatch. Do not overwrite an immutable tag. Review a new commit if a conflicting artifact exists.

## 4. Register, inspect and start the baseline

After approval 3 dispatch **register**. Supply commit, manifest, config and previous. Leave candidate blank. No service update is allowed in this session.

```powershell
gh workflow run deploy.yml -R $repo --ref main -f operation=register -f commit=$sha -f manifest=$digest -f config=$config -f previous=$previous
# Wait for reviewer and successful run. Use the returned number, never guess it.
$candidate = Read-Host 'Verified candidate revision number'
function Get-PixelDefinition([string]$number) {
  (aws ecs describe-task-definition --task-definition "${service}:$number" --include TAGS --output json | ConvertFrom-Json).taskDefinition
}
$next = Get-PixelDefinition $candidate
$worker = $next.containerDefinitions[0]
$worker.environment | Where-Object name -in 'MAX_IMAGE_BYTES','MAX_IMAGE_PIXELS'
if ($next.status -ne 'ACTIVE' -or $worker.image -ne "$account.dkr.ecr.ap-south-1.amazonaws.com/$service@$digest" -or
    ($worker.environment | Where-Object name -eq MAX_IMAGE_BYTES).value -ne '26214400' -or
    ($worker.environment | Where-Object name -eq MAX_IMAGE_PIXELS).value -ne '16000000') { throw 'Candidate mismatch' }
if ((Get-PixelService).taskDefinition -ne $before.taskDefinition) { throw 'Unexpected service change' }
```

Compare the private diff, including roles and tags. The registration job reads the result back and checks all writable fields. The only permitted differences from revision 2 are the image and byte ceiling.

Obtain separate capacity and shutdown approvals before starting the billing clock. The existing scalable target owns desired count. Temporarily clamp it to one, without enabling automatic policies, dashboards or Container Insights. This is a supervised temporary departure from Terraform. Do not run Terraform during the window.

```powershell
# Only under capacity approval
aws application-autoscaling register-scalable-target --service-namespace ecs --resource-id $resource --scalable-dimension ecs:service:DesiredCount --min-capacity 1 --max-capacity 1
aws ecs wait services-stable --cluster $cluster --services $service
$base = Get-PixelService
if ($base.runningCount -ne 1 -or $base.desiredCount -ne 1 -or $base.taskDefinition -ne $before.taskDefinition) { throw 'No verified baseline' }
```

The old worker still has 10 MiB. Keep upload admission closed through rollout and rollback. Verify the current running digest and recent worker logs. Do not continue on a stalled rollout.

## 5. Scenario A · deploy and prove effective configuration

After approval 4 dispatch **deploy** with commit, manifest, config, previous and candidate. This approval must cover automatic recovery to the recorded previous ARN.

```powershell
gh workflow run deploy.yml -R $repo --ref main -f operation=deploy -f commit=$sha -f manifest=$digest -f config=$config -f previous=$previous -f candidate=$candidate
# Wait for reviewer and success. Independently check the running worker.
function Confirm-PixelWorker([string]$number,[string]$expectedDigest) {
  $s = Get-PixelService
  $definition = Get-PixelDefinition $number
  if ($definition.status -ne 'ACTIVE' -or $s.taskDefinition -ne $definition.taskDefinitionArn -or
      $s.deployments.Count -ne 1 -or $s.deployments[0].rolloutState -ne 'COMPLETED' -or
      $s.desiredCount -ne 1 -or $s.runningCount -ne 1 -or $s.pendingCount -ne 0) { throw 'Service mismatch' }
  $ids = @(aws ecs list-tasks --cluster $cluster --service-name $service --query taskArns --output json | ConvertFrom-Json)
  if ($ids.Count -ne 1) { throw 'Unexpected task count' }
  $task = (aws ecs describe-tasks --cluster $cluster --tasks $ids[0] --output json | ConvertFrom-Json).tasks[0]
  $c = $task.containers | Where-Object name -eq worker
  if ($task.taskDefinitionArn -ne $definition.taskDefinitionArn -or $task.lastStatus -ne 'RUNNING' -or
      $c.lastStatus -ne 'RUNNING' -or $c.imageDigest -ne $expectedDigest) { throw 'Task mismatch' }
  if ($definition.containerDefinitions[0].healthCheck -and $task.healthStatus -ne 'HEALTHY') { throw 'Health failed' }
  $stream = 'ecs/worker/' + $task.taskArn.Split('/')[-1]
  $events = (aws logs get-log-events --log-group-name "/ecs/$service" --log-stream-name $stream --start-from-head --limit 100 --output json | ConvertFrom-Json).events
  $ready = $events | ForEach-Object {if ($_.message.StartsWith('{')) {$_.message | ConvertFrom-Json}} | Where-Object event -eq worker_started | Select-Object -First 1
  if ($ready.maxImageBytes -ne 26214400 -or $ready.maxImagePixels -ne 16000000) { throw 'Effective limits unverified' }
  $ready | Select-Object event,maxImageBytes,maxImagePixels,workerId
}
Confirm-PixelWorker $candidate $digest
```

Expect one completed primary and the scanned digest. The release script repeats the observation after 30 seconds. ECS can report UNKNOWN when no container health check exists. The startup event proves process configuration. Functional proof follows.

## 6. Exact-size proof under separate upload approval

The hosted API does not exist. This exercise uses the same signing code from an authorized local operator session. It proves the S3 and worker path only. No access keys or presigned URLs should be copied to the console. Generate a nonce locally with `[guid]::NewGuid().ToString('N')` for the approval, use a fresh key and keep the output image ID. Run the oversized attempt first so a pre-existing object cannot cause a misleading 412. The exact body then uses the same ticket.

```powershell
$nonce = Read-Host 'Unique 32-character lowercase hexadecimal nonce from the upload approval'
if ($nonce -notmatch '^[a-f0-9]{32}$') { throw 'Invalid nonce' }
$env:PROOF_BATCH = "p9b-$nonce"
$env:PROOF_ACCOUNT = $account
$env:PROOF_INPUT = ($worker.environment | Where-Object name -eq INPUT_BUCKET).value
$env:PROOF_OUTPUT = ($worker.environment | Where-Object name -eq OUTPUT_BUCKET).value
@'
from pathlib import Path
import hashlib, http.client, os, time, xml.etree.ElementTree as ET
from urllib.parse import urlsplit
import boto3
from botocore.config import Config
from backend.signing import Transfers
from worker.storage_service import image_id
session = boto3.Session(profile_name="default", region_name="ap-south-1")
assert session.client("sts").get_caller_identity()["Account"] == os.environ["PROOF_ACCOUNT"]
src, dst = os.environ["PROOF_INPUT"], os.environ["PROOF_OUTPUT"]
s3 = session.client("s3", config=Config(signature_version="s3v4",s3={"addressing_style":"virtual"}))
batch = os.environ["PROOF_BATCH"]
key = "uploads/"+batch+"/exact.jpg"
data = Path("artifacts/boundary/exact.jpg").read_bytes()
assert len(data) == 26214400
now = int(time.time())
job = dict(originalBucket=src,originalKey=key,imageId=image_id(key),batchId=batch,status="PENDING",
           uploadUntil=now+300,originalSize=len(data),contentType="image/jpeg",checksum=hashlib.sha256(data).hexdigest())
ticket = Transfers(s3,src,dst).upload(job,now)["upload"]
u = urlsplit(ticket["url"])
assert u.hostname == src+".s3.ap-south-1.amazonaws.com"
print("Record image ID",job["imageId"],"batch",batch)
for body in (data+b"x",data):
    conn = http.client.HTTPSConnection(u.hostname, timeout=90)
    conn.request("PUT",u.path+"?"+u.query,body=body,headers=ticket["headers"])
    result = conn.getresponse()
    response = result.read()
    conn.close()
    code = ET.fromstring(response).findtext("Code") if response else ""
    print(len(body),result.status,code)
    if len(body)>len(data):
        if (result.status,code)!=(403,"SignatureDoesNotMatch"):
            raise SystemExit("Unexpected response. Inspect the key before continuing.")
    elif result.status!=200:
        raise SystemExit("Exact-size request failed")
'@ | & $py -
```

A generic 403, a failure due to expired credentials or an interrupted network transfer does not establish signed-length enforcement. On a short-lived ticket or early disconnect, review the object and request a new test approval. Expect a valid SHA-256 and exact Content-Length on the successful request. The API's own rejection and safe worker behavior are independently covered by the local tests.

```powershell
$id = Read-Host 'Image ID printed by the proof'
$key = "uploads/$env:PROOF_BATCH/exact.jpg"
$expectedId = [Convert]::ToHexString([Security.Cryptography.SHA256]::HashData([Text.Encoding]::UTF8.GetBytes($key))).ToLowerInvariant()
if ($id -cne $expectedId) { throw 'Invalid ID' }
$ddbKey = @{imageId=@{S=$id}} | ConvertTo-Json -Compress
aws s3api head-object --bucket $env:PROOF_INPUT --key $key --query ContentLength
# Repeat this read for up to two minutes while processing finishes.
$row = (aws dynamodb get-item --table-name pixelflow-dev-jobs --key $ddbKey --consistent-read --output json | ConvertFrom-Json).Item
if ($row.status.S -ne 'COMPLETED' -or $row.originalSize.N -ne '26214400' -or $row.originalKey.S -ne $key -or $row.thumbnailKey.S -ne "thumbnails/$id.jpg") { throw 'No matching completion yet' }
aws s3api get-object --bucket $env:PROOF_OUTPUT --key "thumbnails/$id.jpg" "artifacts/boundary/$id.jpg" --query ContentLength
& $py -c "from PIL import Image; im=Image.open('artifacts/boundary/$id.jpg'); im.load(); assert im.format=='JPEG' and im.size==(300,300); print(im.format, im.size)"
Confirm-PixelWorker $candidate $digest
```

Match the row's workerId to the startup event and retain sanitized evidence. No large batch, corrupt uploads, queue purging or DLQ replay is part of this exercise.

## 7. Scenario B · controlled failure and recovery

Begin only after Scenario A has passed, with the same approved main commit. Record its known-good 25 MiB revision as `$good`. Obtain a **separate repeat registration approval** for an equivalent new revision. This gives a distinct test revision without a broken image or another ECR push. Check the registered definition as in step 4. Obtain approval 5 before dispatching **rehearse**. The test intentionally fails the post-rollout verifier after successful runtime checks. It tests client recovery, not a natural crash or the ECS breaker itself.

```powershell
$good = $candidate
# Only after repeat registration approval
gh workflow run deploy.yml -R $repo --ref main -f operation=register -f commit=$sha -f manifest=$digest -f config=$config -f previous=$good
# Wait for successful registration and independently inspect the result
$testRevision = Read-Host 'New, equivalent rehearsal revision'
Get-PixelDefinition $testRevision | Select-Object revision,status
# Only after separate failure and rollback approval
gh workflow run deploy.yml -R $repo --ref main -f operation=rehearse -f commit=$sha -f manifest=$digest -f config=$config -f previous=$good -f candidate=$testRevision
# After the expected failed run
Confirm-PixelWorker $good $digest
```

Expected evidence includes the temporary revision reaching steady state, the controlled verifier error, previous revision verified, a **red** workflow and the healthy 25 MiB baseline back in service. A red run alone proves nothing. If rollback is unverified, freeze other deployments and inspect events. Do not overwrite a third revision.

## 8. Troubleshooting, recovery and shutdown

- OIDC denied — check the selected environment, ref, immutable IDs, role audience, session restrictions and review settings. Do not widen trust. Inspect CloudTrail for the first denied operation.
- Stalled deployment — inspect `(Get-PixelService).events | Select-Object -First 5`, stopped task reasons and the expected log stream. Check image digest, execution role, HTTPS egress, task protection, quota and memory. A missing startup event fails the release.
- Failed first deployment — automatic restoration to revision 2 restores **10 MiB**. Pause uploads larger than that. If no verified 25 MiB image exists, correct the issue and repeat the approved release sequence. A retained, proven 25 MiB revision can instead be restored by its full ARN under separate recovery approval. Confirm it is ACTIVE, the manifest exists, there is no third-party deployment and the service has one worker. Then use the following commands only for that approved recovery.

```powershell
$restore = Get-PixelDefinition $good
if ($restore.status -ne 'ACTIVE' -or $restore.containerDefinitions[0].image -ne "$account.dkr.ecr.ap-south-1.amazonaws.com/$service@$digest") { throw 'Wrong recovery target' }
aws ecs update-service --cluster $cluster --service $service --task-definition $restore.taskDefinitionArn --query service.taskDefinition
aws ecs wait services-stable --cluster $cluster --services $service
Confirm-PixelWorker $good $digest
```

Save before/after screenshots and the sanitized run links. Review Billing → Bills and Budgets now and after reporting catches up. The budget is an alert. ECS, IPv4 and logs accrue while you wait. Arrange shutdown even if a demo fails.

```powershell
# Only after approval to remove this exact test pair and confirming both paths
aws s3api delete-object --bucket $env:PROOF_INPUT --key $key
aws s3api delete-object --bucket $env:PROOF_OUTPUT --key "thumbnails/$id.jpg"
# Under previously secured shutdown approval, after the queue drains
aws application-autoscaling register-scalable-target --service-namespace ecs --resource-id $resource --scalable-dimension ecs:service:DesiredCount --min-capacity 0 --max-capacity 0
aws ecs wait services-stable --cluster $cluster --services $service
Get-PixelService | Select-Object desiredCount,runningCount,pendingCount,taskDefinition
aws application-autoscaling describe-scalable-targets --service-namespace ecs --resource-ids $resource --query 'ScalableTargets[0].[MinCapacity,MaxCapacity]'
aws budgets describe-budget --region us-east-1 --account-id $account --budget-name pixelflow-dev-monthly --query Budget.CalculatedSpend
```

Require 0/0 bounds and zero desired, running and pending. Disable the GitHub release variable. Keep the ECR repository, images, rollback revisions, metadata and DLQ. Any additional cleanup requires its own authorization.
