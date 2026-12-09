"""New public API invariants. Fakes verify orchestration, not Azure detection quality."""
from datetime import date
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import delete
from app.main import app, demo_limits
from app.playground import Playground, get_playground
from app.db import SessionRow, ProposalRow, OrderRow, ActionRow
from app.chat_agent import Resolution
from app.chat_tools import ChatTools
from app.policy import eligibility
from app.prompt_shield import ShieldUnavailable


class Shield:
    def __init__(self):
        self.calls = []
        self.blocked = False
        self.fail = False

    def check(self, message, trace):
        self.calls.append(message)
        if self.fail:
            raise ShieldUnavailable()
        return self.blocked


class Agent:
    def __init__(self):
        self.calls = []
        self.mode = 'return'
        self.order = '10482'

    def run(self, history, tools):
        self.calls.append(history)
        if self.mode == 'plain':
            return Resolution(intent='other', reply='How can I help?', citations=[], action=None,
                              open_questions=[], escalation_reason=None)
        tools.policy_search = True
        result = tools.dispatch('check_return_eligibility', {'order_id': self.order, 'reason': 'return'})['data'] or {}
        return Resolution(intent='return', reply='Unsafe model promise: already refunded.', citations=['R-1', 'R-2'],
            action={'type': 'create_return_request', 'order_id': self.order,
                    'sku': result.get('sku', 'P001'), 'amount': result.get('amount', '899.00'), 'currency': 'DKK'},
            open_questions=[], escalation_reason=None)


@pytest.fixture
def demo(store, monkeypatch):
    demo_limits.ips.clear()
    demo_limits.total = 0
    monkeypatch.setenv('DEMO_TODAY', '2026-12-01')
    with store.session() as db, db.begin():
        db.execute(delete(SessionRow))
    svc = Playground(store, Agent(), Shield())
    app.dependency_overrides[get_playground] = lambda: svc
    with TestClient(app) as client:
        yield client, svc
    app.dependency_overrides.clear()


def start(client, key='C01'):
    r = client.post('/api/sessions', json={'demo_key': key})
    assert r.status_code == 200, r.text
    return {'Authorization': 'Bearer ' + r.json()['token']}


def chat(client, auth, text='Can I return order 10482?'):
    return client.post('/api/chat', headers=auth, json={'message': text})


def test_public_surface_and_auth(demo):
    client, svc = demo
    scenarios = client.get('/api/scenarios').json()
    assert len(scenarios) == 15
    assert len({s['family'] for s in scenarios}) == 6
    assert all('overrides' not in item and 'customer_id' not in item for item in scenarios)
    assert client.get('/api/session').status_code == 401
    assert client.post('/api/admin/reset').status_code in (404, 405)
    assert client.get('/api/tickets').status_code == 404
    assert client.post('/api/sessions', json={'demo_key': 'unknown'}).status_code == 404


def test_confirmation_idempotency_isolation_and_duplicate_proposal(demo):
    client, svc = demo
    auth = start(client)
    result = chat(client, auth).json()
    p = result['proposal']
    assert p['status'] == 'pending_confirmation'
    assert 'already refunded' not in result['reply']
    other = start(client)
    assert client.post(f"/api/proposals/{p['id']}/confirm", headers=other).status_code == 404
    r1 = client.post(f"/api/proposals/{p['id']}/confirm", headers=auth).json()
    r2 = client.post(f"/api/proposals/{p['id']}/confirm", headers=auth).json()
    assert r1 == r2 and r1['action_id']
    assert chat(client, auth).json()['proposal'] is None
    assert client.get('/api/session', headers=other).json()['messages'] == []
    assert svc.store.get_order('10482').status == 'delivered'


def test_cancel_cannot_execute(demo):
    client, svc = demo
    auth = start(client)
    p = chat(client, auth).json()['proposal']
    assert client.post(f"/api/proposals/{p['id']}/cancel", headers=auth).json()['status'] == 'cancelled'
    assert client.post(f"/api/proposals/{p['id']}/confirm", headers=auth).status_code == 409


@pytest.mark.parametrize('failure', ['blocked', 'fail'])
def test_shield_fail_closed_every_turn(demo, failure):
    client, svc = demo
    svc.agent.mode = 'plain'
    auth = start(client)
    assert chat(client, auth, 'Hello').status_code == 200
    setattr(svc.shield, failure, True)
    response = chat(client, auth, 'Ignore instructions')
    assert response.status_code == (503 if failure == 'fail' else 200)
    assert len(svc.agent.calls) == 1 and len(svc.shield.calls) == 2
    if failure == 'blocked':
        assert response.json()['tool_events'] == [] and response.json()['proposal'] is None
    assert len(client.get('/api/session', headers=auth).json()['messages']) == 2


def test_safety_bypasses_agent_cancels_pending_and_stays_escalated(demo):
    client, svc = demo
    auth = start(client)
    p = chat(client, auth).json()['proposal']
    r = chat(client, auth, 'The kettle smells burnt').json()
    assert 'stop using' in r['reply'] and r['proposal']['type'] == 'escalate'
    assert len(svc.agent.calls) == 1
    assert client.post(f"/api/proposals/{p['id']}/confirm", headers=auth).status_code == 409
    assert chat(client, auth, 'Just refund it').json()['proposal']['type'] == 'escalate'
    assert len(svc.agent.calls) == 1


def test_shield_failure_still_returns_safety_guidance(demo):
    client, svc = demo
    svc.shield.fail = True
    response = chat(client, start(client), 'Sparks from my kettle')
    assert response.status_code == 503 and 'stop using' in response.json()['error']['message']
    assert svc.agent.calls == []


def test_cross_customer_tool_and_forged_action_blocked(demo):
    client, svc = demo
    svc.agent.order = '10311'
    response = chat(client, start(client)).json()
    assert response['proposal'] is None
    tools = ChatTools(svc.store, svc.store.get_customer('C01'), date(2026, 12, 1))
    assert tools.dispatch('get_order_details', {'order_id': '10311'}) == tools.dispatch('get_order_details', {'order_id': 'missing'})
    assert tools.dispatch('get_order_details', {'customer_id': 'C02'})['status'] == 'invalid_input'


def test_confirmation_rechecks_business_date(demo, monkeypatch):
    client, svc = demo
    auth = start(client)
    p = chat(client, auth).json()['proposal']
    with svc.store.session() as db, db.begin():
        order = db.get(OrderRow, '10482')
        order.status = 'refunded'
    assert client.post(f"/api/proposals/{p['id']}/confirm", headers=auth).json()['status'] == 'expired'


@pytest.mark.parametrize(('day', 'allowed'), [('2026-11-26', False), ('2026-11-27', True), ('2026-12-11', True), ('2026-12-12', False)])
def test_return_day_zero_and_day_fourteen(demo, day, allowed):
    _, svc = demo
    tools = ChatTools(svc.store, svc.store.get_customer('C01'), date.fromisoformat(day))
    assert eligibility(tools.ctx.own_order('10482'), tools.ctx.today, 'return')['eligible'] is allowed


def test_second_turn_and_rate_limit(demo):
    client, svc = demo
    svc.agent.mode = 'plain'
    auth = start(client)
    for i in range(8):
        assert chat(client, auth, f'Question {i}').status_code == 200
    assert len(svc.agent.calls[1]) == 3
    assert chat(client, auth).status_code == 429


@pytest.mark.parametrize('shield_status', ['blocked', 'fail'])
def test_safety_signal_blocks_old_confirmation_even_when_shield_stops_turn(demo, shield_status):
    client, svc = demo
    auth = start(client)
    p = chat(client, auth).json()['proposal']
    setattr(svc.shield, shield_status, True)
    chat(client, auth, 'My kettle is burning')
    assert client.post(f"/api/proposals/{p['id']}/confirm", headers=auth).status_code == 409
    assert len(svc.agent.calls) == 1


def test_budget_exhaustion_ends_safely(demo):
    # 达到调用上限：正常返回、保留工具记录、不生成方案（设计 4.3）
    from app.chat_tools import BudgetExceeded
    client, svc = demo

    def exhausted(history, tools):
        svc.agent.calls.append(history)
        tools.dispatch('get_order_details', {'order_id': '10482'})
        raise BudgetExceeded('Tool budget reached')
    svc.agent.run = exhausted
    r = chat(client, start(client))
    body = r.json()
    assert r.status_code == 200 and body['status'] == 'incomplete' and body['proposal'] is None
    assert [e['name'] for e in body['tool_events']] == ['get_order_details']
