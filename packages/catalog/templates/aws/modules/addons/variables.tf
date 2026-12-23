variable "name" {
  type        = string
  description = "Prefix for resource names."
}

variable "kms_key_arn" {
  type        = string
  description = "Key that encrypts images and events."
}

variable "protect" {
  type        = bool
  description = "Refuse to delete the user directory."
}

variable "role_arns" {
  type        = map(string)
  description = "Workload roles by node id."
}

variable "registries" {
  type        = map(object({ keep_images = number }))
  description = "Container registries by node id."
  default     = {}
}

variable "event_streams" {
  type        = map(object({ capacity_units = number, retention_hours = number }))
  description = "Event streams by node id."
  default     = {}
}

variable "user_directories" {
  type = map(object({
    self_sign_up        = bool
    mfa                 = string
    min_password_length = number
  }))
  description = "User directories by node id."
  default     = {}
}

variable "grants" {
  type        = map(object({ workload = string, target = string, access = string }))
  description = "What each connection allows, such as pull, write, read, search, query, files, start, publish or invoke."
  default     = {}
}

variable "vpc_id" {
  type        = string
  description = "Network for search and the warehouse."
  default     = null
}

variable "subnet_ids" {
  type        = list(string)
  description = "Subnets, one in each zone, for search and the warehouse."
  default     = []
}

variable "security_group_ids" {
  type        = map(string)
  description = "Security groups of the workloads by node id."
  default     = {}
}

variable "search_indexes" {
  type        = map(object({ aws_type = string, copies = number, storage_gb = number }))
  description = "Search domains by node id."
  default     = {}

  validation {
    condition     = alltrue([for id in keys(var.search_indexes) : length([for g in values(var.grants) : g if g.target == id]) > 0])
    error_message = "Connect a workload to each search part: it sets the index up."
  }
}

variable "data_warehouses" {
  type        = map(object({ aws_rpu = number }))
  description = "Redshift Serverless warehouses by node id."
  default     = {}
}

variable "vpns" {
  type        = map(object({ peer_ip = string, remote_cidr = string }))
  description = "VPNs to an office by node id: its device's public address and its address range."
  default     = {}
}

variable "office_flows" {
  type        = map(object({ vpn = string, target = string, port = number }))
  description = "What the office may reach over each VPN."
  default     = {}
}

variable "file_shares" {
  type        = map(object({ storage_gb = number }))
  description = "Shared folders by node id."
  default     = {}
}

variable "workflows" {
  type        = map(object({ name = string }))
  description = "Workflows by node id."
  default     = {}
}

variable "event_buses" {
  type        = map(object({ name = string }))
  description = "Event buses by node id."
  default     = {}
}

variable "deliveries" {
  type        = map(object({ bus = string, queue = string }))
  description = "Which queue each event bus delivers to."
  default     = {}
}

variable "queue_arns" {
  type        = map(string)
  description = "Queues by node id."
  default     = {}
}

variable "route_table_ids" {
  type        = map(string)
  description = "Route tables that learn the way to an office."
  default     = {}
}

variable "ai_models" {
  type        = map(object({ model_id = string, profile_id = string }))
  description = "Bedrock models by node id, with the inference profile that serves each."
  default     = {}
}
