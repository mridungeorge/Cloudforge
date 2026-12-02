resource "azurerm_monitor_action_group" "this" {
  name                = "${var.name}-alerts"
  resource_group_name = var.resource_group_name
  short_name          = substr(replace(var.name, "-", ""), 0, 12)
  tags                = var.tags

  email_receiver {
    name          = "email"
    email_address = var.alert_email
  }
}

resource "azurerm_monitor_metric_alert" "server_errors" {
  for_each = var.insights_ids

  name                = "${var.name}-${each.key}-failed-requests"
  resource_group_name = var.resource_group_name
  scopes              = [each.value]
  frequency           = "PT5M"
  window_size         = "PT5M"
  tags                = var.tags

  criteria {
    metric_namespace = "microsoft.insights/components"
    metric_name      = "requests/failed"
    aggregation      = "Count"
    operator         = "GreaterThan"
    threshold        = 25
  }

  action {
    action_group_id = azurerm_monitor_action_group.this.id
  }
}

resource "azurerm_monitor_metric_alert" "dead_letters" {
  for_each = var.servicebus_namespace_ids

  name                = "${var.name}-${each.key}-dead-letters"
  resource_group_name = var.resource_group_name
  scopes              = [each.value]
  frequency           = "PT5M"
  window_size         = "PT15M"
  tags                = var.tags

  criteria {
    metric_namespace = "Microsoft.ServiceBus/namespaces"
    metric_name      = "DeadletteredMessages"
    aggregation      = "Maximum"
    operator         = "GreaterThan"
    threshold        = 0
  }

  action {
    action_group_id = azurerm_monitor_action_group.this.id
  }
}

# Resource logs from every service the design draws.
resource "azurerm_monitor_diagnostic_setting" "resources" {
  for_each = var.log_sources

  name                       = "to-workspace"
  target_resource_id         = each.value
  log_analytics_workspace_id = var.workspace_id

  enabled_log {
    category_group = "allLogs"
  }
}

# Audit trail for changes made to the subscription.
resource "azurerm_monitor_diagnostic_setting" "activity" {
  name                       = "${var.name}-activity"
  target_resource_id         = "/subscriptions/${var.subscription_id}"
  log_analytics_workspace_id = var.workspace_id

  enabled_log {
    category = "Administrative"
  }

  enabled_log {
    category = "Security"
  }

  enabled_log {
    category = "Policy"
  }
}

resource "azurerm_consumption_budget_resource_group" "this" {
  count = var.monthly_budget_usd == null ? 0 : 1

  name              = "${var.name}-monthly"
  resource_group_id = var.resource_group_id
  amount            = var.monthly_budget_usd
  time_grain        = "Monthly"

  time_period {
    start_date = var.budget_start_date
  }

  notification {
    operator       = "GreaterThan"
    threshold      = 80
    contact_emails = [var.alert_email]
  }
}
