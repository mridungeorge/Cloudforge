variable "name" {
  type        = string
  description = "Prefix for resource names."
}

variable "kms_key_arn" {
  type        = string
  description = "Key that encrypts every data store."
}

variable "log_bucket_id" {
  type        = string
  description = "Bucket that receives S3 access logs."
}

variable "buckets" {
  type = map(object({
    versioning             = bool
    noncurrent_expiry_days = number
  }))
  description = "Object storage buckets by node id."
  default     = {}
}

variable "sql_databases" {
  type = map(object({
    engine                = string
    engine_version        = string
    parameter_family      = string
    instance_class        = string
    storage_gb            = number
    multi_zone            = bool
    backup_retention_days = number
    subnet_ids            = list(string)
    security_group_id     = string
  }))
  description = "Relational databases by node id."
  default     = {}
}

variable "tables" {
  type = map(object({
    partition_key          = string
    point_in_time_recovery = bool
  }))
  description = "DynamoDB tables by node id."
  default     = {}
}

variable "caches" {
  type = map(object({
    node_type         = string
    multi_zone        = bool
    subnet_ids        = list(string)
    security_group_id = string
  }))
  description = "In-memory caches by node id."
  default     = {}
}

variable "queues" {
  type = map(object({
    visibility_timeout_seconds = number
    max_receive_count          = number
  }))
  description = "Queues by node id, each with a dead-letter queue."
  default     = {}
}

variable "topics" {
  type        = map(object({}))
  description = "Pub/sub topics by node id."
  default     = {}
}

variable "subscriptions" {
  type = map(object({
    topic = string
    queue = string
  }))
  description = "Topic to queue subscriptions taken from the design's edges."
  default     = {}
}

variable "backup_policies" {
  type = map(object({
    frequency      = string
    retention_days = number
    targets        = list(string)
    extra_arns     = list(string)
  }))
  description = "Backup plans by node id."
  default     = {}
}
