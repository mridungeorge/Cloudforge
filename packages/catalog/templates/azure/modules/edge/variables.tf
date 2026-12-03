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
  default     = null
  description = "Contact address API Management requires."
}

variable "backend_client_id" {
  type        = string
  default     = null
  description = "App registration that stands for the backend functions."
}

variable "gateway_identity_id" {
  type        = string
  default     = null
  description = "Identity API Management uses to call backends."
}

variable "gateway_client_id" {
  type        = string
  default     = null
  description = "Client id of that identity."
}

variable "apis" {
  type = map(object({
    require_auth = bool
    throttle_rps = number
  }))
  description = "API gateways by node id."
  default     = {}
}

variable "api_functions" {
  type = map(object({
    api      = string
    function = string
    path     = string
    hostname = string
  }))
  description = "Which function each API path calls."
  default     = {}
}

variable "zones" {
  type        = list(string)
  description = "Availability zones for zonal edge resources."
  default     = []
}

variable "load_balancers" {
  type = map(object({
    subnet_id         = string
    identity_id       = string
    backend_fqdn      = string
    backend_protocol  = string
    backend_port      = number
    health_check_path = string
    waf               = string
    cdn               = string
  }))
  description = "Application gateways by node id."
  default     = {}
}

variable "wafs" {
  type = map(object({
    rate_limit = number
  }))
  description = "Firewall policies by node id."
  default     = {}
}

variable "certificate_secret_id" {
  type        = string
  description = "Key Vault secret id of the TLS certificate the gateway serves."
  default     = null
}

variable "domain_name" {
  type        = string
  description = "Host name the CDN serves and the certificate covers."
  default     = null
}

variable "cdns" {
  type = map(object({
    origin = string
  }))
  description = "Front Door profiles by node id."
  default     = {}
}

variable "cdn_wafs" {
  type = map(object({
    cdn        = string
    rate_limit = number
  }))
  description = "Firewall policies on Front Door by node id."
  default     = {}
}

variable "dns_zones" {
  type = map(object({
    domain = string
  }))
  description = "DNS zones by node id."
  default     = {}
}

variable "dns_records" {
  type = map(object({
    zone = string
    cdn  = string
  }))
  description = "Zones that point at a CDN."
  default     = {}
}

variable "static_sites" {
  type        = map(object({}))
  description = "Static sites by node id."
  default     = {}
}

variable "static_site_location" {
  type        = string
  description = "Region that manages the Static Web Apps."
  default     = "eastasia"
}
