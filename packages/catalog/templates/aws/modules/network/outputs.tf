output "vpc_id" {
  description = "Id of the VPC."
  value       = aws_vpc.this.id
}

output "subnet_ids" {
  description = "Subnet ids by tier node id."
  value = {
    for node in keys(var.subnet_tiers) :
    node => [for k, v in local.subnets : aws_subnet.this[k].id if v.node == node]
  }
}

output "security_group_ids" {
  description = "Security group ids by node id."
  value       = { for k, v in aws_security_group.this : k => v.id }
}
