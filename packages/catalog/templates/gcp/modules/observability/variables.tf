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
