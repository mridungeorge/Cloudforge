output "vnet_id" {
  description = "Virtual network id."
  value       = azurerm_virtual_network.this.id
}

output "subnet_ids" {
  description = "Subnet ids by node id, once the security group is attached."
  value       = { for k, v in azurerm_subnet_network_security_group_association.this : k => v.subnet_id }
}
