# Deploying the bloodlink app

This guide covers the backend (API + PostgreSQL + scheduled jobs), the web app for blood-bank
desks, and the Android app. Read [PLAY_STORE.md](PLAY_STORE.md) for publishing.

## What runs where

| Piece | What it is | Where |
|---|---|---|
| `db` | PostgreSQL 16 | your server (volume `pgdata`) |
| `api` | FastAPI (`bloodapp`), migrates the database on start | your server, port 8080 behind HTTPS |
| `scheduler` | hourly: closes the business day, stores forecasts, applies data retention | your server |
| `web` | the Flutter web build served by nginx (staff desks, admin) | your server, behind HTTPS |
| Android app | Flutter, built by GitHub Actions | Google Play |
| SMS | one-time login codes via MSG91 | MSG91 |
| Push | Firebase Cloud Messaging | Google Firebase |

## 1. Run it locally

```bash
cp .env.example .env                      # set JWT_SECRET and POSTGRES_PASSWORD to random values
(cd mobile && flutter build web --release --no-web-resources-cdn --dart-define=API_BASE_URL=http://localhost:8080)
docker compose -f docker-compose.app.yml up --build -d
docker compose -f docker-compose.app.yml run --rm api python -m bloodapp.cli create-admin --phone 9XXXXXXXXX --name "Your name"
docker compose -f docker-compose.app.yml run --rm api python -m bloodapp.cli seed-demo     # optional demo city
```

- **Web app:** http://localhost:8090
- **API docs:** http://localhost:8080/docs
- **Logging in:** with `APP_ENV=dev` and `OTP_PROVIDER=console`, the login code is shown on screen and in the API log. This is for development only.

## 2. Production server

1. **Server:**
   - A Linux VM with 2 vCPU / 4 GB RAM is enough for a city pilot.
   - Use an **India region** (AWS Mumbai `ap-south-1`, Google Cloud Mumbai `asia-south1` or Azure Central India). Keeping donors' data in India is the safest default under the DPDP Act.
   - Install Docker and the Compose plugin.
2. **DNS:** point two domains at the server, e.g. `api.yourdomain.in` and `app.yourdomain.in`. Put them in `deploy/Caddyfile`.
3. **`.env`:**
   ```
   APP_ENV=prod
   JWT_SECRET=<64+ random characters: python3 -c "import secrets;print(secrets.token_hex(48))">
   POSTGRES_PASSWORD=<random>
   CORS_ORIGINS=https://app.yourdomain.in
   OTP_PROVIDER=msg91
   MSG91_AUTH_KEY=<from MSG91>
   MSG91_TEMPLATE_ID=<your DLT-approved OTP template>
   PUSH_PROVIDER=fcm
   GOOGLE_APPLICATION_CREDENTIALS=/app/secrets/firebase.json
   ```
   - The API **refuses to start** in `prod` with the development secret or console SMS.
   - For FCM, mount the Firebase service-account file into the `api` and `scheduler` containers. Add a `volumes:` entry pointing at `/app/secrets/firebase.json`.
4. **Build the web app** with the real API address:
   `flutter build web --release --no-web-resources-cdn --dart-define=API_BASE_URL=https://api.yourdomain.in`
5. **Start with HTTPS:**
   `docker compose -f docker-compose.app.yml -f docker-compose.prod.yml up -d --build`
   - Caddy obtains TLS certificates automatically.
   - Only ports 80 and 443 are open; the database is never exposed.
6. **Create your admin:**
   `docker compose ... run --rm api python -m bloodapp.cli create-admin --phone <your number> --name "<name>"`
7. **Onboard banks:** log in to the web app as admin, add each blood bank, then add its staff by their work mobile numbers.

**What was tested:** the local stack (db, api, scheduler, web) was started and exercised end to end. The Caddy/HTTPS override follows Caddy's standard setup but has **not** been run here, because it needs a real domain. Check `https://api.yourdomain.in/health` after your first start.

## 3. SMS for login codes (India)

- Indian telecom rules require **DLT registration** before sending SMS.
- Register your business entity and an OTP template on a DLT portal (Jio, Airtel, Vi or BSNL), then link it in MSG91.
- Put the template ID in `MSG91_TEMPLATE_ID`.
- Until then, only `APP_ENV=dev` logins work.

## 4. Push notifications (Firebase)

1. Create a Firebase project and add an Android app with your final application ID (see PLAY_STORE.md).
2. **Server:** Project settings → Service accounts → generate a private key → mount it as described above.
3. **App:** copy the Android app's API key, App ID, sender ID and project ID into GitHub **repository variables** `FIREBASE_API_KEY`, `FIREBASE_APP_ID`, `FIREBASE_SENDER_ID`, `FIREBASE_PROJECT_ID`. CI passes them to the build.

Without Firebase, donors still receive requests in the app's Requests tab. They just aren't alerted.

## 5. Android builds (GitHub Actions)

Every push runs `.github/workflows/ci.yml`, which:
- runs the backend tests
- runs the Flutter analysis and widget tests
- builds `app-release.apk` (to install on test phones) and `app-release.aab` (the file Play Store needs)

Download both from the run's **Artifacts** section.

**Repository variables** (Settings → Secrets and variables → Actions → Variables):

| Variable | Example |
|---|---|
| `API_BASE_URL` | `https://api.yourdomain.in` |
| `PRIVACY_POLICY_URL` | `https://app.yourdomain.in/privacy.html` |
| `FIREBASE_*` | see section 4 |

**Repository secrets**, for signing:
1. Create your upload key once, on your own computer, and **back it up**:
   ```bash
   keytool -genkey -v -keystore upload-keystore.jks -keyalg RSA -keysize 2048 -validity 10000 -alias upload
   base64 -w0 upload-keystore.jks > keystore.b64        # macOS: base64 -i upload-keystore.jks
   ```
2. Add these secrets: `ANDROID_KEYSTORE_BASE64` (contents of keystore.b64), `ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS` (`upload`), `ANDROID_KEY_PASSWORD`.

Without the secrets, CI still builds, but it signs with a debug key. Those builds install for testing but **cannot be uploaded to Play Store**.

Release Android builds only allow `https://` API addresses. Use the emulator (`http://10.0.2.2:8080`) with `flutter run` for local testing.

## 6. Backups and operations

- **Backups:** add a nightly database dump, kept off the server:
  `docker compose -f docker-compose.app.yml exec -T db pg_dump -U bloodlink bloodlink | gzip > backup-$(date +%F).sql.gz`
  Encrypt the copy and store it in a different region or provider. Practise a restore before going live.
- **Health check:** `GET /health` checks the database connection. Point an uptime monitor at it.
- **Audit log:** `GET /admin/audit` (admin only) shows logins, stock changes, requests, exports and deletions.
- **Forecast monitoring:** every day's forecast is stored in `risk_snapshots`. Compare it with `daily_stock` a few days later to see how accurate the alerts were for each bank.
- **Scaling limit:** the API is designed for **one instance**. Live updates (WebSocket) and rate limits are kept in memory. To run several instances, add Redis pub/sub for the live hub and do rate limiting at the load balancer.
- **Updating:** `git pull && docker compose ... up -d --build`. Database migrations run automatically when the API starts.
