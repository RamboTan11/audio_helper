import json
import logging
import uuid
from dataclasses import dataclass, asdict
from pathlib import Path

import httpx

from config import settings

logger = logging.getLogger(__name__)

DEEPSEEK_API_URL = 'https://api.deepseek.com/chat/completions'


@dataclass
class SynthesisResult:
    text: str
    raw_response: dict
    raw: str
    file_id: str


def _ensure_storage_dir(sub_dir: str) -> Path:
    path = Path(settings.storage_path) / sub_dir
    path.mkdir(parents=True, exist_ok=True)
    return path


def synthesize_recommendation(
    asr_text: str,
    address_1: str,
    address_2: str,
    location_1_lng: float | None,
    location_1_lat: float | None,
    location_1_formatted: str | None,
    location_2_lng: float | None,
    location_2_lat: float | None,
    location_2_formatted: str | None,
    route_distance_km: float | None = None,
    route_duration_min: float | None = None,
    route_strategy: str | None = None,
    file_id: str | None = None,
) -> SynthesisResult:
    """
    使用 DeepSeek 模型，根据 ASR 文本、两个地址的地理坐标和高德路线计算结果，
    整合生成一段友好的位置相遇推荐播报文本。
    """
    file_id = file_id or uuid.uuid4().hex

    logger.info(f'[Synthesis] 开始生成推荐文本，file_id={file_id}')

    if not settings.deepseek_api_key or settings.deepseek_api_key == 'your_deepseek_api_key_here':
        raise ValueError('DeepSeek API Key 未配置，请检查 .env 中的 DEEPSEEK_API_KEY')

    # 构造给模型的上下文
    context_parts = [
        f'用户语音输入：{asr_text}',
    ]
    if address_1:
        ctx1 = f'地址1：{address_1}'
        if location_1_formatted:
            ctx1 += f'（格式化地址：{location_1_formatted}）'
        if location_1_lng is not None and location_1_lat is not None:
            ctx1 += f'，坐标：经度{location_1_lng:.6f}，纬度{location_1_lat:.6f}'
        context_parts.append(ctx1)
    if address_2:
        ctx2 = f'地址2：{address_2}'
        if location_2_formatted:
            ctx2 += f'（格式化地址：{location_2_formatted}）'
        if location_2_lng is not None and location_2_lat is not None:
            ctx2 += f'，坐标：经度{location_2_lng:.6f}，纬度{location_2_lat:.6f}'
        context_parts.append(ctx2)
    if route_distance_km is not None:
        context_parts.append(f'两地直线距离：约{route_distance_km:.1f}公里')
    if route_duration_min is not None:
        context_parts.append(f'驾车预计时间：约{route_duration_min:.0f}分钟')

    SYSTEM_PROMPT = """你是一个贴心的位置相遇推荐助手。用户通过语音描述了两个人各自的位置（可能是朋友、家人或恋人）。
请根据两个人的地理位置和高德路线数据，生成一段自然、友好的语音播报文本，内容包括：
1. 简要确认两个人的位置（使用格式化地址中的地名/地标，无需重复完整地址）
2. 两地之间的大致距离和驾车时间（使用提供的数据）
3. 推荐一个适合双方见面的中间位置（可以是商场、地铁站、公园等知名地标）
4. 给出简短的出行建议（如地铁几号线、打车大概多久）

播报文本要求：
- 语言自然、口语化，像朋友之间发语音
- 长度控制在100-200字之间
- 不要出现技术细节（如坐标数值、经纬度等）
- 如果两个地址相同或非常近，提示双方已经在附近
- 如果两个地址相差甚远，给出务实的建议

只返回播报文本，不要加引号、前缀或后缀说明。"""

    USER_PROMPT = '\n\n'.join(context_parts) + '\n\n请根据以上信息生成播报文本：'

    headers = {
        'Authorization': f'Bearer {settings.deepseek_api_key}',
        'Content-Type': 'application/json',
    }

    payload = {
        'model': 'deepseek-chat',
        'messages': [
            {'role': 'system', 'content': SYSTEM_PROMPT},
            {'role': 'user', 'content': USER_PROMPT},
        ],
        'max_tokens': 512,
        'temperature': 0.7,
    }

    try:
        with httpx.Client(timeout=60.0) as client:
            resp = client.post(DEEPSEEK_API_URL, headers=headers, json=payload)

        logger.info(f'[Synthesis] DeepSeek HTTP状态码: {resp.status_code}')
        logger.info(f'[Synthesis] 原始响应: {resp.text[:600]}')

        resp.raise_for_status()
        result: dict = resp.json()

        content = result.get('choices', [{}])[0].get('message', {}).get('content', '').strip()

        if not content:
            logger.warning(f'[Synthesis] DeepSeek 返回内容为空，raw_response: {result}')

        synthesis = SynthesisResult(
            text=content,
            raw_response=result,
            raw=content,
            file_id=file_id,
        )

        storage_dir = _ensure_storage_dir('synthesis')
        output_file = storage_dir / f'{file_id}.json'
        output_file.write_text(
            json.dumps(asdict(synthesis), ensure_ascii=False, indent=2),
            encoding='utf-8'
        )
        logger.info(f'[Synthesis] 生成完成: {content[:100]}...')
        logger.info(f'[Synthesis] 结果已保存: {output_file}')

        return synthesis

    except httpx.HTTPStatusError as e:
        logger.error(f'[Synthesis] HTTP错误: {e.response.status_code} - {e.response.text[:300]}')
        raise RuntimeError(f'DeepSeek 合成API调用失败({e.response.status_code}): {e.response.text[:200]}')
    except Exception as e:
        logger.exception('[Synthesis] 生成推荐文本异常')
        raise RuntimeError(f'DeepSeek 合成API调用异常: {e}')
