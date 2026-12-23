# Where the environments live: one AWS account each, in an organizational unit for production and
# one for everything else, with guardrails no account administrator can remove.
data "aws_organizations_organization" "this" {}

data "aws_partition" "current" {}

resource "aws_organizations_organizational_unit" "project" {
  name      = var.name
  parent_id = data.aws_organizations_organization.this.roots[0].id

  lifecycle {
    precondition {
      condition     = contains(data.aws_organizations_organization.this.enabled_policy_types, "SERVICE_CONTROL_POLICY")
      error_message = "Turn on service control policies in AWS Organizations first, or the guardrails cannot be attached."
    }
  }
}

resource "aws_organizations_organizational_unit" "class" {
  for_each = toset(distinct([for e in local.environments : e.class]))

  name      = each.key
  parent_id = aws_organizations_organizational_unit.project.id
}

resource "aws_organizations_account" "environment" {
  for_each = local.environments

  name      = "${var.name}-${each.key}"
  email     = var.account_emails[each.key]
  parent_id = aws_organizations_organizational_unit.class[each.value.class].id
  role_name = var.admin_role_name

  # AWS cannot read these back, and closing an account is never a side effect of a plan.
  lifecycle {
    ignore_changes  = [role_name]
    prevent_destroy = true
  }
}

# Guardrails for every environment. The services listed run outside a single region, so a region
# rule must not apply to them: the list is the one AWS Control Tower uses.
resource "aws_organizations_policy" "baseline" {
  name        = "${var.name}-baseline"
  description = "Keep to the allowed regions, stay in the organization, no root user"
  type        = "SERVICE_CONTROL_POLICY"

  content = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid       = "AllowedRegions"
        Effect    = "Deny"
        NotAction = local.regionless_actions
        Resource  = "*"
        Condition = { StringNotEquals = { "aws:RequestedRegion" = local.allowed_regions } }
      },
      {
        Sid      = "StayInOrganization"
        Effect   = "Deny"
        Action   = "organizations:LeaveOrganization"
        Resource = "*"
      },
      {
        Sid       = "NoRootUser"
        Effect    = "Deny"
        Action    = "*"
        Resource  = "*"
        Condition = { ArnLike = { "aws:PrincipalArn" = "arn:${data.aws_partition.current.partition}:iam::*:root" } }
      },
    ]
  })
}

resource "aws_organizations_policy_attachment" "baseline" {
  policy_id = aws_organizations_policy.baseline.id
  target_id = aws_organizations_organizational_unit.project.id
}

# Production only, so a test environment can still be destroyed.
resource "aws_organizations_policy" "production" {
  for_each = { for k, v in aws_organizations_organizational_unit.class : k => v if k == "production" }

  name        = "${var.name}-production"
  description = "The audit trail and its records cannot be switched off"
  type        = "SERVICE_CONTROL_POLICY"

  content = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid    = "KeepAuditTrail"
      Effect = "Deny"
      Action = [
        "cloudtrail:DeleteTrail",
        "cloudtrail:StopLogging",
        "config:DeleteConfigurationRecorder",
        "config:StopConfigurationRecorder",
        "guardduty:DeleteDetector",
      ]
      Resource = "*"
    }]
  })
}

resource "aws_organizations_policy_attachment" "production" {
  for_each = aws_organizations_policy.production

  policy_id = each.value.id
  target_id = aws_organizations_organizational_unit.class[each.key].id
}
