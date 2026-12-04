# Hard rules from brief section 12, checked on the generated HCL. Run with `conftest --combine`.
package main

import rego.v1

admin_ports := {22, 3389, 5432, 3306, 6379}

resources(type) := [{"path": file.path, "name": name, "body": body} |
	some file in input
	some name, bodies in file.contents.resource[type]
	some body in bodies
]

deny contains msg if {
	some r in resources("aws_vpc_security_group_ingress_rule")
	r.body.cidr_ipv4 == "0.0.0.0/0"
	not r.body.for_each == "${var.public_ingress}"
	msg := sprintf("%s: ingress rule %s is open to the internet outside public_ingress", [r.path, r.name])
}

deny contains msg if {
	some r in resources("aws_vpc_security_group_ingress_rule")
	r.body.cidr_ipv4 == "0.0.0.0/0"
	admin_ports[r.body.from_port]
	msg := sprintf("%s: %s opens an admin port to the internet", [r.path, r.name])
}

deny contains msg if {
	some r in resources("aws_db_instance")
	not r.body.publicly_accessible == false
	msg := sprintf("%s: database %s must set publicly_accessible = false", [r.path, r.name])
}

deny contains msg if {
	some r in resources("aws_db_instance")
	not r.body.storage_encrypted == true
	msg := sprintf("%s: database %s is not encrypted", [r.path, r.name])
}

deny contains msg if {
	some r in resources("aws_ebs_volume")
	not r.body.encrypted == true
	msg := sprintf("%s: volume %s is not encrypted", [r.path, r.name])
}

deny contains msg if {
	some r in resources("aws_iam_access_key")
	msg := sprintf("%s: long-lived access key %s is not allowed", [r.path, r.name])
}

deny contains msg if {
	some file in input
	some name, _ in file.contents.resource.null_resource
	msg := sprintf("%s: null_resource %s is not allowed", [file.path, name])
}

deny contains msg if {
	some file in input
	some type, named in file.contents.resource
	some name, bodies in named
	some body in bodies
	body.provisioner
	msg := sprintf("%s: %s.%s uses a provisioner", [file.path, type, name])
}

# Required tags: every AWS provider applies the tag map to everything it creates.
deny contains msg if {
	some file in input
	some body in file.contents.provider.aws
	not body.default_tags
	msg := sprintf("%s: an aws provider has no default_tags", [file.path])
}

refers_to(reference, type, name) if contains(reference, sprintf("%s.%s.", [type, name]))

refers_to(reference, type, name) if contains(reference, sprintf("%s.%s[", [type, name]))

# No public storage: every bucket has a public access block with all four switches on.
deny contains msg if {
	some bucket in resources("aws_s3_bucket")
	not blocked(bucket.name)
	msg := sprintf("%s: bucket %s has no complete public access block", [bucket.path, bucket.name])
}

blocked(name) if {
	some b in resources("aws_s3_bucket_public_access_block")
	refers_to(b.body.bucket, "aws_s3_bucket", name)
	b.body.block_public_acls == true
	b.body.block_public_policy == true
	b.body.ignore_public_acls == true
	b.body.restrict_public_buckets == true
}

# Encryption on.
deny contains msg if {
	some bucket in resources("aws_s3_bucket")
	not encrypted_bucket(bucket.name)
	msg := sprintf("%s: bucket %s has no server-side encryption configuration", [bucket.path, bucket.name])
}

encrypted_bucket(name) if {
	some c in resources("aws_s3_bucket_server_side_encryption_configuration")
	refers_to(c.body.bucket, "aws_s3_bucket", name)
}

deny contains msg if {
	some r in resources("aws_elasticache_replication_group")
	not r.body.at_rest_encryption_enabled == true
	msg := sprintf("%s: cache %s is not encrypted at rest", [r.path, r.name])
}

deny contains msg if {
	some r in resources("aws_elasticache_replication_group")
	not r.body.transit_encryption_enabled == true
	msg := sprintf("%s: cache %s is not encrypted in transit", [r.path, r.name])
}

deny contains msg if {
	some r in resources("aws_dynamodb_table")
	not dynamodb_encrypted(r.body)
	msg := sprintf("%s: table %s does not use a KMS key", [r.path, r.name])
}

dynamodb_encrypted(body) if {
	some sse in body.server_side_encryption
	sse.enabled == true
}

deny contains msg if {
	some r in resources("aws_sqs_queue")
	not r.body.kms_master_key_id
	not r.body.sqs_managed_sse_enabled == true
	msg := sprintf("%s: queue %s is not encrypted", [r.path, r.name])
}
