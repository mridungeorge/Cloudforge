# Hard rules from brief section 12 for Azure. `resources` is defined in aws.rego.
package main

import rego.v1

internet_sources := {"*", "0.0.0.0/0", "Internet"}

deny contains msg if {
	some r in resources("azurerm_storage_account")
	not r.body.shared_access_key_enabled == false
	msg := sprintf("%s: storage account %s must disable shared keys", [r.path, r.name])
}

deny contains msg if {
	some r in resources("azurerm_storage_account")
	not r.body.allow_nested_items_to_be_public == false
	msg := sprintf("%s: storage account %s may expose public blobs", [r.path, r.name])
}

deny contains msg if {
	some r in resources("azurerm_cosmosdb_account")
	not r.body.local_authentication_enabled == false
	msg := sprintf("%s: Cosmos DB %s must disable key authentication", [r.path, r.name])
}

deny contains msg if {
	some r in resources("azurerm_servicebus_namespace")
	not r.body.local_auth_enabled == false
	msg := sprintf("%s: Service Bus %s must disable key authentication", [r.path, r.name])
}

deny contains msg if {
	some r in resources("azurerm_postgresql_flexible_server")
	not r.body.public_network_access_enabled == false
	msg := sprintf("%s: database %s must not be public", [r.path, r.name])
}

deny contains msg if {
	some r in resources("azurerm_network_security_rule")
	r.body.direction == "Inbound"
	r.body.access == "Allow"
	internet_sources[r.body.source_address_prefix]
	admin_ports[to_number(r.body.destination_port_range)]
	msg := sprintf("%s: %s opens an admin port to the internet", [r.path, r.name])
}

deny contains msg if {
	some r in resources("azurerm_role_assignment")
	r.body.role_definition_name in {"Owner", "Contributor"}
	msg := sprintf("%s: role assignment %s is too broad", [r.path, r.name])
}

# Resources that cannot carry tags in azurerm: child resources and associations.
untaggable := {
	"azurerm_api_management_api",
	"azurerm_api_management_api_operation",
	"azurerm_api_management_api_policy",
	"azurerm_cdn_frontdoor_custom_domain",
	"azurerm_cdn_frontdoor_origin",
	"azurerm_cdn_frontdoor_origin_group",
	"azurerm_cdn_frontdoor_route",
	"azurerm_cdn_frontdoor_security_policy",
	"azurerm_consumption_budget_resource_group",
	"azurerm_cosmosdb_sql_container",
	"azurerm_cosmosdb_sql_database",
	"azurerm_cosmosdb_sql_role_assignment",
	"azurerm_managed_redis_access_policy_assignment",
	"azurerm_monitor_diagnostic_setting",
	"azurerm_mysql_flexible_server_configuration",
	"azurerm_postgresql_flexible_server_configuration",
	"azurerm_postgresql_flexible_server_database",
	"azurerm_mysql_flexible_database",
	"azurerm_nat_gateway_public_ip_association",
	"azurerm_network_security_rule",
	"azurerm_role_assignment",
	"azurerm_servicebus_queue",
	"azurerm_servicebus_subscription",
	"azurerm_servicebus_topic",
	"azurerm_storage_container",
	"azurerm_storage_share",
	"azurerm_storage_management_policy",
	"azurerm_subnet",
	"azurerm_subnet_nat_gateway_association",
	"azurerm_subnet_network_security_group_association",
	"azurerm_key_vault_access_policy",
	"azurerm_dns_a_record",
	"azurerm_dns_txt_record",
	"azurerm_dns_cname_record",
	"azurerm_private_dns_a_record",
	"azurerm_key_vault_key",
	"azurerm_key_vault_secret",
	"azurerm_eventgrid_event_subscription",
	"azurerm_eventhub",
	"azurerm_management_group",
	"azurerm_management_group_policy_assignment",
	"azurerm_management_group_subscription_association",
}

# Required tags: every taggable Azure resource carries the tag map.
deny contains msg if {
	some file in input
	some type, named in file.contents.resource
	startswith(type, "azurerm_")
	not untaggable[type]
	some name, bodies in named
	some body in bodies
	not body.tags
	msg := sprintf("%s: %s.%s has no tags", [file.path, type, name])
}

# Encryption on, in transit and at rest.
deny contains msg if {
	some r in resources("azurerm_storage_account")
	not r.body.min_tls_version == "TLS1_2"
	msg := sprintf("%s: storage account %s must require TLS 1.2", [r.path, r.name])
}

deny contains msg if {
	some r in resources("azurerm_storage_account")
	r.body.https_traffic_only_enabled == false
	msg := sprintf("%s: storage account %s allows plain HTTP", [r.path, r.name])
}

deny contains msg if {
	some type in {"azurerm_linux_virtual_machine", "azurerm_linux_virtual_machine_scale_set"}
	some r in resources(type)
	not r.body.encryption_at_host_enabled == true
	msg := sprintf("%s: %s must encrypt its disks at the host", [r.path, r.name])
}

deny contains msg if {
	some r in resources("azurerm_servicebus_namespace")
	not r.body.minimum_tls_version == "1.2"
	msg := sprintf("%s: Service Bus %s must require TLS 1.2", [r.path, r.name])
}
