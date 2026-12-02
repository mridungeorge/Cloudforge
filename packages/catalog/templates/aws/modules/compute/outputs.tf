output "autoscaling_group_names" {
  description = "Auto Scaling group names by node id, for alarms and Ansible."
  value       = { for k, v in aws_autoscaling_group.this : k => v.name }
}

output "instance_ids" {
  description = "Single instance ids by node id."
  value       = { for k, v in aws_instance.this : k => v.id }
}

output "instance_arns" {
  description = "Single instance ARNs by node id."
  value       = { for k, v in aws_instance.this : k => v.arn }
}

output "function_arns" {
  description = "Function ARNs by node id."
  value       = { for k, v in aws_lambda_function.this : k => v.arn }
}

output "function_invoke_arns" {
  description = "Function invoke ARNs by node id."
  value       = { for k, v in aws_lambda_function.this : k => v.invoke_arn }
}

output "function_names" {
  description = "Function names by node id."
  value       = { for k, v in aws_lambda_function.this : k => v.function_name }
}

output "cluster_names" {
  description = "EKS cluster names by node id."
  value       = { for k, v in aws_eks_cluster.this : k => v.name }
}
