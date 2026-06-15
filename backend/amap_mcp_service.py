import json
import logging
import os
import time
import uuid
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any

import httpx

from config import settings

logger = logging.getLogger(__name__)

MCP_HTTP_GEOCODE_URL = 'https://restapi.amap.com/v3/geocode/geo'


@dataclass
class GeoLocation:
    lng: float
    lat: float
    formatted_address: str
    level: str
    raw: dict


@dataclass
class RouteInfo:
    distance_km: float
    duration_minutes: float
    strategy: str  # driving, transit, walking
    polyline: list[list[float]] | None  # [[lng, lat], ...]
    raw: dict


@dataclass
class McpCallRecord:
    request_id: str
    mcp_url_host: str
    mcp_enabled: bool
    started_at: str
    finished_at: str | None
    steps: list[dict]
    selected_tools: list[str]
    normalized_result: dict
    fallback_used: bool
    fallback_reason: str | None
    final_locations: dict


def _ensure_storage_dir(sub_dir: str) -> Path:
    path = Path(settings.storage_path) / sub_dir
    path.mkdir(parents=True, exist_ok=True)
    return path


def _mask_key(key: str) -> str:
    if not key or len(key) < 8:
        return '***'
    return key[:4] + '***' + key[-4:]


def _build_mcp_url() -> str:
    if settings.amap_mcp_url:
        return settings.amap_mcp_url
    if settings.amap_maps_api_key:
        return f'https://mcp.amap.com/mcp?key={settings.amap_maps_api_key}'
    raise ValueError('高德 MCP URL 和 Maps API Key 均未配置，请检查 .env')


async def geo_code_via_mcp(
    address: str,
    city: str | None = None,
    request_id: str | None = None,
    record: McpCallRecord | None = None,
) -> tuple[GeoLocation | None, McpCallRecord]:
    request_id = request_id or uuid.uuid4().hex
    mcp_enabled = settings.amap_mcp_enabled

    if record is None:
        record = McpCallRecord(
            request_id=request_id,
            mcp_url_host='https://mcp.amap.com/mcp',
            mcp_enabled=mcp_enabled,
            started_at=time.strftime('%Y-%m-%dT%H:%M:%S'),
            finished_at=None,
            steps=[],
            selected_tools=[],
            normalized_result={},
            fallback_used=False,
            fallback_reason=None,
            final_locations={},
        )

    mcp_url = _build_mcp_url()
    record.mcp_url_host = mcp_url.split('?')[0]

    logger.info(f'[高德MCP] request_id={request_id}, 地址={address}, 城市={city or "未指定"}')
    logger.info(f'[高德MCP] MCP启用={mcp_enabled}, URL主机={record.mcp_url_host}')

    if not mcp_enabled:
        logger.info('[高德MCP] MCP未启用，直接走REST回退')
        result, record = await _geo_code_rest(address, city, request_id, record)
        record.finished_at = time.strftime('%Y-%m-%dT%H:%M:%S')
        return result, record

    init_step = {'name': 'initialize', 'success': False, 'error': None, 'raw_preview': {}}
    list_step = {'name': 'list_tools', 'success': False, 'error': None, 'tools': [], 'raw_preview': {}}
    record.steps.extend([init_step, list_step])

    mcp_headers = {
        'Accept': 'application/json, text/event-stream',
        'Content-Type': 'application/json',
    }
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            # initialize
            init_payload = {
                'jsonrpc': '2.0',
                'id': 1,
                'method': 'initialize',
                'params': {
                    'protocolVersion': '2024-11-05',
                    'capabilities': {},
                    'clientInfo': {'name': 'audio-helper-backend', 'version': '1.0.0'},
                }
            }
            init_resp = await client.post(mcp_url, json=init_payload, headers=mcp_headers)
            init_data = init_resp.json()
            init_step['success'] = True
            init_step['raw_preview'] = {'serverInfo': str(init_data)[:200]}
            logger.info(f'[高德MCP] initialize成功: {str(init_data)[:150]}')

            # list_tools
            list_payload = {
                'jsonrpc': '2.0',
                'id': 2,
                'method': 'tools/list',
            }
            list_resp = await client.post(mcp_url, json=list_payload, headers=mcp_headers)
            list_data = list_resp.json()
            list_step['success'] = True
            raw_tools = list_data.get('result', {}).get('tools', [])
            tool_names = [t.get('name', '') for t in raw_tools]
            list_step['tools'] = tool_names
            list_step['raw_preview'] = {'tool_count': len(raw_tools), 'names': tool_names}
            record.selected_tools = tool_names
            logger.info(f'[高德MCP] 可用工具: {tool_names}')

            if 'maps_geo' not in tool_names:
                logger.warning(f'[高德MCP] maps_geo工具不可用({tool_names})，尝试REST回退')
                list_step['error'] = 'maps_geo not found in tools'
                record.fallback_used = True
                record.fallback_reason = 'maps_geo not available in MCP tools'
                result, record = await _geo_code_rest(address, city, request_id, record)
                record.finished_at = time.strftime('%Y-%m-%dT%H:%M:%S')
                return result, record

            # call_tool
            call_step = {
                'name': 'call_tool',
                'tool': 'maps_geo',
                'arguments': {'address': address},
                'arguments_preview': {'address': address, 'city': city},
                'success': False,
                'raw_preview': {},
                'error': None,
            }
            record.steps.append(call_step)

            call_payload = {
                'jsonrpc': '2.0',
                'id': 3,
                'method': 'tools/call',
                'params': {
                    'name': 'maps_geo',
                    'arguments': {'address': address}
                }
            }
            call_resp = await client.post(mcp_url, json=call_payload, headers=mcp_headers)
            call_data = call_resp.json()
            call_raw = json.dumps(call_data, ensure_ascii=False)[:500]
            call_step['raw_preview'] = {'response_preview': call_raw}
            logger.info(f'[高德MCP] call_tool响应: {call_raw}')

            location = _parse_geo_response(call_data, 'mcp')
            call_step['success'] = location is not None

            if location:
                logger.info(f'[高德MCP] 地理编码成功: {location.formatted_address} ({location.lng}, {location.lat})')
                call_step['normalized_result'] = asdict(location)
            else:
                logger.warning(f'[高德MCP] MCP解析结果为空，尝试REST回退')
                record.fallback_used = True
                record.fallback_reason = 'MCP call succeeded but geo result is empty'
                location, record = await _geo_code_rest(address, city, request_id, record)

            record.finished_at = time.strftime('%Y-%m-%dT%H:%M:%S')
            return location, record

    except Exception as e:
        logger.error(f'[高德MCP] MCP调用异常: {e}，尝试REST回退')
        err_step = {
            'name': 'call_tool',
            'tool': 'maps_geo',
            'success': False,
            'error': str(e),
            'raw_preview': {},
        }
        record.steps.append(err_step)
        record.fallback_used = True
        record.fallback_reason = f'MCP exception: {e}'
        result, record = await _geo_code_rest(address, city, request_id, record)
        record.finished_at = time.strftime('%Y-%m-%dT%H:%M:%S')
        return result, record


async def _geo_code_rest(
    address: str,
    city: str | None,
    request_id: str,
    record: McpCallRecord,
) -> tuple[GeoLocation | None, McpCallRecord]:
    rest_key = settings.amap_web_service_key or settings.amap_maps_api_key
    if not rest_key:
        logger.error('[高德MCP] REST回退需要 Key，但 AMAP_WEB_SERVICE_KEY 和 AMAP_MAPS_API_KEY 均未配置')
        record.fallback_reason = (record.fallback_reason or '') + ' | REST fallback failed: no API key configured'
        return None, record

    params = {
        'key': rest_key,
        'address': address,
    }
    if city:
        params['city'] = city

    logger.info(f'[高德MCP] 尝试REST地理编码: {address}')
    masked_key = rest_key[:4] + '***' + rest_key[-4:] if len(rest_key) >= 8 else '***'

    rest_step = {
        'name': 'rest_fallback',
        'url': 'https://restapi.amap.com/v3/geocode/geo',
        'params_masked': {**params, 'key': masked_key},
        'success': False,
        'raw_preview': {},
        'error': None,
    }
    record.steps.append(rest_step)

    try:
        with httpx.Client(timeout=15.0) as client:
            resp = client.get(MCP_HTTP_GEOCODE_URL, params=params)

        resp_data = resp.json()
        rest_step['raw_preview'] = {'status': resp_data.get('status'), 'info': resp_data.get('info'), 'count': resp_data.get('count')}
        logger.info(f'[高德MCP] REST响应: status={resp_data.get("status")}, count={resp_data.get("count")}')

        location = _parse_geo_response(resp_data, 'rest')
        rest_step['success'] = location is not None

        if location:
            logger.info(f'[高德MCP] REST地理编码成功: {location.formatted_address} ({location.lng}, {location.lat})')
            rest_step['normalized_result'] = asdict(location)
            record.normalized_result = asdict(location)
        else:
            logger.error(f'[高德MCP] REST地理编码失败: {resp_data}')

        return location, record

    except Exception as e:
        logger.exception('[高德MCP] REST回退异常')
        rest_step['error'] = str(e)
        return None, record


def _parse_geo_response(data: dict, source: str) -> GeoLocation | None:
    if source == 'mcp':
        results = data.get('result', {}).get('results', [])
        if not results:
            return None
        first = results[0]
        loc = first.get('location', '')
        if not loc:
            return None
        parts = loc.split(',')
        if len(parts) != 2:
            return None
        return GeoLocation(
            lng=float(parts[0]),
            lat=float(parts[1]),
            formatted_address=first.get('formatted_address', ''),
            level=first.get('level', ''),
            raw=data,
        )
    elif source == 'rest':
        status = data.get('status')
        if status != '1':
            return None
        geocodes = data.get('geocodes', [])
        if not geocodes:
            return None
        first = geocodes[0]
        loc = first.get('location', '')
        if not loc:
            return None
        parts = loc.split(',')
        if len(parts) != 2:
            return None
        return GeoLocation(
            lng=float(parts[0]),
            lat=float(parts[1]),
            formatted_address=first.get('formatted_address', ''),
            level=first.get('level', ''),
            raw=data,
        )
    return None


def save_mcp_record(record: McpCallRecord, file_id: str) -> Path:
    storage_dir = _ensure_storage_dir('mcp')
    output_file = storage_dir / f'{file_id}_mcp.json'
    output_file.write_text(
        json.dumps(asdict(record), ensure_ascii=False, indent=2),
        encoding='utf-8'
    )
    logger.info(f'[高德MCP] 调用链记录已保存: {output_file}')
    return output_file


def _haversine(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """计算两点间球面距离（公里）"""
    import math
    R = 6371
    dlat = math.radians(lat2 - lat1)
    dlng = math.radians(lng2 - lng1)
    a = math.sin(dlat / 2) ** 2 + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(dlng / 2) ** 2
    return R * 2 * math.asin(math.sqrt(a))


async def calculate_route_via_mcp(
    origin_lng: float,
    origin_lat: float,
    dest_lng: float,
    dest_lat: float,
    strategy: str = 'driving',  # driving, transit, walking
    request_id: str | None = None,
    record: McpCallRecord | None = None,
) -> tuple[RouteInfo | None, McpCallRecord]:
    """通过高德 MCP 计算两地之间的路线"""
    request_id = request_id or uuid.uuid4().hex
    mcp_enabled = settings.amap_mcp_enabled

    if record is None:
        record = McpCallRecord(
            request_id=request_id,
            mcp_url_host='https://mcp.amap.com/mcp',
            mcp_enabled=mcp_enabled,
            started_at=time.strftime('%Y-%m-%dT%H:%M:%S'),
            finished_at=None,
            steps=[],
            selected_tools=[],
            normalized_result={},
            fallback_used=False,
            fallback_reason=None,
            final_locations={},
        )

    mcp_url = _build_mcp_url()
    record.mcp_url_host = mcp_url.split('?')[0]

    logger.info(f'[高德MCP-Route] 计算路线: ({origin_lng},{origin_lat}) -> ({dest_lng},{dest_lat}), 策略={strategy}')

    if not mcp_enabled:
        logger.info('[高德MCP-Route] MCP未启用，直接走REST回退')
        result, record = await _route_rest(origin_lng, origin_lat, dest_lng, dest_lat, strategy, request_id, record)
        record.finished_at = time.strftime('%Y-%m-%dT%H:%M:%S')
        return result, record

    mcp_headers = {
        'Accept': 'application/json, text/event-stream',
        'Content-Type': 'application/json',
    }

    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            # initialize (may already be done, safe to call again)
            init_payload = {
                'jsonrpc': '2.0',
                'id': 1,
                'method': 'initialize',
                'params': {
                    'protocolVersion': '2024-11-05',
                    'capabilities': {},
                    'clientInfo': {'name': 'audio-helper-backend', 'version': '1.0.0'},
                }
            }
            init_resp = await client.post(mcp_url, json=init_payload, headers=mcp_headers)
            init_data = init_resp.json()
            logger.info(f'[高德MCP-Route] initialize: {str(init_data)[:150]}')

            # list_tools
            list_payload = {
                'jsonrpc': '2.0',
                'id': 2,
                'method': 'tools/list',
            }
            list_resp = await client.post(mcp_url, json=list_payload, headers=mcp_headers)
            list_data = list_resp.json()
            tool_names = [t.get('name', '') for t in list_data.get('result', {}).get('tools', [])]
            logger.info(f'[高德MCP-Route] 可用工具: {tool_names}')

            # 选择路线工具
            tool_name = None
            if strategy == 'driving' and 'maps_direction_driving' in tool_names:
                tool_name = 'maps_direction_driving'
            elif strategy == 'transit' and 'maps_direction_transit_integrated' in tool_names:
                tool_name = 'maps_direction_transit_integrated'
            elif 'maps_direction_driving' in tool_names:
                tool_name = 'maps_direction_driving'

            if not tool_name:
                logger.warning(f'[高德MCP-Route] 未找到路线工具，工具列表: {tool_names}')
                record.fallback_used = True
                record.fallback_reason = 'No route tool available in MCP tools'
                result, record = await _route_rest(origin_lng, origin_lat, dest_lng, dest_lat, strategy, request_id, record)
                record.finished_at = time.strftime('%Y-%m-%dT%H:%M:%S')
                return result, record

            call_step = {
                'name': 'call_tool',
                'tool': tool_name,
                'arguments': {
                    'origin': f'{origin_lng},{origin_lat}',
                    'destination': f'{dest_lng},{dest_lat}',
                },
                'success': False,
                'raw_preview': {},
                'error': None,
            }
            record.steps.append(call_step)

            call_payload = {
                'jsonrpc': '2.0',
                'id': 3,
                'method': 'tools/call',
                'params': {
                    'name': tool_name,
                    'arguments': {
                        'origin': f'{origin_lng},{origin_lat}',
                        'destination': f'{dest_lng},{dest_lat}',
                    }
                }
            }
            call_resp = await client.post(mcp_url, json=call_payload, headers=mcp_headers)
            call_data = call_resp.json()
            call_raw = json.dumps(call_data, ensure_ascii=False)[:800]
            call_step['raw_preview'] = {'response_preview': call_raw}
            logger.info(f'[高德MCP-Route] call_tool响应: {call_raw}')

            route = _parse_route_response(call_data, tool_name)
            call_step['success'] = route is not None

            if route:
                logger.info(f'[高德MCP-Route] 路线计算成功: {route.distance_km:.1f}km, {route.duration_minutes:.0f}分钟')
                call_step['normalized_result'] = asdict(route)
            else:
                logger.warning('[高德MCP-Route] MCP解析结果为空，尝试REST回退')
                record.fallback_used = True
                record.fallback_reason = 'MCP route result is empty'
                route, record = await _route_rest(origin_lng, origin_lat, dest_lng, dest_lat, strategy, request_id, record)

            record.finished_at = time.strftime('%Y-%m-%dT%H:%M:%S')
            return route, record

    except Exception as e:
        logger.error(f'[高德MCP-Route] MCP调用异常: {e}，尝试REST回退')
        record.fallback_used = True
        record.fallback_reason = f'MCP exception: {e}'
        result, record = await _route_rest(origin_lng, origin_lat, dest_lng, dest_lat, strategy, request_id, record)
        record.finished_at = time.strftime('%Y-%m-%dT%H:%M:%S')
        return result, record


async def _route_rest(
    origin_lng: float,
    origin_lat: float,
    dest_lng: float,
    dest_lat: float,
    strategy: str,
    request_id: str,
    record: McpCallRecord,
) -> tuple[RouteInfo | None, McpCallRecord]:
    """通过高德 REST API 计算路线（回退方案）"""
    rest_key = settings.amap_web_service_key or settings.amap_maps_api_key
    if not rest_key:
        logger.error('[高德MCP-Route] REST回退需要 Key，但 AMAP_WEB_SERVICE_KEY 和 AMAP_MAPS_API_KEY 均未配置')
        record.fallback_reason = (record.fallback_reason or '') + ' | REST fallback failed: no API key'
        return None, record

    # 估算球面距离作为 fallback
    distance_km = _haversine(origin_lat, origin_lng, dest_lat, dest_lng)
    # 估算驾车时间（假设平均速度30km/h）
    duration_min = distance_km / 30 * 60

    rest_step = {
        'name': 'route_rest_fallback',
        'strategy': strategy,
        'success': True,
        'fallback': True,
        'note': '基于球面距离估算，非真实路线',
        'raw_preview': {},
    }
    record.steps.append(rest_step)

    route = RouteInfo(
        distance_km=distance_km,
        duration_minutes=duration_min,
        strategy=strategy,
        polyline=None,
        raw={'fallback': True, 'note': 'Haversine estimation'},
    )

    logger.info(f'[高德MCP-Route] REST回退-估算距离: {distance_km:.1f}km, 时间约: {duration_min:.0f}分钟')
    return route, record


def _parse_route_response(data: dict, tool_name: str) -> RouteInfo | None:
    """解析高德MCP路线响应"""
    try:
        result = data.get('result', {})
        if tool_name == 'maps_direction_driving':
            routes = result.get('routes', [])
            if not routes:
                return None
            route = routes[0]
            distance = route.get('distance', 0)  # 米
            duration = route.get('duration', 0)  # 秒
            strategy = route.get('strategy', 'driving')
            # 尝试获取polyline
            steps = route.get('steps', [])
            polyline = []
            for step in steps:
                road = step.get('road_name', '')
                # 高德返回的路线通常有geometry
                if step.get('polyline'):
                    for coord in step.get('polyline', []):
                        if isinstance(coord, list) and len(coord) >= 2:
                            polyline.append(coord[:2])
            return RouteInfo(
                distance_km=distance / 1000,
                duration_minutes=duration / 60,
                strategy=strategy,
                polyline=polyline if polyline else None,
                raw=data,
            )
        elif tool_name == 'maps_direction_transit_integrated':
            routes = result.get('routes', [])
            if not routes:
                return None
            route = routes[0]
            distance = route.get('distance', 0)
            duration = route.get('duration', 0)
            return RouteInfo(
                distance_km=distance / 1000,
                duration_minutes=duration / 60,
                strategy='transit',
                polyline=None,
                raw=data,
            )
        return None
    except Exception as e:
        logger.warning(f'[高德MCP-Route] 解析路线响应异常: {e}')
        return None


def save_route_record(record: McpCallRecord, file_id: str) -> Path:
    """保存路线计算记录"""
    storage_dir = _ensure_storage_dir('mcp')
    output_file = storage_dir / f'{file_id}_route_mcp.json'
    output_file.write_text(
        json.dumps(asdict(record), ensure_ascii=False, indent=2),
        encoding='utf-8'
    )
    logger.info(f'[高德MCP-Route] 路线记录已保存: {output_file}')
    return output_file
