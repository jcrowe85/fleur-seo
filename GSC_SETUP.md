# Google Search Console — Service Account Setup

A **service account** is a Google identity (not a person) that the cron job logs in as. The credential is a **JSON key file**, not an "API key." You'll create it once, download it, save it to this repo's `.secrets/` folder, and grant it read access to the tryfleur.com property in GSC.

You'll do this while signed in as **team@tryfleur.com** (the account that owns the GSC property). Total time: ~10 minutes.

---

## Step 1 — Create or open a Google Cloud project

1. Go to https://console.cloud.google.com/ while signed in as `team@tryfleur.com`.
2. If you don't have a project yet, click the project dropdown at the top → **NEW PROJECT** → name it `fleur-seo` → Create.
3. Make sure the project is selected in the top bar.

## Step 2 — Enable the Search Console API

1. Go to https://console.cloud.google.com/apis/library/searchconsole.googleapis.com
2. Make sure the `fleur-seo` project is selected.
3. Click **ENABLE**.

(No billing card required — Search Console API is free within generous quotas.)

## Step 3 — Create the service account

1. Go to https://console.cloud.google.com/iam-admin/serviceaccounts
2. Click **+ CREATE SERVICE ACCOUNT**.
3. Service account name: `fleur-seo-cron` (any name is fine).
4. The form will auto-generate an email like `fleur-seo-cron@fleur-seo.iam.gserviceaccount.com` — **copy this email**, you'll need it in Step 5.
5. Click **CREATE AND CONTINUE**.
6. Skip the "Grant this service account access to project" step (click **CONTINUE** — no roles needed for GSC).
7. Skip the "Grant users access" step (click **DONE**).

## Step 4 — Create and download the JSON key

1. In the service-accounts list, click your new `fleur-seo-cron` account.
2. Go to the **KEYS** tab.
3. Click **ADD KEY** → **Create new key** → choose **JSON** → **CREATE**.
4. A JSON file downloads automatically. Move it to:
   ```
   /home/jcrow/web-projects/fleur-seo/.secrets/gsc-service-account.json
   ```
   (I'll create the `.secrets/` directory during scaffolding, and `.gitignore` will exclude it from git.)

## Step 5 — Grant the service account read access to tryfleur.com in GSC

This is the step people miss. The service account exists, but Search Console doesn't know it's allowed to read tryfleur.com data yet.

1. Go to https://search.google.com/search-console (signed in as `team@tryfleur.com`).
2. Select the `tryfleur.com` property.
3. Click **Settings** (gear icon, bottom left) → **Users and permissions**.
4. Click **ADD USER**.
5. Paste the service-account email from Step 3 (e.g., `fleur-seo-cron@fleur-seo.iam.gserviceaccount.com`).
6. Permission: **Restricted** (read-only is all we need).
7. Click **ADD**.

## Step 6 — Tell me you're done

Reply with "GSC done" and I'll run a connection test (`fleur-seo gsc-test`) that pulls one row of data to confirm everything works.

---

## What if the property is verified as `sc-domain:tryfleur.com` vs `https://tryfleur.com/`?

GSC has two property types. The "domain property" (`sc-domain:tryfleur.com`) is the better one — it covers all subdomains and protocols. If you see both, prefer the domain property. If you only have the URL-prefix version, that's fine too — I'll detect which one and use it.

## Security notes

- The JSON key is a credential. Treat it like a password.
- It will live in `.secrets/` which is in `.gitignore` — it will never be committed.
- If you ever suspect it's leaked, you can revoke it from the same Keys tab and create a new one.
