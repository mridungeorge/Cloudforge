# https://docs.aws.amazon.com/controltower/latest/controlreference/primary-region-deny-policy.html
# Read on 2026-12-23. Kept to the services a workload account uses, to fit the policy size limit.
locals {
  regionless_actions = [
    "access-analyzer:*", "account:*", "acm:*", "artifact:*", "aws-marketplace:*", "aws-portal:*",
    "billing:*", "billingconductor:*", "budgets:*", "ce:*", "chatbot:*", "cloudfront:*",
    "cloudtrail:LookupEvents", "compute-optimizer:*", "config:*", "consoleapp:*",
    "consolidatedbilling:*", "cur:*", "directconnect:*", "ec2:DescribeRegions",
    "ec2:DescribeTransitGateways", "ec2:DescribeVpnGateways", "ecr-public:*", "fms:*",
    "freetier:*", "globalaccelerator:*", "health:*", "iam:*", "invoicing:*", "kms:*",
    "networkmanager:*", "notifications-contacts:*", "notifications:*", "organizations:*",
    "payments:*", "pricing:*", "resource-explorer-2:*", "route53-recovery-cluster:*",
    "route53-recovery-control-config:*", "route53-recovery-readiness:*", "route53:*",
    "route53domains:*", "s3:GetAccountPublicAccessBlock", "s3:GetBucketLocation",
    "s3:GetBucketPolicyStatus", "s3:GetBucketPublicAccessBlock", "s3:ListAllMyBuckets",
    "s3:PutAccountPublicAccessBlock", "savingsplans:*", "shield:*", "sso:*", "sts:*",
    "support:*", "supportapp:*", "supportplans:*", "sustainability:*", "tag:GetResources",
    "tax:*", "trustedadvisor:*", "waf-regional:*", "waf:*", "wafv2:*",
  ]
}
