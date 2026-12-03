# Open items and what was found

Researched 2026-12-04. Nothing here has been built or loaded into the catalog yet.

## Static sites on Google Cloud: no longer blocked

Cloud CDN can serve a **private** bucket to anonymous visitors, with no signed URLs
([private bucket access](https://docs.cloud.google.com/cdn/docs/configure-private-bucket-access),
[setup](https://docs.cloud.google.com/cdn/docs/setting-up-cdn-with-bucket)). This fits
`policies/gcp.rego`, which forbids public buckets.

- Grant only `roles/storage.objectViewer` to
  `service-PROJECT_NUMBER@https-lb.iam.gserviceaccount.com`.
- That account exists only after the project has a backend bucket, so the grant must depend on it.
- Global external Application Load Balancer; the setup page uses the "force cache all" cache mode.
- The pages read do not say whether the feature is generally available or in preview, or how it
  interacts with public access prevention. Check both with a real plan and apply.

## Log agent on AWS

The [download page](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/download-CloudWatch-Agent-on-EC2-Instance-commandline-first.html)
gives only a `latest/` address, so a checksum stops matching when AWS publishes a new version.
Download the package once, check its signature, keep your own copy, and point
`baseline_log_package_url` at that copy.
[Signature check](https://docs.aws.amazon.com/AmazonCloudWatch/latest/monitoring/verify-CloudWatch-Agent-Package-Signature.html):
key `https://amazoncloudwatch-agent.s3.amazonaws.com/assets/amazon-cloudwatch-agent.gpg`,
fingerprint `9376 16F3 450B 7D80 6CBD 9725 D581 6730 3B78 9C72`.

The manual (script-free) pinned install of Google's Ops Agent was not found.

## Not settled

- **Google Cloud SLA figures:** the SLA pages returned placeholders or no figures to automated
  reading. Read them in a browser. No figure from a search summary was loaded.
- **Google Cloud prices:** the [Billing Catalog API](https://docs.cloud.google.com/billing/v1/how-tos/catalog-api)
  needs an API key.
- **Azure Static Web Apps in Australia:** search results suggest it is not offered there, but they
  conflict, and the [FAQ](https://learn.microsoft.com/en-us/azure/static-web-apps/faq) lists no
  regions. Check with the Azure products-by-region page.
- **Savings Plans:** code written; price books not yet refreshed or verified.
