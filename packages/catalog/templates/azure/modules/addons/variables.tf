variable "name" {
  type        = string
  description = "Prefix for resource names."
}

variable "location" {
  type        = string
  description = "Azure region."
}

variable "resource_group_name" {
  type        = string
  description = "Resource group for everything here."
}

variable "suffix" {
  type        = string
  description = "Makes globally unique names unique."
}

variable "tags" {
  type        = map(string)
  description = "Tags for every resource."
}

variable "principal_ids" {
  type        = map(string)
  description = "Workload identities by node id."
}

variable "registries" {
  type        = map(object({ keep_images = number }))
  description = "Container registries by node id. The Standard tier keeps every image."
  default     = {}
}

variable "event_streams" {
  type        = map(object({ capacity_units = number, retention_hours = number }))
  description = "Event streams by node id."
  default     = {}
}

variable "grants" {
  type        = map(object({ workload = string, target = string, access = string }))
  description = "What each connection allows, such as pull, write, read, search, query, files, start, publish or invoke."
  default     = {}
}

variable "admin_object_id" {
  type        = string
  description = "Who administers the Fabric capacity: the identity that runs Terraform."
}

variable "search_indexes" {
  type        = map(object({ azure_sku = string, copies = number }))
  description = "Search services by node id."
  default     = {}
}

variable "data_warehouses" {
  type        = map(object({ azure_sku = string }))
  description = "Fabric capacities by node id."
  default     = {}
}

variable "vpns" {
  type        = map(object({ peer_ip = string, remote_cidr = string }))
  description = "VPNs to an office by node id: its device's public address and its address range."
  default     = {}
}

variable "office_flows" {
  type        = map(object({ vpn = string, target = string, port = number, priority = number }))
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

variable "queue_ids" {
  type        = map(string)
  description = "Queues by node id."
  default     = {}
}

variable "network_cidr" {
  type        = string
  description = "Address range of the network."
  default     = null
}

variable "vnet_id" {
  type        = string
  description = "Network for file shares and VPNs."
  default     = null
}

variable "subnet_ids" {
  type        = map(string)
  description = "Workload subnets by node id."
  default     = {}
}
