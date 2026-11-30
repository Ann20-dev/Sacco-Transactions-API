#!/usr/bin/env bash
# Create a local kind cluster, load the image and deploy the app.
# Usage: scripts/kind-up.sh        (scripts/kind-down.sh to remove everything)
set -euo pipefail
cd "$(dirname "$0")/.."

CLUSTER=sacco
IMAGE=sacco-transactions-api:local

if ! kind get clusters | grep -qx "$CLUSTER"; then
  kind create cluster --name "$CLUSTER" --config k8s/kind-config.yaml
fi

docker build -t "$IMAGE" .
kind load docker-image "$IMAGE" --name "$CLUSTER"

kubectl apply -f k8s/namespace.yaml
kubectl -n sacco create configmap liquibase-changelog \
  --from-file=liquibase/changelog/ \
  --from-file=liquibase/changelog/changes/ \
  --dry-run=client -o yaml | kubectl apply -f -

kubectl apply -k k8s/
kubectl -n sacco rollout status statefulset/postgres --timeout=180s
kubectl -n sacco rollout status deployment/sacco-api --timeout=300s

echo
echo "API is up: curl http://localhost:8080/health"
