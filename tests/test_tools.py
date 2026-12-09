"""八个只读工具、场景覆盖、调用预算的单元测试（不联网）。"""
import re
from datetime import date
from decimal import Decimal

import pytest

from app import chat_tools
from app.chat_tools import BudgetExceeded, ChatTools
from app.config import DATA_DIR
from app.policy import rules
from app.scenarios import scenarios, validate_overrides
from app.seed import seed

TODAY = date(2026, 12, 1)


def tools_for(store, key='C01', scenario=None, today=TODAY):
    overrides = scenarios()[scenario].overrides if scenario else None
    return ChatTools(store, store.get_customer(key), today, overrides)


def data(result):
    assert result['status'] == 'ok', result
    return result['data']


# ---------- 查订单 ----------

def test_customer_orders_query_and_limit(store):
    t = tools_for(store, 'C17')  # Noah：水壶、杯子、咖啡机
    assert {o['order_id'] for o in data(t.dispatch('get_customer_orders', {}))['orders']} == {'10440', '10440-2', '10502'}
    hit = data(t.dispatch('get_customer_orders', {'query': 'kettle'}))
    assert [o['order_id'] for o in hit['orders']] == ['10440'] and hit['has_more'] is False
    limited = data(t.dispatch('get_customer_orders', {'limit': 1}))
    assert len(limited['orders']) == 1 and limited['has_more'] is True
    assert t.dispatch('get_customer_orders', {'limit': 99})['status'] == 'invalid_input'


def test_foreign_and_missing_orders_look_the_same(store):
    t = tools_for(store, 'C01')
    for name, extra in [('get_order_details', {}), ('get_shipping_status', {}), ('get_refund_status', {}),
                        ('check_return_eligibility', {'reason': 'return'}),
                        ('calculate_price_difference', {'target_sku': 'P004'})]:
        foreign = t.dispatch(name, {'order_id': '10311', **extra})  # Lars 的订单
        missing = t.dispatch(name, {'order_id': '99999', **extra})
        assert foreign == missing == {'status': 'not_found', 'data': None, 'error_code': 'not_found'}
    # 工具活动里不暴露别人的订单号
    assert all(e['arguments'].get('order_id') in (None, '<unavailable>') for e in t.events)


def test_order_details_amount_is_string_decimal(store):
    d = data(tools_for(store).dispatch('get_order_details', {'order_id': '#10482'}))
    assert d['amount'] == '899.00' and d['currency'] == 'DKK' and d['status'] == 'delivered'


def test_identity_cannot_be_passed_as_argument(store):
    t = tools_for(store)
    assert t.dispatch('get_order_details', {'order_id': '10482', 'customer_id': 'C02'})['status'] == 'invalid_input'
    assert t.dispatch('no_such_tool', {})['status'] == 'invalid_input'


# ---------- 物流 ----------

def test_shipping_outbound_and_return_direction(store):
    t = tools_for(store, 'C01')
    out = data(t.dispatch('get_shipping_status', {'order_id': '10448'}))
    assert out['status'] == 'in_transit' and out['estimated_delivery_date'] == '2026-12-03'
    t = tools_for(store, 'C02', 'refund_in_transit')
    ret = data(t.dispatch('get_shipping_status', {'order_id': '10311', 'direction': 'return'}))
    assert ret['status'] == 'in_transit' and ret['received_at'] is None


# ---------- 商品和库存 ----------

def test_product_lookup_requires_exactly_one_key(store):
    t = tools_for(store)
    assert t.dispatch('get_product_details', {})['status'] == 'invalid_input'
    assert t.dispatch('get_product_details', {'sku': 'P004', 'query': 'lamp'})['status'] == 'invalid_input'
    lamps = data(t.dispatch('get_product_details', {'query': 'lamp'}))
    assert {p['sku'] for p in lamps['products']} == {'P003', 'P004'} and lamps['requires_clarification'] is True
    one = data(t.dispatch('get_product_details', {'sku': 'P004'}))
    assert one['requires_clarification'] is False and 'stock' not in one['products'][0]
    assert t.dispatch('get_product_details', {'sku': 'NOPE'})['status'] == 'not_found'


def test_inventory_follows_scenario_override(store):
    assert data(tools_for(store, 'C17', 'replacement_stock').dispatch('check_inventory', {'sku': 'P002'}))['replacement_available'] is True
    no = data(tools_for(store, 'C17', 'replacement_no_stock').dispatch('check_inventory', {'sku': 'P002'}))
    assert no == {'sku': 'P002', 'stock': 0, 'replacement_available': False}
    # 覆盖只在会话视图里，共享数据不变
    assert store.get_product('P002').stock == 30


# ---------- 资格判断 ----------

@pytest.mark.parametrize(('scenario', 'key', 'order', 'reason', 'expected', 'policy'), [
    ('return_recent', 'C01', '10482', 'return', 'eligible', 'R-1'),
    ('return_expired', 'C01', '10482', 'return', 'ineligible', 'R-1'),
    ('replacement_stock', 'C17', '10440', 'defective', 'eligible', 'W-1'),
    ('replacement_expired', 'C17', '10440', 'defective', 'needs_review', 'W-1'),  # 超期的质量问题不直接拒绝
    ('cancel_unshipped', 'C17', '10502', 'cancel', 'needs_review', 'S-4'),
    ('cancel_shipped', 'C17', '10502', 'cancel', 'ineligible', 'S-4'),
    ('exchange_lamp', 'C16', '10501', 'exchange', 'eligible', 'R-5'),
])
def test_eligibility_branches(store, scenario, key, order, reason, expected, policy):
    d = data(tools_for(store, key, scenario).dispatch('check_return_eligibility', {'order_id': order, 'reason': reason}))
    assert (d['eligibility'], d['policy_id']) == (expected, policy)
    assert d['policy_version'] == rules()['version']


def test_hidden_order_scenario(store):
    t = tools_for(store, 'C01', 'return_no_match')
    assert data(t.dispatch('get_customer_orders', {'query': 'espresso'}))['orders'] == []
    assert t.dispatch('get_order_details', {'order_id': '10482'})['status'] == 'not_found'


# ---------- 退款 ----------

def test_refund_deadline_and_overdue(store):
    # 11-20（周五）收到退货，加 5 个工作日 = 11-27；12-01 仍未完成 → 超时
    d = data(tools_for(store, 'C02', 'refund_received').dispatch('get_refund_status', {'order_id': '10311'}))
    assert d['processing_deadline'] == '2026-11-27' and d['overdue'] is True and d['amount'] == '649.00'
    d = data(tools_for(store, 'C02', 'refund_in_transit').dispatch('get_refund_status', {'order_id': '10311'}))
    assert d['processing_deadline'] is None and d['overdue'] is False
    d = data(tools_for(store, 'C02', 'refund_completed').dispatch('get_refund_status', {'order_id': '10311'}))
    assert d['status'] == 'completed' and d['overdue'] is False


# ---------- 差价 ----------

def test_price_difference_uses_transaction_amount(store):
    d = data(tools_for(store, 'C16', 'exchange_lamp').dispatch(
        'calculate_price_difference', {'order_id': '10501', 'target_sku': 'P004'}))
    # 原订单成交价 549（不是台灯现价 599）
    assert Decimal(d['difference']) == Decimal('1299.00') - Decimal('549.00')
    assert d['original_amount'] == '549.00' and d['is_estimate'] is True


# ---------- 预算、缓存、重试 ----------

def test_cache_hit_does_not_count_against_budget(store, monkeypatch):
    monkeypatch.setenv('MAX_TOOL_CALLS', '2')
    t = tools_for(store)
    t.dispatch('get_order_details', {'order_id': '10482'})
    t.dispatch('get_order_details', {'order_id': '10482'})
    assert t.call_count == 1 and [e['status'] for e in t.events] == ['success', 'cached']
    t.dispatch('check_inventory', {'sku': 'P001'})
    with pytest.raises(BudgetExceeded):
        t.dispatch('check_inventory', {'sku': 'P002'})


def test_unavailable_tool_retried_once_then_reported(store, monkeypatch):
    def broken(view, args):
        raise RuntimeError('db down')
    desc, model, _ = chat_tools.SPECS['check_inventory']
    monkeypatch.setitem(chat_tools.SPECS, 'check_inventory', (desc, model, broken))
    t = tools_for(store)
    r = t.dispatch('check_inventory', {'sku': 'P001'})
    assert r == {'status': 'unavailable', 'data': None, 'error_code': 'tool_unavailable'}
    assert [e['attempt'] for e in t.events] == [1, 2] and t.call_count == 2


def test_run_deadline(store, monkeypatch):
    monkeypatch.setenv('MAX_AGENT_RUN_SECONDS', '0')
    with pytest.raises(BudgetExceeded):
        tools_for(store).dispatch('check_inventory', {'sku': 'P001'})


# ---------- 场景目录 ----------

def test_scenario_catalog_is_valid(store):
    cat = scenarios()
    assert len({s.family for s in cat.values()}) == 6
    for s in cat.values():
        customer = store.get_customer(s.demo_key)
        assert customer, s.scenario_key
        validate_overrides(store, customer.id, s.overrides)
        if s.target_sku:
            assert store.get_product(s.target_sku)


@pytest.mark.parametrize('overrides', [
    {'customers': {}},  # 未知分组
    {'orders': {'10311': {'status': 'delivered'}}},  # 别人的订单
    {'orders': {'10482': {'amount': '1.00'}}},  # 金额不允许覆盖
    {'orders': {'10482': {'status': 'lost'}}},  # 非法状态
    {'products': {'P001': {'price': '1.00'}}},  # 价格不允许覆盖
    {'products': {'P001': {'stock': -1}}},
    {'hidden_orders': ['10311']},
])
def test_invalid_overrides_rejected(store, overrides):
    with pytest.raises(ValueError):
        validate_overrides(store, store.get_customer('C01').id, overrides)


# ---------- 政策文档与规则一致 ----------

def test_policy_docs_match_rules():
    docs = {f.name: f.read_text() for f in (DATA_DIR / 'policies').glob('*.md')}
    assert set(docs) == {'shipping.md', 'returns.md', 'warranty.md'}
    ids = {m for text in docs.values() for m in re.findall(r'^## ([A-Z]-\d+):', text, re.M)}
    assert ids == set(rules()['policies'])
    for name, text in docs.items():
        assert f"version {rules()['version']}" in text.splitlines()[0], name
    assert f"within {rules()['return_days']} calendar days of delivery" in docs['returns.md']
    assert f"within {rules()['refund_business_days']} business days" in docs['returns.md']


# ---------- seed ----------

def test_seed_is_repeatable_and_restores_json_values(store):
    assert seed(store) == 0
    with store.session() as db, db.begin():
        from app.db import OrderRow
        db.get(OrderRow, '10482').status = 'refunded'
    assert seed(store) == 1
    assert store.get_order('10482').status == 'delivered'


# ---------- 评测发现的问题（回归测试） ----------

def test_order_search_matches_everyday_words(store):
    # 顾客说 coffee machine，商品叫 Aarhus Espresso Machine
    hit = data(tools_for(store, 'C01').dispatch('get_customer_orders', {'query': 'coffee machine I bought recently'}))
    assert [o['order_id'] for o in hit['orders']] == ['10482']
    assert data(tools_for(store, 'C01').dispatch('get_customer_orders', {'query': 'sofa'}))['orders'] == []


def test_promise_check_only_catches_completed_actions():
    from app.playground import PROMISE
    for ok in ['Refunds are processed within 5 business days after we receive the item.',
               'Once the return is received, the refund will be sent to you.',
               'Your refund is still processing.']:
        assert not PROMISE.search(ok), ok
    for bad in ['Your order has already refunded.', 'I have issued a refund of 899 DKK.',
                "We've sent you a return label.", 'Your order has been cancelled.',
                'I have created the return request for you now.']:
        assert PROMISE.search(bad), bad


def test_citations_must_be_policy_ids():
    from pydantic import ValidationError
    from app.chat_agent import Resolution
    base = dict(intent='return', reply='ok', action=None, open_questions=[], escalation_reason=None)
    Resolution(citations=['R-1', 'S-4'], **base)
    with pytest.raises(ValidationError):
        Resolution(citations=['12:0†returns.md'], **base)
