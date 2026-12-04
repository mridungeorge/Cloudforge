# Hard rules from brief section 12 for Google Cloud. `resources` is defined in aws.rego.
package main

import rego.v1

public_members := {"allUsers", "allAuthenticatedUsers"}

basic_roles := {"roles/owner", "roles/editor"}

iam_types := {
	"google_project_iam_member",
	"google_storage_bucket_iam_member",
	"google_pubsub_topic_iam_member",
	"google_pubsub_subscription_iam_member",
	"google_secret_manager_secret_iam_member",
	"google_cloud_run_v2_service_iam_member",
}

deny contains msg if {
	some type in iam_types
	some r in resources(type)
	public_members[r.body.member]
	msg := sprintf("%s: %s grants access to everyone", [r.path, r.name])
}

deny contains msg if {
	some type in iam_types
	some r in resources(type)
	basic_roles[r.body.role]
	msg := sprintf("%s: %s uses a basic role", [r.path, r.name])
}

deny contains msg if {
	some r in resources("google_service_account_key")
	msg := sprintf("%s: %s creates a long-lived key", [r.path, r.name])
}

deny contains msg if {
	some r in resources("google_storage_bucket")
	not r.body.public_access_prevention == "enforced"
	msg := sprintf("%s: bucket %s must enforce public access prevention", [r.path, r.name])
}

deny contains msg if {
	some r in resources("google_storage_bucket")
	not r.body.uniform_bucket_level_access == true
	msg := sprintf("%s: bucket %s must use uniform bucket-level access", [r.path, r.name])
}

deny contains msg if {
	some r in resources("google_compute_firewall")
	"0.0.0.0/0" in r.body.source_ranges
	some rule in r.body.allow
	some port in rule.ports
	admin_ports[to_number(port)]
	msg := sprintf("%s: %s opens an admin port to the internet", [r.path, r.name])
}

deny contains msg if {
	some r in resources("google_sql_database_instance")
	some settings in r.body.settings
	some ip in settings.ip_configuration
	not ip.ipv4_enabled == false
	msg := sprintf("%s: database %s must not have a public address", [r.path, r.name])
}

# Required tags: every Google provider applies the label map.
deny contains msg if {
	some file in input
	some provider in {"google", "google-beta"}
	some body in file.contents.provider[provider]
	not body.default_labels
	msg := sprintf("%s: provider %s has no default_labels", [file.path, provider])
}

# Encryption in transit; Google encrypts every store at rest.
deny contains msg if {
	some r in resources("google_sql_database_instance")
	some settings in r.body.settings
	some ip in settings.ip_configuration
	not ip.ssl_mode == "ENCRYPTED_ONLY"
	msg := sprintf("%s: database %s must accept encrypted connections only", [r.path, r.name])
}

deny contains msg if {
	some r in resources("google_redis_instance")
	not r.body.transit_encryption_mode == "SERVER_AUTHENTICATION"
	msg := sprintf("%s: cache %s must encrypt traffic", [r.path, r.name])
}
