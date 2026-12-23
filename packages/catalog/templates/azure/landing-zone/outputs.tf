output "management_group_ids" {
  description = "Management group of each class of environment, for access reviews and budgets."
  value       = { for k, g in azurerm_management_group.class : k => g.id }
}
