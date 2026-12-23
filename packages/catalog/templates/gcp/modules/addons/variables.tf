variable "name" {
  type        = string
  description = "Prefix for resource names."
}

variable "region" {
  type        = string
  description = "Google Cloud region."
}

variable "project_id" {
  type        = string
  description = "Project to deploy into."
}

variable "members" {
  type        = map(string)
  description = "Workload identities by node id."
}

variable "registries" {
  type        = map(object({ keep_images = number }))
  description = "Container registries by node id."
  default     = {}
}

variable "event_streams" {
  type        = map(object({ retention_hours = number }))
  description = "Event streams by node id."
  default     = {}
}

variable "user_directories" {
  type        = map(object({ self_sign_up = bool, mfa = string }))
  description = "User directories by node id."
  default     = {}
}

variable "grants" {
  type        = map(object({ workload = string, target = string, access = string }))
  description = "What each connection allows, such as pull, write, read, search, query, files, start, publish or invoke."
  default     = {}
}

variable "data_warehouses" {
  type        = map(object({ size = string }))
  description = "BigQuery datasets by node id. Queries are billed one by one, so size is not used."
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

variable "network_id" {
  type        = string
  description = "Network for file shares and VPNs."
  default     = null
}

variable "network_cidr" {
  type        = string
  description = "Address range of that network."
  default     = null
}

variable "ai_models" {
  type        = map(object({ model_id = string }))
  description = "Models by node id."
  default     = {}
}
