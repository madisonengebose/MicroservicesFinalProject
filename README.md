# Paint Match

I paint as a hobby, and I kept finding reference photos I wanted to paint, then buying colors that were close to paints I already owned. I made Paint Match to help me use the paints I have.

Upload a photo and Paint Match finds its main colors, then shows the closest paints in your collection. You can compare the closest match or see the top three options, save the photo and palette as a project, and add notes for later. Matches use digital swatches, so test colors on paper or canvas before you start.

## Features

- **My Paints:** Save paint names, brands, and colors. Add a color with the picker or upload a swatch image.
- **Photo to Palette:** Find 3–8 main colors in a photo and compare them with your paints. Colors without a close match include a mixing hint.
- **Saved Projects:** Keep the reference photo, palette, chosen paints, and notes together.
- **Admin:** View endpoint usage and latency for both services.

## How it works

The app has a web frontend and two FastAPI services behind an nginx gateway. The paint service manages accounts, paint collections, and projects. The palette service extracts colors with k-means clustering in CIELAB and compares paints using CIEDE2000. Each service has its own PostgreSQL database.

## Installation and local setup


1. Clone the repository and go to the project folder.
2. Create your local environment file:

   ```bash
   cp .env.example .env
   ```

3. Set `ADMIN_USERNAME`, `ADMIN_PASSWORD`, and a private `JWT_SECRET` in `.env`.
4. Build and start the services:

   ```bash
   docker compose up --build
   ```

5. Open [http://localhost:8080](http://localhost:8080). Sign in with a username, add your paints, then upload a photo under **Photo to Palette**. The first time you sign in with a username, Paint Match creates your account.


## API documentation


| Method | Endpoint | What it does |
|---|---|---|
| `POST` | `/api/auth/login` | Sign in or create a user account; returns an access token |
| `GET` | `/api/paints` | List your paints |
| `POST` | `/api/paints` | Add a paint (`name`, optional `brand`, and `hex`) |
| `POST` | `/api/palette/analyze` | Extract colors from an uploaded photo and match them to your paints |
| `GET` | `/api/projects` | List your saved projects |
| `POST` | `/api/projects` | Save a project with its name, optional notes, palette, and image |
| `GET` | `/api/admin/stats` | View paint service request counts and latency |
| `GET` | `/api/palette/admin/stats` | View palette service request counts and latency |

### Example: match a photo to paints you own

This example signs in, adds two paints, then uploads a reference image. Replace `sunset.jpg` with the path to your image.

```bash
BASE=http://localhost:8080/api

# Add paints from your collection.
curl -X POST "$BASE/paints" \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"name":"Payne’s Gray","brand":"Liquitex","hex":"#3e4b57"}'

curl -X POST "$BASE/paints" \
  -H "Authorization: Bearer $TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"name":"Titanium White","hex":"#f4f4ef"}'

# Upload a reference image and get its main colors with paint matches.
curl -X POST "$BASE/palette/analyze" \
  -H "Authorization: Bearer $TOKEN" \
  -F image=@sunset.jpg -F k=5 -F top_k=3
```

To save a project from the app, open **Saved Projects** after analyzing the photo and save the reference image, palette, chosen paints, and notes.


## Project structure

```text
paint-service/      Accounts, paints, projects, and usage stats
palette-service/    Color extraction, paint matching, and usage stats
frontend/           Web app and nginx gateway
db/                 PostgreSQL initialization
k8s/                Kubernetes manifests
deploy/aws/         EC2 deployment script
loadtest/           Load testing tools and results
docker-compose.yml  Local Docker setup
```
