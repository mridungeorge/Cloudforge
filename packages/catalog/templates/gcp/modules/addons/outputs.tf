output "ids" {
  description = "By node id: address or name of each part."
  value = merge(
    { for k, v in google_artifact_registry_repository.this : k => v.id },
    { for k, v in google_pubsub_topic.stream : k => v.name },
    { for k, v in google_identity_platform_config.this : k => v.id },
    { for k, v in google_bigquery_dataset.this : k => v.dataset_id },
    { for k, v in google_compute_vpn_tunnel.this : k => v.name },
    { for k, v in google_filestore_instance.this : k => v.name },
    { for k, v in google_workflows_workflow.this : k => v.name },
    { for k, v in var.ai_models : k => v.model_id },
  )
}

output "vpn_settings" {
  description = "Gateway address and shared key for each office device."
  value = {
    for k, v in random_password.vpn : k => {
      gateway_address = google_compute_address.vpn[0].address
      shared_key      = v.result
    }
  }
  sensitive = true
}
