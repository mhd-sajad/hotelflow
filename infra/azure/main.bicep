// HotelFlow AI on Azure (docs/deployment.md). One resource group, Central India.
//
//   infra/azure/what-if.sh                     (preview, placeholder secrets; Cloud Shell)
//   az deployment group create -g rg-hotelflow-prod -f infra/azure/main.bicep -p infra/azure/main.bicepparam
//
// Secrets are @secure() parameters: main.bicepparam reads them from environment variables
// (GitHub environment "production" secrets in deploy.yml), so no secret is in the repo, the
// deployment history or the what-if output. Resource names and sizes: docs/deployment.md §3.

targetScope = 'resourceGroup'

@description('Region of every resource (the student policy allows centralindia).')
param location string = resourceGroup().location

@description('Image of the API app (ghcr.io/<owner>/hotelflow-api:<sha>).')
param apiImage string

@description('Image of the migrate, summary and demo-data jobs: the same API image. deploy.yml sets it to the new image first, runs the migrate job, then moves apiImage (docs/deployment.md §6).')
param jobImage string = apiImage

@description('Image of the web app (ghcr.io/<owner>/hotelflow-web:<sha>).')
param webImage string

@description('API size: measured peak 1.65 GiB, so 1.5 vCPU / 3 GiB (docs/deployment.md §3).')
param apiCpu string = '1.5'
param apiMemory string = '3Gi'

@description('0 = scale to zero (default; deploys always use it). 1 only around a demo: about ₹3,200/month if left on.')
@minValue(0)
@maxValue(1)
param apiMinReplicas int = 0

@description('BR-42 job schedule (UTC cron). Every 15 minutes keeps it inside the free grant.')
param summaryCron string = '*/15 * * * *'

@description('Ordered LLM providers (SPEC §9.1): Groq first, NIM on rate limits.')
param llmProviders string = 'groq:openai/gpt-oss-120b,nim:nvidia/nemotron-3.5-super-vl-120b-a12b'

@description('Log Analytics daily ingestion cap in GB (5 GB/month are free).')
param logDailyCapGb string = '0.15'

@description('Seed the two demo hotels on each deploy (migrate job). false after remove-demo-hotels (docs/runbook.md).')
param seedDemoHotels bool = true

@description('Custom domain for the web app, e.g. hotelflow.example.com (empty = default URL only). DNS first: docs/runbook.md "Custom domain".')
param customDomain string = ''

@description('How Azure checks you own customDomain for the free managed certificate: CNAME for a subdomain, HTTP for an apex domain (A record).')
@allowed([ 'CNAME', 'HTTP' ])
param customDomainValidation string = 'CNAME'

@description('Bind customDomain to its managed certificate. false on the first deploy with a new domain (the certificate does not exist yet); deploy.yml sets it.')
param customDomainBound bool = false

@description('Optional public IP of the owner for psql (empty = no rule).')
param ownerIp string = ''

param pgAdminLogin string = 'hfadmin'

@secure()
param pgAdminPassword string
@secure()
param pgAppPassword string
@secure()
param jwtSecret string
@secure()
param staffPassword string
@secure()
param groqApiKey string
@secure()
param nvidiaApiKey string
@secure()
param langfusePublicKey string
@secure()
param langfuseSecretKey string

var suffix = take(uniqueString(resourceGroup().id), 6)
var names = {
  logs: 'log-hotelflow-prod'
  env: 'cae-hotelflow-prod'
  api: 'ca-hotelflow-api'
  web: 'ca-hotelflow-web'
  summary: 'caj-hotelflow-summary'
  migrate: 'caj-hotelflow-migrate'
  demoData: 'caj-hotelflow-demo-data'
  pg: 'psql-hotelflow-${suffix}'
  storage: 'sthotelflow${suffix}'
}
var dbName = 'hotelflow'
var appRole = 'hotelflow_app'
var mediaContainer = 'media'
var tags = {
  app: 'hotelflow'
  env: 'production'
}

// ------------------------------------------------------------------ logs (30 days, capped)
resource logs 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: names.logs
  location: location
  tags: tags
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
    workspaceCapping: { dailyQuotaGb: json(logDailyCapGb) }
  }
}

// ------------------------------------------------------------------ Container Apps environment
// environmentMode pinned (first deploy, 22 Dec): left out, Azure created an *Express*
// environment, which allows no jobs and no allowInsecure ingress. The mode can't change in
// place: an environment in another mode must be deleted first (docs/runbook.md, deploy.yml
// stops with the commands). 2026-07-01 is the first API version whose Bicep types have it.
resource env 'Microsoft.App/managedEnvironments@2026-07-01' = {
  name: names.env
  location: location
  tags: tags
  properties: {
    environmentMode: 'WorkloadProfiles'
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: logs.properties.customerId
        sharedKey: logs.listKeys().primarySharedKey
      }
    }
    workloadProfiles: [
      { name: 'Consumption', workloadProfileType: 'Consumption' }
    ]
    zoneRedundant: false
  }
}

// ------------------------------------------------------------------ PostgreSQL Flexible Server (B1MS, free tier)
resource pg 'Microsoft.DBforPostgreSQL/flexibleServers@2024-08-01' = {
  name: names.pg
  location: location
  tags: tags
  sku: { name: 'Standard_B1ms', tier: 'Burstable' }
  properties: {
    version: '16'
    administratorLogin: pgAdminLogin
    administratorLoginPassword: pgAdminPassword
    authConfig: { passwordAuth: 'Enabled', activeDirectoryAuth: 'Disabled' }
    storage: { storageSizeGB: 32, autoGrow: 'Disabled' }
    backup: { backupRetentionDays: 7, geoRedundantBackup: 'Disabled' }
    highAvailability: { mode: 'Disabled' }
    network: { publicNetworkAccess: 'Enabled' }
  }
}

// The server's child resources go one after another (configurations -> firewall rules ->
// database): run in parallel, Azure answers ServerIsBusy (first deploy, 22 Dec).
// pgvector + btree_gist for the schema (SPEC §6); TLS is required by default, kept explicit.
resource pgExtensions 'Microsoft.DBforPostgreSQL/flexibleServers/configurations@2024-08-01' = {
  parent: pg
  name: 'azure.extensions'
  properties: { value: 'VECTOR,BTREE_GIST', source: 'user-override' }
}

resource pgTls 'Microsoft.DBforPostgreSQL/flexibleServers/configurations@2024-08-01' = {
  parent: pg
  name: 'require_secure_transport'
  properties: { value: 'ON', source: 'user-override' }
  dependsOn: [ pgExtensions ]
}

// Consumption Container Apps have no fixed outbound IP: allow Azure services (docs/deployment.md §4).
resource pgAzure 'Microsoft.DBforPostgreSQL/flexibleServers/firewallRules@2024-08-01' = {
  parent: pg
  name: 'AllowAllAzureServicesAndResourcesWithinAzureIps'
  properties: { startIpAddress: '0.0.0.0', endIpAddress: '0.0.0.0' }
  dependsOn: [ pgTls ]
}

resource pgOwner 'Microsoft.DBforPostgreSQL/flexibleServers/firewallRules@2024-08-01' = if (!empty(ownerIp)) {
  parent: pg
  name: 'owner'
  properties: { startIpAddress: ownerIp, endIpAddress: ownerIp }
  dependsOn: [ pgAzure ]
}

resource pgDb 'Microsoft.DBforPostgreSQL/flexibleServers/databases@2024-08-01' = {
  parent: pg
  name: dbName
  properties: { charset: 'UTF8', collation: 'en_US.utf8' }
  dependsOn: [ pgAzure, pgOwner ] // last child of the server
}

// ------------------------------------------------------------------ Blob storage for room photos (private)
resource storage 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: names.storage
  location: location
  tags: tags
  sku: { name: 'Standard_LRS' }
  kind: 'StorageV2'
  properties: {
    accessTier: 'Hot'
    allowBlobPublicAccess: false
    allowSharedKeyAccess: true // the API uses the connection string (docs/deployment.md §5)
    minimumTlsVersion: 'TLS1_2'
    supportsHttpsTrafficOnly: true
  }
}

resource blobService 'Microsoft.Storage/storageAccounts/blobServices@2023-05-01' = {
  parent: storage
  name: 'default'
}

resource media 'Microsoft.Storage/storageAccounts/blobServices/containers@2023-05-01' = {
  parent: blobService
  name: mediaContainer
  properties: { publicAccess: 'None' }
}

// ------------------------------------------------------------------ shared settings
var defaultUrl = 'https://${names.web}.${env.properties.defaultDomain}'
var publicUrl = empty(customDomain) ? defaultUrl : 'https://${customDomain}' // hotel links + QR codes
var pgHost = pg.properties.fullyQualifiedDomainName
var appDbUrl = 'postgresql+psycopg://${appRole}:${uriComponent(pgAppPassword)}@${pgHost}:5432/${dbName}?sslmode=require'
var ownerDbUrl = 'postgresql+psycopg://${pgAdminLogin}:${uriComponent(pgAdminPassword)}@${pgHost}:5432/${dbName}?sslmode=require'
var storageConn = 'DefaultEndpointsProtocol=https;AccountName=${storage.name};AccountKey=${storage.listKeys().keys[0].value};EndpointSuffix=${environment().suffixes.storage}'

var llmSecrets = [
  { name: 'groq-api-key', value: groqApiKey }
  { name: 'nvidia-api-key', value: nvidiaApiKey }
  { name: 'langfuse-public-key', value: langfusePublicKey }
  { name: 'langfuse-secret-key', value: langfuseSecretKey }
]
var llmEnv = [
  { name: 'LLM_PROVIDERS', value: llmProviders }
  { name: 'LLM_FALLBACK', value: 'true' }
  { name: 'GROQ_API_KEY', secretRef: 'groq-api-key' }
  { name: 'NVIDIA_API_KEY', secretRef: 'nvidia-api-key' }
  { name: 'LANGFUSE_HOST', value: 'https://cloud.langfuse.com' }
  { name: 'LANGFUSE_PUBLIC_KEY', secretRef: 'langfuse-public-key' }
  { name: 'LANGFUSE_SECRET_KEY', secretRef: 'langfuse-secret-key' }
]
var baseEnv = [
  { name: 'HOTELFLOW_ENV', value: 'production' }
  { name: 'PUBLIC_BASE_URL', value: publicUrl }
  { name: 'DATABASE_URL', secretRef: 'database-url' }
]

// ------------------------------------------------------------------ API (internal ingress only)
resource api 'Microsoft.App/containerApps@2025-01-01' = {
  name: names.api
  location: location
  tags: tags
  properties: {
    environmentId: env.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: false // only the web app's nginx reaches it (docs/deployment.md §2)
        targetPort: 8000
        transport: 'auto' // HTTP/1.1 incl. the live WebSocket
        allowInsecure: true // plain http inside the environment; nothing outside can reach it
      }
      secrets: concat(llmSecrets, [
        { name: 'database-url', value: appDbUrl }
        { name: 'jwt-secret', value: jwtSecret }
        { name: 'storage-connection-string', value: storageConn }
      ])
    }
    template: {
      containers: [
        {
          name: 'api'
          image: apiImage
          resources: { cpu: json(apiCpu), memory: apiMemory }
          env: concat(baseEnv, llmEnv, [
            { name: 'CORS_ORIGINS', value: publicUrl }
            { name: 'JWT_SECRET', secretRef: 'jwt-secret' }
            { name: 'TRUSTED_PROXY', value: 'true' }
            { name: 'DB_POOL_SIZE', value: '5' }
            { name: 'DB_MAX_OVERFLOW', value: '5' }
            { name: 'MEDIA_STORAGE', value: 'azure_blob' }
            { name: 'AZURE_STORAGE_CONNECTION_STRING', secretRef: 'storage-connection-string' }
            { name: 'AZURE_STORAGE_CONTAINER', value: mediaContainer }
            { name: 'INJECTION_MODE', value: 'monitor' }
            { name: 'LIVE_UPDATES', value: 'true' }
          ])
          probes: [
            {
              type: 'Startup' // models load before /health answers: allow 3 minutes
              httpGet: { path: '/health', port: 8000 }
              initialDelaySeconds: 5
              periodSeconds: 10
              failureThreshold: 18
              timeoutSeconds: 5
            }
            {
              type: 'Readiness'
              httpGet: { path: '/ready', port: 8000 }
              periodSeconds: 15
              failureThreshold: 3
              timeoutSeconds: 5
            }
            {
              type: 'Liveness'
              httpGet: { path: '/health', port: 8000 }
              periodSeconds: 30
              failureThreshold: 3
              timeoutSeconds: 5
            }
          ]
        }
      ]
      scale: {
        minReplicas: apiMinReplicas
        maxReplicas: 1 // B1MS connection budget (docs/deployment.md §4)
        rules: [
          { name: 'http', http: { metadata: { concurrentRequests: '20' } } }
        ]
      }
    }
  }
  dependsOn: [ pgDb, pgAzure, media ]
}

// ------------------------------------------------------------------ web (the public URL)
// A custom domain takes two deploys, because Azure issues the free managed certificate only for a
// hostname that is already on the app: (1) customDomainBound=false adds the hostname unbound and
// creates the certificate (Azure checks the DNS records); (2) customDomainBound=true binds the
// hostname to it (SNI). deploy.yml picks the value itself: true once the certificate exists.
var certificateName = 'cert-${replace(customDomain, '.', '-')}'

module web 'web.bicep' = {
  name: 'web'
  params: {
    name: names.web
    location: location
    tags: tags
    environmentId: env.id
    image: webImage
    apiName: names.api
    customDomain: customDomain
    certificateId: !empty(customDomain) && customDomainBound
      ? resourceId('Microsoft.App/managedEnvironments/managedCertificates', names.env, certificateName)
      : ''
  }
}

resource certificate 'Microsoft.App/managedEnvironments/managedCertificates@2026-07-01' = if (!empty(customDomain)) {
  parent: env
  name: certificateName
  location: location
  tags: tags
  properties: {
    subjectName: customDomain
    domainControlValidation: customDomainValidation
  }
  dependsOn: [ web ] // the hostname must be on the app first
}

// ------------------------------------------------------------------ jobs (same image as the API)
resource summary 'Microsoft.App/jobs@2025-01-01' = {
  name: names.summary
  location: location
  tags: tags
  properties: {
    environmentId: env.id
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: 'Schedule'
      scheduleTriggerConfig: { cronExpression: summaryCron, parallelism: 1, replicaCompletionCount: 1 }
      replicaTimeout: 300
      replicaRetryLimit: 0
      secrets: concat(llmSecrets, [ { name: 'database-url', value: appDbUrl } ])
    }
    template: {
      containers: [
        {
          name: 'summary'
          image: jobImage
          command: [ 'python', '-m', 'hotelflow.jobs', '--once' ] // BR-42; loads no models
          resources: { cpu: json('0.25'), memory: '0.5Gi' }
          env: concat(baseEnv, llmEnv, [ { name: 'PRELOAD_MODELS', value: 'false' } ])
        }
      ]
    }
  }
  dependsOn: [ pgDb, pgAzure ]
}

resource migrate 'Microsoft.App/jobs@2025-01-01' = {
  name: names.migrate
  location: location
  tags: tags
  properties: {
    environmentId: env.id
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: 'Manual'
      manualTriggerConfig: { parallelism: 1, replicaCompletionCount: 1 }
      replicaTimeout: 1800
      replicaRetryLimit: 0
      secrets: concat(llmSecrets, [
        { name: 'database-url', value: appDbUrl }
        { name: 'migration-database-url', value: ownerDbUrl }
        { name: 'staff-password', value: staffPassword }
      ])
    }
    template: {
      containers: [
        {
          name: 'migrate'
          image: jobImage
          // Migrations, demo hotels if missing (+ staff password), demo PDFs (an unchanged PDF
          // is skipped, AC-17), prompts to Langfuse Cloud. Every step is idempotent.
          command: [ 'sh', '-c', 'alembic upgrade head && python -m hotelflow.db.seed && python -m hotelflow.rag.ingest --demo && python -m hotelflow.llm.prompts sync' ]
          resources: { cpu: json('1'), memory: '2Gi' } // the demo PDF ingestion loads e5
          env: concat(baseEnv, llmEnv, [
            { name: 'MIGRATION_DATABASE_URL', secretRef: 'migration-database-url' }
            { name: 'STAFF_PASSWORD', secretRef: 'staff-password' }
            { name: 'SEED_DEMO_HOTELS', value: string(seedDemoHotels) } // 'True'/'False', read case-blind
            { name: 'INJECTION_CLASSIFIER', value: 'off' }
          ])
        }
      ]
    }
  }
  dependsOn: [ pgDb, pgAzure, pgExtensions ]
}

// Manual only: .github/workflows/demo-data.yml sets DEMO_DATA_ACTION / DEMO_DATA_CONFIRM on it,
// starts one execution and removes them again (docs/runbook.md "Demo data"). With neither set
// the command only prints its usage. Owner role (it deletes) + Blob (remove deletes photos).
resource demoData 'Microsoft.App/jobs@2025-01-01' = {
  name: names.demoData
  location: location
  tags: tags
  properties: {
    environmentId: env.id
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: 'Manual'
      manualTriggerConfig: { parallelism: 1, replicaCompletionCount: 1 }
      replicaTimeout: 900
      replicaRetryLimit: 0
      secrets: [
        { name: 'database-url', value: appDbUrl }
        { name: 'migration-database-url', value: ownerDbUrl }
        { name: 'storage-connection-string', value: storageConn }
      ]
    }
    template: {
      containers: [
        {
          name: names.demoData // demo-data.yml reads its logs by this container name
          image: jobImage
          command: [ 'python', '-m', 'hotelflow.db.seed.demo_data' ]
          resources: { cpu: json('0.5'), memory: '1Gi' } // no models: only SQL and Blob calls
          env: concat(baseEnv, [
            { name: 'MIGRATION_DATABASE_URL', secretRef: 'migration-database-url' }
            { name: 'MEDIA_STORAGE', value: 'azure_blob' }
            { name: 'AZURE_STORAGE_CONNECTION_STRING', secretRef: 'storage-connection-string' }
            { name: 'AZURE_STORAGE_CONTAINER', value: mediaContainer }
          ])
        }
      ]
    }
  }
  dependsOn: [ pgDb, pgAzure, media ]
}

output webUrl string = publicUrl
output defaultUrl string = defaultUrl
@description('TXT record value for asuid.<customDomain> (custom domain ownership check).')
output customDomainVerificationId string = env.properties.customDomainConfiguration.customDomainVerificationId
output postgresHost string = pgHost
output storageAccount string = storage.name
