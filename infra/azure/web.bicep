// The public web app (nginx + the built React app). A module so the custom-domain binding
// (hostname unbound, or bound to the managed certificate) stays in one place; main.bicep
// explains the two-deploy order. Without a custom domain only the default URL is served.

param name string
param location string
param tags object
param environmentId string
param image string
param apiName string

@description('Custom hostname, e.g. hotelflow.example.com; empty = default URL only.')
param customDomain string = ''

@description('Managed certificate id for customDomain; empty = hostname added but not bound yet.')
param certificateId string = ''

resource web 'Microsoft.App/containerApps@2025-01-01' = {
  name: name
  location: location
  tags: tags
  properties: {
    environmentId: environmentId
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        targetPort: 8080
        transport: 'auto'
        allowInsecure: false // http redirects to https
        customDomains: empty(customDomain)
          ? []
          : [
              empty(certificateId)
                ? { name: customDomain, bindingType: 'Disabled' }
                : { name: customDomain, bindingType: 'SniEnabled', certificateId: certificateId }
            ]
      }
    }
    template: {
      containers: [
        {
          name: 'web'
          image: image
          resources: { cpu: json('0.25'), memory: '0.5Gi' }
          env: [
            { name: 'API_URL', value: 'http://${apiName}' } // internal ingress, same environment
            { name: 'API_HOST', value: apiName }
            { name: 'REAL_IP_FROM_XFF', value: 'on' }
          ]
          probes: [
            { type: 'Liveness', httpGet: { path: '/', port: 8080 }, periodSeconds: 30 }
          ]
        }
      ]
      scale: {
        minReplicas: 0
        maxReplicas: 1
        rules: [
          { name: 'http', http: { metadata: { concurrentRequests: '50' } } }
        ]
      }
    }
  }
}

output fqdn string = web.properties.configuration.ingress.fqdn
