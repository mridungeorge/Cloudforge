variable "name" {
  type        = string
  description = "Prefix for resource names."
}

variable "region" {
  type        = string
  description = "Region data is stored in."
}

variable "project_id" {
  type        = string
  description = "Project the data lives in."
}

variable "project_number" {
  type        = string
  description = "Project number, for the Pub/Sub service agent."
}

variable "suffix" {
  type        = string
  description = "Stable suffix for unique names."
}

variable "protect" {
  type        = bool
  description = "Block deletion of stateful resources."
}

variable "members" {
  type        = map(string)
  description = "IAM member by workload."
}

variable "tables" {
  type = map(object({
    point_in_time_recovery = bool
    backup_retention_days  = optional(number)
  }))
  description = "Document databases, by node."
  default     = {}
}

variable "table_access" {
  type = map(object({
    table    = string
    workload = string
  }))
  description = "Which workload uses which database, from the design's edges."
  default     = {}
}

variable "queues" {
  type = map(object({
    ack_deadline_seconds  = number
    max_delivery_attempts = number
    source_topic          = optional(string)
  }))
  description = "Queues, by node."
  default     = {}
}

variable "publishers" {
  type = map(object({
    queue    = string
    workload = string
  }))
  description = "Which workload sends to which queue, from the design's edges."
  default     = {}
}

variable "consumers" {
  type = map(object({
    url     = string
    invoker = string
  }))
  description = "Where each consumed queue delivers, and who calls it."
  default     = {}
}

variable "topics" {
  type        = map(object({}))
  description = "Fan-out topics, by node."
  default     = {}
}

variable "topic_publishers" {
  type = map(object({
    topic    = string
    workload = string
  }))
  description = "Which workload publishes to which topic, from the design's edges."
  default     = {}
}

variable "buckets" {
  type = map(object({
    versioning             = bool
    noncurrent_expiry_days = number
  }))
  description = "Object stores, by node."
  default     = {}
}

variable "bucket_access" {
  type = map(object({
    bucket   = string
    workload = string
  }))
  description = "Which workload uses which object store, from the design's edges."
  default     = {}
}
