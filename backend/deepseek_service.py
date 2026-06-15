import json
import logging
import os
import uuid
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any

import httpx

from config import settings

logger = logging.getLogger(__name__)

DEEPSEEK_API_URL = 'https://api.deepseek.com/chat/completions'

EXTRACT_PROMPT = """你是一个地址提取助手。请从用户query中提取出两个人各自的地址。

用户Query：{query}

请严格以JSON格式返回，不要有任何其他内容，格式如下：
{{
    "address_1": "第一个人所在地址",
    "address_2": "第二个人所在地址",
    "reason": "简要说明为什么提取这两个地址"
}}

注意：
- 如果query中只有一个地址，返回其中一个，另一个填空字符串""
- 如果没有明确地址，返回reason说明无法提取的原因
- 地址要尽量完整，包含城市信息"""


@dataclass
class AddressExtractionResult:
    address_1: str
    address_2: str
    reason: str
    raw_response: dict
    raw: str
    file_id: str


def _ensure_storage_dir(sub_dir: str) -> Path:
    path = Path(settings.storage_path) / sub_dir
    path.mkdir(parents=True, exist_ok=True)
    return path


def extract_addresses(query: str, file_id: str | None = None) -> AddressExtractionResult:
    file_id = file_id or uuid.uuid4().hex
    request_id = uuid.uuid4().hex

    logger.info(f'[DeepSeek] 开始提取地址，request_id={request_id}')
    logger.info(f'[DeepSeek] 原始Query: {query}')

    if not settings.deepseek_api_key or settings.deepseek_api_key == 'your_deepseek_api_key_here':
        logger.error('[DeepSeek] API Key 未配置或为占位符')
        raise ValueError('DeepSeek API Key 未配置，请检查 .env 中的 DEEPSEEK_API_KEY')

    headers = {
        'Authorization': f'Bearer {settings.deepseek_api_key}',
        'Content-Type': 'application/json',
    }

    payload = {
        'model': 'deepseek-chat',
        'messages': [
            {
                'role': 'user',
                'content': EXTRACT_PROMPT.format(query=query)
            }
        ],
        'max_tokens': 512,
        'temperature': 0.1,
    }

    try:
        with httpx.Client(timeout=60.0) as client:
            resp = client.post(DEEPSEEK_API_URL, headers=headers, json=payload)

        logger.info(f'[DeepSeek] HTTP状态码: {resp.status_code}')
        logger.info(f'[DeepSeek] 原始响应: {resp.text[:600]}')

        resp.raise_for_status()
        result: dict = resp.json()

        content = result.get('choices', [{}])[0].get('message', {}).get('content', '').strip()

        try:
            parsed = json.loads(content)
            parse_failed = False
        except json.JSONDecodeError:
            logger.warning(f'[DeepSeek] JSON解析失败，尝试提取法解析')
            parsed = {'address_1': '', 'address_2': '', 'reason': f'JSON解析失败，原始内容：{content[:200]}'}
            parse_failed = True

        extraction = AddressExtractionResult(
            address_1=parsed.get('address_1', ''),
            address_2=parsed.get('address_2', ''),
            reason=parsed.get('reason', ''),
            raw_response=result,
            raw=content,
            file_id=file_id,
        )

        logger.info(f'[DeepSeek] 提取完成: address_1={extraction.address_1}, address_2={extraction.address_2}')
        logger.info(f'[DeepSeek] 提取理由: {extraction.reason}')

        storage_dir = _ensure_storage_dir('deepseek')
        output_file = storage_dir / f'{file_id}.json'
        output_file.write_text(
            json.dumps(asdict(extraction), ensure_ascii=False, indent=2),
            encoding='utf-8'
        )
        logger.info(f'[DeepSeek] 提取结果已保存: {output_file}')

        return extraction

    except httpx.HTTPStatusError as e:
        logger.error(f'[DeepSeek] HTTP错误: {e.response.status_code} - {e.response.text[:300]}')
        raise RuntimeError(f'DeepSeek API调用失败({e.response.status_code}): {e.response.text[:200]}')
    except Exception as e:
        logger.exception('[DeepSeek] 提取地址异常')
        raise RuntimeError(f'DeepSeek API调用异常: {e}')
