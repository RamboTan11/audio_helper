import asyncio
import json
import logging
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI, UploadFile, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, FileResponse
from fastapi.staticfiles import StaticFiles
import uvicorn

from config import settings
from asr_service import recognize_audio
from deepseek_service import extract_addresses, AddressExtractionResult
from amap_mcp_service import geo_code_via_mcp, save_mcp_record, GeoLocation, calculate_route_via_mcp, save_route_record, RouteInfo
from synthesis_service import synthesize_recommendation, SynthesisResult
from tts_service import synthesize_speech, TtsResult

logger = logging.getLogger(__name__)

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
)

_executor = ThreadPoolExecutor(max_workers=4)


def ensure_storage_dir(sub_dir: str = '') -> Path:
    if sub_dir:
        storage_path = Path(settings.storage_path) / sub_dir
    else:
        storage_path = Path(settings.storage_path)
    storage_path.mkdir(parents=True, exist_ok=True)
    return storage_path


def startup_handler():
    for sub_dir in ('audio', 'asr', 'deepseek', 'mcp', 'synthesis', 'tts'):
        ensure_storage_dir(sub_dir)
    logger.info('=' * 50)
    logger.info('[启动] 存储目录初始化完成')
    logger.info('[启动] 高德MCP启用: %s', settings.amap_mcp_enabled)
    if settings.amap_mcp_url:
        logger.info('[启动] 高德MCP URL: %s', settings.amap_mcp_url.split('?')[0] + '?key=***')
    elif settings.amap_maps_api_key:
        logger.info('[启动] 高德MCP将使用 Maps API Key: %s***', settings.amap_maps_api_key[:4])
    if settings.amap_web_service_key:
        logger.info('[启动] 高德REST Web Service Key: %s***', settings.amap_web_service_key[:4])
    logger.info('=' * 50)


app = FastAPI(title='位置相遇推荐助手', version='1.1.0')

app.add_event_handler('startup', startup_handler)

# 挂载 Storage 目录为静态文件服务，支持前端访问 TTS 音频
storage_path = Path(settings.storage_path)
if storage_path.exists():
    app.mount('/storage', StaticFiles(directory=str(storage_path)), name='storage')
    logger.info(f'[启动] 静态文件服务: /storage -> {storage_path}')


@app.get('/')
def root():
    return {'message': '位置相遇推荐助手 API', 'version': '1.1.0'}


@app.get('/health')
def health_check():
    return {'status': 'ok'}


@app.get('/api/audio/{file_id}')
def get_audio(file_id: str):
    """获取 TTS 生成的音频文件"""
    tts_dir = Path(settings.storage_path) / 'tts'
    wav_file = tts_dir / f'{file_id}.wav'
    if wav_file.exists():
        return FileResponse(wav_file, media_type='audio/wav', filename=f'{file_id}.wav')
    raise HTTPException(status_code=404, detail='音频文件不存在')


@app.post('/api/audio')
async def upload_audio(audio: UploadFile):
    if not audio.filename:
        raise HTTPException(status_code=400, detail='未提供音频文件')

    allowed_extensions = {'webm', 'mp4', 'wav', 'm4a', 'ogg', 'mp3', 'aac', 'flac'}
    ext = audio.filename.rsplit('.', 1)[-1].lower() if '.' in audio.filename else ''
    if ext not in allowed_extensions:
        raise HTTPException(
            status_code=400,
            detail=f'不支持的文件格式: .{ext}，仅支持: {", ".join(allowed_extensions)}'
        )

    file_id = uuid.uuid4().hex
    safe_filename = f'{file_id}.{ext}'
    audio_dir = ensure_storage_dir('audio')
    file_path = audio_dir / safe_filename

    with open(file_path, 'wb') as f:
        content = await audio.read()
        f.write(content)

    logger.info(f'[API] 收到音频文件: {safe_filename}')

    # ── 第1步：ASR 语音识别 ──
    logger.info('[步骤1] 开始 ASR 语音识别...')
    try:
        loop = asyncio.get_running_loop()
        asr_result = await loop.run_in_executor(
            _executor, recognize_audio, str(file_path), file_id
        )
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        logger.exception('[步骤1] ASR 识别异常')
        raise HTTPException(status_code=502, detail=f'ASR 识别失败: {e}')

    logger.info(f'[步骤1] ASR 完成: "{asr_result.text[:50]}..." (语言={asr_result.language})')

    # ── 第2步：DeepSeek 地址提取 ──
    logger.info('[步骤2] 开始 DeepSeek 地址提取...')
    deepseek_result: AddressExtractionResult | None = None
    synthesis_result: SynthesisResult | None = None
    tts_result: TtsResult | None = None

    try:
        loop = asyncio.get_running_loop()
        deepseek_result = await loop.run_in_executor(
            _executor, extract_addresses, asr_result.text, file_id
        )
    except Exception as e:
        logger.warning(f'[步骤2] DeepSeek 地址提取失败: {e}，跳过地址解析')

    location_1: GeoLocation | None = None
    location_2: GeoLocation | None = None
    route_info: RouteInfo | None = None
    step_errors: dict[str, str] = {}  # 记录各步骤错误信息

    if deepseek_result and (deepseek_result.address_1 or deepseek_result.address_2):
        logger.info(f'[步骤2] DeepSeek 提取结果: address_1={deepseek_result.address_1}, address_2={deepseek_result.address_2}')

        # ── 第3步：高德 MCP 地理编码（地址1）──
        if deepseek_result.address_1:
            logger.info(f'[步骤3] 高德地理编码 - 地址1: {deepseek_result.address_1}')
            try:
                location_1, mcp_record = await geo_code_via_mcp(
                    deepseek_result.address_1,
                    city=settings.amap_geocode_default_city or None,
                    request_id=file_id,
                )
                save_mcp_record(mcp_record, f'{file_id}_addr1')
                logger.info(
                    f'[步骤3] 地址1编码结果: {location_1.formatted_address if location_1 else "失败"} '
                    f'坐标=({location_1.lng}, {location_1.lat})'
                )
            except Exception as e:
                logger.warning(f'[步骤3] 地址1地理编码异常: {e}')
                step_errors['geocoding'] = f'地址1地理编码失败: {str(e)}'

        # ── 第4步：高德 MCP 地理编码（地址2）──
        if deepseek_result.address_2:
            logger.info(f'[步骤4] 高德地理编码 - 地址2: {deepseek_result.address_2}')
            try:
                location_2, mcp_record = await geo_code_via_mcp(
                    deepseek_result.address_2,
                    city=settings.amap_geocode_default_city or None,
                    request_id=f'{file_id}_b',
                )
                save_mcp_record(mcp_record, f'{file_id}_addr2')
                logger.info(
                    f'[步骤4] 地址2编码结果: {location_2.formatted_address if location_2 else "失败"} '
                    f'坐标=({location_2.lng}, {location_2.lat})'
                )
            except Exception as e:
                logger.warning(f'[步骤4] 地址2地理编码异常: {e}')
                if 'geocoding' not in step_errors:
                    step_errors['geocoding'] = f'地址2地理编码失败: {str(e)}'
                else:
                    step_errors['geocoding'] = '地理编码失败'

        # ── 第5步：高德 MCP 路线计算（相遇地点推荐）──
        if location_1 and location_2:
            logger.info('[步骤5] 高德路线计算 - 寻找相遇地点...')
            try:
                route_info, route_record = await calculate_route_via_mcp(
                    origin_lng=location_1.lng,
                    origin_lat=location_1.lat,
                    dest_lng=location_2.lng,
                    dest_lat=location_2.lat,
                    strategy='driving',
                    request_id=f'{file_id}_route',
                )
                save_route_record(route_record, f'{file_id}_route')
                if route_info:
                    logger.info(
                        f'[步骤5] 路线计算结果: 距离={route_info.distance_km:.1f}km, '
                        f'时间约={route_info.duration_minutes:.0f}分钟'
                    )
                else:
                    step_errors['route'] = '路线计算未返回有效结果'
            except Exception as e:
                logger.warning(f'[步骤5] 路线计算异常: {e}')
                step_errors['route'] = f'路线计算失败: {str(e)}'
    else:
        logger.info('[步骤2] DeepSeek 未提取到有效地址，跳过高德编码')
        step_errors['deepseek'] = '无法提取有效地址，请重新录音并描述清楚位置'

    # ── 第6步：DeepSeek 整合推荐文本（基于高德路线结果）──
    synthesis_text: str | None = None
    if deepseek_result and (location_1 or location_2):
        logger.info('[步骤6] 开始生成推荐文本...')
        try:
            synthesis_result = await loop.run_in_executor(
                _executor,
                synthesize_recommendation,
                asr_result.text,
                deepseek_result.address_1,
                deepseek_result.address_2,
                location_1.lng if location_1 else None,
                location_1.lat if location_1 else None,
                location_1.formatted_address if location_1 else None,
                location_2.lng if location_2 else None,
                location_2.lat if location_2 else None,
                location_2.formatted_address if location_2 else None,
                route_info.distance_km if route_info else None,
                route_info.duration_minutes if route_info else None,
                route_info.strategy if route_info else None,
                file_id,
            )
            synthesis_text = synthesis_result.text
            logger.info(f'[步骤6] 推荐文本: "{synthesis_text[:80]}..."')
        except Exception as e:
            logger.warning(f'[步骤6] 推荐文本生成失败: {e}')
            step_errors['synthesis'] = f'推荐生成失败: {str(e)}'

    # ── 第7步：TTS 语音合成 ──
    if synthesis_text:
        logger.info('[步骤7] 开始 TTS 语音合成...')
        try:
            tts_result = await loop.run_in_executor(
                _executor, synthesize_speech, synthesis_text, file_id
            )
            logger.info(f'[步骤7] TTS 完成: {tts_result.audio_path}')
        except Exception as e:
            logger.warning(f'[步骤7] TTS 合成失败: {e}')
            step_errors['tts'] = f'语音合成失败: {str(e)}'

    # ── 汇总返回 ──
    response_data = {
        'success': True,
        'message': '音频处理完成',
        'file_id': file_id,
        'audio_filename': safe_filename,
        'audio_path': str(file_path),
        'step_errors': step_errors,  # 各步骤错误信息
        'asr': {
            'text': asr_result.text,
            'language': asr_result.language,
            'emotion': asr_result.emotion,
            'seconds': asr_result.seconds,
            'result_path': str(Path(settings.storage_path) / 'asr' / f'{file_id}.json'),
        },
    }

    if deepseek_result:
        response_data['deepseek'] = {
            'address_1': deepseek_result.address_1,
            'address_2': deepseek_result.address_2,
            'reason': deepseek_result.reason,
            'result_path': str(Path(settings.storage_path) / 'deepseek' / f'{file_id}.json'),
        }

    if route_info:
        response_data['route'] = {
            'distance_km': round(route_info.distance_km, 1),
            'duration_minutes': round(route_info.duration_minutes, 0),
            'strategy': route_info.strategy,
        }

    if synthesis_result:
        response_data['synthesis'] = {
            'text': synthesis_result.text,
            'result_path': str(Path(settings.storage_path) / 'synthesis' / f'{file_id}.json'),
        }

    if tts_result:
        response_data['tts'] = {
            'audio_path': tts_result.audio_path,
            'duration_seconds': tts_result.duration_seconds,
            'result_path': str(Path(settings.storage_path) / 'tts' / f'{file_id}_meta.json'),
        }

    if location_1 or location_2:
        locations = {}
        if location_1:
            locations['address_1'] = {
                'address': deepseek_result.address_1 if deepseek_result else None,
                'formatted_address': location_1.formatted_address,
                'lng': location_1.lng,
                'lat': location_1.lat,
                'level': location_1.level,
            }
        if location_2:
            locations['address_2'] = {
                'address': deepseek_result.address_2 if deepseek_result else None,
                'formatted_address': location_2.formatted_address,
                'lng': location_2.lng,
                'lat': location_2.lat,
                'level': location_2.level,
            }
        response_data['geocoding'] = locations

    logger.info(f'[API] 请求完成，file_id={file_id}')
    return JSONResponse(response_data)


if __name__ == '__main__':
    uvicorn.run(
        'main:app',
        host=settings.host,
        port=settings.port,
        reload=True
    )
