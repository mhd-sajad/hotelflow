// Parameters for main.bicep. Nothing secret is in this file: every secret, and the images and
// switches that change per deploy, come from environment variables (deploy.yml maps the GitHub
// environment "production" secrets and variables onto them; what-if.sh uses placeholders).
using 'main.bicep'

param location = 'centralindia'

param apiImage = readEnvironmentVariable('API_IMAGE')
param webImage = readEnvironmentVariable('WEB_IMAGE')
param jobImage = readEnvironmentVariable('JOB_IMAGE', readEnvironmentVariable('API_IMAGE'))

// Sizes and switches (docs/deployment.md §3). apiMinReplicas stays 0: a demo sets it by hand.
param apiCpu = '1.5'
param apiMemory = '3Gi'
param apiMinReplicas = 0
param summaryCron = '*/15 * * * *'
param logDailyCapGb = '0.15'
param seedDemoHotels = toLower(readEnvironmentVariable('SEED_DEMO_HOTELS', 'true')) == 'true'
param customDomain = readEnvironmentVariable('CUSTOM_DOMAIN', '')
param customDomainValidation = readEnvironmentVariable('CUSTOM_DOMAIN_VALIDATION', 'CNAME')
param customDomainBound = toLower(readEnvironmentVariable('CUSTOM_DOMAIN_BOUND', 'false')) == 'true'
param ownerIp = readEnvironmentVariable('OWNER_IP', '')

// Secrets (GitHub environment secrets, docs/deployment.md §5).
param pgAdminPassword = readEnvironmentVariable('PG_ADMIN_PASSWORD')
param pgAppPassword = readEnvironmentVariable('PG_APP_PASSWORD')
param jwtSecret = readEnvironmentVariable('JWT_SECRET')
param staffPassword = readEnvironmentVariable('STAFF_PASSWORD')
param groqApiKey = readEnvironmentVariable('GROQ_API_KEY')
param nvidiaApiKey = readEnvironmentVariable('NVIDIA_API_KEY')
param langfusePublicKey = readEnvironmentVariable('LANGFUSE_PUBLIC_KEY')
param langfuseSecretKey = readEnvironmentVariable('LANGFUSE_SECRET_KEY')
