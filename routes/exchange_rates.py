"""汇率接口。"""
import json
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from flask import Blueprint, current_app, request

from utils.api_response import APIResponse


exchange_rates_bp = Blueprint('exchange_rates', __name__)

SUPPORTED_CURRENCIES = (
    'USD', 'EUR', 'JPY', 'GBP', 'HKD', 'AUD', 'CAD',
    'SGD', 'CHF', 'KRW', 'THB', 'MYR',
)

# 内存缓存：汇率一天一更，缓存 1 小时可显著减少外部请求与页面等待
_CACHE_TTL_SECONDS = 3600
_rate_cache = {}
_rate_cache_lock = threading.Lock()


def _cache_key(base, to_currencies):
    return f"{base}|{','.join(sorted(to_currencies))}"


def _get_cached(base, to_currencies):
    """返回未过期的缓存数据（如果有）。"""
    with _rate_cache_lock:
        cached = _rate_cache.get(_cache_key(base, to_currencies))
    if cached and time.time() - cached['fetched_at'] < _CACHE_TTL_SECONDS:
        return cached['data']
    return None


def _get_stale(base, to_currencies):
    """返回已过期但可兜底的缓存数据（如果有）。"""
    with _rate_cache_lock:
        cached = _rate_cache.get(_cache_key(base, to_currencies))
    return cached['data'] if cached else None


def _store_cache(base, to_currencies, data):
    with _rate_cache_lock:
        _rate_cache[_cache_key(base, to_currencies)] = {
            'fetched_at': time.time(),
            'data': data,
        }


@exchange_rates_bp.route('/exchange-rates/latest', methods=['GET'])
def latest_exchange_rates():
    """从免账号公开接口拉取最新汇率。"""
    base = request.args.get('base', 'CNY').upper()
    symbols = request.args.get('symbols')
    to_currencies = [
        item.strip().upper()
        for item in (symbols.split(',') if symbols else SUPPORTED_CURRENCIES)
        if item.strip().upper() != base
    ]
    api_base_url = current_app.config.get('EXCHANGE_RATE_API_BASE_URL')

    # 命中缓存直接返回
    cached_data = _get_cached(base, to_currencies)
    if cached_data is not None:
        return APIResponse.success(dict(cached_data, cached=True), message='实时汇率已加载')

    url = f'{api_base_url.rstrip("/")}/v6/latest/{base}'
    req = Request(
        url,
        headers={
            'Accept': 'application/json',
            'User-Agent': 'inventory-exchange-rate/1.0',
        },
    )

    try:
        with urlopen(req, timeout=10) as response:
            payload = json.loads(response.read().decode('utf-8'))
    except HTTPError as exc:
        current_app.logger.warning('汇率接口 HTTP 错误: %s', exc.code)
        stale = _get_stale(base, to_currencies)
        if stale is not None:
            return APIResponse.success(dict(stale, cached=True), message='使用上次缓存的汇率')
        return APIResponse.error(
            message='实时汇率接口请求失败',
            code=502,
            error_code='EXCHANGE_RATE_API_HTTP_ERROR',
            details={'status': exc.code},
        )
    except (URLError, TimeoutError, json.JSONDecodeError) as exc:
        current_app.logger.warning('汇率接口不可用: %s', exc)
        stale = _get_stale(base, to_currencies)
        if stale is not None:
            return APIResponse.success(dict(stale, cached=True), message='使用上次缓存的汇率')
        return APIResponse.error(
            message='实时汇率接口暂时不可用',
            code=502,
            error_code='EXCHANGE_RATE_API_UNAVAILABLE',
        )

    if payload.get('result') and payload.get('result') != 'success':
        return APIResponse.error(
            message='实时汇率接口返回失败',
            code=502,
            error_code='EXCHANGE_RATE_API_FAILED',
            details={'result': payload.get('result')},
        )

    source_rates = payload.get('rates') or {}
    rates = {
        code: float(source_rates[code])
        for code in to_currencies
        if code in source_rates and source_rates[code] is not None
    }
    if not rates:
        return APIResponse.error(
            message='实时汇率响应为空',
            code=502,
            error_code='EXCHANGE_RATE_API_EMPTY_RATES',
        )

    result_data = {
        'base': base,
        'source': 'open.er-api.com',
        'timestamp': payload.get('time_last_update_unix'),
        'updated_at': payload.get('time_last_update_utc'),
        'rates': rates,
    }
    _store_cache(base, to_currencies, result_data)

    return APIResponse.success(result_data, message='实时汇率已加载')
