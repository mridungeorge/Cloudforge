# Rules from brief section 12 that hold on every cloud: required tags and the regions that data
# residency allows. `data.cloudforge` comes from infra/policy/data.json in the bundle.
package main

import rego.v1

required_tags := {"project", "environment", "owner", "cost_center", "managed_by"}

# Values of these attributes are regions. Literal values must be allowed; references are checked
# where the variable is declared.
region_attributes := {"region", "location", "location_id"}

# Names that are not regions: Cloud Logging's global bucket.
not_regions := {"global"}

deny contains msg if {
	not data.cloudforge.allowed_regions
	msg := "infra/policy/data.json is missing: the residency policy has no allowed regions"
}

tag_maps contains {"path": file.path, "map": block[key]} if {
	some file in input
	some block in file.contents.locals
	some key in {"tags", "labels"}
	is_object(block[key])
}

deny contains msg if {
	some root in {"envs/", "bootstrap/"}
	not root_has_tags(root)
	msg := sprintf("%s has no tags or labels local", [root])
}

root_has_tags(root) if {
	some t in tag_maps
	contains(t.path, root)
}

deny contains msg if {
	some t in tag_maps
	some key in required_tags
	not t.map[key]
	msg := sprintf("%s: the tag map lacks %s", [t.path, key])
}

allowed contains region if some region in data.cloudforge.allowed_regions

global_allowed contains region if some region in data.cloudforge.global_regions

literal(value) if {
	is_string(value)
	not startswith(value, "${")
}

deny contains msg if {
	some file in input
	some name in {"region", "location"}
	some body in file.contents.variable[name]
	literal(body.default)
	not allowed[body.default]
	msg := sprintf("%s: default %s %s is outside the residency allow-list %v", [file.path, name, body.default, data.cloudforge.allowed_regions])
}

deny contains msg if {
	some file in input
	some provider, bodies in file.contents.provider
	some body in bodies
	literal(body.region)
	not provider_region_allowed(body)
	msg := sprintf("%s: provider %s uses region %s, outside the residency allow-list", [file.path, provider, body.region])
}

provider_region_allowed(body) if allowed[body.region]

provider_region_allowed(body) if {
	body.alias == "global"
	global_allowed[body.region]
}

deny contains msg if {
	some file in input
	some type, named in file.contents.resource
	some name, bodies in named
	some body in bodies
	some attribute in region_attributes
	value := body[attribute]
	literal(value)
	not allowed[value]
	not not_regions[value]
	msg := sprintf("%s: %s.%s sets %s %s, outside the residency allow-list", [file.path, type, name, attribute, value])
}
