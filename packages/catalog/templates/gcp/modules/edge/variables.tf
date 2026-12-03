variable "name" {
  type        = string
  description = "Prefix for resource names."
}

variable "gateway_region" {
  type        = string
  description = "Region of the API gateway, which is not offered everywhere."
  default     = ""
}

variable "api_audience" {
  type        = string
  description = "Audience that callers' ID tokens must carry."
  default     = ""
}

variable "gateway_service_account" {
  type        = string
  description = "Identity the gateway calls backends with."
  default     = ""
}

variable "function_urls" {
  type        = map(string)
  description = "Function address by node."
  default     = {}
}

variable "apis" {
  type = map(object({
    require_auth = bool
    routes       = map(string)
  }))
  description = "APIs by node, with the path of each backend."
  default     = {}
}

variable "region" {
  type        = string
  description = "Region of serverless backends."
}

variable "domain_name" {
  type        = string
  description = "Host name users visit."
  default     = ""
}

variable "load_balancers" {
  type = map(object({
    backend              = string
    backend_kind         = string
    protocol             = string
    rate_limit_per_5_min = optional(number)
    cache_seconds        = optional(number)
  }))
  description = "Load balancers, by node."
  default     = {}
}

variable "dns_zones" {
  type = map(object({
    domain        = string
    load_balancer = string
  }))
  description = "DNS zones, by node."
  default     = {}
}

variable "service_names" {
  type        = map(string)
  description = "Container service name by node."
  default     = {}
}

variable "instance_groups" {
  type        = map(string)
  description = "Instance group by node."
  default     = {}
}

variable "health_check_ids" {
  type        = map(string)
  description = "Health check by virtual machine group."
  default     = {}
}
