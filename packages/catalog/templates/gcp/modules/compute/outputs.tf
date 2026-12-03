output "function_names" {
  description = "Function name by node."
  value       = { for k, v in google_cloudfunctions2_function.this : k => v.name }
}

output "function_urls" {
  description = "Function address by node."
  value       = { for k, v in google_cloudfunctions2_function.this : k => v.service_config[0].uri }
}

output "service_names" {
  description = "Container service name by node."
  value       = { for k, v in google_cloud_run_v2_service.this : k => v.name }
}

output "instance_groups" {
  description = "Instance group by node."
  value       = { for k, v in google_compute_region_instance_group_manager.this : k => v.instance_group }
}

output "health_check_ids" {
  description = "Health check by virtual machine group."
  value       = { for k, v in google_compute_health_check.this : k => v.id }
}

output "vm_names" {
  description = "Virtual machine name by node."
  value       = { for k, v in google_compute_instance.this : k => v.name }
}

output "cluster_names" {
  description = "Cluster name by node."
  value       = { for k, v in google_container_cluster.this : k => v.name }
}
