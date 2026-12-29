# pr-review-bot

A small Python service that asks an LLM (Google Gemini API) to summarize a pull request diff and point out possible issues. The model is asked to reply in a fixed JSON shape, and the code validates the reply and retries once if it is malformed.

Status: work in progress.

## What works now
- `reviewer.py`: `summarize_diff(diff)` sends a git diff to the model and returns `{"summary": ..., "notes": [...]}`
- Output validation (valid JSON, required fields, 1 to 3 notes) with one automatic retry
- Unit tests that run without calling the real API (`pytest`)
- HTTP service with FastAPI: `GET /health` and `POST /review`
- `POST /review` protected by an API key (`X-API-Key` header); `/health` stays open for probes
- The app listens on `$PORT` when set (default 8000), ready for platforms such as Cloud Run
- Docker image (the API key is passed at runtime, not baked into the image)
- Kubernetes manifests (Deployment, Service) tested on a local minikube cluster
- `deploy.sh`: one-command deploy to minikube (image tagged with the commit SHA, rollout wait and `/health` check)
- Terraform config (`infra/minikube/`) that creates a separate namespace, Deployment and Service on minikube, with the image tag passed in as a variable
- CI workflow that runs the tests on push and pull request
- Security scan workflow: `pip-audit` checks the Python dependencies and Trivy scans the Docker image (critical and high severity) on every push, pull request and weekly; the first scan found 15 known vulnerabilities, fixed by updating the dependencies. A third job runs `trivy config` on the Dockerfile, the Kubernetes manifests and the Terraform code, and fails on HIGH or CRITICAL misconfigurations.
- Hardened container: the image runs as a non-root user (UID 10001). The Deployment (YAML and Terraform) sets `runAsNonRoot`, a read-only root filesystem, no privilege escalation, all Linux capabilities dropped and the `RuntimeDefault` seccomp profile; only `/tmp` is writable (an `emptyDir`).
- GitHub Actions workflow that runs the reviewer on pull requests and posts the result as a comment
- GitHub Actions workflow that builds the Docker image and publishes it to GitHub Container Registry on every push to `main` (linux/amd64 only)
- `/metrics` endpoint with review outcomes and model latency, scraped by Prometheus, with three alert rules and a Grafana dashboard provisioned from JSON (minikube)
- Go command-line client (`cmd/review-cli`) with `httptest`-based tests; CI checks `gofmt`, `go vet` and `go test`

## Run it
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
echo "GEMINI_API_KEY=your-key" > .env
echo "REVIEW_API_KEY=$(python -c 'import secrets; print(secrets.token_urlsafe(32))')" >> .env
python try_call.py samples/diff1.diff
python -m pytest -q
```

Run the HTTP service:
```bash
uvicorn app:app --port 8000
curl http://localhost:8000/health
```

`POST /review` requires an `X-API-Key` header that matches `REVIEW_API_KEY`. `/health` is open so probes can reach it. If `REVIEW_API_KEY` is not set on the server, `/review` returns 500 instead of running unprotected. If the Gemini API is too slow, `/review` returns 504; other model errors return 502.

```bash
curl -X POST http://localhost:8000/review \
  -H "Content-Type: application/json" \
  -H "X-API-Key: $REVIEW_API_KEY" \
  -d '{"diff": "..."}'
```

### Command-line client (Go)
`cmd/review-cli` is a small Go client for `POST /review`. It reads a diff from a file or from stdin, sends it with the API key from `REVIEW_API_KEY`, and prints the summary and notes. It exits with status 1 on any error (missing key, 401, 504, timeout), so it can be used in scripts.

```bash
go build -o review-cli ./cmd/review-cli
export REVIEW_API_KEY=...            # same key as the server
git diff | ./review-cli --url http://localhost:8000
./review-cli --file samples/diff1.diff --url http://localhost:8000
```
The tests use `httptest` to fake the server, so they do not call the Gemini API: `go test ./...`

Run with Docker:
```bash
docker build -t pr-review-bot .
docker run --env-file .env -p 8000:8000 pr-review-bot
```

Pull the published image:
```bash
docker pull --platform linux/amd64 ghcr.io/wasd-su65/pr-review-bot:latest
```
The image is built for linux/amd64 only. On Apple Silicon, `--platform linux/amd64` runs it under emulation.

Run on Kubernetes (minikube):
```bash
minikube start --driver=docker
docker build -t pr-review-bot:local .
minikube image load pr-review-bot:local
kubectl create secret generic gemini-api --from-env-file=.env
kubectl apply -f k8s/
kubectl port-forward service/pr-review-bot 8080:80
curl http://localhost:8080/health
```
The manifests in `k8s/` define a Deployment (readiness and liveness probes on `/health`, the API key read from a Secret) and a ClusterIP Service. Tested on a local minikube cluster only. `/health` checks that the process is up, not that the Gemini API is reachable.

Or deploy with one command after the cluster and secret are set up:
```bash
./deploy.sh
```
The script checks that Docker, kubectl and minikube are available, that minikube is running and that the `gemini-api` secret exists. It then builds an image tagged with the current commit SHA, loads it into minikube, applies `k8s/`, points the Deployment at the new image, waits for the rollout and checks `/health`. Tagging each build with the commit SHA makes sure the cluster runs the new code instead of a cached `:local` image. It warns and asks before deploying when there are uncommitted changes, and it always stops the temporary port-forward on exit, even if the health check fails. If the rollout or the health check fails, it rolls the Deployment back to the previous version with `kubectl rollout undo` and exits with an error.

### Deploy with Terraform (minikube)
`infra/minikube/` defines the same app in Terraform, in its own namespace (`pr-review-bot-tf`) so it does not clash with the resources that `deploy.sh` manages in `default`.

```bash
# build the image and load it into minikube first (deploy.sh does this)
./deploy.sh

cd infra/minikube
kubectl create namespace pr-review-bot-tf   # skip if Terraform already created it
kubectl create secret generic gemini-api --from-env-file=../../.env -n pr-review-bot-tf
terraform init
terraform plan  -var="image_tag=$(git rev-parse --short HEAD)"
terraform apply -var="image_tag=$(git rev-parse --short HEAD)"
```
Terraform only references the `gemini-api` secret by name, so the API keys never end up in Terraform state. It does not build images: the tag must already be loaded into minikube, otherwise the pod stays in `ImagePullBackOff`. After `apply`, `terraform output` shows the namespace, service name and image tag that were deployed. Use `-raw` to pass a value to another command:

```bash
kubectl get pods -n "$(terraform output -raw namespace)"
```

A separate workflow runs `terraform fmt -check` and `terraform validate` whenever files under `infra/` change.

### Monitoring (Prometheus and Grafana)
`GET /metrics` exposes two metrics in the Prometheus format:
- `reviews_total{outcome}`: review requests by result (`ok`, `invalid_output`, `model_error`, `timeout`)
- `model_request_seconds`: a histogram of the time spent waiting for the Gemini API

`k8s/monitoring/` runs Prometheus (scrapes the app every 15 seconds) and Grafana on minikube:

```bash
kubectl apply -k k8s/monitoring/
kubectl port-forward svc/grafana 3000:3000
```
Grafana loads Prometheus as its data source and the dashboard in `k8s/monitoring/dashboards/pr-review-bot.json` on start-up, so no manual import is needed. Kustomize builds the dashboard ConfigMap from the JSON file and adds a content hash to its name, so editing the JSON restarts Grafana with the new version.

Prometheus also evaluates three alert rules: `ReviewBotDown` (the app cannot be scraped for 1 minute), `HighReviewErrorRate` (more than 20% of reviews failed over 5 minutes) and `SlowModelResponses` (average model latency above 10 seconds). Alerts show on the Prometheus Alerts page; there is no Alertmanager, so nothing is sent out yet.

![Grafana dashboard](docs/grafana-dashboard.png)

![ReviewBotDown alert firing](docs/prometheus-alert-firing.png)

Both run as non-root with read-only root filesystems, like the app. Prometheus keeps its data in an `emptyDir` volume, so metrics are lost when the pod restarts (the dashboard is reloaded from the JSON file). Grafana keeps the default admin login, so this setup is for local use only.

## Demo
On a test pull request with a deliberate bug (`apply_discount` subtracted `percent / 100` instead of a percentage of the price), the bot flagged the wrong formula, the missing input validation and the missing tests.

![Bot comment on a test PR](docs/pr-review-comment.png)

The workflow is `.github/workflows/pr-review.yml`. It needs a `GEMINI_API_KEY` repository secret, and it skips pull requests from forks so the secret is not exposed.

## Not done yet
- A larger set of sample diffs to evaluate prompt changes
- Deployment to a public cloud (planned: Google Cloud Run) and automatic deployment from GitHub Actions after merge
- The Terraform config targets minikube only and keeps its state locally; there is no remote state or cloud infrastructure in Terraform yet
- Monitoring keeps no data across restarts, has no Alertmanager to send notifications, and `/metrics` is not protected by the API key

## Notes
- The API key is read from the environment or a local `.env` file, which is not committed.
- Sample diffs are short and written for testing only.
- Tested on a handful of examples only. The output comes from a language model and can be inaccurate, so treat it as a hint for a human reviewer, not a verdict.
- The free Gemini tier may use submitted content to improve Google products, so only use this on public or your own code.
- Problems met during development are in `NOTES.md`.
- Licensed under the MIT License. This is a personal learning project; issues and pull requests are welcome, but support is limited.