data "aws_availability_zones" "available" {
  #checkov:skip=CKV_AWS_394:Only the first var.zones zones are used; zone names are region specific.
  state = "available"
}

locals {
  zones = slice(data.aws_availability_zones.available.names, 0, var.zones)

  # One subnet per tier node per zone. Four address slots are reserved per tier.
  subnets = merge([
    for key, tier in var.subnet_tiers : {
      for i, zone in local.zones : "${key}.${i}" => {
        node  = key
        tier  = tier.tier
        zone  = zone
        index = i
        cidr  = cidrsubnet(var.vpc_cidr, 6, tier.index * 4 + i)
      }
    }
  ]...)

  public_subnets  = { for k, v in local.subnets : k => v if v.tier == "public" }
  private_subnets = { for k, v in local.subnets : k => v if v.tier == "private" }

  nat_zones = var.nat == null ? [] : var.nat.per_zone ? local.zones : [local.zones[0]]
  nat_subnet = var.nat == null ? {} : {
    for i, zone in local.nat_zones : zone => [
      for k, v in local.public_subnets : k if v.zone == zone
    ][0]
  }

}

resource "aws_vpc" "this" {
  cidr_block           = var.vpc_cidr
  enable_dns_support   = true
  enable_dns_hostnames = true

  tags = { Name = var.name }
}

# The default security group allows nothing.
resource "aws_default_security_group" "this" {
  vpc_id = aws_vpc.this.id
}

resource "aws_subnet" "this" {
  for_each = local.subnets

  vpc_id                  = aws_vpc.this.id
  cidr_block              = each.value.cidr
  availability_zone       = each.value.zone
  map_public_ip_on_launch = false

  tags = {
    Name = "${var.name}-${each.value.node}-${each.value.index}"
    tier = each.value.tier
    node = each.value.node
  }
}

resource "aws_internet_gateway" "this" {
  count = length(local.public_subnets) > 0 ? 1 : 0

  vpc_id = aws_vpc.this.id
}

resource "aws_route_table" "this" {
  for_each = local.subnets

  vpc_id = aws_vpc.this.id

  tags = { Name = "${var.name}-${each.key}" }
}

resource "aws_route_table_association" "this" {
  for_each = local.subnets

  subnet_id      = aws_subnet.this[each.key].id
  route_table_id = aws_route_table.this[each.key].id
}

resource "aws_route" "internet" {
  for_each = local.public_subnets

  route_table_id         = aws_route_table.this[each.key].id
  destination_cidr_block = "0.0.0.0/0"
  gateway_id             = aws_internet_gateway.this[0].id
}

resource "aws_eip" "nat" {
  for_each = local.nat_subnet

  domain = "vpc"
}

resource "aws_nat_gateway" "this" {
  for_each = local.nat_subnet

  allocation_id = aws_eip.nat[each.key].id
  subnet_id     = aws_subnet.this[each.value].id

  depends_on = [aws_internet_gateway.this]
}

# Data subnets get no default route at all.
resource "aws_route" "nat" {
  for_each = var.nat == null ? {} : local.private_subnets

  route_table_id         = aws_route_table.this[each.key].id
  destination_cidr_block = "0.0.0.0/0"
  nat_gateway_id = aws_nat_gateway.this[
    contains(keys(aws_nat_gateway.this), each.value.zone) ? each.value.zone : local.zones[0]
  ].id
}

resource "aws_security_group" "this" {
  #checkov:skip=CKV2_AWS_5:Attached by the compute, data and edge modules.
  for_each = var.security_groups

  name_prefix = "${var.name}-${each.key}-"
  description = each.value.description
  vpc_id      = aws_vpc.this.id

  tags = { Name = "${var.name}-${each.key}", node = each.key }

  lifecycle {
    create_before_destroy = true
  }
}

# Rules come from the design's edges.
resource "aws_vpc_security_group_ingress_rule" "from_group" {
  for_each = var.sg_rules

  security_group_id            = aws_security_group.this[each.value.to].id
  referenced_security_group_id = aws_security_group.this[each.value.from].id
  description                  = "${each.value.from} to ${each.value.to}"
  from_port                    = each.value.port
  to_port                      = each.value.port
  ip_protocol                  = each.value.protocol
}

resource "aws_vpc_security_group_egress_rule" "to_group" {
  for_each = var.sg_rules

  security_group_id            = aws_security_group.this[each.value.from].id
  referenced_security_group_id = aws_security_group.this[each.value.to].id
  description                  = "${each.value.from} to ${each.value.to}"
  from_port                    = each.value.port
  to_port                      = each.value.port
  ip_protocol                  = each.value.protocol
}

#trivy:ignore:AVD-AWS-0107 Only entry points whose design edge says exposure public.
resource "aws_vpc_security_group_ingress_rule" "public" {
  #checkov:skip=CKV_AWS_260:Port 80 is open only to redirect to HTTPS.
  for_each = var.public_ingress

  security_group_id = aws_security_group.this[each.value.to].id
  cidr_ipv4         = "0.0.0.0/0"
  description       = "public entry to ${each.value.to}"
  from_port         = each.value.port
  to_port           = each.value.port
  ip_protocol       = "tcp"
}

data "aws_ec2_managed_prefix_list" "cloudfront" {
  count = length(var.cdn_ingress) > 0 ? 1 : 0

  name = "com.amazonaws.global.cloudfront.origin-facing"
}

resource "aws_vpc_security_group_ingress_rule" "from_cdn" {
  for_each = var.cdn_ingress

  security_group_id = aws_security_group.this[each.value.to].id
  prefix_list_id    = data.aws_ec2_managed_prefix_list.cloudfront[0].id
  description       = "CloudFront to ${each.value.to}"
  from_port         = each.value.port
  to_port           = each.value.port
  ip_protocol       = "tcp"
}

# Compute reaches package mirrors and AWS APIs over HTTPS only.
#trivy:ignore:AVD-AWS-0104 Outbound HTTPS to AWS APIs and package repositories.
resource "aws_vpc_security_group_egress_rule" "https" {
  for_each = { for k, v in var.security_groups : k => v if v.https_egress }

  security_group_id = aws_security_group.this[each.key].id
  cidr_ipv4         = "0.0.0.0/0"
  description       = "outbound HTTPS"
  from_port         = 443
  to_port           = 443
  ip_protocol       = "tcp"
}

resource "aws_cloudwatch_log_group" "flow" {
  name_prefix       = "/${var.name}/vpc-flow-"
  retention_in_days = var.log_retention_days
  kms_key_id        = var.kms_key_arn
}

data "aws_iam_policy_document" "flow_assume" {
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["vpc-flow-logs.amazonaws.com"]
    }
  }
}

data "aws_iam_policy_document" "flow" {
  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"]
    resources = ["${aws_cloudwatch_log_group.flow.arn}:*"]
  }
}

resource "aws_iam_role" "flow" {
  name_prefix        = substr("${var.name}-flow-", 0, 38)
  assume_role_policy = data.aws_iam_policy_document.flow_assume.json
}

resource "aws_iam_role_policy" "flow" {
  name_prefix = "flow-"
  role        = aws_iam_role.flow.id
  policy      = data.aws_iam_policy_document.flow.json
}

resource "aws_flow_log" "this" {
  vpc_id          = aws_vpc.this.id
  traffic_type    = "ALL"
  iam_role_arn    = aws_iam_role.flow.arn
  log_destination = aws_cloudwatch_log_group.flow.arn
}
