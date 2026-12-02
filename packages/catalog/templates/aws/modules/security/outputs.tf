output "kms_key_arn" {
  description = "ARN of the platform key."
  value       = aws_kms_key.platform.arn
}

output "secret_arns" {
  description = "Secret ARNs by node id."
  value       = { for k, v in aws_secretsmanager_secret.this : k => v.arn }
}

output "role_arns" {
  description = "Workload role ARNs by node id."
  value       = { for k, v in aws_iam_role.this : k => v.arn }
}

output "instance_profile_names" {
  description = "Instance profile names by node id."
  value       = { for k, v in aws_iam_instance_profile.this : k => v.name }
}

output "log_bucket_id" {
  description = "Name of the central log bucket."
  value       = aws_s3_bucket.logs.id

  # Writers must not start before the bucket accepts their logs.
  depends_on = [aws_s3_bucket_policy.logs, aws_s3_bucket_ownership_controls.logs]
}

output "log_bucket_domain_name" {
  description = "Domain name of the central log bucket."
  value       = aws_s3_bucket.logs.bucket_domain_name

  depends_on = [aws_s3_bucket_policy.logs, aws_s3_bucket_ownership_controls.logs]
}
