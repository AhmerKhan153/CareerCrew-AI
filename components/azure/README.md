# Azure Dapr components (reference)

Same component **names** as `components/local/`, different backends. App code never changes.

In Azure Container Apps, Dapr components are created by **Bicep** (`Microsoft.App/managedEnvironments/daprComponents`)
in Phase 3, using these files as the reference for types and metadata. Authentication uses the app's
**managed identity** (`azureClientId`), so no keys or connection strings appear anywhere.

| Component | Local | Azure |
| --- | --- | --- |
| `jobs` | `pubsub.rabbitmq` | `pubsub.azure.servicebus.queues` |
| `statestore` | `state.redis` | `state.azure.cosmosdb` |
| `files` | `bindings.azure.blobstorage` (Azurite) | `bindings.azure.blobstorage` (Blob Storage) |
| `secrets` | `secretstores.local.file` | `secretstores.azure.keyvault` |
