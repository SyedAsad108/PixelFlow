mock_provider "aws" {}
variables { expected_account_id = "123456789012" }
run "separate_keys" {
  command = plan
  assert {
    condition = (
      one(aws_s3_bucket_versioning.state.versioning_configuration).status == "Enabled" &&
      aws_s3_bucket_public_access_block.state.block_public_policy &&
      !aws_s3_bucket.state.force_destroy &&
      length(distinct([for s in values(output.proposed_backend) : s.key])) == 3 &&
      alltrue([for s in values(output.proposed_backend) : s.encrypt && s.use_lockfile])
    )
    error_message = "Use distinct locked, encrypted, versioned state."
  }
}
