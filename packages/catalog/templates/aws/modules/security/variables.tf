variable "name" {
  type        = string
  description = "Prefix for resource names, usually project and environment."
}

variable "log_retention_days" {
  type        = number
  description = "Days to keep objects in the log bucket."

  validation {
    condition     = var.log_retention_days >= 365
    error_message = "Keep logs for at least 365 days."
  }
}

variable "autoscaling" {
  type        = bool
  description = "Whether Auto Scaling groups need to use the platform key."
  default     = false
}

variable "kms_keys" {
  type = map(object({
    deletion_window_days = number
  }))
  description = "Additional customer-managed keys, by design node id."
  default     = {}
}

variable "secrets" {
  type = map(object({
    recovery_window_days = number
  }))
  description = "Secret containers to create, by design node id."
  default     = {}
}

variable "workload_roles" {
  type = map(object({
    service   = string
    needs_kms = bool
    statements = list(object({
      actions   = list(string)
      resources = list(string)
    }))
  }))
  description = "One least-privilege IAM role per workload, by design node id."
  default     = {}
}
