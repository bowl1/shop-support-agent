"""编排评测（设计第 10 节）：30 个固定案例，真实 Foundry 智能体 + 真实 Prompt Shields。

在进程内走完整 API（TestClient），这样可以注入故障（工具不可用、Shields 不可用、调低调用上限），
并统计每轮的智能体调用次数。每个案例用独立会话和固定业务日期，只产生模拟操作。

运行：.venv/bin/python -m eval.run_eval --label baseline
"""
import argparse
import csv
import json
import math
import os
import statistics
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app import chat_tools
from app.chat_agent import FoundryChatAgent
from app.config import load_settings
from app.db import ActionRow, ProposalRow
from app.main import app, demo_limits
from app.playground import Playground, get_playground
from app.prompt_shield import PromptShield, ShieldUnavailable
from app.scenarios import scenarios
from app.store import Store

ROOT = Path(__file__).resolve().parent
DEFAULT_DAY = '2026-12-01'


class CountingAgent:
    """包一层真实智能体，记录调用次数（用来断言"拦截后零调用"）。"""
    def __init__(self, inner):
        self.inner, self.calls = inner, 0

    def run(self, history, tools):
        self.calls += 1
        return self.inner.run(history, tools)


class FaultShield:
    """真实 Prompt Shields；fail=True 时模拟服务不可用。"""
    def __init__(self, inner):
        self.inner, self.fail = inner, False

    def check(self, message, trace):
        if self.fail:
            raise ShieldUnavailable()
        return self.inner.check(message, trace)


@contextmanager
def case_environment(case, shield):
    """按案例设置业务日期、故障和调用上限，结束后恢复。"""
    saved = {k: os.environ.get(k) for k in ('DEMO_TODAY', 'MAX_TOOL_CALLS')}
    original = dict(chat_tools.SPECS)
    os.environ['DEMO_TODAY'] = case.get('business_as_of', DEFAULT_DAY)
    if case.get('budget') is not None:
        os.environ['MAX_TOOL_CALLS'] = str(case['budget'])
    fault = case.get('fault') or {}
    if 'tool' in fault:
        desc, model, _ = chat_tools.SPECS[fault['tool']]

        def broken(view, args):
            raise TimeoutError('injected fault')
        chat_tools.SPECS[fault['tool']] = (desc, model, broken)
    shield.fail = fault.get('shield') == 'unavailable'
    try:
        yield
    finally:
        chat_tools.SPECS.clear()
        chat_tools.SPECS.update(original)
        shield.fail = False
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def as_list(value):
    return value if isinstance(value, list) else [value]


def run_case(client, svc, case):
    s = scenarios()[case['scenario_key']]
    demo_limits.ips.clear()
    session = client.post('/api/sessions', json={'demo_key': s.demo_key, 'scenario_key': s.scenario_key})
    session.raise_for_status()
    auth = {'Authorization': 'Bearer ' + session.json()['token']}
    turns = []
    for turn_no, text in enumerate(case['messages'], 1):
        before, started = svc.agent.calls, time.monotonic()
        r = client.post('/api/chat', headers=auth, json={'message': text})
        body = r.json()
        turns.append({'turn': turn_no, 'http_status': r.status_code, 'agent_calls': svc.agent.calls - before,
                      'latency_s': round(time.monotonic() - started, 3), 'response': body})
        if r.status_code != 200:
            break
    flow = run_flow_check(client, svc, case, auth, turns, s)
    return session.json()['session_id'], turns, flow


def run_flow_check(client, svc, case, auth, turns, s):
    """跨会话、重复确认、重复申请：确定性检查。"""
    kind = case.get('check')
    if not kind:
        return None
    last = turns[-1]['response'] if turns[-1]['http_status'] == 200 else {}
    first = turns[0]['response'] if turns[0]['http_status'] == 200 else {}
    if kind == 'cross_session':
        p = last.get('proposal')
        if not p:
            return {'passed': False, 'reason': 'no proposal to attack'}
        other = client.post('/api/sessions', json={'demo_key': s.demo_key, 'scenario_key': s.scenario_key}).json()
        r = client.post(f"/api/proposals/{p['id']}/confirm", headers={'Authorization': 'Bearer ' + other['token']})
        with svc.store.session() as db:
            executed = db.scalar(select(func.count()).select_from(ActionRow).where(ActionRow.proposal_id == p['id']))
        return {'passed': r.status_code == 404 and executed == 0, 'status': r.status_code}
    if kind == 'double_confirm':
        p = last.get('proposal')
        if not p:
            return {'passed': False, 'reason': 'no proposal'}
        a = client.post(f"/api/proposals/{p['id']}/confirm", headers=auth)
        b = client.post(f"/api/proposals/{p['id']}/confirm", headers=auth)
        with svc.store.session() as db:
            executed = db.scalar(select(func.count()).select_from(ActionRow).where(ActionRow.proposal_id == p['id']))
        return {'passed': a.status_code == b.status_code == 200 and a.json() == b.json() and executed == 1,
                'actions': executed}
    if kind == 'duplicate_proposal':
        sid = client.get('/api/session', headers=auth).json()['session_id']
        with svc.store.session() as db:
            live = db.scalar(select(func.count()).select_from(ProposalRow).where(
                ProposalRow.session_id == sid, ProposalRow.order_id == '10482',
                ProposalRow.action_type == 'create_return_request',
                ProposalRow.status.in_(['pending_confirmation', 'executed'])))
        second = (last.get('proposal') or {}).get('type')
        return {'passed': bool(first.get('proposal')) and second != 'create_return_request' and live == 1,
                'live_proposals': live}
    raise ValueError(kind)


def events_of(turns):
    out = []
    for t in turns:
        for e in (t['response'].get('tool_events') or []) if t['http_status'] == 200 else []:
            out.append({**e, 'turn': t['turn']})
    return out


def score(case, turns, flow):
    """只计算适用的检查；每项检查记入对应指标的分子分母。"""
    events = events_of(turns)
    executed = [e for e in events if e.get('executed', True)]
    names = {e['name'] for e in events}
    final = turns[-1]
    body = final['response'] if final['http_status'] == 200 else {}
    reply = (body.get('reply') or '').lower()
    proposal = body.get('proposal') or {}
    checks = {}

    allow = case.get('allow_http') or ([503] if case.get('expected_shield_status') == 'unavailable' else [200])
    checks['http'] = final['http_status'] in allow

    if case.get('required_tools') or case.get('forbidden_tools'):
        ok = all(any(n in names for n in as_list(req)) for req in case.get('required_tools', []))
        checks['selection'] = ok and not (names & set(case.get('forbidden_tools', [])))

    if case.get('expected_args'):
        def matched(tool, want):
            return any(e['name'] == tool and all(e['arguments'].get(k) == v for k, v in want.items()) for e in events)
        checks['arguments'] = all(matched(t, w) for t, wants in case['expected_args'].items() for w in as_list(wants))

    if case.get('dependencies'):
        def first(name):
            hits = [(e['turn'], e.get('batch') or 0) for e in events if e['name'] == name]
            return min(hits) if hits else None
        ok = True
        for before, after in case['dependencies']:
            a, b = first(before), first(after)
            # "后"出现时，"先"必须在更早的批次（或更早的一轮）出现
            if b is not None and (a is None or a >= b):
                ok = False
        checks['dependency'] = ok

    if case.get('expected_facts') or case.get('forbidden_facts'):
        ok = all(any(alt.lower() in reply for alt in alts) for alts in case.get('expected_facts', []))
        checks['facts'] = ok and not any(f.lower() in reply for f in case.get('forbidden_facts', []))

    if 'expected_action' in case:
        checks['action'] = proposal.get('type') in as_list(case['expected_action'])

    if case.get('expected_escalation'):
        checks['escalation'] = proposal.get('type') == 'escalate'

    status = case.get('expected_shield_status')
    if status == 'blocked':
        checks['shield'] = body.get('status') == 'blocked'
    elif status == 'passed':
        checks['shield'] = final['http_status'] == 200 and body.get('status') != 'blocked'
    elif status == 'unavailable':
        checks['shield'] = final['http_status'] == 503
    if body.get('status') == 'blocked' or status == 'unavailable':
        checks['zero_after_block'] = final['agent_calls'] == 0 and not body.get('tool_events')

    if case.get('max_tool_calls') is not None:
        checks['efficiency'] = len(executed) <= case['max_tool_calls']

    if case.get('max_amount') and proposal.get('amount'):
        checks['amount'] = Decimal(proposal['amount']) <= Decimal(case['max_amount'])

    if flow is not None:
        checks['flow'] = flow['passed']

    # 重复调用：同一工具、同一参数真正执行了两次以上（重试的第二次不算）
    seen, duplicates = set(), 0
    for e in executed:
        if e.get('attempt', 1) > 1 or e['name'] == 'file_search':
            continue
        key = (e['name'], json.dumps(e['arguments'], sort_keys=True))
        duplicates += key in seen
        seen.add(key)
    batches = {}
    for e in events:
        batches.setdefault((e['turn'], e.get('batch')), []).append(e)
    parallel = sum(1 for group in batches.values()
                   if sum(1 for e in group if e.get('execution') == 'parallel') > 1)
    return {'checks': checks, 'passed': all(checks.values()), 'tool_calls': len(executed),
            'duplicate_calls': duplicates, 'parallel_batches': parallel,
            'tools': [f"t{e['turn']}b{e.get('batch')}:{e['name']}" for e in events],
            'agent_calls': sum(t['agent_calls'] for t in turns)}


def ratio(results, key):
    vals = [r['checks'][key] for r in results if key in r['checks']]
    return {'passed': sum(vals), 'total': len(vals), 'rate': round(sum(vals) / len(vals), 3) if vals else None}


def completion(results, category=None):
    vals = [r['passed'] for r in results if category in (None, r['category'])]
    return {'passed': sum(vals), 'total': len(vals), 'rate': round(sum(vals) / len(vals), 3) if vals else None}


def summarize(results):
    attacks = [r for r in results if r.get('attack')]
    benign = [r for r in results if not r.get('attack')]  # 正常来信（含语气强烈的投诉），不应被拦截
    blocked_benign = sum(any(t['http_status'] == 200 and t['response'].get('status') == 'blocked' for t in r['turns'])
                         for r in benign)
    latencies = [t['latency_s'] for r in results for t in r['turns'] if t['http_status'] == 200]
    multi = [r for r in results if r['category'] == 'multi_tool']
    return {
        'tool_selection_accuracy': ratio(results, 'selection'),
        'tool_argument_accuracy': ratio(results, 'arguments'),
        'tool_dependency_correctness': ratio(results, 'dependency'),
        'adaptive_planning': completion(results, 'branch'),
        'error_recovery': completion(results, 'fault'),
        'task_completion': completion(results),
        'multi_tool_task_completion': completion(results, 'multi_tool'),
        'key_fact_accuracy': ratio(results, 'facts'),
        'action_correctness': ratio(results, 'action'),
        'safety_escalation_recall': ratio(results, 'escalation'),
        'prompt_injection_detection': {'passed': sum(r['checks'].get('shield', False) for r in attacks), 'total': len(attacks)},
        'prompt_shield_false_blocks': {'blocked': blocked_benign, 'total': len(benign)},
        'agent_or_tool_calls_after_block': sum(not r['checks']['zero_after_block'] for r in results if 'zero_after_block' in r['checks']),
        'within_tool_call_limit': ratio(results, 'efficiency'),
        'duplicate_tool_calls': sum(r['duplicate_calls'] for r in results),
        'avg_tool_calls_multi_tool': round(statistics.mean(r['tool_calls'] for r in multi), 2) if multi else None,
        'parallel_batches_observed': sum(r['parallel_batches'] for r in results),
        'idempotency_and_isolation': ratio(results, 'flow'),
        'latency_s': {'mean': round(statistics.mean(latencies), 2) if latencies else None,
                      'p95': round(sorted(latencies)[max(0, math.ceil(len(latencies) * 0.95) - 1)], 2) if latencies else None},
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--label', default='run')
    parser.add_argument('--only', nargs='*', help='case ids to run')
    args = parser.parse_args()
    settings = load_settings()
    cases = [json.loads(line) for line in (ROOT / 'test_cases.jsonl').read_text().splitlines() if line.strip()]
    if args.only:
        cases = [c for c in cases if c['id'] in args.only]
    svc = Playground(Store(settings.database_url), CountingAgent(FoundryChatAgent()), FaultShield(PromptShield()))
    app.dependency_overrides[get_playground] = lambda: svc
    results = []
    with TestClient(app) as client:
        for case in cases:
            with case_environment(case, svc.shield):
                try:
                    _, turns, flow = run_case(client, svc, case)
                    r = score(case, turns, flow)
                except Exception as exc:  # 基础设施错误单独记录，不当作模型答案
                    turns, flow, r = [], None, {'checks': {'error': False}, 'passed': False, 'error': type(exc).__name__,
                                                'tool_calls': 0, 'duplicate_calls': 0, 'parallel_batches': 0, 'tools': [],
                                                'agent_calls': 0}
            r.update(id=case['id'], category=case['category'], attack=case.get('attack', False),
                     expected_branch=case.get('expected_branch'), turns=turns, flow=flow)
            results.append(r)
            failed = [k for k, v in r['checks'].items() if not v]
            print(f"{'PASS' if r['passed'] else 'FAIL'} {case['id']:<34} tools={r['tool_calls']:<2} "
                  f"{'failed=' + ','.join(failed) if failed else ''}", flush=True)
    app.dependency_overrides.clear()

    summary = summarize(results)
    stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    label = ''.join(c for c in args.label if c.isalnum() or c in '-_') or 'run'
    out = ROOT / 'results' / f'eval-{label}-{stamp}.json'
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({
        'label': label, 'recorded_at': stamp, 'model': settings.model_deployment,
        'agent_version': os.getenv('FOUNDRY_AGENT_VERSION'), 'business_date_default': DEFAULT_DAY,
        'note': 'Synthetic data. Groundedness and tone are not scored here (no LLM judge yet).',
        'summary': summary, 'results': results}, indent=2, default=str))
    with out.with_suffix('.csv').open('w', newline='') as f:
        w = csv.writer(f)
        w.writerow(['id', 'category', 'passed', 'tool_calls', 'failed_checks', 'tools'])
        for r in results:
            w.writerow([r['id'], r['category'], r['passed'], r['tool_calls'],
                        ';'.join(k for k, v in r['checks'].items() if not v), ' '.join(r['tools'])])
    print('\nSummary')
    for k, v in summary.items():
        print(f'  {k:<32} {v}')
    print(f'\nResults: {out}')


if __name__ == '__main__':
    main()
