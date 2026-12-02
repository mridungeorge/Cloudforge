output "action_group_id" {
  description = "Where alerts are sent."
  value       = azurerm_monitor_action_group.this.id
}
