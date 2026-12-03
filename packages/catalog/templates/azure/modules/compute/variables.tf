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

variable "zone_redundant" {
  type        = bool
  description = "Spread instances and storage across availability zones."
}

variable "workspace_id" {
  type        = string
  description = "Log Analytics workspace for application telemetry."
}

variable "tenant_id" {
  type        = string
  description = "Entra tenant that issues tokens."
}

variable "backend_client_id" {
  type        = string
  description = "App registration that stands for the backend functions. Null without an API."
  default     = null
}

variable "gateway_client_id" {
  type        = string
  description = "Client id of the API gateway identity. Null without an API."
  default     = null
}

variable "functions" {
  type = map(object({
    runtime_name    = string
    runtime_version = string
    memory_mb       = number
    timeout         = string
    identity_id     = string
    client_id       = string
    principal_id    = string
    behind_gateway  = bool
    settings        = map(string)
  }))
  description = "Function apps by node id."
  default     = {}
}

variable "vnet_id" {
  type        = string
  description = "Virtual network of the design, if it has one."
  default     = null
}

variable "container_services" {
  type = map(object({
    cpu           = number
    memory        = string
    min_instances = number
    max_instances = number
    port          = number
    image         = string
    subnet_id     = string
    identity_id   = string
    client_id     = string
    settings      = map(string)
  }))
  description = "Container apps by node id."
  default     = {}
}

variable "zones" {
  type        = list(string)
  description = "Availability zones for virtual machines."
  default     = []
}

variable "admin_ssh_public_key" {
  type        = string
  description = "SSH public key for the administrator account on virtual machines."
  default     = null
}

variable "vm_groups" {
  type = map(object({
    sku              = string
    min_instances    = number
    max_instances    = number
    os_disk_gb       = number
    subnet_id        = string
    identity_id      = string
    backend_pool_ids = list(string)
  }))
  description = "Virtual machine scale sets by node id."
  default     = {}
}

variable "vms" {
  type = map(object({
    sku         = string
    os_disk_gb  = number
    subnet_id   = string
    identity_id = string
  }))
  description = "Single virtual machines by node id."
  default     = {}
}

variable "clusters" {
  type = map(object({
    version   = string
    node_sku  = string
    min_nodes = number
    max_nodes = number
    subnet_id = string
  }))
  description = "Kubernetes clusters by node id."
  default     = {}
}
