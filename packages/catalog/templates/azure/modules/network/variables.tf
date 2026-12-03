variable "name" {
  type        = string
  description = "Prefix for resource names."
}

variable "location" {
  type        = string
  description = "Azure region."
}

variable "resource_group_name" {
  type        = string
  description = "Resource group to create in."
}

variable "tags" {
  type        = map(string)
  description = "Tags applied to every resource."
}

variable "vnet_cidr" {
  type        = string
  description = "Address space of the virtual network."
}

variable "subnets" {
  type = map(object({
    tier       = string
    index      = number
    delegation = optional(string)
  }))
  description = "Subnets by the node placed in them."
}

variable "flows" {
  type = map(object({
    from     = string
    to       = string
    port     = number
    protocol = string
    priority = number
  }))
  description = "Allowed traffic between subnets, from the design's edges."
}

variable "public_ingress" {
  type = map(object({
    to       = string
    port     = number
    priority = number
  }))
  description = "Ports open to the internet."
}

variable "gateway_subnets" {
  type        = map(string)
  description = "Subnets that hold an application gateway."
}

variable "nat" {
  type        = bool
  description = "Give private subnets outbound access through a NAT gateway."
}

variable "cdn_ingress" {
  type = map(object({
    to       = string
    priority = number
  }))
  description = "Load balancers that only the CDN may reach."
  default     = {}
}
