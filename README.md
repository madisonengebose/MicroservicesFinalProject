# Paint Match

*Paint with what you already have.*

I paint as a hobby, and I kept running into the same problem: I'd find a photo I wanted to
paint, then end up at the art store buying tubes that were close to ones I already owned.
Paint Match is my fix for that. I upload a reference photo, the app pulls out its main
colors, and next to each one it shows the closest paint from my own collection. That takes me
from "I want to paint this photo" to "here are the paints I can pull out to get started."

Apps like Coolors make palettes, and GOLDEN's Virtual Paint Mixer helps with mixing. I wanted
one place that ties together the inspiration photo, the paints I actually own, and my notes
for the project.

> Matches compare *digital* swatches, so they're a starting point. Always test on paper or canvas.

| Part of the app | What you do |
|---|---|
| **My Paints** | Add each paint once: name, optional brand, and its color. Upload or paste a swatch image (for example from the paint maker's website) and the color is read from the photo, or use the color picker. |
| **Photo to Palette** | Upload a reference photo, see 3–8 main colors, and see the closest paint you own next to each. Switch between *closest paint* and *top 3 options*. Colors with no close match are flagged with a mixing hint. |
| **Saved Projects** | Keep the reference image, palette, chosen paints ("paints to pull out"), and notes. |
| **Admin** | See how often every endpoint of both services is called, with average and slowest latency. |

---

## Architecture

```mermaid
flowchart LR
    B[Browser<br/>single-page app] -->|HTTPS| G[frontend<br/>nginx: static files + API gateway]
    G -->|/api/*| P[paint-service<br/>FastAPI]
    G -->|/api/palette/*| C[palette-service<br/>FastAPI + NumPy]
    C -->|GET /paints<br/>forwards user's JWT| P
    P --> D1[(Postgres<br/>db: paints)]
    C --> D2[(Postgres<br/>db: palette)]
```

| Service | Responsibility | State |
|---|---|---|
| **paint-service** | Accounts and sign-in (issues JWTs), paint collections, saved projects and images, usage stats | Postgres `paints` database |
| **palette-service** | Dominant-color extraction (k-means clustering in CIELAB), paint matching (CIEDE2000), usage stats | Stateless apart from its own `palette` stats database, so it scales horizontally |
| **frontend** | nginx serves the web app and routes `/api/*` to the services, so the browser talks to one origin (no CORS). Upstreams are resolved per request, so scaled replicas are load-balanced automatically. | none |
| **db** | PostgreSQL 16 container, one database per service | volume / PVC |

**Access control.** To keep sign-in quick, regular users just type a username (no email, no
password); a new username creates an account. The admin account is the exception and needs a
password, so the usage stats stay private. paint-service signs JWTs (HS256) at login. Both services verify them with
the shared `JWT_SECRET`, so palette-service needs no users table. Users can only see their own
paints and projects. Another user's IDs return `404`, so IDs can't be probed. `/admin/*`
endpoints need the admin role.

**Usage statistics.** Middleware in each service records every request against its *route
template* (`/projects/{project_id}`, not `/projects/17`), with call count, error count, total
and max latency. Counts are stored with an atomic `UPDATE … SET calls = calls + 1`, so they
stay correct across several replicas and restarts.

### How the color matching works

1. The photo is decoded at reduced size (JPEG draft mode) and downsampled to about 25k pixels.
2. Pixels are converted from sRGB to **CIELAB**, a color space where distance roughly matches
   how different two colors *look*.
3. **k-means clustering** (k-means++ seeding, fixed random seed so results repeat) groups the
   pixels. Each cluster becomes a palette color, and its size is its share of the photo.
4. Each palette color is compared with every paint using **CIEDE2000 (ΔE₀₀)**, the industry
   standard for perceptual color difference. ΔE ≈ 2 is about the smallest difference people
   notice. Labels: great ≤ 5, good ≤ 10, rough ≤ 15, otherwise **no close match**.
5. A plain-language hint suggests how the closest paint differs (lighten with white, mute it, …).

**Swatch photos.** For a paint maker's swatch image, `/palette/swatch` crops to the middle 70%
(dropping borders and white backgrounds), clusters the pixels into 3 groups, and returns the
median color of the largest group, so glare from canvas texture doesn't lighten the result.

The ΔE implementation is checked against the published test data from Sharma, Wu & Dalal (2005).

---

## Requirements coverage

| Course requirement | Where |
|---|---|
| Multiple services with multiple endpoints, consumed over REST | `paint-service` (15 endpoints), `palette-service` (7), web app in `frontend/`. palette-service also calls paint-service over REST. |
| Containerized, deployed on a cloud platform | Dockerfiles in every service, `docker-compose.yml`, `k8s/`. See [Cloud deployment](#cloud-deployment). |
| Access controls on endpoints | JWT bearer auth, per-user ownership checks, admin-only endpoints |
| Per-endpoint usage stats via an admin endpoint | `GET /api/admin/stats`, `GET /api/palette/admin/stats`, Admin page |
| *Extra:* Kubernetes orchestration | `k8s/`: Deployments, Services, StatefulSet + PVC for Postgres, HorizontalPodAutoscaler on palette-service, probes, resource limits |
| *Extra:* Containerized storage | PostgreSQL container, one database per service |
| *Extra:* Machine learning | Unsupervised k-means clustering for palette extraction |
| *Extra:* Testing & monitoring | pytest suites for both services (33 tests), health checks, usage dashboard, load-test tooling |

---

## Quick start (Docker)

Requires Docker Desktop (or Docker Engine + Compose v2).

```bash
cp .env.example .env        # then edit the passwords and JWT_SECRET
docker compose up --build
```

Open **http://localhost:8080**, type any username to get started, add paints (or click
*Add a starter set*), then go to **Photo to Palette**.

The admin account comes from `ADMIN_USERNAME` / `ADMIN_PASSWORD` in `.env` and is created on
first start. Without a `.env`, the development defaults are `admin` / `admin12345`.

Interactive API docs (Swagger UI):

- paint-service: http://localhost:8080/api/docs
- palette-service: http://localhost:8080/api/palette/docs

### Running the tests

```bash
cd paint-service   && pip install -r requirements-dev.txt && pytest
cd palette-service && pip install -r requirements-dev.txt && pytest
```

The tests use a throwaway SQLite database, so you don't need Postgres or Docker to run them.

---

## API reference

All paths below are as seen through the gateway (`http://localhost:8080`).
🔒 = needs `Authorization: Bearer <token>`. 👑 = admin only.

### paint-service: `/api/...`

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/api/health` | | Liveness check |
| POST | `/api/auth/login` | | `{username, password?}` → `{access_token, user, new_account}`. A new username creates an account (201). `password` is only needed for the admin. Username: 3–30 letters, numbers, `.` `_` `-` (case-insensitive) |
| GET | `/api/auth/me` | 🔒 | Current user |
| GET | `/api/paints` | 🔒 | List my paints |
| POST | `/api/paints` | 🔒 | `{name, brand?, hex}` add a paint (409 if I already have it) |
| PUT | `/api/paints/{id}` | 🔒 | Update a paint |
| DELETE | `/api/paints/{id}` | 🔒 | Delete a paint |
| GET | `/api/projects` | 🔒 | List my projects |
| POST | `/api/projects` | 🔒 | multipart: `name`, `notes?`, `palette?` (JSON), `image?` |
| GET | `/api/projects/{id}` | 🔒 | One project |
| PATCH | `/api/projects/{id}` | 🔒 | `{name?, notes?, palette?}` |
| GET | `/api/projects/{id}/image?size=full\|thumb` | 🔒 | Reference image (JPEG, EXIF/GPS stripped) |
| DELETE | `/api/projects/{id}` | 🔒 | Delete a project |
| GET | `/api/admin/stats` | 👑 | Per-endpoint usage statistics + user count |
| DELETE | `/api/admin/stats` | 👑 | Reset counters |

### palette-service: `/api/palette/...`

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/api/palette/health` | | Liveness check |
| POST | `/api/palette/swatch` | | multipart `image` → the single color of a paint swatch photo (`{hex, rgb, coverage}`) |
| POST | `/api/palette/extract` | | multipart `image`, `k` (2–10) → dominant colors with share of the photo |
| POST | `/api/palette/match` | 🔒 | `{colors: ["#rrggbb"], paints?, top_k?, threshold?}` → ranked paints per color (uses my collection if `paints` is omitted) |
| POST | `/api/palette/analyze` | 🔒 | multipart `image`, `k`, `top_k`, `threshold` → colors + matches from my collection |
| GET | `/api/palette/admin/stats` | 👑 | Per-endpoint usage statistics |
| DELETE | `/api/palette/admin/stats` | 👑 | Reset counters |

### Use case: "What can I paint this sunset with?"

```bash
BASE=http://localhost:8080/api

# 1. Sign in with a username (creates the account the first time) and keep the token
TOKEN=$(curl -s -X POST $BASE/auth/login -H 'Content-Type: application/json' \
  -d '{"username":"sunset_painter"}' | jq -r .access_token)

# 2. Add the paints you own
curl -s -X POST $BASE/paints -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name":"Payne'\''s Gray","brand":"Liquitex","hex":"#3e4b57"}'
curl -s -X POST $BASE/paints -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"name":"Titanium White","hex":"#f4f4ef"}'

# 3. Upload the photo: main colors + closest paints you own
curl -s -X POST $BASE/palette/analyze -H "Authorization: Bearer $TOKEN" \
  -F image=@sunset.jpg -F k=5 -F top_k=3 | jq '.colors[] | {hex, share, best: .best.name, delta_e: .best.delta_e, no_close_match}'
```

Example response (shortened):

```json
{ "hex": "#2c3c56", "share": 0.16, "best": "Payne's Gray", "delta_e": 8.28, "no_close_match": false }
{ "hex": "#b4a7d5", "share": 0.20, "best": "Quinacridone Rose", "delta_e": 23.83, "no_close_match": true }
```

```bash
# 4. Save it as a project
curl -s -X POST $BASE/projects -H "Authorization: Bearer $TOKEN" \
  -F name="Sunset" -F notes="16x20 canvas" -F image=@sunset.jpg \
  -F 'palette=[{"hex":"#2c3c56","share":0.16,"chosen":{"name":"Payne'\''s Gray","hex":"#3e4b57","delta_e":8.28}}]'

# 5. (admin) Endpoint usage
curl -s $BASE/admin/stats -H "Authorization: Bearer $ADMIN_TOKEN"
```

### Use case: palette only, no account

```bash
curl -s -X POST http://localhost:8080/api/palette/extract -F image=@photo.jpg -F k=6
```

---

## Load testing / performance

`loadtest/loadtest.py` sends palette requests at increasing concurrency (1, 2, 4, … 64
requests in flight) and records the latency of every request (p50/p95/p99, throughput, errors).

```bash
cd loadtest && pip install -r requirements.txt

python loadtest.py --label 1-replica                    # baseline
docker compose up -d --scale palette-service=3      # nginx picks up new replicas within 10 s
python loadtest.py --label 3-replicas
python chart.py                                         # -> results/latency.png
```

Use `--image my-photo.jpg` to test with a real reference photo and `--endpoint extract` to
test the public, extraction-only endpoint.

To test a cloud server without measuring your home internet, run the load tester *inside*
the server, next to the app (it reuses the palette-service image, which has the libraries it needs):

```bash
ssh -i <key.pem> ubuntu@<server-ip> 'cd paint-match && sudo docker compose run --rm --no-deps \
  -v ~/paint-match/loadtest:/lt -w /lt palette-service python loadtest.py \
  --base http://frontend:8080/api --label aws'
```

Draw specific runs with `python chart.py <label> <label> --out name.png`.

### Results

**AWS EC2 t3.small (2 vCPU), tested inside AWS, `/palette/analyze` with a 1600×1067 photo.**
Profiling showed k-means took 57 ms of each request on this CPU. Fitting it on a 4,000-pixel
sample with a vectorized update made palette extraction 2.4× faster (74 → 31 ms):

| Concurrency | Before: req/s | p50 ms | p95 ms | After: req/s | p50 ms | p95 ms |
|---:|---:|---:|---:|---:|---:|---:|
| 1  | 9.2  | 99   | 143  | 14.8 | 61   | 90   |
| 4  | 12.1 | 315  | 478  | 19.3 | 188  | 350  |
| 8  | 12.6 | 614  | 826  | 22.1 | 344  | 535  |
| 32 | 11.5 | 2595 | 3756 | 21.8 | 1360 | 2104 |

![AWS before vs after](loadtest/results/aws.png)

**Laptop (Docker Desktop, 18 CPUs): scaling palette-service from 1 to 3 replicas.**

| Concurrency | 1 replica: req/s | p50 ms | p95 ms | 3 replicas: req/s | p50 ms | p95 ms |
|---:|---:|---:|---:|---:|---:|---:|
| 1  | 25.7  | 37  | 45  | 25.9  | 38  | 43  |
| 8  | 117.7 | 64  | 83  | 144.0 | 53  | 72  |
| 16 | 129.2 | 119 | 170 | 196.3 | 75  | 106 |
| 32 | 113.0 | 253 | 466 | 220.7 | 126 | 224 |

![Laptop scaling](loadtest/results/local-scaling.png)

**From a home connection to AWS** (105 KB photo), throughput levels off at about 14.5 req/s:
that is the home upload speed (about 1.5 MB/s), not the server.

---

## Kubernetes

Manifests are in `k8s/` (kustomize). Local run with **minikube**:

```bash
minikube start --cpus 4 --memory 6g
minikube addons enable metrics-server        # needed by the HorizontalPodAutoscaler

# Build the images locally, then copy them into the cluster
for s in paint-service palette-service frontend; do
  docker build -t $s:1.0 $s && minikube image load $s:1.0
done

kubectl apply -f k8s/namespace.yaml
cp k8s/secret.example.yaml k8s/secret.yaml   # edit values, keep the DB password in sync
kubectl apply -f k8s/secret.yaml
kubectl apply -k k8s
kubectl -n paint-app get pods,hpa
minikube service frontend -n paint-app      # opens the app
```

While a load test runs, `kubectl -n paint-app get hpa -w` shows palette-service scaling from 2 to
up to 6 replicas.

---

## Cloud deployment

**Option A: AWS EC2 with Docker Compose (how the class demo is deployed).**

1. In the AWS console, go to **EC2 → Launch instance**:
   - **AMI:** Ubuntu Server 24.04 LTS (x86_64)
   - **Instance type:** `t3.small` (2 vCPU, 2 GB)
   - **Key pair:** create one (`.pem`) and save it
   - **Network settings:** allow SSH from *My IP* and HTTP from *Anywhere*
   - **Storage:** 16 GB
2. Copy the instance's **Public IPv4 address**, then from this folder run:

```bash
deploy/aws/deploy.sh <public-ip> ~/Downloads/<your-key>.pem
```

The script uploads the code, installs Docker, generates random secrets in a server-only
`.env`, and runs `docker compose up -d --build`. The app is then at `http://<public-ip>`.
Run the same command again to deploy code changes. Stop the instance when you're not using
it to save credits (its public IP changes on restart unless you attach an Elastic IP).

**Option B: managed Kubernetes (GKE / AKS / EKS).** Push the images to a registry, point
`k8s/kustomization.yaml` at them, and apply:

```bash
# Apple Silicon Macs build arm64 images by default; cloud nodes are usually amd64.
docker buildx build --platform linux/amd64 -t ghcr.io/<user>/paint-service:1.0   --push paint-service
docker buildx build --platform linux/amd64 -t ghcr.io/<user>/palette-service:1.0 --push palette-service
docker buildx build --platform linux/amd64 -t ghcr.io/<user>/frontend:1.0        --push frontend
# edit k8s/kustomization.yaml: add newName: ghcr.io/<user>/<image> for each image
kubectl apply -f k8s/namespace.yaml && kubectl apply -f k8s/secret.yaml && kubectl apply -k k8s
kubectl -n paint-app get svc frontend      # EXTERNAL-IP is the public address
```

---

## Project structure

```
paint-service/      FastAPI: auth, paints, projects, admin stats (+ tests/)
palette-service/    FastAPI: color extraction & matching (+ tests/)
frontend/           Web app (vanilla JS, no build step) + nginx gateway (default.conf.template)
db/init.sql         Creates the second database (one DB per service)
deploy/aws/         One-command deploy to an EC2 server
k8s/                Kubernetes manifests (kustomize)
loadtest/           Load generator + chart script + results/
docker-compose.yml
```

## Limitations and next steps

- Username-only sign-in is convenient for a class demo, but anyone who knows (or guesses) your
  username can open your projects. A real release would add passwords or a sign-in provider.

- Matching is against single paints. A next version could suggest two-paint mixes
  (for example with Kubelka–Munk pigment mixing).
- Swatches are entered on screen, so accuracy depends on the user's monitor. Photographing a
  painted swatch card next to a white reference would be more accurate.
- `/palette/analyze` fetches the user's paints from paint-service on every call. Under load,
  paint-service becomes the next bottleneck (see the load test). A short-lived cache or sending
  the paints from the client would remove that hop.
