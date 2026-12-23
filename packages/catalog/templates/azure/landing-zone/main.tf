# Where the environments live: one subscription each, under a management group for production and
# one for everything else, with policies that apply to every subscription below them.
resource "azurerm_management_group" "project" {
  display_name = var.name
}

resource "azurerm_management_group" "class" {
  for_each = toset(distinct([for e in local.environments : e.class]))

  display_name               = "${var.name}-${each.key}"
  parent_management_group_id = azurerm_management_group.project.id
}

# Subscriptions are created with your billing agreement, not here; this puts them in their place.
resource "azurerm_management_group_subscription_association" "environment" {
  for_each = local.environments

  management_group_id = azurerm_management_group.class[each.value.class].id
  subscription_id     = "/subscriptions/${var.subscription_ids[each.key]}"
}

data "azurerm_policy_definition" "guardrail" {
  for_each = local.guardrails

  display_name = each.value.definition
}

# Built-in policies. The two location rules refuse a resource; the storage rules report one, so
# turning them on breaks nothing that already runs.
resource "azurerm_management_group_policy_assignment" "guardrail" {
  for_each = local.guardrails

  name                 = each.key
  display_name         = each.value.definition
  management_group_id  = azurerm_management_group.project.id
  policy_definition_id = data.azurerm_policy_definition.guardrail[each.key].id
  parameters           = each.value.parameters
}

locals {
  allowed = jsonencode({ listOfAllowedLocations = { value = local.allowed_locations } })
  guardrails = {
    allowed-locations = { definition = "Allowed locations", parameters = local.allowed }
    allowed-group-loc = { definition = "Allowed locations for resource groups", parameters = local.allowed }
    storage-https     = { definition = "Secure transfer to storage accounts should be enabled", parameters = null }
    storage-private   = { definition = "Storage account public access should be disallowed", parameters = null }
  }
}
