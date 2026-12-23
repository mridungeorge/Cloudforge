output "ids" {
  description = "By node id: address or name of each part."
  value = merge(
    { for k, v in aws_ecr_repository.this : k => v.repository_url },
    { for k, v in aws_kinesis_stream.this : k => v.name },
    { for k, v in aws_cognito_user_pool.this : k => v.id },
    { for k, v in aws_opensearch_domain.this : k => v.endpoint },
    { for k, v in aws_redshiftserverless_workgroup.this : k => v.workgroup_name },
    { for k, v in aws_vpn_connection.this : k => v.id },
    { for k, v in aws_efs_file_system.this : k => v.id },
    { for k, v in aws_sfn_state_machine.this : k => v.arn },
    { for k, v in aws_cloudwatch_event_bus.this : k => v.name },
    { for k, v in var.ai_models : k => v.profile_id },
  )
}

output "app_client_ids" {
  description = "Client id your application signs people in with, by node id."
  value       = { for k, v in aws_cognito_user_pool_client.app : k => v.id }
}

output "vpn_settings" {
  description = "Tunnel settings for each office device, with the shared keys."
  value       = { for k, v in aws_vpn_connection.this : k => v.customer_gateway_configuration }
  sensitive   = true
}
