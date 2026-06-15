import base64
import json
import logging
import os
import uuid
from dataclasses import dataclass, asdict
from pathlib import Path

import requests

from config import settings
from audio_utils import get_mime_type

logger = logging.getLogger(__name__)

DASASHSCOPE_TTS_URL = 'https://dashscope.aliyuncs.com/api/v1/services/audio/tts/SpeechSynthesizer'

SUPPORTED_VOICES = {
    'longxia':        '适合cosyvoice-v2系列',
    'longxiaochun_v2': '适合cosyvoice-v2系列',
    'longanyang':     '适合cosyvoice-v3系列',
    'longanhuan':     '适合cosyvoice-v3系列',
    'longxiaoyu_v2':  '适合cosyvoice-v2系列',
}

# 映射 .env 中的旧模型名到当前有效模型
MODEL_ALIAS_MAP = {
    'cosyvoice-v1': 'cosyvoice-v3-flash',
    'cosyvoice-v2': 'cosyvoice-v2',
    'cosyvoice-v3': 'cosyvoice-v3-flash',
    'cosyvoice-v3.5': 'cosyvoice-v3.5-flash',
}

# 映射 .env 中的旧音色名到当前有效音色（v3 系列）
VOICE_ALIAS_MAP = {
    'longxia':        'longanyang',    # v2 -> v3
    'longxiaochun_v2': 'longanhuan',   # v2 -> v3
}


@dataclass
class TtsResult:
    text: str
    audio_path: str
    duration_seconds: float | None
    file_id: str
    raw_response: dict


def _clear_proxy_env() -> dict[str, str | None]:
    proxy_keys = ['http_proxy', 'https_proxy', 'HTTP_PROXY', 'HTTPS_PROXY', 'no_proxy', 'NO_PROXY']
    original: dict[str, str | None] = {}
    for key in proxy_keys:
        original[key] = os.environ.pop(key, None)
    return original


def _restore_proxy_env(original: dict[str, str | None]) -> None:
    for key, val in original.items():
        if val is not None:
            os.environ[key] = val


def _ensure_storage_dir(sub_dir: str) -> Path:
    path = Path(settings.storage_path) / sub_dir
    path.mkdir(parents=True, exist_ok=True)
    return path


def synthesize_speech(text: str, file_id: str | None = None) -> TtsResult:
    """Synthesize speech using CosyVoice non-streaming HTTP API."""
    file_id = file_id or uuid.uuid4().hex

    if not settings.dashscope_api_key:
        raise ValueError('DASHSCOPE_API_KEY 未配置，请检查 .env')

    if not text or not text.strip():
        raise ValueError('合成文本不能为空')

    # Resolve effective model/voice with alias mapping
    raw_model = settings.tts_model or 'cosyvoice-v3-flash'
    model = MODEL_ALIAS_MAP.get(raw_model, raw_model)
    raw_voice = settings.tts_voice or 'longanyang'
    voice = VOICE_ALIAS_MAP.get(raw_voice, raw_voice)

    logger.info(f'[TTS] 开始合成: file_id={file_id}, model={model}, voice={voice}')
    logger.info(f'[TTS] 文本长度: {len(text)} 字符')

    original_proxy = _clear_proxy_env()

    try:
        headers = {
            'Authorization': f'Bearer {settings.dashscope_api_key}',
            'Content-Type': 'application/json',
        }

        payload = {
            'model': model,
            'input': {
                'text': text,
                'voice': voice,
                'format': 'wav',
                'sample_rate': 22050,
            },
        }

        response = requests.post(
            DASASHSCOPE_TTS_URL,
            headers=headers,
            json=payload,
            timeout=60,
        )

        logger.info(f'[TTS] HTTP状态码: {response.status_code}')
        if response.status_code != 200:
            logger.error(f'[TTS] 错误响应: {response.text[:1000]}')
        logger.info(f'[TTS] 响应内容(前500字): {response.text[:500]}')

        response.raise_for_status()
        result: dict = response.json()

        audio_url = result.get('output', {}).get('audio', {}).get('url')
        audio_data_b64 = result.get('output', {}).get('audio', {}).get('data')

        storage_dir = _ensure_storage_dir('tts')
        output_wav = storage_dir / f'{file_id}.wav'
        output_meta = storage_dir / f'{file_id}_meta.json'

        if audio_data_b64:
            audio_bytes = base64.b64decode(audio_data_b64)
            output_wav.write_bytes(audio_bytes)
            logger.info(f'[TTS] Base64音频已保存: {output_wav} ({len(audio_bytes)} bytes)')
        elif audio_url:
            audio_bytes = _download_audio(audio_url)
            output_wav.write_bytes(audio_bytes)
            logger.info(f'[TTS] 音频已下载并保存: {output_wav} ({len(audio_bytes)} bytes)')
        else:
            raise RuntimeError(f'TTS响应缺少 audio.url 或 audio.data: {result}')

        # Estimate duration from file size (24kHz, 16-bit mono: 48000 bytes/sec)
        est_duration = len(audio_bytes) / 48000

        meta = {
            'file_id': file_id,
            'text': text,
            'model': model,
            'voice': voice,
            'audio_path': str(output_wav),
            'audio_bytes': len(audio_bytes),
            'duration_seconds': round(est_duration, 2),
            'raw_response': result,
        }
        output_meta.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding='utf-8')

        logger.info(f'[TTS] 合成完成: {output_wav}, 预计时长={est_duration:.1f}s')

        return TtsResult(
            text=text,
            audio_path=str(output_wav),
            duration_seconds=round(est_duration, 2),
            file_id=file_id,
            raw_response=result,
        )

    finally:
        _restore_proxy_env(original_proxy)


def _download_audio(url: str) -> bytes:
    """Download audio from URL with proxy cleared."""
    original_proxy = _clear_proxy_env()
    try:
        resp = requests.get(url, timeout=60)
        resp.raise_for_status()
        return resp.content
    finally:
        _restore_proxy_env(original_proxy)
