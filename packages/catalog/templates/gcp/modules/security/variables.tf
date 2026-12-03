variable "name" {
  type        = string
  description = "Prefix for resource names."
}

variable "project_id" {
  type        = string
  description = "Project everything is created in."
}

variable "region" {
  type        = string
  description = "Region for regional resources."
}

variable "services" {
  type        = set(string)
  description = "APIs the design needs enabled."
}

variable "audited_services" {
  type        = set(string)
  description = "Services whose data access is logged."
}

variable "workloads" {
  type        = map(object({ kind = string }))
  description = "Workloads that get their own service account."
}

variable "secrets" {
  type        = map(object({ recovery_window_days = number }))
  description = "Secrets, by node."
}

variable "secret_access" {
  type = map(object({
    secret   = string
    workload = string
  }))
  description = "Which workload may read which secret, from the design's edges."
}

variable "kms_keys" {
  type        = map(object({ deletion_window_days = number }))
  description = "Encryption keys, by node."
  default     = {}
}
