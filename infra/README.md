# Azure deployment

The frontend and API deploy independently, following the same hosting model as [ordkort](https://github.com/bowl1/ordkort).

```mermaid
flowchart LR
  Browser --> SWA[Static Web Apps · React]
  Browser --> API[App Service · FastAPI]
  API --> PG[Azure PostgreSQL]
  API --> Foundry[Foundry agent + File Search]
  API --> Safety[Prompt Shields]
  API --> Insights[Application Insights traces]
```

| Component | Configuration |
| --- | --- |
| Frontend | Static Web Apps Free, `eastus2`, global static delivery |
| API | Linux App Service F1, Python 3.11, one Uvicorn worker |
| Database | PostgreSQL 17, B1ms, 32 GiB, seven-day backups, North Europe |
| AI | Existing `askdocs` Foundry project; pinned agent version |
| Telemetry | Existing Application Insights, service name `hygge-support`, content capture disabled |

F1 can sleep and has shared compute quotas. This is a portfolio deployment, without a high availability guarantee. PostgreSQL and AI usage are billed separately. Keep one API worker and one instance: request budgets currently live in process memory and reset on restart. Redis is required before sharing these budgets across instances.

## Publishing

Initial release: Azure CLI deployment. Since 2026-12-09, releases run through GitHub Actions with OIDC: both release workflows were manually dispatched and completed successfully (frontend upload; backend tests, ZIP deploy and API/database verification).

Frontend: https://hygge-customer-support.bowen-dev.dk (custom domain; default hostname https://agreeable-sand-077ff920f.8.azurestaticapps.net)

API: https://hygge-app-3zp2xvsue44cq.azurewebsites.net

Repository: [bowl1/shop-support-agent](https://github.com/bowl1/shop-support-agent).

- `frontend-deploy.yml`: lint/build React, then upload `frontend/dist` to Static Web Apps.
- `backend-deploy.yml`: run SQLite tests, build dependencies on Linux, ZIP-deploy the API, verify API and seeded data.
- `ci.yml`: verify Alembic migrations and run tests against PostgreSQL 17.

Main-branch pushes deploy only the affected component. Both release workflows also support manual dispatch. For schema changes, complete CI and apply the reviewed Alembic migration before deploying dependent API code. The running API does not perform schema migrations.

GitHub repository variables: `AZURE_CLIENT_ID`, `AZURE_TENANT_ID`, `AZURE_SUBSCRIPTION_ID`, `AZURE_RESOURCE_GROUP`, `AZURE_WEBAPP_NAME`, `AZURE_STATIC_WEB_APP_NAME`, `VITE_API_URL`. They are public resource identifiers. GitHub authenticates with OIDC; no Azure client secret is stored. The Static Web Apps deployment credential is retrieved and masked during the job.

## Infrastructure and database access

`main.bicep` creates independent application/database resources. Existing Foundry and Application Insights resources are reused. Deployment parameters include the Entra administrator, Foundry endpoint/version, Content Safety endpoint and a secure Application Insights connection string. Store local deployment state only under ignored `infra/.state/`.

The API uses its system-assigned identity for PostgreSQL, Foundry and Prompt Shields. PostgreSQL disables password authentication. `app/database_auth.py` gets a new Entra token for each physical connection. The database firewall permits exact App Service outbound addresses. A temporary operator IP rule is needed for initial migration and removed afterwards.

Bootstrap sequence: create infrastructure → grant AI data-plane roles → register the API identity with `pgaadauth_create_principal_with_oid` in `postgres` → migrate/seed `hygge` as the Entra administrator → execute `sql/grant-app-access.sql` → configure GitHub variables → publish. The runtime can read the business catalog and write conversation/action tables; it cannot change the schema or catalog. For later migrations, grant any new runtime permissions explicitly.

CORS permits only the deployed frontend origins: the custom domain and the default Static Web Apps hostname (`customFrontendHostname` in `main.bicep`). The browser calls the API directly with bearer session tokens; no Static Web Apps API proxy or shared cookies are used. The custom domain is a CNAME at the DNS provider pointing to the default hostname, bound in Static Web Apps with CNAME validation. When adding another domain, update `customFrontendHostname`/`FRONTEND_ORIGINS`; a frontend rebuild is needed only if the API origin changes.

## Operations

`/health` checks the process. `scripts/check_deployment.py` also checks seeded database reads. Application Insights spans identify `hygge-support`; they record tool/guard metadata without message content. Foundry evaluation remains a separate offline process.

Expired sessions are removed by `python -m app.cleanup` under an operator identity with the corresponding database permissions. No recurring cleanup job is provisioned. Monitor database growth and run cleanup regularly. Reapplying the infrastructure template does not delete obsolete firewall rules; review them after an App Service plan change.

Roll back application code by rerunning a previous successful release commit. Database migrations require their own reviewed recovery plan; do not assume application rollback reverses a migration. Backups are retained for seven days.

## Release verification · 2026-12-09

- SQLite: 55 tests passed. Isolated PostgreSQL 17: all migrations and 55 tests passed.
- Frontend lint/build passed; deployed JavaScript points to the Azure API.
- Cloud database: 5 customers, 9 products, 10 orders; 15 scenario variants readable.
- Actual Foundry run retrieved policy R-1 and proposed DKK 899.00 for order 10482.
- Cross-session confirmation returned 404; duplicate confirmation returned the same action ID.
- Prompt Shields blocked an injection before any tool execution. Exact-origin CORS checks passed.
- Application Insights ingestion was queried successfully.

One other live run reached the 45-second agent budget and returned `incomplete` without creating an action. This release has functional cloud verification, not a latency or availability guarantee.
