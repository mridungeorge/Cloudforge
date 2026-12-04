variable "name" {
  type        = string
  description = "Prefix for resource names."
}

variable "project_id" {
  type        = string
  description = "Project being watched."
}

variable "project_number" {
  type        = string
  description = "Project number, used by budgets."
}

variable "log_retention_days" {
  type        = number
  description = "Days logs are kept."

  validation {
    condition     = var.log_retention_days >= 1 && var.log_retention_days <= 3650
    error_message = "Cloud Logging keeps logs for 1 to 3650 days."
  }
}

variable "alert_email" {
  type        = string
  description = "Address for alerts."
}

variable "services" {
  type        = map(string)
  description = "Service names to watch for server errors, by node."
  default     = {}
}

variable "dead_letter_subscriptions" {
  type        = map(string)
  description = "Dead-letter subscriptions to watch, by node."
  default     = {}
}

variable "monthly_budget_usd" {
  type        = number
  description = "Budget to alert on, if the design has one."
  default     = null

  validation {
    condition     = var.monthly_budget_usd == null || var.monthly_budget_usd > 0
    error_message = "The monthly budget must be more than zero."
  }
}

variable "billing_account" {
  type        = string
  description = "Billing account the budget belongs to."
  default     = null
}

variable "database_instances" {
  type        = map(string)
  description = "Database instance names to watch, by node."
  default     = {}
}

variable "watch_load_balancers" {
  type        = bool
  description = "Whether the design has a load balancer to watch."
  default     = false
}

variable "watch_machines" {
  type        = bool
  description = "Whether the design has virtual machines whose CPU to watch."
  default     = false
}
