targetScope = 'resourceGroup'
param location string = resourceGroup().location
param staticWebAppLocation string = 'eastus2'
param namePrefix string = 'hygge'
param githubRepository string = 'bowl1/shop-support-agent'
param githubOwnerId string = '174901566'
param githubRepositoryId string = '1489322861'
param postgresEntraAdminObjectId string
param postgresEntraAdminName string
param foundryProjectEndpoint string
param foundryAgentVersion string
param contentSafetyEndpoint string
@secure()
param applicationInsightsConnectionString string = ''
@description('Custom frontend hostname bound to the Static Web App (empty to use only the default hostname).')
param customFrontendHostname string = 'hygge-customer-support.bowen-dev.dk'
var suffix = uniqueString(resourceGroup().id)
var githubSubject = '${split(githubRepository, '/')[0]}@${githubOwnerId}/${split(githubRepository, '/')[1]}@${githubRepositoryId}'
resource plan 'Microsoft.Web/serverfarms@2024-11-01' = {
  name: '${namePrefix}-plan-${suffix}'
  location: location
  kind: 'linux'
  sku: { name: 'F1', tier: 'Free' }
  properties: { reserved: true }
}
resource postgres 'Microsoft.DBforPostgreSQL/flexibleServers@2024-08-01' = {
  name: '${namePrefix}-pg-${suffix}'
  location: location
  sku: { name: 'Standard_B1ms', tier: 'Burstable' }
  properties: {
    createMode: 'Default'
    version: '17'
    storage: { storageSizeGB: 32, autoGrow: 'Disabled' }
    backup: { backupRetentionDays: 7, geoRedundantBackup: 'Disabled' }
    highAvailability: { mode: 'Disabled' }
    network: { publicNetworkAccess: 'Enabled' }
    authConfig: { passwordAuth: 'Disabled', activeDirectoryAuth: 'Enabled', tenantId: tenant().tenantId }
  }
}
resource administrator 'Microsoft.DBforPostgreSQL/flexibleServers/administrators@2024-08-01' = {
  parent: postgres
  name: postgresEntraAdminObjectId
  properties: {
    principalName: postgresEntraAdminName
    principalType: 'User'
    tenantId: tenant().tenantId
  }
}
resource database 'Microsoft.DBforPostgreSQL/flexibleServers/databases@2024-08-01' = {
  parent: postgres
  name: 'hygge'
  properties: { charset: 'UTF8', collation: 'en_US.utf8' }
  dependsOn: [administrator]
}
resource frontend 'Microsoft.Web/staticSites@2024-11-01' = {
  name: '${namePrefix}-web-${suffix}'
  location: staticWebAppLocation
  sku: { name: 'Free', tier: 'Free' }
  properties: {
    provider: 'Custom'
    stagingEnvironmentPolicy: 'Disabled'
    buildProperties: { skipGithubActionWorkflowGeneration: true }
  }
}
resource app 'Microsoft.Web/sites@2024-11-01' = {
  name: '${namePrefix}-app-${suffix}'
  location: location
  kind: 'app,linux'
  identity: { type: 'SystemAssigned' }
  properties: {
    serverFarmId: plan.id
    httpsOnly: true
    siteConfig: {
      linuxFxVersion: 'PYTHON|3.11'
      appCommandLine: 'sh startup.sh'
      alwaysOn: false
      ftpsState: 'Disabled'
      minTlsVersion: '1.2'
      scmMinTlsVersion: '1.2'
      healthCheckPath: '/health'
    }
  }
}
resource settings 'Microsoft.Web/sites/config@2024-11-01' = {
  parent: app
  name: 'appsettings'
  properties: {
    FRONTEND_ORIGINS: empty(customFrontendHostname) ? 'https://${frontend.properties.defaultHostname}' : 'https://${customFrontendHostname},https://${frontend.properties.defaultHostname}'
    SERVE_FRONTEND: 'false'
    WEBSITE_WARMUP_PATH: '/health'
    DATABASE_AUTHENTICATION: 'ManagedIdentity'
    DATABASE_URL: 'postgresql+psycopg://hygge_app@${postgres.properties.fullyQualifiedDomainName}:5432/hygge?connect_timeout=10&sslmode=verify-full&sslrootcert=/etc/ssl/certs/ca-certificates.crt'
    FOUNDRY_PROJECT_ENDPOINT: foundryProjectEndpoint
    FOUNDRY_AGENT_VERSION: foundryAgentVersion
    CONTENT_SAFETY_ENDPOINT: contentSafetyEndpoint
    CONTENT_SAFETY_API_VERSION: '2024-09-01'
    MAX_TOOL_CALLS: '8'
    MAX_AGENT_RUN_SECONDS: '45'
    MAX_PARALLEL_TOOLS: '4'
    SESSION_TTL_HOURS: '24'
    DEMO_MAX_CONCURRENT: '4'
    DEMO_DAILY_REQUEST_LIMIT: '1000'
    OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT: 'false'
    APPLICATIONINSIGHTS_CONNECTION_STRING: applicationInsightsConnectionString
    SCM_DO_BUILD_DURING_DEPLOYMENT: 'false'
  }
  dependsOn: [database]
}
module firewall 'postgres-firewall.bicep' = {
  name: '${namePrefix}-database-firewall'
  params: {
    serverName: postgres.name
    outboundIpAddresses: split(app.properties.possibleOutboundIpAddresses, ',')
  }
  dependsOn: [database]
}
resource githubDeployer 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' = {
  name: '${namePrefix}-github-${suffix}'
  location: location
}
resource githubTrust 'Microsoft.ManagedIdentity/userAssignedIdentities/federatedIdentityCredentials@2023-01-31' = {
  parent: githubDeployer
  name: 'github-main'
  properties: {
    issuer: 'https://token.actions.githubusercontent.com'
    subject: 'repo:${githubSubject}:ref:refs/heads/main'
    audiences: ['api://AzureADTokenExchange']
  }
}
resource githubApiRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: app
  name: guid(app.id, githubDeployer.id, 'api-deployment')
  properties: {
    principalId: githubDeployer.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'de139f84-1756-47ae-9be6-808fbbe84772')
  }
}
resource githubFrontendRole 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  scope: frontend
  name: guid(frontend.id, githubDeployer.id, 'frontend-deployment')
  properties: {
    principalId: githubDeployer.properties.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', 'b24988ac-6180-42a0-ab88-20f7382dd24c')
  }
}
output appName string = app.name
output appUrl string = 'https://${app.properties.defaultHostName}'
output frontendName string = frontend.name
output frontendUrl string = 'https://${frontend.properties.defaultHostname}'
output postgresServerName string = postgres.name
output databaseHost string = postgres.properties.fullyQualifiedDomainName
output databaseIdentityObjectId string = app.identity.principalId
output deploymentClientId string = githubDeployer.properties.clientId
output deploymentTenantId string = tenant().tenantId
output deploymentSubscriptionId string = subscription().subscriptionId
