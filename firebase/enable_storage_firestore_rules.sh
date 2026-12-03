#!/usr/bin/env bash
set -euo pipefail

PROJECT_ID="${1:-${GCP_PROJECT:-$(gcloud config get-value project 2>/dev/null || true)}}"
if [[ -z "$PROJECT_ID" || "$PROJECT_ID" == "(unset)" ]]; then
  echo "Usage: bash firebase/enable_storage_firestore_rules.sh <GCP_PROJECT_ID>" >&2
  exit 1
fi

PROJECT_NUMBER="$(gcloud projects describe "$PROJECT_ID" --format='value(projectNumber)')"
RULES_SERVICE_ACCOUNT="service-${PROJECT_NUMBER}@firebase-rules.iam.gserviceaccount.com"
STORAGE_SERVICE_ACCOUNT="service-${PROJECT_NUMBER}@gcp-sa-firebasestorage.iam.gserviceaccount.com"

gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:${RULES_SERVICE_ACCOUNT}" \
  --role="roles/firebaserules.system" \
  --quiet

gcloud projects add-iam-policy-binding "$PROJECT_ID" \
  --member="serviceAccount:${STORAGE_SERVICE_ACCOUNT}" \
  --role="roles/firebaserules.firestoreServiceAgent" \
  --quiet

echo "Enabled Firebase Rules Firestore access for ${PROJECT_ID}."
