variable "name" {
  type        = string
  description = "Prefix for resource names."
}

variable "region" {
  type        = string
  description = "Region the workloads run in."
}

variable "project_id" {
  type        = string
  description = "Project the workloads run in."
}

variable "suffix" {
  type        = string
  description = "Stable suffix for unique names."
}

variable "service_accounts" {
  type        = map(string)
  description = "Service account email by workload."
}

variable "members" {
  type        = map(string)
  description = "IAM member by workload."
}

variable "functions" {
  type = map(object({
    runtime         = string
    source_files    = map(string)
    memory_mb       = number
    timeout_seconds = number
    public          = bool
    settings        = map(string)
  }))
  description = "Functions, by node."
  default     = {}
}

variable "invokers" {
  type = map(object({
    function = string
    caller   = string
  }))
  description = "Which identity may call which function."
  default     = {}
}

variable "protect" {
  type        = bool
  description = "Block deletion of services."
}

variable "network_id" {
  type        = string
  description = "Network the workloads join, if the design has one."
  default     = null
}

variable "subnet_ids" {
  type        = map(string)
  description = "Subnet id by tier node."
  default     = {}
}

variable "images" {
  type        = map(string)
  description = "Container image per service."
  default     = {}
}

variable "services" {
  type = map(object({
    cpu                  = string
    memory               = string
    container_port       = number
    min_instances        = number
    max_instances        = number
    behind_load_balancer = bool
    subnet               = optional(string)
    settings             = map(string)
  }))
  description = "Container services, by node."
  default     = {}
}

variable "vm_groups" {
  type = map(object({
    machine_type      = string
    disk_gb           = number
    min_instances     = number
    max_instances     = number
    port              = number
    protocol          = string
    health_check_path = string
    subnet            = string
    zones             = list(string)
  }))
  description = "Virtual machine groups, by node."
  default     = {}
}

variable "vms" {
  type = map(object({
    machine_type = string
    disk_gb      = number
    subnet       = string
    zone         = string
  }))
  description = "Single virtual machines, by node."
  default     = {}
}

variable "clusters" {
  type = map(object({
    version      = string
    machine_type = string
    min_nodes    = number
    max_nodes    = number
    subnet       = string
    zones        = list(string)
  }))
  description = "Kubernetes clusters, by node."
  default     = {}
}
