#!/usr/bin/env bash
# One-time setup of a Google Cloud project for CloudForge. Run it yourself in Cloud Shell
# (console.cloud.google.com, the terminal icon), as a project owner:
#   bash deploy/gcp/bootstrap.sh <project-id>
# This is the only step that is not done through GitHub: it creates the identity GitHub signs in
# with. After it, every deploy runs from .github/workflows/gcp-deploy.yml. It is safe to run again.
#
# It creates: a registry for the images, a private network with only web and IAP SSH open, a
# static address, a secret for the app's settings (stored in Australia), a service account for
# the VM and one for GitHub, and a workload identity provider that trusts only this repository's
# main branch. It creates no VM and starts nothing that bills by the hour (the static address is
# billed while unused); the first deploy creates the VM.
set -euo pipefail

PROJECT=${1:?usage: bootstrap.sh <project-id>}
REGION=australia-southeast1
REPO_ID=1483369858 # github.com/mridungeorge/Cloudforge; the id stays the same if it is renamed
SA_VM=cloudforge-vm@$PROJECT.iam.gserviceaccount.com
SA_DEPLOY=cloudforge-deployer@$PROJECT.iam.gserviceaccount.com

quiet() { "$@" >/dev/null 2>&1 || true; } # "create" again on a second run: already exists
gcloud config set project "$PROJECT"
NUMBER=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')

gcloud services enable compute.googleapis.com artifactregistry.googleapis.com \
  iam.googleapis.com iamcredentials.googleapis.com sts.googleapis.com \
  secretmanager.googleapis.com iap.googleapis.com

quiet gcloud artifacts repositories create cloudforge --repository-format=docker \
  --location="$REGION" --description="CloudForge images"

# A network of its own, so the default network's open SSH rule does not apply to the VM.
quiet gcloud compute networks create cloudforge --subnet-mode=custom
quiet gcloud compute networks subnets create cloudforge-$REGION --network=cloudforge \
  --region="$REGION" --range=10.20.0.0/24
quiet gcloud compute firewall-rules create cloudforge-web --network=cloudforge \
  --direction=INGRESS --allow=tcp:80,tcp:443,udp:443 --source-ranges=0.0.0.0/0 \
  --target-tags=cloudforge
# SSH only through Identity-Aware Proxy, which checks Google sign-in first.
quiet gcloud compute firewall-rules create cloudforge-iap-ssh --network=cloudforge \
  --direction=INGRESS --allow=tcp:22 --source-ranges=35.235.240.0/20 --target-tags=cloudforge
quiet gcloud compute addresses create cloudforge-ip --region="$REGION"

quiet gcloud secrets create cloudforge-app-env --replication-policy=user-managed \
  --locations="$REGION"

quiet gcloud iam service-accounts create cloudforge-vm --display-name="CloudForge VM"
quiet gcloud iam service-accounts create cloudforge-deployer \
  --display-name="CloudForge deploys from GitHub"

# The VM: pull images, read its one secret, write logs and metrics.
gcloud artifacts repositories add-iam-policy-binding cloudforge --location="$REGION" \
  --member="serviceAccount:$SA_VM" --role=roles/artifactregistry.reader >/dev/null
gcloud secrets add-iam-policy-binding cloudforge-app-env \
  --member="serviceAccount:$SA_VM" --role=roles/secretmanager.secretAccessor >/dev/null
for role in roles/logging.logWriter roles/monitoring.metricWriter; do
  gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$SA_VM" \
    --role="$role" --condition=None >/dev/null
done

# GitHub: push images, create and reach the VM over IAP, and run it as the VM account.
gcloud artifacts repositories add-iam-policy-binding cloudforge --location="$REGION" \
  --member="serviceAccount:$SA_DEPLOY" --role=roles/artifactregistry.writer >/dev/null
for role in roles/compute.instanceAdmin.v1 roles/compute.osAdminLogin \
  roles/iap.tunnelResourceAccessor roles/compute.networkUser; do
  gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$SA_DEPLOY" \
    --role="$role" --condition=None >/dev/null
done
gcloud iam service-accounts add-iam-policy-binding "$SA_VM" \
  --member="serviceAccount:$SA_DEPLOY" --role=roles/iam.serviceAccountUser >/dev/null

# Keyless sign-in from GitHub Actions, for this repository's main branch only.
quiet gcloud iam workload-identity-pools create github --location=global \
  --display-name="GitHub Actions"
quiet gcloud iam workload-identity-pools providers create-oidc cloudforge --location=global \
  --workload-identity-pool=github --issuer-uri=https://token.actions.githubusercontent.com \
  --attribute-mapping="google.subject=assertion.sub,attribute.repository_id=assertion.repository_id,attribute.ref=assertion.ref" \
  --attribute-condition="assertion.repository_id=='$REPO_ID' && assertion.ref=='refs/heads/main'"
gcloud iam service-accounts add-iam-policy-binding "$SA_DEPLOY" \
  --role=roles/iam.workloadIdentityUser \
  --member="principalSet://iam.googleapis.com/projects/$NUMBER/locations/global/workloadIdentityPools/github/attribute.repository_id/$REPO_ID" \
  >/dev/null

ADDRESS=$(gcloud compute addresses describe cloudforge-ip --region="$REGION" --format='value(address)')
cat <<DONE

Done. Next steps (deploy/gcp/README.md):
1. Point your domain's A record at $ADDRESS.
2. Store the app's settings:  gcloud secrets versions add cloudforge-app-env --data-file=app.env
3. In GitHub, Settings > Secrets and variables > Actions > Variables, add:
     GCP_APP_PROJECT_ID          $PROJECT
     GCP_APP_WORKLOAD_PROVIDER   projects/$NUMBER/locations/global/workloadIdentityPools/github/providers/cloudforge
     GCP_APP_DEPLOY_ACCOUNT      $SA_DEPLOY
     CLOUDFORGE_DOMAIN           your domain
     GCP_DEPLOY_ENABLED          true   (last, when the rest is in place)
DONE
