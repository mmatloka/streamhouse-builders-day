# Golden Hour's own Confluent Cloud environment: Kafka, Schema Registry, a Flink compute pool, and the keys the
# generator, the Flink SQL runner and the app use. Everything Golden Hour-specific on top of it (tables, the model,
# the agents, the MCP connection, Lightning Tables) is created by tools/deploy.py.

resource "random_id" "suffix" {
  byte_length = 3
}

locals {
  name = "${var.resource_prefix}-${random_id.suffix.hex}"
}

resource "confluent_environment" "golden_hour" {
  display_name = "${local.name}-env"

  stream_governance {
    package = "ADVANCED"
  }
}

resource "confluent_kafka_cluster" "golden_hour" {
  display_name = "${local.name}-cluster"
  availability = "SINGLE_ZONE"
  cloud        = "AWS"
  region       = var.cloud_region
  standard {}

  environment {
    id = confluent_environment.golden_hour.id
  }
}

data "confluent_schema_registry_cluster" "golden_hour" {
  environment {
    id = confluent_environment.golden_hour.id
  }
  depends_on = [confluent_kafka_cluster.golden_hour]
}

resource "confluent_flink_compute_pool" "golden_hour" {
  display_name = "${local.name}-pool"
  cloud        = "AWS"
  region       = var.cloud_region
  max_cfu      = var.flink_max_cfu

  environment {
    id = confluent_environment.golden_hour.id
  }
}

data "confluent_flink_region" "golden_hour" {
  cloud  = "AWS"
  region = var.cloud_region
}

data "confluent_organization" "main" {}

# --- app-manager: runs Flink statements, produces and consumes ---------------------------------------------------

resource "confluent_service_account" "app_manager" {
  display_name = "${local.name}-app-manager"
  description  = "Golden Hour: Flink statements, generator and app"
}

resource "confluent_role_binding" "app_manager_env_admin" {
  principal   = "User:${confluent_service_account.app_manager.id}"
  role_name   = "EnvironmentAdmin"
  crn_pattern = confluent_environment.golden_hour.resource_name
}

resource "confluent_api_key" "kafka" {
  display_name = "${local.name}-kafka"
  owner {
    id          = confluent_service_account.app_manager.id
    api_version = confluent_service_account.app_manager.api_version
    kind        = confluent_service_account.app_manager.kind
  }
  managed_resource {
    id          = confluent_kafka_cluster.golden_hour.id
    api_version = confluent_kafka_cluster.golden_hour.api_version
    kind        = confluent_kafka_cluster.golden_hour.kind
    environment {
      id = confluent_environment.golden_hour.id
    }
  }
  depends_on = [confluent_role_binding.app_manager_env_admin]
}

resource "confluent_api_key" "schema_registry" {
  display_name = "${local.name}-schema-registry"
  owner {
    id          = confluent_service_account.app_manager.id
    api_version = confluent_service_account.app_manager.api_version
    kind        = confluent_service_account.app_manager.kind
  }
  managed_resource {
    id          = data.confluent_schema_registry_cluster.golden_hour.id
    api_version = data.confluent_schema_registry_cluster.golden_hour.api_version
    kind        = data.confluent_schema_registry_cluster.golden_hour.kind
    environment {
      id = confluent_environment.golden_hour.id
    }
  }
  depends_on = [confluent_role_binding.app_manager_env_admin]
}

resource "confluent_api_key" "flink" {
  display_name = "${local.name}-flink"
  owner {
    id          = confluent_service_account.app_manager.id
    api_version = confluent_service_account.app_manager.api_version
    kind        = confluent_service_account.app_manager.kind
  }
  managed_resource {
    id          = data.confluent_flink_region.golden_hour.id
    api_version = data.confluent_flink_region.golden_hour.api_version
    kind        = data.confluent_flink_region.golden_hour.kind
    environment {
      id = confluent_environment.golden_hour.id
    }
  }
  depends_on = [confluent_role_binding.app_manager_env_admin]
}

# --- rtce-reader: the Real-Time Context Engine (Lightning queries, the agents' MCP tool) -------------------------

resource "confluent_service_account" "rtce_reader" {
  display_name = "${local.name}-rtce-reader"
  description  = "Golden Hour: Lightning queries and the agents' MCP tool (read-only)"
}

resource "confluent_role_binding" "rtce_reader_topics" {
  principal   = "User:${confluent_service_account.rtce_reader.id}"
  role_name   = "DeveloperRead"
  crn_pattern = "${confluent_kafka_cluster.golden_hour.rbac_crn}/kafka=${confluent_kafka_cluster.golden_hour.id}/topic=*"
}

resource "confluent_role_binding" "rtce_reader_subjects" {
  principal   = "User:${confluent_service_account.rtce_reader.id}"
  role_name   = "DeveloperRead"
  crn_pattern = "${data.confluent_schema_registry_cluster.golden_hour.resource_name}/subject=*"
}

resource "confluent_api_key" "rtce_global" {
  display_name = "${local.name}-rtce-global"
  description  = "Global key for the Real-Time Context Engine: Lightning Query API and MCP"
  owner {
    id          = confluent_service_account.rtce_reader.id
    api_version = confluent_service_account.rtce_reader.api_version
    kind        = confluent_service_account.rtce_reader.kind
  }
  managed_resource {
    id          = "global"
    api_version = "global/v1"
    kind        = "Global"
  }
  depends_on = [confluent_role_binding.rtce_reader_topics, confluent_role_binding.rtce_reader_subjects]
}
