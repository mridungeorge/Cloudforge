variable "name" {
  type        = string
  description = "Prefix for resource names."
}

variable "kms_key_arn" {
  type        = string
  description = "Key that encrypts the alert topic and audit logs."
}

variable "log_bucket_id" {
  type        = string
  description = "Bucket that receives the audit trail."
}

variable "log_retention_days" {
  type        = number
  description = "Days to keep audit logs."

  validation {
    condition     = var.log_retention_days >= 1 && var.log_retention_days <= 3653
    error_message = "Keep logs for 1 to 3653 days, the CloudWatch limit."
  }
}

variable "alert_email" {
  type        = string
  description = "Address that receives alarms and budget warnings."

  validation {
    condition     = can(regex("^[^@\\s]+@[^@\\s]+$", var.alert_email))
    error_message = "alert_email must be an email address."
  }
}

variable "monthly_budget_usd" {
  type        = number
  description = "Monthly budget that triggers a warning, or null for none."
  default     = null

  validation {
    condition     = var.monthly_budget_usd == null || var.monthly_budget_usd > 0
    error_message = "The monthly budget must be more than zero."
  }
}

variable "load_balancer_arn_suffixes" {
  type        = map(string)
  description = "Load balancers to watch for server errors."
  default     = {}
}

variable "autoscaling_group_names" {
  type        = map(string)
  description = "Auto Scaling groups to watch for CPU."
  default     = {}
}

variable "database_identifiers" {
  type        = map(string)
  description = "Databases to watch for free storage."
  default     = {}
}

variable "machine_logs" {
  type        = bool
  description = "Create the log group that virtual machines write to."
  default     = false
}
