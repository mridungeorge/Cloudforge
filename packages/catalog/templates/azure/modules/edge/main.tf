resource "azurerm_api_management" "this" {
  #checkov:skip=CKV_AZURE_107:The consumption tier cannot join a virtual network.
  #checkov:skip=CKV_AZURE_174:This is the public entry point the design draws.
  #checkov:skip=CKV_AZURE_173:The consumption tier chooses the platform API version.
  for_each = var.apis

  name                = "${var.name}-${each.key}-${var.suffix}"
  location            = var.location
  resource_group_name = var.resource_group_name
  publisher_name      = var.name
  publisher_email     = var.publisher_email
  sku_name            = "Consumption_0"
  tags                = var.tags

  identity {
    type         = "UserAssigned"
    identity_ids = [var.gateway_identity_id]
  }
}

resource "azurerm_api_management_api" "this" {
  for_each = var.api_functions

  name                  = each.value.function
  api_management_name   = azurerm_api_management.this[each.value.api].name
  resource_group_name   = var.resource_group_name
  revision              = "1"
  display_name          = each.value.function
  path                  = each.value.path
  protocols             = ["https"]
  service_url           = "https://${each.value.hostname}/api"
  subscription_required = var.apis[each.value.api].require_auth
}

resource "azurerm_api_management_api_operation" "this" {
  for_each = merge([
    for key, route in var.api_functions : {
      for method in ["GET", "POST", "PUT", "PATCH", "DELETE"] :
      "${key}.${method}" => { route = key, method = method }
    }
  ]...)

  operation_id        = lower(each.value.method)
  api_name            = azurerm_api_management_api.this[each.value.route].name
  api_management_name = azurerm_api_management_api.this[each.value.route].api_management_name
  resource_group_name = var.resource_group_name
  display_name        = each.value.method
  method              = each.value.method
  url_template        = "/*"
}

# Throttle callers, then call the function with a token for the gateway identity.
resource "azurerm_api_management_api_policy" "this" {
  for_each = var.api_functions

  api_name            = azurerm_api_management_api.this[each.key].name
  api_management_name = azurerm_api_management_api.this[each.key].api_management_name
  resource_group_name = var.resource_group_name

  xml_content = <<-XML
    <policies>
      <inbound>
        <base />
        %{if var.apis[each.value.api].require_auth}<rate-limit calls="${var.apis[each.value.api].throttle_rps * 60}" renewal-period="60" />%{endif}
        <authentication-managed-identity resource="${var.backend_client_id}" client-id="${var.gateway_client_id}" />
      </inbound>
      <backend>
        <base />
      </backend>
      <outbound>
        <base />
      </outbound>
      <on-error>
        <base />
      </on-error>
    </policies>
  XML
}
