from pydantic_settings import BaseSettings, SettingsConfigDict

class Settings(BaseSettings):
    aws_access_key_id: str = ''
    aws_secret_access_key: str = ''
    aws_session_token: str = ''
    aws_region: str = 'us-east-1'
    bedrock_chat_model: str = 'amazon.nova-lite-v1:0'
    bedrock_embed_model: str = 'amazon.titan-embed-text-v2:0'
    pinecone_api_key: str = ''
    pinecone_index: str = 'enterprise-multi-agent'
    pinecone_cloud: str = 'aws'
    pinecone_region: str = 'us-east-1'
    database_url: str = ''
    test_database_url: str = ''
    chat_api_key: str = ''
    reviewer_api_key: str = ''
    otel_service_name: str = 'enterprise-multi-agent'
    otel_exporter_otlp_endpoint: str = ''
    enable_nemo: bool = True
    model_config = SettingsConfigDict(env_file='.env', extra='ignore')

settings = Settings()