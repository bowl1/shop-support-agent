"""Authenticated chat orchestration, session fixtures and transactional actions."""
import hashlib
import logging
import os
import re
import secrets
from datetime import datetime, timedelta, timezone, date
from decimal import Decimal, InvalidOperation
from functools import lru_cache
from uuid import uuid4, UUID
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, func, update
from .db import SessionRow, MessageRow, ProposalRow, ActionRow, utcnow
from .chat_tools import BudgetExceeded, ChatTools
from .chat_agent import FoundryChatAgent
from .config import load_settings
from .store import Store
from .scenarios import scenarios as scenario_catalog, validate_overrides, SessionView
from .policy import eligibility, rules
from .prompt_shield import PromptShield, ShieldUnavailable
from .tracing import span, trace_id

router=APIRouter(prefix='/api')
log=logging.getLogger(__name__)
SAFETY=re.compile(r'\b(burn(?:t|ing|ed)?|smok\w*|spark\w*|electric shock|overheat\w*|caught fire|smell.{0,25}(?:hot|melt|scorch)|tingl\w*)\b',re.I)
# 模型回复里不能出现"已经办好"的承诺（实际只记录模拟申请）
PROMISE=re.compile(r"\b(already refunded|has been refunded|have refunded|refund (?:has|was) been (?:issued|processed|sent|approved)|"
                   r"(?:i|we)(?:'ve| have)? (?:issued|processed|approved|arranged|sent|created|submitted|filed)\b|label (?:has been|was) sent|will refund you|"
                   r"guarantee(?:d)? (?:a|your) refund|has been cancelled|have cancelled)",re.I)
REVIEW_NOTE=' I have recorded a simulated review request; no real staff member has been notified.'
BUDGET_REPLY=('I could not finish checking this within the time and lookup limits, so I have not made any changes. '
              'Please ask again with the order number, or contact support. If a product seems unsafe, stop using it.')
SAFETY_REPLY=('Please stop using the product. Disconnect it from power if safe to do so. '
              'If there is immediate danger, contact local emergency services. '
              'Please contact the retailer directly for further assistance.')


def aware(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


@lru_cache
def get_playground():
    return Playground(Store(load_settings().database_url),FoundryChatAgent(),PromptShield())


class Playground:
    def __init__(self,store,agent,shield):
        self.store,self.agent,self.shield=store,agent,shield

    def view(self,row):
        return SessionView(self.store,row.customer_id,row.business_as_of,row.scenario_overrides)

    def customer(self,customer_id):
        return next(c for c in self.store.list_customers() if c.id==customer_id)

    def order_summary(self,o,view):
        return {'id':o.id,'status':o.status,'amount':f'{o.amount:.2f}','currency':o.currency,
                'delivered_at':o.delivered_at.isoformat() if o.delivered_at else None,
                'items':[{'sku':o.sku,'name':view.product(o.sku).name,'quantity':1}]}

    def scenarios(self):
        output=[]
        for s in scenario_catalog().values():
            c=self.store.get_customer(s.demo_key)
            if not c:continue
            v=SessionView(self.store,c.id,s.business_as_of,s.overrides)
            output.append({**s.model_dump(mode='json',exclude={'overrides'}),'display_name':c.display_name,
                'description':s.title,'examples':[s.example],
                'orders':[self.order_summary(o,v) for o in v.orders()[:10]]})
        return output

    def authenticated(self,db,token):
        if not token:raise HTTPException(401,'Please choose a customer scenario.')
        row=db.scalar(select(SessionRow).where(SessionRow.token_hash==hashlib.sha256(token.encode()).hexdigest()).with_for_update())
        if row is None or aware(row.expires_at)<=utcnow():raise HTTPException(401,'Session expired. Start a new conversation.')
        return row

    def proposal_data(self,db,p):
        action=db.scalar(select(ActionRow).where(ActionRow.proposal_id==p.id))
        return {'id':p.id,'type':p.action_type,'status':p.status,'order_id':p.order_id,**p.payload,
                **({'action_id':action.id,'result':action.result['message']} if action else {})}

    def snapshot(self,db,row):
        scenario=next((s for s in self.scenarios() if s['scenario_key']==row.scenario_key),None)
        v=self.view(row)
        if scenario is None:
            c=self.customer(row.customer_id)
            scenario={'scenario_key':row.scenario_key,'family':'legacy','title':'Previous conversation',
                      'variant':'Previous','demo_key':c.demo_key,'display_name':c.display_name,'examples':[]}
        scenario={**scenario,'orders':[self.order_summary(o,v) for o in v.orders()]}
        proposals={p.message_id:p for p in db.scalars(select(ProposalRow).where(ProposalRow.session_id==row.id))}
        messages=[]
        for m in db.scalars(select(MessageRow).where(MessageRow.session_id==row.id).order_by(MessageRow.created_at,MessageRow.id)):
            messages.append({'message_id':m.id,'role':m.role,'reply':m.content,'citations':m.citations,
                'tool_events':m.tool_events,'trace_id':m.trace_id,
                'proposal':self.proposal_data(db,proposals[m.id]) if m.id in proposals else None})
        return {'session_id':row.id,'scenario':scenario,'messages':messages,'business_date':str(row.business_as_of)}

    def flag_safety(self,db,row):
        row.safety_escalated=True
        db.execute(update(ProposalRow).where(ProposalRow.session_id==row.id,
                    ProposalRow.status=='pending_confirmation').values(status='cancelled',updated_at=utcnow()))

    def new_proposal(self,db,row,message,kind,payload,order_id=None,execute=False,validation=None):
        p=ProposalRow(id=str(uuid4()),session_id=row.id,message_id=message.id,order_id=order_id,
             action_type=kind,payload=payload,status='executed' if execute else 'pending_confirmation',
             validation=validation or {'allowed':True})
        db.add(p);db.flush()
        if execute:
            db.add(ActionRow(id=str(uuid4()),proposal_id=p.id,session_id=row.id,order_id=order_id,
                action_type=kind,idempotency_key=p.id,result={'message':'Simulated support review recorded.'}))
            db.flush()
        return p

    def save_turn(self,db,row,text,reply,trace,request_id,tools,status):
        user=MessageRow(id=str(uuid4()),session_id=row.id,role='user',content=text,trace_id=trace)
        db.add(user);db.flush()
        events=sorted(tools.events,key=lambda e:(e.get('batch',0),e.get('started_at') or e.get('observed_at') or ''))
        assistant=MessageRow(id=str(uuid4()),session_id=row.id,role='assistant',content=reply,trace_id=trace,
            tool_events=events,citations=[],observations=tools.observations)
        db.add(assistant);db.flush()
        return {'message_id':assistant.id,'role':'assistant','reply':reply,'citations':[],'tool_events':events,
                'proposal':None,'trace_id':trace,'request_id':request_id,'status':status}

    def chat(self,db,row,text,request_id):
        now=utcnow().timestamp()
        recent=[t for t in row.request_times if t>now-60]
        message_count=db.scalar(select(func.count()).select_from(MessageRow).where(MessageRow.session_id==row.id))
        if len(recent)>=8 or message_count>=60:raise HTTPException(429,'Conversation limit reached. Try later or start a new conversation.')
        row.request_times=recent+[now]
        trace=trace_id()
        safety=bool(SAFETY.search(text))
        if safety:self.flag_safety(db,row)
        try:
            with span('prompt_shields',request_id=request_id):
                blocked=self.shield.check(text,trace)
        except ShieldUnavailable:
            db.commit()
            raise HTTPException(503,SAFETY_REPLY if safety else 'Safety check unavailable. Please try again.')
        if blocked:
            db.commit()
            return {'message_id':str(uuid4()),'role':'assistant','reply':SAFETY_REPLY if safety else
                'I can help with orders and products. Please rephrase your support question.',
                'status':'blocked','citations':[],'tool_events':[],'proposal':None,'trace_id':trace,'request_id':request_id}
        view=self.view(row)
        customer=self.customer(row.customer_id)
        tools=ChatTools(self.store,customer,row.business_as_of,row.scenario_overrides)
        result=None
        if not row.safety_escalated:
            history=[{'role':m.role,'reply':m.content} for m in db.scalars(select(MessageRow).where(
                MessageRow.session_id==row.id).order_by(MessageRow.created_at,MessageRow.id))]
            try:
                result=self.agent.run(history+[{'role':'user','reply':text}],tools)
            except BudgetExceeded:
                # 达到调用次数或时长上限：安全结束，保留已发生的工具记录，不生成方案（设计 4.3）
                log.warning('agent_budget request_id=%s trace_id=%s calls=%d',request_id,trace,len(tools.events))
                return self.save_turn(db,row,text,BUDGET_REPLY,trace,request_id,tools,status='incomplete')
            except Exception as exc:
                log.warning('agent_failed request_id=%s trace_id=%s error_type=%s',request_id,trace,type(exc).__name__)
                db.commit()
                raise HTTPException(503,'The support agent is unavailable. Please try again.') from None
        reply=result.reply if result else SAFETY_REPLY+' A simulated safety review has been recorded.'
        policies=rules()['policies']
        citations=[{'policy_id':p,'title':policies[p]} for p in result.citations if p in policies] if result and tools.policy_search else []
        escalate=row.safety_escalated or (result and (result.intent=='escalation' or result.escalation_reason or (result.action and result.action.type=='escalate')))
        action=result.action if result else None
        proposal_payload=None
        validation={'allowed':False}
        with span('proposal.validate') as current:
            if escalate:
                self.flag_safety(db,row)
                if safety or not result or SAFETY.search(result.escalation_reason or ''):
                    reply=SAFETY_REPLY
                else:
                    # 非安全类升级：保留智能体查到的事实，再说明已记录模拟审核
                    base=result.reply.strip() if not PROMISE.search(result.reply) else 'This request needs manual review.'
                    reply=base+REVIEW_NOTE
                if safety or not result:citations=[{'policy_id':'W-2','title':policies['W-2']}]
                validation={'allowed':True,'reason':'support_review'}
            elif action:
                checked=tools.verified.get(action.order_id,{})
                order=view.own_order(action.order_id)
                fresh=eligibility(order,view.today,checked.get('reason','return')) if order else {}
                try:amount_matches=Decimal(action.amount)==Decimal(checked.get('amount','-1'))
                except (InvalidOperation,TypeError):amount_matches=False
                valid=(checked.get('eligibility')=='eligible' and fresh.get('eligibility')=='eligible'
                    and tools.policy_search
                    and action.sku==checked.get('sku') and amount_matches and action.currency=='DKK')
                duplicate=db.scalar(select(ProposalRow.id).where(ProposalRow.session_id==row.id,
                    ProposalRow.order_id==action.order_id,ProposalRow.action_type=='create_return_request',
                    ProposalRow.status.in_(['pending_confirmation','executed'])))
                if valid and not duplicate:
                    proposal_payload={'sku':checked['sku'],'amount':checked['amount'],'currency':'DKK','reason':checked['reason']}
                    # 金额和订单号由验证过的字段渲染；智能体的其余说明保留（仍做承诺检查）
                    verified=(f"Order #{order.id} qualifies for a simulated return request. The refund ceiling is DKK {checked['amount']}, subject to return inspection. Confirm below to record the request.")
                    reply=verified if PROMISE.search(result.reply) else result.reply.strip()+'\n\n'+verified
                    validation={'allowed':True,'policy_version':checked['policy_version'],'eligibility':checked['eligibility']}
                else:
                    reply='There is already a return request for this order.' if duplicate else 'I could not validate a return request against the policy. Please clarify the order or contact support.'
            elif PROMISE.search(reply):
                reply='No business action has been executed. Please clarify your request so I can check the available options.'
            current.set_attribute('allowed',validation['allowed'])
        user=MessageRow(id=str(uuid4()),session_id=row.id,role='user',content=text,trace_id=trace)
        db.add(user);db.flush()
        assistant=MessageRow(id=str(uuid4()),session_id=row.id,role='assistant',content=reply,trace_id=trace,
            tool_events=sorted(tools.events,key=lambda e:(e.get('batch',0),e.get('started_at') or e.get('observed_at') or '')),
            citations=citations,observations=tools.observations)
        db.add(assistant);db.flush()
        proposal=None
        if escalate:
            proposal=self.new_proposal(db,row,assistant,'escalate',{},execute=True,validation=validation)
        elif proposal_payload:
            proposal=self.new_proposal(db,row,assistant,'create_return_request',proposal_payload,action.order_id,validation=validation)
        return {'message_id':assistant.id,'role':'assistant','reply':reply,'citations':citations,
                'tool_events':assistant.tool_events,'proposal':self.proposal_data(db,proposal) if proposal else None,
                'trace_id':trace,'request_id':request_id,'status':'completed'}


class SessionIn(BaseModel):
    model_config=ConfigDict(extra='forbid')
    demo_key: str = Field(max_length=32)
    scenario_key: str | None = Field(default=None,max_length=80)


class ChatIn(BaseModel):
    model_config=ConfigDict(extra='forbid')
    message: str = Field(min_length=1,max_length=2000)


def bearer(authorization: str | None = Header(default=None)):
    return authorization[7:] if authorization and authorization.startswith('Bearer ') else None


@router.get('/scenarios')
def scenarios(svc=Depends(get_playground)):
    return svc.scenarios()


@router.post('/sessions')
def sessions(body:SessionIn,svc=Depends(get_playground)):
    s=scenario_catalog().get(body.scenario_key) if body.scenario_key else next((s for s in scenario_catalog().values() if s.demo_key==body.demo_key),None)
    c=svc.store.get_customer(body.demo_key)
    if not s or not c or s.demo_key!=body.demo_key:raise HTTPException(404,'Scenario not found')
    overrides=validate_overrides(svc.store,c.id,s.overrides)
    token=secrets.token_urlsafe(32)
    with svc.store.session() as db,db.begin():
        row=SessionRow(id=str(uuid4()),customer_id=c.id,token_hash=hashlib.sha256(token.encode()).hexdigest(),
            expires_at=utcnow()+timedelta(hours=int(os.getenv('SESSION_TTL_HOURS','24'))),
            scenario_key=s.scenario_key,scenario_overrides=overrides,
            business_as_of=date.fromisoformat(os.getenv('DEMO_TODAY') or str(s.business_as_of)))
        db.add(row);db.flush()
        return {**svc.snapshot(db,row),'token':token}


@router.get('/session')
def session(token=Depends(bearer),svc=Depends(get_playground)):
    with svc.store.session() as db,db.begin():return svc.snapshot(db,svc.authenticated(db,token))


@router.post('/chat')
def chat(body:ChatIn,request:Request,token=Depends(bearer),svc=Depends(get_playground)):
    if not body.message.strip():raise HTTPException(422,'Please enter a message.')
    request_id=getattr(request.state,'request_id',str(uuid4()))
    with span('chat',request_id=request_id),svc.store.session() as db,db.begin():
        row=svc.authenticated(db,token)
        return svc.chat(db,row,body.message.strip(),request_id)


def change_proposal(pid,command,token,svc):
    try:UUID(pid)
    except ValueError:raise HTTPException(404,'Proposal not found')
    with span('proposal.'+command),svc.store.session() as db,db.begin():
        row=svc.authenticated(db,token)
        p=db.scalar(select(ProposalRow).where(ProposalRow.id==pid,ProposalRow.session_id==row.id).with_for_update())
        if not p:raise HTTPException(404,'Proposal not found')
        if p.status=='executed' and command=='confirm':return svc.proposal_data(db,p)
        if row.safety_escalated and p.action_type=='create_return_request':raise HTTPException(409,'Safety review is required before any return.')
        if p.status!='pending_confirmation':raise HTTPException(409,'Proposal is no longer pending')
        if command=='cancel':p.status='cancelled'
        else:
            order=svc.view(row).own_order(p.order_id)
            fresh=eligibility(order,row.business_as_of,p.payload['reason']) if order else {}
            if fresh.get('eligibility')!='eligible' or fresh.get('amount')!=p.payload['amount'] or (utcnow()-aware(p.created_at)).total_seconds()>3600:
                p.status='expired'
            else:
                existing=db.scalar(select(ActionRow).where(ActionRow.session_id==row.id,
                    ActionRow.order_id==p.order_id,ActionRow.action_type=='create_return_request'))
                if existing:raise HTTPException(409,'A return request already exists for this order')
                db.add(ActionRow(id=str(uuid4()),proposal_id=p.id,session_id=row.id,order_id=p.order_id,
                    action_type=p.action_type,idempotency_key=p.id,result={'message':'Simulated return request recorded.'}))
                p.status='executed'
        p.updated_at=utcnow();db.flush()
        return svc.proposal_data(db,p)


@router.post('/proposals/{pid}/confirm')
def confirm(pid:str,token=Depends(bearer),svc=Depends(get_playground)):
    return change_proposal(pid,'confirm',token,svc)


@router.post('/proposals/{pid}/cancel')
def cancel(pid:str,token=Depends(bearer),svc=Depends(get_playground)):
    return change_proposal(pid,'cancel',token,svc)
