# Stops a plan that runs against the wrong AWS account. The number is in the landing zone's
# account_ids output; without one, nothing is checked.
variable "account_id" {
  type        = string
  description = "The AWS account this environment belongs in."
  default     = null
}

data "aws_caller_identity" "signed_in" {}

locals {
  signed_in = data.aws_caller_identity.signed_in.account_id
}

resource "terraform_data" "right_account" {
  lifecycle {
    precondition {
      condition     = var.account_id == null || local.signed_in == var.account_id
      error_message = "You are signed in to another AWS account than this environment's."
    }
  }
}
