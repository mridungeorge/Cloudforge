variable "name" {
  type        = string
  description = "Prefix for resource names."
}

variable "location" {
  type        = string
  description = "Azure region."
}

variable "tags" {
  type        = map(string)
  description = "Tags applied to every resource."
}

variable "log_retention_days" {
  type        = number
  description = "Days to keep logs. Log Analytics keeps at most 730."

  validation {
    condition     = var.log_retention_days >= 30 && var.log_retention_days <= 730
    error_message = "Log Analytics keeps logs for 30 to 730 days."
  }
}

variable "secrets" {
  type = map(object({
    recovery_window_days = number
  }))
  description = "Secret stores by node id."
}

variable "kms_keys" {
  type = map(object({
    deletion_window_days = number
  }))
  description = "Encryption keys by node id."
}

variable "workload_roles" {
  type = map(object({
    assignments = map(object({
      role   = string
      scope  = optional(string)
      secret = optional(string)
    }))
  }))
  description = "Workload identities by node id, with the roles each one needs."
}
