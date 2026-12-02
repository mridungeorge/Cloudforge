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

variable "suffix" {
  type        = string
  description = "Suffix for globally unique names."
}

variable "tags" {
  type        = map(string)
  description = "Tags applied to every resource."
}

variable "publisher_email" {
  type        = string
  description = "Contact address API Management requires."
}

variable "backend_client_id" {
  type        = string
  description = "App registration that stands for the backend functions."
}

variable "gateway_identity_id" {
  type        = string
  description = "Identity API Management uses to call backends."
}

variable "gateway_client_id" {
  type        = string
  description = "Client id of that identity."
}

variable "apis" {
  type = map(object({
    require_auth = bool
    throttle_rps = number
  }))
  description = "API gateways by node id."
}

variable "api_functions" {
  type = map(object({
    api      = string
    function = string
    path     = string
    hostname = string
  }))
  description = "Which function each API path calls."
}
