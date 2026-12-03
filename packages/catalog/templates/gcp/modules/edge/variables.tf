variable "name" {
  type        = string
  description = "Prefix for resource names."
}

variable "gateway_region" {
  type        = string
  description = "Region of the API gateway, which is not offered everywhere."
}

variable "api_audience" {
  type        = string
  description = "Audience that callers' ID tokens must carry."
}

variable "gateway_service_account" {
  type        = string
  description = "Identity the gateway calls backends with."
}

variable "function_urls" {
  type        = map(string)
  description = "Function address by node."
}

variable "apis" {
  type = map(object({
    require_auth = bool
    routes       = map(string)
  }))
  description = "APIs by node, with the path of each backend."
}
