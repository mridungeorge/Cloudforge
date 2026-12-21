#!/usr/bin/env bash
# First setup of CloudForge's Google Cloud project. Run it yourself in Cloud Shell
# (console.cloud.google.com, the terminal icon), as a project owner, from the repository root:
#   bash deploy/gcp/bootstrap.sh <project-id> <domain> <alert-email> [billing-account-id]
# It makes the bucket that keeps Terraform's state, then runs the first `terraform apply` of
# deploy/gcp/terraform with your own sign-in. That apply creates the identity GitHub uses; every
# later change runs from .github/workflows/gcp-terraform.yml. Safe to run again.
#
# The first apply creates the VM, so billing starts (the free trial's credit covers it).
set -euo pipefail

PROJECT=${1:?usage: bootstrap.sh <project-id> <domain> <alert-email> [billing-account-id]}
DOMAIN=${2:?domain, such as cloudforge.example.com}
EMAIL=${3:?an email address for uptime and budget alerts}
BILLING=${4:-}
REGION=australia-southeast1
BUCKET=$PROJECT-tfstate
HERE=$(cd "$(dirname "$0")" && pwd)

terraform version
gcloud config set project "$PROJECT"
gcloud services enable serviceusage.googleapis.com cloudresourcemanager.googleapis.com \
  storage.googleapis.com iam.googleapis.com

# Terraform state: in Sydney, never public, every version kept.
if ! gcloud storage buckets describe "gs://$BUCKET" >/dev/null 2>&1; then
  gcloud storage buckets create "gs://$BUCKET" --location="$REGION" \
    --uniform-bucket-level-access --public-access-prevention
fi
gcloud storage buckets update "gs://$BUCKET" --versioning

cd "$HERE/terraform"
export TF_VAR_project_id=$PROJECT TF_VAR_domain=$DOMAIN TF_VAR_alert_email=$EMAIL
export TF_VAR_billing_account=$BILLING
terraform init -input=false -backend-config="bucket=$BUCKET"
terraform apply

# GitHub's Terraform account must read and write the state, and manage the budget.
TERRAFORM_SA=$(terraform output -json github_variables | python3 -c \
  "import json,sys; print(json.load(sys.stdin)['GCP_APP_TERRAFORM_ACCOUNT'])")
gcloud storage buckets add-iam-policy-binding "gs://$BUCKET" \
  --member="serviceAccount:$TERRAFORM_SA" --role=roles/storage.objectAdmin >/dev/null
if [[ -n $BILLING ]]; then
  gcloud billing accounts add-iam-policy-binding "$BILLING" \
    --member="serviceAccount:$TERRAFORM_SA" --role=roles/billing.costsManager >/dev/null
fi

cat <<DONE

Done. Next (deploy/gcp/README.md):
1. Point $DOMAIN's A record at $(terraform output -raw address).
2. Store the app's settings:  gcloud secrets versions add cloudforge-app-env --data-file=app.env
3. In GitHub, add these repository variables, then GCP_DEPLOY_ENABLED = true last:
$(terraform output -json github_variables | python3 -c \
  "import json,sys; [print(f'     {k} = {v}') for k, v in json.load(sys.stdin).items()]")
   and these as repository secrets (Actions logs mask secrets, not variables):
     CLOUDFORGE_ALERT_EMAIL = $EMAIL
$( [[ -n $BILLING ]] && echo "     GCP_BILLING_ACCOUNT = $BILLING" )
DONE
