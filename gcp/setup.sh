#!/usr/bin/env bash
# ═══════════════════════════════════════════════════════════════════════════
# Sales Automation Agents — GCP Bootstrap
#
# Run ONCE to provision all infrastructure.
# Prerequisites:
#   1. gcloud CLI installed and authenticated (gcloud auth login)
#   2. Billing account attached to the project
#   3. Fill in the variables below
#
# Usage:
#   chmod +x gcp/setup.sh
#   ./gcp/setup.sh
# ═══════════════════════════════════════════════════════════════════════════
set -euo pipefail

# ── CONFIGURE THESE ────────────────────────────────────────────────────────
PROJECT_ID="sales-agents-prod"          # your GCP project ID
REGION="us-central1"
DB_PASSWORD="CHANGE_ME_STRONG_PASSWORD"  # Cloud SQL password
# ─────────────────────────────────────────────────────────────────────────

echo "🚀 Bootstrapping GCP project: $PROJECT_ID"

# 1. Set default project
gcloud config set project "$PROJECT_ID"

# 2. Enable APIs
echo "Enabling GCP APIs..."
gcloud services enable \
  run.googleapis.com \
  sqladmin.googleapis.com \
  redis.googleapis.com \
  secretmanager.googleapis.com \
  artifactregistry.googleapis.com \
  cloudbuild.googleapis.com \
  vpcaccess.googleapis.com \
  servicenetworking.googleapis.com \
  iam.googleapis.com \
  monitoring.googleapis.com \
  logging.googleapis.com

# 3. VPC + private subnet
echo "Creating VPC..."
gcloud compute networks create sales-agents-vpc \
  --subnet-mode=custom \
  --quiet 2>/dev/null || echo "VPC already exists"

gcloud compute networks subnets create sales-agents-subnet \
  --network=sales-agents-vpc \
  --region="$REGION" \
  --range=10.0.0.0/24 \
  --quiet 2>/dev/null || echo "Subnet already exists"

# 4. VPC Connector (Cloud Run → VPC)
echo "Creating VPC Connector..."
gcloud compute networks vpc-access connectors create sales-agents-connector \
  --region="$REGION" \
  --network=sales-agents-vpc \
  --range=10.8.0.0/28 \
  --quiet 2>/dev/null || echo "Connector already exists"

# 5. Artifact Registry
echo "Creating Artifact Registry..."
gcloud artifacts repositories create sales-agents \
  --repository-format=docker \
  --location="$REGION" \
  --description="Sales Automation Agents Docker images" \
  --quiet 2>/dev/null || echo "Registry already exists"

# 6. Cloud SQL (PostgreSQL 15) — private IP
echo "Creating Cloud SQL (this takes ~5 min)..."
gcloud sql instances create sales-agents-db \
  --database-version=POSTGRES_15 \
  --tier=db-f1-micro \
  --region="$REGION" \
  --network=sales-agents-vpc \
  --no-assign-ip \
  --quiet 2>/dev/null || echo "Cloud SQL already exists"

gcloud sql databases create sales_agents \
  --instance=sales-agents-db --quiet 2>/dev/null || true

gcloud sql users set-password postgres \
  --instance=sales-agents-db \
  --password="$DB_PASSWORD" \
  --quiet

# 7. Cloud Memorystore (Redis)
echo "Creating Redis..."
gcloud redis instances create sales-agents-redis \
  --size=1 \
  --region="$REGION" \
  --network=sales-agents-vpc \
  --tier=BASIC \
  --quiet 2>/dev/null || echo "Redis already exists"

# 8. Secret Manager — store credentials
echo "Creating secrets..."
echo -n "postgresql+asyncpg://postgres:${DB_PASSWORD}@$(gcloud sql instances describe sales-agents-db --format='value(ipAddresses[0].ipAddress)'):5432/sales_agents" \
  | gcloud secrets create DATABASE_URL --data-file=- --quiet 2>/dev/null || \
  echo -n "postgresql+asyncpg://postgres:${DB_PASSWORD}@10.0.0.2:5432/sales_agents" \
  | gcloud secrets versions add DATABASE_URL --data-file=-

# Placeholders — fill in your actual keys
printf "" | gcloud secrets create OPENAI_API_KEY --data-file=- --quiet 2>/dev/null || true
printf "" | gcloud secrets create PROXYCURL_API_KEY --data-file=- --quiet 2>/dev/null || true
printf "" | gcloud secrets create FIREBASE_PROJECT_ID --data-file=- --quiet 2>/dev/null || true

echo ""
echo "✅ Infrastructure provisioned!"
echo ""
echo "Next steps:"
echo "  1. Fill in secrets:  gcloud secrets versions add OPENAI_API_KEY --data-file=-"
echo "  2. Build image:      make gcp-build"
echo "  3. Deploy:           make gcp-deploy"
