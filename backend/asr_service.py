import base64
import json
import logging
import os
import uuid
from dataclasses import dataclass
from pathlib import Path

import requests

from config import settings
from audio_utils import get_mime_type

logger = logging.getLogger(__name__)


DASHSCOPE_ASR_URL = 'https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions'
POLL_INTERVAL_SECONDS = 2
MAX_POLL_SECONDS = 60


@dataclass
class AsrResult:
    text: str
    language: str | None
    emotion: str | None
    seconds: float | None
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


def recognize_audio(audio_file_path: str, file_id: str | None = None) -> AsrResult:
    file_id = file_id or uuid.uuid4().hex
    file_path = Path(audio_file_path)

    if not file_path.exists():
        raise FileNotFoundError(f'音频文件不存在: {audio_file_path}')

    ext = file_path.suffix.lstrip('.')
    mime_type = get_mime_type(ext)

    original_proxy = _clear_proxy_env()

    try:
        audio_bytes = file_path.read_bytes()
        b64_str = base64.b64encode(audio_bytes).decode('ascii')
        data_uri = f'data:{mime_type};base64,{b64_str}'

        payload = {
            'model': settings.asr_model,
            'messages': [
                {
                    'content': [
                        {
                            'type': 'input_audio',
                            'input_audio': {
                                'data': data_uri
                            }
                        }
                    ],
                    'role': 'user'
                }
            ],
            'stream': False,
        }

        headers = {
            'Authorization': f'Bearer {settings.dashscope_api_key}',
            'Content-Type': 'application/json',
        }

        resp = requests.post(
            DASHSCOPE_ASR_URL,
            headers=headers,
            json=payload,
            timeout=60,
        )

        logger.info(f'ASR 请求状态码: {resp.status_code}')
        logger.info(f'ASR 响应内容: {resp.text[:500]}')

        resp.raise_for_status()
        result: dict = resp.json()

        content = result.get('choices', [{}])[0].get('message', {}).get('content', '')
        annotations = result.get('choices', [{}])[0].get('message', {}).get('annotations', [])
        usage = result.get('usage', {})

        language = None
        emotion = None
        if annotations:
            for ann in annotations:
                if ann.get('type') == 'audio_info':
                    language = ann.get('language')
                    emotion = ann.get('emotion')
                    break

        asr_output = {
            'file_id': file_id,
            'audio_file': str(file_path),
            'text': content,
            'language': language,
            'emotion': emotion,
            'seconds': usage.get('seconds'),
            'usage': usage,
            'raw_response': result,
        }

        storage_dir = _ensure_storage_dir('asr')
        output_file = storage_dir / f'{file_id}.json'
        output_file.write_text(json.dumps(asr_output, ensure_ascii=False, indent=2), encoding='utf-8')

        return AsrResult(
            text=content,
            language=language,
            emotion=emotion,
            seconds=usage.get('seconds'),
            file_id=file_id,
            raw_response=asr_output,
        )

    finally:
        _restore_proxy_env(original_proxy)
