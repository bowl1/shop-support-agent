"""Regressions from real Foundry integration: grounding and output contract."""
import json
from datetime import date
from types import SimpleNamespace as Obj
import pytest
from pydantic import ValidationError
from app import chat_agent
from app.chat_tools import ChatTools
from app.models import Customer


def message(payload):
    return Obj(type='message', content=[Obj(type='output_text', text=json.dumps(payload))])


def resolution():
    return {'intent':'return','reply':'Please confirm the simulated return.',
            'citations':['R-1'],'action':{'type':'create_return_request','order_id':'10482',
            'sku':'P001','amount':'899.00','currency':'DKK'},'open_questions':[], 'escalation_reason':None}


class Client:
    def __init__(self, outputs):
        self.outputs=iter(outputs)
        self.calls=[]
        self.responses=self

    def with_options(self, **kwargs):
        return self

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return Obj(id=f'resp-{len(self.calls)}', output=next(self.outputs))


def test_missing_grounding_triggers_one_real_agent_continuation(store, monkeypatch):
    client=Client([[message(resolution())],
                   [Obj(type='file_search_call',status='completed'),message(resolution())]])
    monkeypatch.setattr(chat_agent,'agent_openai_client',lambda settings:client)
    tools=ChatTools(store,store.get_customer('C01'),date(2026,12,1))
    result=chat_agent.FoundryChatAgent().run([{'role':'user','reply':'Return order 10482'}],tools)
    assert result.action.type=='create_return_request'
    assert len(client.calls)==2
    assert client.calls[1]['input'][0]['role']=='developer'
    assert tools.policy_search and tools.events[0]['name']=='file_search'
    assert 'instructions' not in client.calls[0] and 'text' not in client.calls[0]


def test_grounding_correction_is_bounded(store, monkeypatch):
    client=Client([[message(resolution())],[message(resolution())]])
    monkeypatch.setattr(chat_agent,'agent_openai_client',lambda settings:client)
    tools=ChatTools(store,store.get_customer('C01'),date(2026,12,1))
    chat_agent.FoundryChatAgent().run([{'role':'user','reply':'Return order 10482'}],tools)
    assert len(client.calls)==2 and not tools.policy_search
    # Playground validation will reject this ungrounded action; no bypass is enabled.


def test_old_email_output_is_rejected(store, monkeypatch):
    old=message({'actions':[], 'reply':'Email draft','citations':[],'open_questions':[]})
    client=Client([[old],[old]])
    monkeypatch.setattr(chat_agent,'agent_openai_client',lambda settings:client)
    tools=ChatTools(store,store.get_customer('C01'),date(2026,12,1))
    with pytest.raises(ValidationError):
        chat_agent.FoundryChatAgent().run([{'role':'user','reply':'Hi'}],tools)
    # 格式错误只纠正一次（设计 7.1），第二次仍错就报错
    assert len(client.calls)==2 and client.calls[1]['input'][0]['role']=='developer'
