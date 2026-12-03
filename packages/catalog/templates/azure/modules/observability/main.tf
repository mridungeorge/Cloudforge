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

resource "azurerm_monitor_metric_alert" "gateway_errors" {
  for_each = var.gateway_ids

  name                = "${var.name}-${replace(each.key, "_", "-")}-failed"
  resource_group_name = var.resource_group_name
  scopes              = [each.value]
  frequency           = "PT5M"
  window_size         = "PT5M"
  tags                = var.tags

  criteria {
    metric_namespace = "Microsoft.Network/applicationGateways"
    metric_name      = "FailedRequests"
    aggregation      = "Total"
    operator         = "GreaterThan"
    threshold        = 25
  }

  action {
    action_group_id = azurerm_monitor_action_group.this.id
  }
}

resource "azurerm_monitor_metric_alert" "database" {
  for_each = {
    for pair in setproduct(keys(var.database_ids), ["cpu_percent", "storage_percent"]) :
    "${pair[0]}.${pair[1]}" => { database = pair[0], metric = pair[1] }
  }

  name                = "${var.name}-${replace(each.key, ".", "-")}"
  resource_group_name = var.resource_group_name
  scopes              = [var.database_ids[each.value.database].id]
  frequency           = "PT5M"
  window_size         = "PT15M"
  tags                = var.tags

  criteria {
    metric_namespace = var.database_ids[each.value.database].namespace
    metric_name      = each.value.metric
    aggregation      = "Average"
    operator         = "GreaterThan"
    threshold        = 80
  }

  action {
    action_group_id = azurerm_monitor_action_group.this.id
  }
}

# Network flow logs. The regional Network Watcher is created by Azure with the first network.
#trivy:ignore:AVD-AZU-0012 Network Watcher writes from outside the network; shared keys are disabled.
resource "azurerm_storage_account" "flow" {
  #checkov:skip=CKV_AZURE_33:Holds flow log blobs only.
  #checkov:skip=CKV_AZURE_206:Zone-redundant storage; flow logs do not need geo replication.
  #checkov:skip=CKV_AZURE_59:Network Watcher writes over the public endpoint; shared keys are disabled.
  #checkov:skip=CKV2_AZURE_33:Network Watcher writes from outside the network.
  #checkov:skip=CKV2_AZURE_1:Encrypted with Microsoft-managed keys.
  for_each = var.networks

  name                            = "stflow${var.suffix}"
  location                        = var.location
  resource_group_name             = var.resource_group_name
  account_tier                    = "Standard"
  account_replication_type        = "ZRS"
  min_tls_version                 = "TLS1_2"
  https_traffic_only_enabled      = true
  shared_access_key_enabled       = false
  allow_nested_items_to_be_public = false
  local_user_enabled              = false
  tags                            = var.tags

  blob_properties {
    delete_retention_policy {
      days = 7
    }
  }

  sas_policy {
    expiration_period = "01.00:00:00"
  }
}

resource "azurerm_network_watcher_flow_log" "this" {
  for_each = var.networks

  name                 = "${var.name}-flow"
  network_watcher_name = "NetworkWatcher_${var.location}"
  resource_group_name  = "NetworkWatcherRG"
  target_resource_id   = each.value
  storage_account_id   = azurerm_storage_account.flow[each.key].id
  enabled              = true
  tags                 = var.tags

  retention_policy {
    enabled = true
    days    = 90
  }
}

resource "azurerm_monitor_metric_alert" "machine_cpu" {
  for_each = var.scale_set_ids

  name                = "${var.name}-${replace(each.key, "_", "-")}-cpu"
  resource_group_name = var.resource_group_name
  scopes              = [each.value]
  frequency           = "PT5M"
  window_size         = "PT15M"
  tags                = var.tags

  criteria {
    metric_namespace = "Microsoft.Compute/virtualMachineScaleSets"
    metric_name      = "Percentage CPU"
    aggregation      = "Average"
    operator         = "GreaterThan"
    threshold        = 80
  }

  action {
    action_group_id = azurerm_monitor_action_group.this.id
  }
}

resource "azurerm_monitor_metric_alert" "single_machine_cpu" {
  for_each = var.vm_ids

  name                = "${var.name}-${replace(each.key, "_", "-")}-cpu"
  resource_group_name = var.resource_group_name
  scopes              = [each.value]
  frequency           = "PT5M"
  window_size         = "PT15M"
  tags                = var.tags

  criteria {
    metric_namespace = "Microsoft.Compute/virtualMachines"
    metric_name      = "Percentage CPU"
    aggregation      = "Average"
    operator         = "GreaterThan"
    threshold        = 80
  }

  action {
    action_group_id = azurerm_monitor_action_group.this.id
  }
}
