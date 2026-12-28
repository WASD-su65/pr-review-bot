#!/usr/bin/env bash
set -euo pipefail

PF_PID=""

cleanup() {
  if [ -n "$PF_PID" ]; then
    kill "$PF_PID" 2>/dev/null || true
  fi
}
trap cleanup EXIT

IMAGE="pr-review-bot"
DEPLOYMENT="pr-review-bot"
CONTAINER="pr-review-bot"
K8S_DIR="k8s"
TAG=$(git rev-parse --short HEAD)

echo "==> Checking tools"
for tool in docker kubectl minikube; do
  command -v "$tool" >/dev/null || { echo "Missing: $tool"; exit 1; }
done

echo "==> Checking for uncommitted changes"
if [ -n "$(git status --porcelain)" ]; then
  echo "Warning: you have uncommitted changes. The image tag $TAG will not match the code being built."
  read -r -p "Continue anyway? [y/N] " answer
  [ "$answer" = "y" ] || exit 1
fi

echo "==> Checking minikube"
minikube status >/dev/null || { echo "minikube is not running. Run: minikube start"; exit 1; }

echo "==> Checking secret"
kubectl get secret gemini-api >/dev/null || { echo "Secret gemini-api not found"; exit 1; }

echo "==> Building $IMAGE:$TAG"
docker build -t "$IMAGE:$TAG" .

echo "==> Loading image into minikube"
minikube image load "$IMAGE:$TAG"

echo "==> Applying manifests"
kubectl apply -f "$K8S_DIR"

echo "==> Updating image"
kubectl set image deployment/"$DEPLOYMENT" "$CONTAINER"="$IMAGE:$TAG"

echo "==> Waiting for rollout"
if ! kubectl rollout status deployment/"$DEPLOYMENT" --timeout=120s; then
  echo "Rollout failed. Rolling back..."
  kubectl rollout undo deployment/"$DEPLOYMENT"
  exit 1
fi

echo "==> Checking /health"
kubectl port-forward deployment/"$DEPLOYMENT" 8080:8000 >/dev/null 2>&1 &
PF_PID=$!
sleep 3
if ! curl -fsS http://localhost:8080/health; then
  echo "Health check failed. Rolling back..."
  kubectl rollout undo deployment/"$DEPLOYMENT"
  kubectl rollout status deployment/"$DEPLOYMENT" --timeout=120s
  exit 1
fi

echo
echo "Deployed $IMAGE:$TAG"