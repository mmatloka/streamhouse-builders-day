variable "confluent_cloud_api_key" {
  description = "Cloud API key (OrganizationAdmin) that creates the environment; tools/deploy.py makes one with the CLI"
  type        = string
  sensitive   = true
}

variable "confluent_cloud_api_secret" {
  type      = string
  sensitive = true
}

variable "cloud_region" {
  description = "AWS region: Lightning Tables, the Real-Time Context Engine and Claude hosted in Confluent run there"
  type        = string
  default     = "us-east-1"
}

variable "resource_prefix" {
  type    = string
  default = "golden-hour"
}

variable "flink_max_cfu" {
  type    = number
  default = 20
}
