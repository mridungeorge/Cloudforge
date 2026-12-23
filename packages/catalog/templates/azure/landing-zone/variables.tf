variable "name" {
  type        = string
  description = "Prefix for the management groups."
}

variable "admin_subscription_id" {
  type        = string
  description = "Subscription the provider signs in to. Any one you administer."
}

variable "subscription_ids" {
  type        = map(string)
  description = "The subscription of each environment."

  validation {
    condition     = length(distinct(values(var.subscription_ids))) == length(var.subscription_ids)
    error_message = "Every environment needs its own subscription."
  }
}
