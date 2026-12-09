#!/usr/bin/env bash
# Create a local kind cluster, load the image and deploy the app plus monitoring.
# Usage: scripts/kind-up.sh                (scripts/kind-down.sh to remove everything)
#        MONITORING=0 scripts/kind-up.sh   (app only, skip Prometheus/Grafana/Loki)
set -euo pipefail
cd "$(dirname "$0")/.."

CLUSTER=sacco
IMAGE=sacco-transactions-api:local
MONITORING=${MONITORING:-1}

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

if [ "$MONITORING" = "1" ]; then
  # Config files shared with Docker Compose, turned into ConfigMaps.
  kubectl apply -f k8s/monitoring/namespace.yaml
  configmap() { # name, then --from-file args
    local name=$1; shift
    kubectl -n monitoring create configmap "$name" "$@" \
      --dry-run=client -o yaml | kubectl apply -f -
  }
  configmap prometheus-rules --from-file=monitoring/prometheus/alerts.yml
  configmap grafana-datasources --from-file=monitoring/grafana/provisioning/datasources/
  configmap grafana-dashboard-provider --from-file=monitoring/grafana/provisioning/dashboards/
  configmap grafana-dashboards --from-file=monitoring/grafana/dashboards/

  kubectl apply -k k8s/monitoring/
  # Pick up ConfigMap changes on re-runs.
  kubectl -n monitoring rollout restart deployment/prometheus deployment/grafana >/dev/null
  for d in prometheus loki grafana; do
    kubectl -n monitoring rollout status "deployment/$d" --timeout=300s
  done
  kubectl -n monitoring rollout status daemonset/promtail --timeout=180s
fi

echo
echo "API is up:   curl http://localhost:8080/health"
if [ "$MONITORING" = "1" ]; then
  echo "Grafana:     http://localhost:3001  (admin / admin)"
  echo "Prometheus:  http://localhost:9091"
fi
