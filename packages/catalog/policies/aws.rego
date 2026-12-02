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
