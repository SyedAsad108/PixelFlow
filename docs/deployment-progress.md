# PixelFlow deployment progress

## 13 December 2026 · Phase 1

Protected main at `f38347f` passed [all seven checks](https://github.com/SyedAsad108/PixelFlow/actions/runs/49096790748). The production connection is pending. No AWS or GitHub changes were made during this inspection.

- AWS reported revision 2, zero desired and running tasks, scaling bounds 0–0, a 10 MiB limit and no ECS health probe. The originals bucket delivers creation events to the jobs queue. No messages were consumed.
- The API and Cognito pool are absent. The table has the batch index and TTL is off. The React entry point still uses the demo. CloudFront has an origin access control and response headers policy, but no distribution. The private site has 36 objects. The last create failed account verification. Support case status remains unknown.
- The local candidate separates publish, registration and deployment. The caller and IAM trust both pin reusable workflows at `089a02d14f71fbec2bfb19530088c92d6003fe72`. The workflows pin trusted tooling at `f0d15737c75ce304b10fa4d04d0fff6e577093e3`. Preserve both commits in history and verify both on GitHub before provisioning trust.
- Local checks passed for 90 worker and release tests, 31 mocked Terraform tests, workflow lint, image liveness and archive transfer. Trivy reported zero findings. No live OIDC, deployment or rollback test has run.
- The initial plan proposed replacement of revision 2 and two SQS policy changes. Offline checks on a temporary state copy show the revised task definition needs only an in-place retention setting and the isolated IAM target adds seven resources. Refresh against AWS before any approval. Review the queue policies separately.

## PR #2 rollback review

[PR #2](https://github.com/SyedAsad108/PixelFlow/pull/2) passed [seven checks](https://github.com/SyedAsad108/PixelFlow/actions/runs/49101860232) at `6074047`. A local simulation then reproduced a false rollback confirmation when ECS returned stale service data. The correction tracks the deployment ID, waits for fresh rollback evidence and checks the previous ECR manifest before rollout. All 57 release tests and 10 targeted mocked Terraform tests passed locally. Live rollback remains unverified.

Next, verify CI on the corrected head before merge approval. Keep the release workflow disabled until an independent environment reviewer is available. Configure the environment account secret separately. Restore AWS access and verify the hosting case. Request an IAM-only plan approval before a supervised worker release. Resolve the HTTPS origin before configuring Cognito callbacks, CORS and the site's connection policy. Connect the production React client and verify the real worker output before recording a live demonstration.
