output "bucket_arns" {
  description = "Bucket ARNs by node id."
  value       = { for k, v in aws_s3_bucket.this : k => v.arn }
}

output "bucket_ids" {
  description = "Bucket names by node id."
  value       = { for k, v in aws_s3_bucket.this : k => v.id }
}

output "bucket_domain_names" {
  description = "Regional domain names of buckets by node id."
  value       = { for k, v in aws_s3_bucket.this : k => v.bucket_regional_domain_name }
}

output "sql_secret_arns" {
  description = "Secrets Manager ARN of each database password."
  value       = { for k, v in aws_db_instance.this : k => v.master_user_secret[0].secret_arn }
}

output "sql_endpoints" {
  description = "Database endpoints by node id."
  value       = { for k, v in aws_db_instance.this : k => v.endpoint }
}

output "sql_identifiers" {
  description = "Database identifiers by node id."
  value       = { for k, v in aws_db_instance.this : k => v.identifier }
}

output "table_arns" {
  description = "Table ARNs by node id."
  value       = { for k, v in aws_dynamodb_table.this : k => v.arn }
}

output "cache_endpoints" {
  description = "Primary cache endpoints by node id."
  value       = { for k, v in aws_elasticache_replication_group.this : k => v.primary_endpoint_address }
}

output "cache_secret_arns" {
  description = "Secrets holding each cache auth token."
  value       = { for k, v in aws_secretsmanager_secret.cache : k => v.arn }
}

output "queue_arns" {
  description = "Queue ARNs by node id."
  value       = { for k, v in aws_sqs_queue.this : k => v.arn }
}

output "topic_arns" {
  description = "Topic ARNs by node id."
  value       = { for k, v in aws_sns_topic.this : k => v.arn }
}
