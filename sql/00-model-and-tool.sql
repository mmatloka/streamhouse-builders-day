-- Claude hosted in Confluent (Flink Native Inference): the model both agents run on. No key to manage.
-- confluent-chat input lets the agent call tools.
CREATE MODEL IF NOT EXISTS `er_agent_model`
INPUT (prompt STRING)
OUTPUT (response STRING)
WITH (
  'provider' = 'confluent',
  'task' = 'text_generation',
  'confluent.model' = 'anthropic.claude-sonnet-4-6',
  'confluent.input_format' = 'confluent-chat',
  'confluent.params.max_tokens' = '2048'
);

-- The agents' live context: the Real-Time Context Engine MCP server over Lightning Tables.
-- `rtce-connection` is created by tools/deploy.py (Confluent CLI, streamable HTTP, the rtce-reader Global key).
CREATE TOOL IF NOT EXISTS `er_live_context`
USING CONNECTION `rtce-connection`
WITH (
  'type' = 'mcp',
  'allowed_tools' = 'getMetadata,queryData',
  'request_timeout' = '30'
);
