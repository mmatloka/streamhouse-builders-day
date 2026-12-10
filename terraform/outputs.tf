# tools/deploy.py turns these into card.env.

output "region" { value = var.cloud_region }
output "organization_id" { value = data.confluent_organization.main.id }
output "environment_id" { value = confluent_environment.golden_hour.id }
output "environment_name" { value = confluent_environment.golden_hour.display_name }
output "cluster_id" { value = confluent_kafka_cluster.golden_hour.id }
output "cluster_name" { value = confluent_kafka_cluster.golden_hour.display_name }
output "kafka_bootstrap" { value = confluent_kafka_cluster.golden_hour.bootstrap_endpoint }
output "compute_pool_id" { value = confluent_flink_compute_pool.golden_hour.id }
output "flink_rest_endpoint" { value = data.confluent_flink_region.golden_hour.rest_endpoint }
output "schema_registry_url" { value = data.confluent_schema_registry_cluster.golden_hour.rest_endpoint }

output "kafka_api_key" { value = confluent_api_key.kafka.id }
output "kafka_api_secret" {
  value     = confluent_api_key.kafka.secret
  sensitive = true
}
output "sr_api_key" { value = confluent_api_key.schema_registry.id }
output "sr_api_secret" {
  value     = confluent_api_key.schema_registry.secret
  sensitive = true
}
output "flink_api_key" { value = confluent_api_key.flink.id }
output "flink_api_secret" {
  value     = confluent_api_key.flink.secret
  sensitive = true
}
output "rtce_api_key" { value = confluent_api_key.rtce_global.id }
output "rtce_api_secret" {
  value     = confluent_api_key.rtce_global.secret
  sensitive = true
}
