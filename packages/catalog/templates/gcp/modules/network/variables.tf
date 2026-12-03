variable "name" {
  type        = string
  description = "Prefix for resource names."
}

variable "region" {
  type        = string
  description = "Region of the subnets."
}

variable "subnets" {
  type        = map(object({ cidr = string }))
  description = "Subnets, by tier node."
}

variable "nat" {
  type        = bool
  description = "Whether private workloads get outbound internet access."
}

variable "private_services" {
  type        = bool
  description = "Whether managed services need private addresses in this network."
}

variable "firewall_rules" {
  type = map(object({
    source_ranges = list(string)
    target_tag    = string
    port          = number
  }))
  description = "Allowed inbound flows, from the design's edges."
}
