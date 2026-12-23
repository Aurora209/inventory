"""核心业务流测试：订单库存联动、生产计划、MRP 报表、BOM 展开。

conftest 使用 session 级 app 与独立临时数据库，测试间共享同一库，
因此每个用例都用 uuid 生成唯一 SKU 隔离数据，报表断言按 SKU 过滤。
"""
import json
import os
import uuid

import pytest


def _sku(prefix):
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


def _create_product(client, sku, name, quantity=0, price=0, unit='个'):
    resp = client.post('/api/products', json={
        'sku': sku, 'name': name, 'quantity': quantity, 'price': price, 'unit': unit,
    })
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()['data']['id']


def _quantity(client, product_id):
    return client.get(f'/api/products/{product_id}').get_json()['data']['quantity']


def _create_order(client, order_type, items, shipping_cost=0):
    resp = client.post('/api/orders', json={
        'order_type': order_type,
        'customer_supplier': '测试往来方',
        'order_date': '2026-12-22',
        'shipping_cost': shipping_cost,
        'items': items,
    })
    assert resp.status_code == 201, resp.get_json()
    return resp.get_json()['data']['id']


def _item(product_id, quantity, unit_price=10):
    return {'product_id': product_id, 'description': '测试商品',
            'quantity': quantity, 'unit_price': unit_price}


def _add_bom(client, product_id, material_id, quantity, unit='个'):
    resp = client.post('/api/bom', json={
        'product_id': product_id, 'material_id': material_id,
        'quantity_required': quantity, 'unit': unit,
    })
    assert resp.status_code in (200, 201), resp.get_json()


def _finished_with_materials(client):
    """成品 1 件 = 0.1 L 原料液（库存 ml）+ 1 个瓶子。"""
    fin = _create_product(client, _sku('FIN'), '成品', quantity=0, price=0)
    mat_ml_sku = _sku('MATML')
    mat_ml = _create_product(client, mat_ml_sku, '原料液', quantity=1000, price=0.02, unit='ml')
    mat_bottle_sku = _sku('MATB')
    mat_bottle = _create_product(client, mat_bottle_sku, '瓶子', quantity=50, price=1)
    _add_bom(client, fin, mat_ml, 0.1, unit='L')
    _add_bom(client, fin, mat_bottle, 1)
    return fin, mat_ml, mat_ml_sku, mat_bottle, mat_bottle_sku


def test_health(client):
    resp = client.get('/health')
    assert resp.status_code == 200
    assert resp.get_json()['status'] == 'healthy'


def test_purchase_order_complete_inbound_weighted_price(client):
    pid = _create_product(client, _sku('PUR'), '采购品', quantity=10, price=2)
    # 采购 10 件 @4，运费 20 按金额分摊后入库单价 6，
    # 移动加权价 = (10*2 + 10*6) / 20 = 4
    order_id = _create_order(client, 'purchase', [_item(pid, 10, unit_price=4)],
                             shipping_cost=20)
    resp = client.post(f'/api/orders/{order_id}/complete')
    assert resp.status_code == 200
    product = client.get(f'/api/products/{pid}').get_json()['data']
    assert product['quantity'] == 20
    assert product['price'] == pytest.approx(4.0)


def test_sales_order_oversell_rejected_and_rolled_back(client):
    pid = _create_product(client, _sku('SAL'), '销售品', quantity=5, price=10)
    # 同一产品两行 3+3=6 > 库存 5，合并校验后拒绝
    order_id = _create_order(client, 'sales', [_item(pid, 3), _item(pid, 3)])
    resp = client.post(f'/api/orders/{order_id}/complete')
    assert resp.status_code == 400
    assert '库存不足' in resp.get_json()['error']['message']
    assert _quantity(client, pid) == 5
    order = client.get(f'/api/orders/{order_id}').get_json()['data']
    assert order['status'] == 'pending'

    # 改为 5 件后可完成，库存归零
    resp = client.put(f'/api/orders/{order_id}', json={'items': [_item(pid, 5)]})
    assert resp.status_code == 200
    resp = client.post(f'/api/orders/{order_id}/complete')
    assert resp.status_code == 200
    assert _quantity(client, pid) == 0

    # 已完成订单改大到 6 件：回滚后库存 5 < 6，拒绝且保持原状
    resp = client.put(f'/api/orders/{order_id}', json={'items': [_item(pid, 6)]})
    assert resp.status_code == 400
    assert _quantity(client, pid) == 0
    order = client.get(f'/api/orders/{order_id}').get_json()['data']
    assert order['status'] == 'completed'
    assert order['items'][0]['quantity'] == 5


def test_production_delta_moves_inventory(client):
    fin, mat_ml, _, mat_bottle, _ = _finished_with_materials(client)
    resp = client.post('/api/production', json={
        'product_id': fin, 'quantity': 10, 'scheduled_date': '2026-12-23'})
    assert resp.status_code == 201
    plan_id = resp.get_json()['data']['id']

    resp = client.put(f'/api/production/{plan_id}',
                      json={'produced_quantity': 4, 'status': 'in_progress'})
    assert resp.status_code == 200
    assert (_quantity(client, mat_ml), _quantity(client, mat_bottle),
            _quantity(client, fin)) == (600, 46, 4)

    # 物料不足整次拒绝
    resp = client.put(f'/api/production/{plan_id}',
                      json={'quantity': 20, 'produced_quantity': 11, 'status': 'in_progress'})
    assert resp.status_code == 400
    assert '物料库存不足' in resp.get_json()['error']['message']
    assert (_quantity(client, mat_ml), _quantity(client, mat_bottle),
            _quantity(client, fin)) == (600, 46, 4)

    # 进度调减冲回
    resp = client.put(f'/api/production/{plan_id}',
                      json={'produced_quantity': 1, 'status': 'in_progress'})
    assert resp.status_code == 200
    assert (_quantity(client, mat_ml), _quantity(client, mat_bottle),
            _quantity(client, fin)) == (900, 49, 1)

    # 已生产的计划不能直接删除
    resp = client.delete(f'/api/production/{plan_id}')
    assert resp.status_code == 400

    # 直接标记完成视为全部生产完成（计划量仍为 10）
    resp = client.put(f'/api/production/{plan_id}', json={'status': 'completed'})
    assert resp.status_code == 200
    assert resp.get_json()['data']['produced_quantity'] == 10
    assert (_quantity(client, mat_ml), _quantity(client, mat_bottle),
            _quantity(client, fin)) == (0, 40, 10)


def test_material_requirements_follow_open_plans(client):
    fin, _, mat_ml_sku, _, mat_bottle_sku = _finished_with_materials(client)

    def rows_by_sku(path):
        rows = client.get(path).get_json()['data']
        return {row['物料SKU']: row for row in rows}

    # 无未完成计划时，本用例的物料不应出现在报表里
    assert mat_ml_sku not in rows_by_sku('/api/reports/material-requirements')

    resp = client.post('/api/production', json={
        'product_id': fin, 'quantity': 20, 'scheduled_date': '2026-12-23'})
    plan_id = resp.get_json()['data']['id']

    rows = rows_by_sku('/api/reports/material-requirements')
    assert rows[mat_ml_sku]['总需求数量'] == 2000
    assert rows[mat_ml_sku]['缺货数量'] == 1000
    assert rows[mat_ml_sku]['单位'] == 'ml'
    assert rows[mat_bottle_sku]['总需求数量'] == 20
    assert rows[mat_bottle_sku]['缺货数量'] == 0

    purchase = rows_by_sku('/api/reports/purchase-list')
    assert mat_bottle_sku not in purchase
    assert purchase[mat_ml_sku]['采购金额'] == pytest.approx(20.0)

    # 取消计划后需求消失
    resp = client.put(f'/api/production/{plan_id}', json={'status': 'cancelled'})
    assert resp.status_code == 200
    assert mat_ml_sku not in rows_by_sku('/api/reports/material-requirements')


def test_bom_diamond_expansion(client):
    # A 用 S×2 + B×1，B 用 S×3，S 用 M×10 => 每件 A 需 M 50
    a = _create_product(client, _sku('DIA'), 'A')
    b = _create_product(client, _sku('DIB'), 'B')
    s = _create_product(client, _sku('DIS'), 'S')
    m_sku = _sku('DIM')
    m = _create_product(client, m_sku, 'M', quantity=1000, price=1)
    _add_bom(client, a, s, 2)
    _add_bom(client, a, b, 1)
    _add_bom(client, b, s, 3)
    _add_bom(client, s, m, 10)

    from models.bom import BOM
    items = BOM.get_by_product_with_components(a)
    assert len(items) == 1
    assert items[0]['material_sku'] == m_sku
    assert items[0]['quantity_required'] == 50


def test_audit_events_recorded(client):
    client.get('/api/products')
    resp = client.get('/api/audit/events?per_page=5')
    assert resp.status_code == 200
    data = resp.get_json()['data']
    assert data['total'] >= 1
    assert data['events'][0]['event_type'] == 'api_access'


def test_exchange_rates_uses_cache(client, monkeypatch):
    import routes.exchange_rates as exchange_rates

    calls = {'count': 0}

    class FakeResponse:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            calls['count'] += 1
            return json.dumps({
                'result': 'success',
                'time_last_update_unix': 0,
                'time_last_update_utc': 'test',
                'rates': {'EUR': 0.9},
            }).encode('utf-8')

    monkeypatch.setattr(exchange_rates, 'urlopen',
                        lambda req, timeout=10: FakeResponse())
    exchange_rates._rate_cache.clear()

    resp = client.get('/api/exchange-rates/latest?base=USD&symbols=EUR')
    assert resp.status_code == 200
    assert resp.get_json()['data']['rates']['EUR'] == 0.9

    resp = client.get('/api/exchange-rates/latest?base=USD&symbols=EUR')
    assert resp.status_code == 200
    assert resp.get_json()['data'].get('cached') is True
    assert calls['count'] == 1


def test_docker_compose_volumes_match_image_data_dir():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    with open(os.path.join(root, 'docker-compose.yml'), encoding='utf-8') as f:
        compose = f.read()
    assert './data:/data' in compose
    assert './logs:/logs' in compose
    assert '/app/data' not in compose
    assert 'INVENTORY_DATA_DIR=/data' in compose


def test_css_bundle_single_request_and_gzip(client):
    resp = client.get('/static/assets/css/bundle.css?v=2026122201',
                      headers={'Accept-Encoding': 'gzip'})
    assert resp.status_code == 200
    assert resp.headers.get('Content-Encoding') == 'gzip'
    assert 'immutable' in (resp.headers.get('Cache-Control') or '')
    import gzip as gzip_module
    body = gzip_module.decompress(resp.data).decode('utf-8')
    assert '@import' not in body
    assert '.pagination-bar' in body
    # ETag 协商返回 304
    resp2 = client.get('/static/assets/css/bundle.css',
                       headers={'If-None-Match': resp.headers.get('ETag')})
    assert resp2.status_code == 304


def test_dashboard_summary_stock_counts(client):
    _create_product(client, _sku('ZERO'), '零库存品', quantity=0, price=1)
    low = _create_product(client, _sku('LOW'), '低库存品', quantity=1, price=1)
    resp = client.put(f'/api/products/{low}', json={'min_stock': 5})
    assert resp.status_code == 200
    summary = client.get('/api/dashboard').get_json()['data']['summary']
    assert summary['zero_stock_count'] >= 1
    assert summary['low_stock_only_count'] >= 1
    assert summary['low_stock_count'] >= summary['low_stock_only_count']


def test_product_options_full_list(client):
    pid = _create_product(client, _sku('OPT'), '选项品', quantity=3, price=2)
    resp = client.get('/api/products/options')
    assert resp.status_code == 200
    options = resp.get_json()['data']
    match = [o for o in options if o['id'] == pid]
    assert match and match[0]['quantity'] == 3 and 'description' not in match[0]


def test_inventory_check_rejects_negative(client):
    pid = _create_product(client, _sku('NEG'), '负数盘点品', quantity=5, price=1)
    resp = client.post('/api/inventory/check', json={'items': [
        {'product_id': pid, 'system_quantity': 5, 'actual_quantity': -1}]})
    assert resp.status_code == 400


def test_completed_plan_cannot_be_reopened(client):
    material = _create_product(client, _sku('MAT2'), '原料2', quantity=1000, price=0.1)
    finished = _create_product(client, _sku('FIN2'), '成品2', quantity=0, price=10)
    assert client.post('/api/bom', json={
        'product_id': finished, 'material_id': material, 'quantity_required': 10,
    }).status_code in (200, 201)
    plan = client.post('/api/production', json={
        'product_id': finished, 'quantity': 2, 'scheduled_date': '2026-12-23',
    }).get_json()['data']
    plan_id = plan['id'] if isinstance(plan, dict) else plan
    assert client.put(f'/api/production/{plan_id}',
                      json={'status': 'completed'}).status_code == 200
    resp = client.put(f'/api/production/{plan_id}',
                      json={'produced_quantity': 0, 'status': 'in_progress'})
    assert resp.status_code == 400


def test_bom_batch_create_atomic(client):
    fin = _create_product(client, _sku('BFIN'), '批量成品', quantity=0)
    mat_a = _create_product(client, _sku('BMATA'), '物料A', quantity=100)
    mat_b = _create_product(client, _sku('BMATB'), '物料B', quantity=100)

    # 正常批量创建
    resp = client.post('/api/bom/batch', json={
        'product_id': fin,
        'items': [
            {'material_id': mat_a, 'quantity_required': 2, 'unit': '个'},
            {'material_id': mat_b, 'quantity_required': 3, 'unit': '个'},
        ],
    })
    assert resp.status_code == 201, resp.get_json()
    assert resp.get_json()['data']['count'] == 2
    items = client.get(f'/api/bom?product_id={fin}').get_json()['data']['items']
    assert {i['material_id'] for i in items} == {mat_a, mat_b}

    # 第二项与已有 BOM 重复：整批回滚，第一项（新物料）也不能留下
    mat_c = _create_product(client, _sku('BMATC'), '物料C', quantity=100)
    resp = client.post('/api/bom/batch', json={
        'product_id': fin,
        'items': [
            {'material_id': mat_c, 'quantity_required': 1, 'unit': '个'},
            {'material_id': mat_a, 'quantity_required': 1, 'unit': '个'},
        ],
    })
    assert resp.status_code == 400
    items = client.get(f'/api/bom?product_id={fin}').get_json()['data']['items']
    assert {i['material_id'] for i in items} == {mat_a, mat_b}

    # 用量非正、批内重复、空 items 均拒绝
    for payload in (
        {'product_id': fin, 'items': [{'material_id': mat_c, 'quantity_required': 0}]},
        {'product_id': fin, 'items': [
            {'material_id': mat_c, 'quantity_required': 1},
            {'material_id': mat_c, 'quantity_required': 2}]},
        {'product_id': fin, 'items': []},
    ):
        resp = client.post('/api/bom/batch', json=payload)
        assert resp.status_code == 400, resp.get_json()


def test_database_export_import_roundtrip(client):
    """导出 .db 后改数据，再导入应恢复到导出时状态；非法文件被拒绝。"""
    import io
    pid = _create_product(client, _sku('DBX'), '导出测试品', quantity=7)

    resp = client.get('/api/database/export')
    assert resp.status_code == 200
    assert resp.data[:16] == b'SQLite format 3\x00'
    exported = resp.data

    # 导出后改库存，导入应回滚到 7
    client.put(f'/api/products/{pid}', json={'quantity': 99})
    assert _quantity(client, pid) == 99

    resp = client.post('/api/database/import',
                       data={'file': (io.BytesIO(exported), 'inventory.db')},
                       content_type='multipart/form-data')
    assert resp.status_code == 200, resp.get_json()
    assert _quantity(client, pid) == 7

    # 非数据库文件拒绝
    resp = client.post('/api/database/import',
                       data={'file': (io.BytesIO(b'not a db'), 'bad.db')},
                       content_type='multipart/form-data')
    assert resp.status_code == 400

    # 数据库管理页可达
    assert client.get('/pages/database.html').status_code == 200


def test_packing_update_does_not_touch_stock(client):
    """装箱配置专用接口：已完成销售单改每箱数量不影响库存。"""
    pid = _create_product(client, _sku('PK'), '装箱品', quantity=50)
    oid = _create_order(client, 'sales', [{'product_id': pid, 'description': '装箱品', 'quantity': 5, 'unit_price': 10}])
    client.post(f'/api/orders/{oid}/complete')
    assert _quantity(client, pid) == 45

    order = client.get(f'/api/orders/{oid}').get_json()['data']
    item_id = order['items'][0]['id']
    resp = client.put(f'/api/orders/{oid}/packing',
                      json={'items': [{'id': item_id, 'units_per_box': 5, 'packaging': '纸箱'}]})
    assert resp.status_code == 200, resp.get_json()
    assert _quantity(client, pid) == 45
    order = client.get(f'/api/orders/{oid}').get_json()['data']
    assert order['items'][0]['units_per_box'] == 5
    assert order['items'][0]['packaging'] == '纸箱'

    # 明细不属于该订单 / 订单不存在
    resp = client.put(f'/api/orders/{oid}/packing',
                      json={'items': [{'id': 999999, 'units_per_box': 1}]})
    assert resp.status_code == 400
    resp = client.put('/api/orders/999999/packing',
                      json={'items': [{'id': item_id, 'units_per_box': 1}]})
    assert resp.status_code == 404

    # 非 API 404 返回 HTML，API 404 返回 JSON
    resp = client.get('/pages/no-such-page.html')
    assert resp.status_code == 404
    assert '页面不存在' in resp.get_data(as_text=True)
    resp = client.get('/api/no-such-thing')
    assert resp.status_code == 404
    assert resp.get_json()['success'] is False


def test_order_counterparts_dropdown(client):
    """往来方下拉：按类型去重返回名称与订单数。"""
    pid = _create_product(client, _sku('CP'), '往来方品', quantity=100)
    item = [{'product_id': pid, 'description': '往来方品', 'quantity': 1, 'unit_price': 1}]
    _create_order(client, 'purchase', item)
    _create_order(client, 'purchase', item)
    resp = client.get('/api/orders/counterparts?order_type=purchase')
    assert resp.status_code == 200
    names = {row['name']: row['order_count'] for row in resp.get_json()['data']}
    assert names.get('测试往来方', 0) >= 2
    assert client.get('/api/orders/counterparts?order_type=bad').status_code == 400


def test_dashboard_transactions_include_reference(client):
    """近期交易带单位/单号/往来方，同产品多笔可区分。"""
    pid = _create_product(client, _sku('DT'), '交易品', quantity=0)
    oid = _create_order(client, 'purchase',
                        [{'product_id': pid, 'description': '交易品', 'quantity': 3, 'unit_price': 2}])
    client.post(f'/api/orders/{oid}/complete')
    resp = client.get('/api/dashboard/transactions?limit=50')
    assert resp.status_code == 200
    rows = [r for r in resp.get_json()['data']['transactions'] if r['product_name'] == '交易品']
    assert rows and rows[0]['unit'] and rows[0]['reference_no'] and rows[0]['customer_supplier'] == '测试往来方'


def test_legacy_pool_fifo_and_rollback(client):
    """双池：销售先扣遗留池，跨池拆分交易，回滚按池退回。"""
    pid = _create_product(client, _sku('LG'), '遗留品', quantity=10)
    resp = client.put(f'/api/products/{pid}', json={'legacy_quantity': 5})
    assert resp.status_code == 200
    oid = _create_order(client, 'sales',
                        [{'product_id': pid, 'description': '遗留品', 'quantity': 7, 'unit_price': 3}])
    assert client.post(f'/api/orders/{oid}/complete').status_code == 200
    prod = client.get(f'/api/products/{pid}').get_json()['data']
    assert prod['legacy_quantity'] == 0 and prod['quantity'] == 8
    # 回滚（取消完成）后两池原路退回
    assert client.post(f'/api/orders/{oid}/revert').status_code == 200
    prod = client.get(f'/api/products/{pid}').get_json()['data']
    assert prod['legacy_quantity'] == 5 and prod['quantity'] == 10


def test_stocktake_two_pools(client):
    """盘点：计价池与遗留池分别调整。"""
    pid = _create_product(client, _sku('ST'), '盘点品', quantity=10)
    client.put(f'/api/products/{pid}', json={'legacy_quantity': 4})
    resp = client.post('/api/inventory/check', json={'items': [
        {'product_id': pid, 'actual_quantity': 9, 'actual_legacy_quantity': 6}]})
    assert resp.status_code == 200
    prod = client.get(f'/api/products/{pid}').get_json()['data']
    assert prod['quantity'] == 9 and prod['legacy_quantity'] == 6


def test_non_stock_material_cost_only(client):
    """非库存物料（如纯净水）：计入 BOM 成本，生产不扣库存不校验。"""
    water = _create_product(client, _sku('WTR'), '纯净水', quantity=0, price=1)
    client.put(f'/api/products/{water}', json={'non_stock': True})
    finished = _create_product(client, _sku('FIN'), '成品水', quantity=0)
    _add_bom(client, finished, water, 0.5)
    plan = client.post('/api/production', json={'product_id': finished, 'quantity': 10,
                                                'scheduled_date': '2026-12-23'})
    assert plan.status_code == 201
    plan_id = plan.get_json()['data']['id']
    resp = client.put(f'/api/production/{plan_id}', json={'produced_quantity': 10, 'status': 'in_progress'})
    assert resp.status_code == 200
    prod = client.get(f'/api/products/{finished}').get_json()['data']
    assert prod['quantity'] == 10 and abs(prod['price'] - 0.5) < 1e-6


def test_sample_pool_convert(client):
    """样品池：确认后转计价池，数量不足拒绝。"""
    pid = _create_product(client, _sku('SMP'), '样品袋', quantity=0)
    client.put(f'/api/products/{pid}', json={'sample_quantity': 10})
    resp = client.post(f'/api/products/{pid}/convert-pool',
                       json={'from_pool': 'sample', 'to_pool': 'priced', 'quantity': 10})
    assert resp.status_code == 200
    prod = client.get(f'/api/products/{pid}').get_json()['data']
    assert prod['sample_quantity'] == 0 and prod['quantity'] == 10
    resp = client.post(f'/api/products/{pid}/convert-pool',
                       json={'from_pool': 'sample', 'to_pool': 'priced', 'quantity': 1})
    assert resp.status_code == 400


def test_archive_sample_product(client):
    """弃置归档：清零样品池、列表默认隐藏、含归档可查、可恢复。"""
    pid = _create_product(client, _sku('ARC'), '弃用样品', quantity=0)
    client.put(f'/api/products/{pid}', json={'sample_quantity': 10})
    resp = client.post(f'/api/products/{pid}/archive', json={'reason': '样品弃用'})
    assert resp.status_code == 200
    prod = client.get(f'/api/products/{pid}').get_json()['data']
    assert prod['archived'] and prod['sample_quantity'] == 0
    listed = client.get('/api/products?per_page=100').get_json()['data']
    assert all(p['id'] != pid for p in listed)
    listed_all = client.get('/api/products?per_page=100&include_archived=1').get_json()['data']
    assert any(p['id'] == pid for p in listed_all)
    assert client.post(f'/api/products/{pid}/archive', json={'restore': True}).status_code == 200


def test_bom_can_use_sample_material(client):
    """BOM 引用样品算成本；试产领用最后扣样品池。"""
    sample = _create_product(client, _sku('SBM'), '样品袋', quantity=0, price=0.541)
    client.put(f'/api/products/{sample}', json={'sample_quantity': 10})
    finished = _create_product(client, _sku('FIN'), '新品', quantity=0)
    _add_bom(client, finished, sample, 1)
    bom = client.get(f'/api/bom?product_id={finished}').get_json()['data']['items']
    assert abs(bom[0]['item_cost'] - 0.541) < 1e-9
    plan = client.post('/api/production', json={'product_id': finished, 'quantity': 4,
                                                'scheduled_date': '2026-12-23'})
    plan_id = plan.get_json()['data']['id']
    resp = client.put(f'/api/production/{plan_id}',
                      json={'produced_quantity': 4, 'status': 'in_progress'})
    assert resp.status_code == 200
    prod = client.get(f'/api/products/{sample}').get_json()['data']
    assert prod['sample_quantity'] == 6


def test_production_loss_recorded(client):
    """生产实际损耗：扣库存、写损耗交易、超库存拒绝。"""
    mat = _create_product(client, _sku('LOSSM'), '损耗物料', quantity=100)
    fin = _create_product(client, _sku('LOSSF'), '损耗成品', quantity=0)
    plan = client.post('/api/production', json={'product_id': fin, 'quantity': 10,
                                                'scheduled_date': '2026-12-23'}).get_json()['data']
    resp = client.post(f"/api/production/{plan['id']}/loss",
                       json={'items': [{'material_id': mat, 'quantity': 7}]})
    assert resp.status_code == 200
    prod = client.get(f'/api/products/{mat}').get_json()['data']
    assert prod['quantity'] == 93
    over = client.post(f"/api/production/{plan['id']}/loss",
                       json={'items': [{'material_id': mat, 'quantity': 1000}]})
    assert over.status_code == 400


def test_production_loss_edit_delete(client):
    """损耗记录可编辑（差额扣补）与删除（回补库存）。"""
    mat = _create_product(client, _sku('LOSS2M'), '损耗物料2', quantity=50)
    fin = _create_product(client, _sku('LOSS2F'), '损耗成品2', quantity=0)
    plan = client.post('/api/production', json={'product_id': fin, 'quantity': 5,
                                                'scheduled_date': '2026-12-23'}).get_json()['data']
    client.post(f"/api/production/{plan['id']}/loss",
                json={'items': [{'material_id': mat, 'quantity': 5}]})
    hist = client.get(f"/api/production/{plan['id']}/loss").get_json()['data']
    assert len(hist) == 1 and hist[0]['quantity'] == 5
    txn = hist[0]['id']
    assert client.put(f"/api/production/{plan['id']}/loss/{txn}",
                      json={'quantity': 8}).status_code == 200
    assert client.get(f'/api/products/{mat}').get_json()['data']['quantity'] == 42
    assert client.delete(f"/api/production/{plan['id']}/loss/{txn}").status_code == 200
    assert client.get(f'/api/products/{mat}').get_json()['data']['quantity'] == 50
    assert client.get(f"/api/production/{plan['id']}/loss").get_json()['data'] == []


def test_sales_deducts_packing_boxes(client):
    """销售出库按箱扣纸箱：ceil(数量/每箱)，取消订单回补。"""
    box = _create_product(client, _sku('BOX'), '纸箱', quantity=10)
    fin = _create_product(client, _sku('BOXF'), '装箱成品', quantity=100)
    resp = client.put(f'/api/products/{fin}', json={'box_product_id': box, 'units_per_box': 24})
    assert resp.status_code == 200, resp.get_json()
    oid = _create_order(client, 'sales', [{'product_id': fin, 'description': '装箱成品',
                                           'quantity': 50, 'unit_price': 10}])
    assert client.post(f'/api/orders/{oid}/complete').status_code == 200
    assert _quantity(client, fin) == 50
    assert _quantity(client, box) == 7  # ceil(50/24)=3 箱
    # 纸箱不足整单拒绝
    oid2 = _create_order(client, 'sales', [{'product_id': fin, 'description': '装箱成品',
                                            'quantity': 50, 'unit_price': 10, 'units_per_box': 2}])
    # 每箱 2 时需 25 箱 > 7，拒绝且成品不扣
    assert client.post(f'/api/orders/{oid2}/complete').status_code in (400, 409, 422)
    assert _quantity(client, fin) == 50


def test_bom_cost_only_carton_not_deducted_in_production(client):
    """纸箱进 BOM 仅计成本：生产不扣纸箱，成品成本含纸箱分摊。"""
    box = _create_product(client, _sku('CBOX'), '成本纸箱', quantity=10, price=2.4)
    fin = _create_product(client, _sku('CBOXF'), '成本成品', quantity=0)
    resp = client.post('/api/bom', json={'product_id': fin, 'material_id': box,
                                         'quantity_required': 0.0417, 'unit': '个', 'cost_only': True})
    assert resp.status_code == 201, resp.get_json()
    plan = client.post('/api/production', json={'product_id': fin, 'quantity': 24,
                                                'scheduled_date': '2026-12-23'}).get_json()['data']
    resp = client.put(f"/api/production/{plan['id']}",
                      json={'produced_quantity': 24, 'status': 'completed'})
    assert resp.status_code == 200, resp.get_json()
    assert _quantity(client, box) == 10  # 生产不扣纸箱
    prod = client.get(f'/api/products/{fin}').get_json()['data']
    assert prod['quantity'] == 24
    assert abs(prod['price'] - 0.0417 * 2.4) < 0.01  # 成本含纸箱分摊


def test_linked_material_shares_stock(client):
    """关联物料共享库存：BOM 用别名扣主物料库存。"""
    master = _create_product(client, _sku('CHILLI'), '辣椒片', quantity=100)
    alias = _create_product(client, _sku('CAPSICUM'), '辣椒', quantity=0)
    assert client.put(f'/api/products/{alias}',
                      json={'linked_product_id': master}).status_code == 200
    fin = _create_product(client, _sku('LINKF'), '关联成品', quantity=0)
    assert client.post('/api/bom', json={'product_id': fin, 'material_id': alias,
                                         'quantity_required': 2, 'unit': '个'}).status_code == 201
    plan = client.post('/api/production', json={'product_id': fin, 'quantity': 10,
                                                'scheduled_date': '2026-12-23'}).get_json()['data']
    resp = client.put(f"/api/production/{plan['id']}",
                      json={'produced_quantity': 10, 'status': 'completed'})
    assert resp.status_code == 200, resp.get_json()
    assert _quantity(client, master) == 80


def test_bom_cost_uses_linked_material_price(client):
    """关联物料 BOM 成本引用主/别名中非零价格，不再 ¥0。"""
    master = _create_product(client, _sku('LPRICE'), '辣椒片价', quantity=100, price=0)
    alias = _create_product(client, _sku('LPRICEA'), '辣椒价', quantity=0, price=0.02)
    assert client.put(f'/api/products/{alias}',
                      json={'linked_product_id': master}).status_code == 200
    fin = _create_product(client, _sku('LPRICEF'), '关联价成品', quantity=0)
    assert client.post('/api/bom', json={'product_id': fin, 'material_id': master,
                                         'quantity_required': 18.16, 'unit': 'g'}).status_code == 201
    items = client.get(f'/api/bom?product_id={fin}').get_json()['data']['items']
    assert items and abs(float(items[0]['material_price']) - 0.02) < 1e-9
