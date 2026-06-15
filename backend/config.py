from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict


def get_env_file_path() -> Path:
    return Path(__file__).parent / '.env'


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=str(get_env_file_path()),
        env_file_encoding='utf-8',
        extra='ignore',
    )

    host: str = '0.0.0.0'
    port: int = 8008
    storage_path: str = './Storage'
    dashscope_api_key: str = ''
    asr_model: str = 'qwen3-asr-flash'
    tts_model: str = 'cosyvoice-v1'
    tts_voice: str = 'longxia'
    deepseek_api_key: str = ''
    deepseek_base_url: str = 'https://api.deepseek.com'

    # 高德地图配置
    amap_mcp_enabled: bool = True
    amap_mcp_url: str = ''
    amap_maps_api_key: str = ''
    amap_web_service_key: str = ''
    amap_mcp_distance_type: int = 0
    amap_http_geocode_fallback: bool = True
    amap_geocode_default_city: str = ''


settings = Settings()
