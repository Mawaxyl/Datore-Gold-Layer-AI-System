# Putting the demo online on Azure App Service

One-off set-up, about 20 minutes. After this, every push to `main` runs the tests and deploys.

**Cost:** an App Service plan **B1** is about $13 a month, paid from the subscription's credit. Nothing else here costs money in demo mode.

## 1. Create the web app (Azure portal)

1. Portal → **Create a resource** → **Web App**.
2. **Basics**
   - Subscription: the one with the credit. Resource group: **Create new** → `rg-datore-gold-demo`
   - Name: e.g. `datore-gold-demo` (becomes `https://<name>.azurewebsites.net`; must be unique; Azure may add a suffix)
   - Publish: **Code**. Runtime stack: **Python 3.12**. Operating system: **Linux**. Region: **UK South**
   - Pricing plan: create a new Linux plan, choose **Basic B1**
3. **Deployment** tab: leave GitHub Actions **off** (the repo already has its own workflow).
4. **Review + create** → **Create**. Wait for "Your deployment is complete" → **Go to resource**.

## 2. Settings (the web app's page)

**Settings → Environment variables → App settings → + Add**, one at a time, then **Apply**:

| Name | Value |
|---|---|
| `APP_ENV` | `production` |
| `SECRET_KEY` | a long random string (e.g. from a password manager, 40+ characters) |
| `ADMIN_EMAIL` | your work email |
| `ADMIN_PASSWORD` | a strong password for the Datore admin |
| `DATA_ROOT` | `/home/datore-data` |
| `SCM_DO_BUILD_DURING_DEPLOYMENT` | `true` |

**Settings → Configuration → General settings**
- Startup Command: `gunicorn --bind=0.0.0.0 --timeout 600 -w 1 -k uvicorn.workers.UvicornWorker app.main:app`
- **SCM Basic Auth Publishing Credentials: On** (needed for the publish profile below)
- HTTPS only: On (under TLS/SSL settings if not here). **Save**.

## 3. Connect GitHub to it

1. Web app **Overview** → **Download publish profile**. Open the file in Notepad and copy everything.
2. GitHub repo → **Settings → Secrets and variables → Actions**
   - **Secrets** tab → New repository secret: `AZURE_WEBAPP_PUBLISH_PROFILE` = paste
   - **Variables** tab → New repository variable: `AZURE_WEBAPP_NAME` = your web app's name
3. GitHub repo → **Settings → Environments → New environment** → `production` (optionally add yourself as a required reviewer, so each deploy waits for your OK).
4. **Actions** tab → **Deploy app to Azure** → **Run workflow**.

## 4. Check it

- `https://<name>.azurewebsites.net/healthz` shows `{"ok":true}`.
- Sign in with ADMIN_EMAIL / ADMIN_PASSWORD → add client "Northgate Facilities" → **Load sample data** (about 30 seconds) → **View as client**.
- Invite a test user to the client and sign in as them in a private window.

If the site shows an error: web app → **Log stream** shows the app's output live.

## Rules while this runs on Datore's Azure

- Synthetic data only, until someone agrees otherwise.
- Deploy only through GitHub Actions; don't upload code by hand.
- The credit expires on **4 January 2027**. After that the subscription stops unless someone upgrades it, so run the exec demo before then, or agree the upgrade with Datore first.
