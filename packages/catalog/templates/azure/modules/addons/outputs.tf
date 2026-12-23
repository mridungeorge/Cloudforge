output "ids" {
  description = "By node id: address or name of each part."
  value = merge(
    { for k, v in azurerm_container_registry.this : k => v.login_server },
    { for k, v in azurerm_eventhub_namespace.this : k => v.name },
    { for k, v in azurerm_search_service.this : k => v.name },
    { for k, v in azurerm_fabric_capacity.this : k => v.name },
    { for k, v in azurerm_virtual_network_gateway_connection.this : k => v.name },
    { for k, v in azurerm_storage_account.files : k => v.name },
    { for k, v in azurerm_logic_app_workflow.this : k => v.name },
    { for k, v in azurerm_eventgrid_topic.this : k => v.name },
  )
}

output "vpn_settings" {
  description = "Gateway address and shared key for each office device."
  value = {
    for k, v in random_password.vpn : k => {
      gateway_address = azurerm_public_ip.vpn[0].ip_address
      shared_key      = v.result
    }
  }
  sensitive = true
}
