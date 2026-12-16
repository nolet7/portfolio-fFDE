# Deploying the Northstar Financial Report Analyzer

| Path | Use it for | Auth | Time |
| --- | --- | --- | --- |
| [A. Docker Compose demo](#a-docker-compose-demo) | Demos, evaluation on a laptop | Demo tokens | 5 min |
| [B. Local Python](#b-local-python-no-docker) | Development | Demo tokens | 5 min |
| [C. Single VM with TLS](#c-single-vm-with-tls) | Small internal pilot | OIDC | 30 min |
| [D. Kubernetes](#d-kubernetes-production) | Production | OIDC through oauth2-proxy | 1–2 h |

Every path runs the same image and the same configuration rules: `APP_ENV=prod` refuses demo tokens, and the service won't start if any corpus fails validation.

---

## A. Docker Compose demo

Prerequisites: Docker with Compose v2.20+, `python3`, `make`.

```bash
git clone https://github.com/nolet7/portfolio-fFDE.git && cd portfolio-fFDE
make demo
```

`make demo` does four things:

1. `demo-env` writes `.env` with random analyst and controller tokens (an existing `.env` is left untouched).
2. `demo-prepare` copies `data/tenants` to `var/demo-data`, a writable demo corpus.
3. `demo-up` builds the image and starts it on <http://127.0.0.1:8000>, waiting for the healthcheck.
4. `demo-walkthrough` runs the scripted questions in [`demo/walkthrough.py`](../demo/walkthrough.py) and checks every answer.

Open the dashboard and paste `DEMO_ANALYST_TOKEN` or `DEMO_CONTROLLER_TOKEN` from `.env`. Suggested talk track: [`demo/README.md`](../demo/README.md).

**Live ingestion.** With the demo running, import the FY2023 annual report:

```bash
make demo-import        # hashes the PDF, imports 7 reviewed facts, validates the whole corpus
make demo-walkthrough   # act 5 now answers FY2023 questions with citations
```

There's no restart: the corpus is mounted read-only into the container, and the service reloads when the file changes.

**Optional model suggestions** (a local Ollama container):

```bash
echo "OLLAMA_URL=http://ollama:11434" >> .env
docker compose --profile model up -d
docker compose exec ollama ollama pull llama3.2
```

Stop with `make demo-down`. Reset the data with `make demo-prepare`.

**Windows / no make:** run the same steps by hand: `python demo/env.py`, then `sh demo/prepare.sh` (or copy `data/tenants` to `var/demo-data`), then `docker compose up -d --build --wait analyzer`, then `python demo/walkthrough.py`.

---

## B. Local Python (no Docker)

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install --require-hashes -r requirements.txt -r requirements-dev.txt
python demo/env.py && ./demo/prepare.sh
set -a && . ./.env && set +a
DATA_DIR=$CORPUS_DIR uvicorn app.main:create_app --factory --port 8000 --no-access-log
# in another terminal
python demo/walkthrough.py
python -m app.ingest import-facts --data-dir var/demo-data --tenant northstar --doc-id ns-ar-fy2023 \
  --csv demo/fy2023/facts.csv --register-from demo/fy2023/document.json \
  --extracted-by table-parser@northstar.example --reviewed-by fpa-lead@northstar.example
```

`make check` runs every CI gate locally.

---

## Identity provider setup (paths C and D)

Register an OIDC application in your IdP (Entra ID, Okta, Auth0, Keycloak, and so on):

1. **Redirect URI:** `https://<host>/oauth2/callback` (oauth2-proxy), or your gateway's callback.
2. **Token claims:**
   - `tenant`: an issuer-controlled value naming the customer, for example `northstar`. It must match `^[a-z][a-z0-9-]{1,62}$` and the corpus directory name. Set it from a directory attribute users can't edit.
   - `groups`: must include `finance-analyst` or `finance-controller`. You can rename these with `OIDC_ANALYST_GROUP` and `OIDC_CONTROLLER_GROUP`.
   - Standard `iss`, `aud`, `sub`, `iat` and `exp`.
3. **Signing:** RS256, PS256 or ES256. HMAC algorithms are rejected.
4. Note the issuer URL, the JWKS URL and the client id. With oauth2-proxy, the client id is the audience.

IdP-specific notes: Entra ID puts groups in `groups` as object ids, so either map the ids in `OIDC_ANALYST_GROUP`/`OIDC_CONTROLLER_GROUP` or emit app roles and set `OIDC_GROUPS_CLAIM=roles`. Okta and Auth0 need a custom claim rule for `tenant`. The `groups` scope in `examples/oauth2-proxy.yaml` is Keycloak/Okta style, so remove it if your IdP doesn't support it.

---

## C. Single VM with TLS

Suitable for a pilot of up to a few dozen users. You need a Linux VM with Docker, a DNS name, and ports 80 and 443 open.

```bash
git clone https://github.com/nolet7/portfolio-fFDE.git /opt/northstar && cd /opt/northstar
sudo install -d -o 10001 -g 10001 -m 755 /srv/northstar/corpus
sudo cp -R data/tenants/. /srv/northstar/corpus/        # replace with the customer's validated corpora
```

`/opt/northstar/.env`:

```dotenv
APP_ENV=prod
AUTH_MODE=oidc
OIDC_JWKS_URL=https://login.example.com/.well-known/jwks.json
OIDC_ISSUER=https://login.example.com/
OIDC_AUDIENCE=<oauth2-proxy client id>
CORPUS_DIR=/srv/northstar/corpus
OAUTH2_PROXY_CLIENT_ID=<client id>
OAUTH2_PROXY_CLIENT_SECRET=<client secret>
OAUTH2_PROXY_COOKIE_SECRET=<32 random characters>
```

`/opt/northstar/docker-compose.override.yml` puts oauth2-proxy and Caddy (automatic HTTPS) in front, and stops publishing the analyzer port:

```yaml
services:
  analyzer:
    ports: !reset []
  oauth2-proxy:
    image: quay.io/oauth2-proxy/oauth2-proxy:v7.15.6
    env_file: .env
    command:
      - --provider=oidc
      - --oidc-issuer-url=https://login.example.com/
      - --upstream=http://analyzer:8000
      - --http-address=0.0.0.0:4180
      - --reverse-proxy=true
      - --email-domain=*
      - --pass-authorization-header=true
      - --skip-provider-button=true
    restart: unless-stopped
  caddy:
    image: caddy:2.11
    ports: ["80:80", "443:443"]
    command: caddy reverse-proxy --from analyzer.example.com --to oauth2-proxy:4180
    volumes: [caddy-data:/data]
    restart: unless-stopped
volumes:
  caddy-data:
```

```bash
docker compose up -d --build
curl -fsS https://analyzer.example.com/readyz
```

Back up `/srv/northstar/corpus` and ship container logs to your log platform. The `northstar.audit` events are the audit trail.

---

## D. Kubernetes (production)

You need a cluster with ingress-nginx and cert-manager (or equivalents), a storage class with ReadWriteMany or ReadOnlyMany, and the IdP application from above.

### 1. Publish the image

```bash
git tag v1.0.0 && git push origin v1.0.0
```

[`release.yml`](../.github/workflows/release.yml) builds the image, blocks on HIGH/CRITICAL findings from Trivy, then pushes `ghcr.io/<owner>/northstar-finance` with an SBOM and provenance attestations. It prints the digest in the run summary. Pin that digest:

```yaml
# deploy/k8s/kustomization.yaml
images:
  - name: northstar-finance
    newName: ghcr.io/nolet7/northstar-finance
    digest: sha256:<digest from the release summary>
```

If the package is private, add an `imagePullSecret` or make the GHCR package visible to the cluster.

### 2. Configure

Edit [`deploy/k8s/configmap.yaml`](../deploy/k8s/configmap.yaml): the `OIDC_*` values (audience = oauth2-proxy client id), and the group names if you renamed them. Edit the issuer URL in `examples/oauth2-proxy.yaml` and the host in `examples/ingress.yaml`.

### 3. Deploy

```bash
kubectl apply -f deploy/k8s/namespace.yaml
kubectl apply -f deploy/k8s/examples/corpus-loader.yaml
kubectl -n northstar-finance wait --for=condition=Ready pod/corpus-loader
python -m app.ingest validate /path/to/customer/tenants          # never load an unvalidated corpus
kubectl -n northstar-finance cp /path/to/customer/tenants/. corpus-loader:/corpus/
kubectl -n northstar-finance delete pod corpus-loader

kubectl -n northstar-finance create secret generic oauth2-proxy \
  --from-literal=client-id=<id> --from-literal=client-secret=<secret> \
  --from-literal=cookie-secret="$(python3 -c 'import secrets;print(secrets.token_urlsafe(24)[:32])')"

kubectl apply -k deploy/k8s
kubectl apply -f deploy/k8s/examples/oauth2-proxy.yaml -f deploy/k8s/examples/ingress.yaml
kubectl -n northstar-finance rollout status deployment/northstar-finance
```

### 4. Verify

```bash
kubectl -n northstar-finance get pods
kubectl -n northstar-finance logs deploy/northstar-finance | grep '"event":"startup"'
```

Then, as a real analyst:

1. Sign in at `https://analyzer.example.com` and ask a question.
2. Check that the request's `northstar.audit` event lists your subject and tenant.
3. Check that a user without a finance group gets **403**.
4. Check that a user from another tenant can't see this tenant's documents.

### 5. Update data or roll back

To update data, re-run the loader steps with the new validated corpus. Pods pick up the change automatically, or a controller can call `POST /v1/admin/reload`. To roll back a release, run `kubectl -n northstar-finance rollout undo deployment/northstar-finance`. Operational procedures are in [RUNBOOK.md](RUNBOOK.md).

---

## Production checklist

- [ ] `APP_ENV=prod`, `AUTH_MODE=oidc`, HTTPS end to end, demo tokens absent
- [ ] Image pinned by digest; Trivy and SBOM from the release run archived
- [ ] Customer corpora validated with `python -m app.ingest validate`, each fact with an independent reviewer
- [ ] `tenant` claim set from an issuer-controlled attribute; cross-tenant test performed
- [ ] Audit events shipped to access-controlled, retention-managed storage
- [ ] Alerts from RUNBOOK.md configured; SLO dashboard on `http_request` logs
- [ ] Rate limits enforced at the gateway if running more than one replica
- [ ] Held-out evaluation on the customer's own filings reviewed by the analyst lead

## Troubleshooting

| Symptom | Cause | Fix |
| --- | --- | --- |
| Container exits with `ConfigError: AUTH_MODE=demo is not allowed when APP_ENV=prod` | Demo tokens with the production default | Set `APP_ENV=dev` for demos; use OIDC in production |
| `ConfigError: AUTH_MODE must be set` | Missing env | Copy `.env.example` or run `make demo-env` |
| Startup fails with `no tenant corpora are provisioned` | Empty or wrong `DATA_DIR`/`CORPUS_DIR` mount | Run `make demo-prepare`, or check the volume contains `<tenant>/corpus.json` |
| `/readyz` returns 503 | A corpus file became invalid | `python -m app.ingest validate <dir>`, then fix it or restore the last good copy |
| Every request returns 401 in OIDC mode | Audience, issuer or JWKS mismatch, or an expired token | Compare token `iss`/`aud` with `OIDC_ISSUER`/`OIDC_AUDIENCE`; check egress to the JWKS URL |
| 403 "Finance group membership required" | Token has no finance group | Fix group claims in the IdP or `OIDC_*_GROUP` |
| `refused` with `no_reports` | Token tenant has no corpus directory | Load `<tenant>/corpus.json` or fix the tenant claim |
| `make demo-import` permission denied | Corpus copy owned by another user | Run `make demo-prepare` as your user |
