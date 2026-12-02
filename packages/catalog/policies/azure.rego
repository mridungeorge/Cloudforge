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
