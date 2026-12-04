variable "name" {
  type        = string
  description = "Prefix for resource names."
}

variable "environment" {
  type        = string
  description = "Environment name, tagged onto hosts for dynamic inventory."
}

variable "tags" {
  type        = map(string)
  description = "Tags for resources that do not inherit provider default tags."
}

variable "kms_key_arn" {
  type        = string
  description = "Key that encrypts disks, logs and function settings."
}

variable "log_retention_days" {
  type        = number
  description = "Days to keep application logs."

  validation {
    condition     = var.log_retention_days >= 1 && var.log_retention_days <= 3653
    error_message = "Keep logs for 1 to 3653 days, the CloudWatch limit."
  }
}

variable "vm_groups" {
  type = map(object({
    instance_type         = string
    min_instances         = number
    max_instances         = number
    os_disk_gb            = number
    subnet_ids            = list(string)
    security_group_id     = string
    instance_profile_name = string
    target_group_arns     = list(string)
  }))
  description = "Auto Scaling groups by node id."
  default     = {}
}

variable "vms" {
  type = map(object({
    instance_type         = string
    os_disk_gb            = number
    subnet_ids            = list(string)
    security_group_id     = string
    instance_profile_name = string
    target_group_arns     = list(string)
  }))
  description = "Single instances by node id."
  default     = {}
}

variable "container_services" {
  type = map(object({
    cpu_units         = number
    memory_mib        = number
    min_instances     = number
    max_instances     = number
    port              = number
    image             = string
    subnet_ids        = list(string)
    security_group_id = string
    task_role_arn     = string
    target_group_arns = list(string)
  }))
  description = "Fargate services by node id."
  default     = {}
}

variable "clusters" {
  type = map(object({
    version           = string
    instance_type     = string
    min_nodes         = number
    max_nodes         = number
    subnet_ids        = list(string)
    security_group_id = string
  }))
  description = "EKS clusters by node id."
  default     = {}
}

variable "functions" {
  type = map(object({
    runtime              = string
    memory_mb            = number
    timeout_seconds      = number
    reserved_concurrency = number
    role_arn             = string
    environment          = map(string)
  }))
  description = "Lambda functions by node id."
  default     = {}
}

variable "queue_triggers" {
  type = map(object({
    queue_arn = string
    function  = string
  }))
  description = "Queues that invoke functions, from the design's edges."
  default     = {}
}
