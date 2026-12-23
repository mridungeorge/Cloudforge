output "account_ids" {
  description = "Put each one in account_id of that environment's terraform.tfvars."
  value       = { for k, a in aws_organizations_account.environment : k => a.id }
}

output "admin_role_arns" {
  description = "Role to assume from the management account to set each environment up."
  value = {
    for k, a in aws_organizations_account.environment :
    k => "arn:${data.aws_partition.current.partition}:iam::${a.id}:role/${var.admin_role_name}"
  }
}
