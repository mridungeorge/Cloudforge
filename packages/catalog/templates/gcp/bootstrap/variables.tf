variable "project_id" {
  type        = string
  description = "Project to deploy into."
}

variable "name" {
  type        = string
  description = "Prefix for the state bucket."
}

variable "region" {
  type        = string
  description = "Region the state is stored in."
}
