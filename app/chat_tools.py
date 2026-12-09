"""Eight read-only capabilities and a generic measured, budgeted dispatcher."""
import json
import os
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4
from pydantic import BaseModel, ConfigDict, Field, model_validator
from .scenarios import SessionView
from .policy import eligibility as check_policy, business_date, add_workdays, rules
from .tracing import span
from opentelemetry import context as otel_context


def envelope(status='ok',data=None,error_code=None):
    return {'status':status,'data':data,'error_code':error_code}


class Args(BaseModel):
    model_config=ConfigDict(extra='forbid')


class CustomerOrdersArgs(Args):
    query: str | None = Field(default=None,max_length=100)
    limit: int = Field(default=5,ge=1,le=10)


class OrderArgs(Args):
    order_id: str = Field(min_length=1,max_length=64)


class ShippingArgs(OrderArgs):
    direction: Literal['outbound','return']='outbound'


class ProductArgs(Args):
    sku: str | None = Field(default=None,max_length=32)
    query: str | None = Field(default=None,max_length=100)

    @model_validator(mode='after')
    def one_key(self):
        if bool(self.sku)==bool(self.query):
            raise ValueError('Provide exactly one SKU or query')
        return self


class InventoryArgs(Args):
    sku: str = Field(min_length=1,max_length=32)


class EligibilityArgs(OrderArgs):
    reason: Literal['return','defective','cancel','exchange']


class DifferenceArgs(OrderArgs):
    target_sku: str = Field(min_length=1,max_length=32)


STOPWORDS={'the','a','an','my','i','me','of','for','and','or','order','orders','item','product','bought','recently','new','old'}


def customer_orders(view,args):
    orders=view.orders()
    if args.query:
        # 任一关键词命中即算候选，按命中数排序；是否唯一由智能体判断，不唯一就问顾客
        terms=[t for t in re.findall(r'[a-z0-9]+',args.query.casefold()) if t not in STOPWORDS]
        def hits(o):
            words=set(re.findall(r'[a-z0-9]+',(view.product(o.sku).name+' '+o.sku).casefold()))
            return sum(any(w.startswith(t) or t.startswith(w) for w in words if len(w)>2) for t in terms)
        ranked=sorted(((hits(o),i,o) for i,o in enumerate(orders)),key=lambda x:(-x[0],x[1]))
        orders=[o for h,_,o in ranked if h>0]
    return envelope(data={'orders':[{'order_id':o.id,'sku':o.sku,'product_name':view.product(o.sku).name}
                                    for o in orders[:args.limit]],'has_more':len(orders)>args.limit})


def order_details(view,args):
    o=view.own_order(args.order_id)
    return envelope(data={'order_id':o.id,'sku':o.sku,'amount':f'{o.amount:.2f}','currency':o.currency,
                          'status':o.status,'ordered_at':o.ordered_at.isoformat(),
                          'delivered_at':o.delivered_at.isoformat() if o.delivered_at else None}) if o else envelope('not_found',error_code='not_found')


def shipping_status(view,args):
    o=view.own_order(args.order_id)
    if not o:return envelope('not_found',error_code='not_found')
    data={'order_id':o.id,'direction':args.direction}
    if args.direction=='return':
        data.update(status=o.return_shipping_status,received_at=o.return_received_at.isoformat() if o.return_received_at else None)
    else:
        data.update(status=o.status,tracking_ref=o.tracking_ref,
                    estimated_delivery_date=str(o.estimated_delivery_date) if o.estimated_delivery_date else None,
                    delivered_at=o.delivered_at.isoformat() if o.delivered_at else None)
    return envelope(data=data)


def product_details(view,args):
    if args.sku:
        p=view.product(args.sku)
        candidates=[p] if p else []
    else:
        words=args.query.casefold().split()
        candidates=[p for p in view.products() if all(w in (p.name+' '+p.sku).casefold() for w in words)][:5]
    return envelope(data={'products':[p.model_dump(mode='json',exclude={'stock'}) for p in candidates],
                          'requires_clarification':len(candidates)>1}) if candidates else envelope('not_found',error_code='not_found')


def inventory(view,args):
    p=view.product(args.sku)
    return envelope(data={'sku':p.sku,'stock':p.stock,'replacement_available':p.stock>0}) if p else envelope('not_found',error_code='not_found')


def return_eligibility(view,args):
    o=view.own_order(args.order_id)
    return envelope(data=check_policy(o,view.today,args.reason)) if o else envelope('not_found',error_code='not_found')


def refund_status(view,args):
    o=view.own_order(args.order_id)
    if not o:return envelope('not_found',error_code='not_found')
    deadline=add_workdays(business_date(o.return_received_at),rules()['refund_business_days']) if o.return_received_at else None
    return envelope(data={'order_id':o.id,'status':o.refund_status,
        'amount':f'{o.refund_amount:.2f}' if o.refund_amount is not None else None,'currency':o.currency,
        'requested_at':o.refund_requested_at.isoformat() if o.refund_requested_at else None,
        'completed_at':o.refund_completed_at.isoformat() if o.refund_completed_at else None,
        'processing_deadline':str(deadline) if deadline else None,
        'overdue':deadline is not None and view.today>deadline and o.refund_status not in ('completed','not_requested')})


def price_difference(view,args):
    o=view.own_order(args.order_id)
    p=view.product(args.target_sku)
    if not o or not p:return envelope('not_found',error_code='not_found')
    return envelope(data={'order_id':o.id,'target_sku':p.sku,'original_amount':f'{o.amount:.2f}',
        'target_price':f'{p.price:.2f}','difference':f'{p.price-o.amount:.2f}',
        'currency':o.currency,'is_estimate':True})


SPECS={
 'get_customer_orders':('List the current customer\'s orders, optionally filtered by product words (any word may match, best matches first). Call without query to list all orders. Clarify if several candidates fit.',CustomerOrdersArgs,customer_orders),
 'get_order_details':('Read an owned order: SKU, original transaction amount, status and delivery date.',OrderArgs,order_details),
 'get_shipping_status':('Read outbound shipment or return shipment status; direction must match the investigation.',ShippingArgs,shipping_status),
 'get_product_details':('Find product facts by exactly one SKU or query. Search can return multiple candidates; do not guess.',ProductArgs,product_details),
 'check_inventory':('Check stock and replacement availability for a known SKU.',InventoryArgs,inventory),
 'check_return_eligibility':('Determine eligible, ineligible or needs_review for return, defective, cancellation or exchange. Use authoritative amount and policy ID.',EligibilityArgs,return_eligibility),
 'get_refund_status':('Read refund status, amount, dates, five-business-day deadline and overdue flag. Check return shipping separately when needed.',OrderArgs,refund_status),
 'calculate_price_difference':('Calculate target current price minus owned order original transaction amount using Decimal; only an estimate.',DifferenceArgs,price_difference),
}


class BudgetExceeded(Exception):
    pass


class ChatTools:
    def __init__(self,store,customer,today,overrides=None):
        self.ctx=SessionView(store,customer.id,today,overrides)
        self.events=[]
        self.verified={}
        self.observations={}
        self.policy_search=False
        self.lock=threading.Lock()
        self.cache={}
        self.call_count=0
        self.managed_calls=0
        self.limit=min(int(os.getenv('MAX_TOOL_CALLS','12')),32)
        self.deadline=time.monotonic()+float(os.getenv('MAX_AGENT_RUN_SECONDS','45'))

    def remaining(self):
        seconds=self.deadline-time.monotonic()
        if seconds<=0:raise BudgetExceeded('Run deadline reached')
        return seconds

    def safe_arguments(self,args):
        out={}
        for k,v in args.items():
            if k in ('direction','reason','limit'):out[k]=v
            elif k=='order_id':out[k]=v if self.ctx.own_order(v) else '<unavailable>'
            elif k in ('sku','target_sku'):out[k]=v if self.ctx.product(v) else '<unavailable>'
            elif k=='query':out[k]='<product search>'
        return out

    def dispatch(self,name,args,batch=1,execution='sequential',call_id=None):
        self.remaining()
        event_id=str(uuid4())
        spec=SPECS.get(name)
        try:
            if not spec:raise ValueError('Unknown tool')
            validated=spec[1].model_validate(args)
            parameters=validated.model_dump(exclude_none=True)
        except (ValueError,TypeError):
            parameters={}
            validated=None
        # Cache by canonical validated input. A cache hit is not another business query.
        key=json.dumps([name,parameters],sort_keys=True)
        with self.lock:
            cached=self.cache.get(key) if validated else None
        attempts=1 if cached else 2
        for attempt in range(1,attempts+1):
            self.remaining()
            start=datetime.now(timezone.utc);tick=time.monotonic()
            if not cached:
                with self.lock:
                    if self.call_count+self.managed_calls>=self.limit:raise BudgetExceeded('Tool budget reached')
                    self.call_count+=1
            with span('tool.'+name if spec else 'tool.invalid',tool_name=name if spec else 'unknown',batch=batch,attempt=attempt):
                try:
                    result=cached or (spec[2](self.ctx,validated) if validated else envelope('invalid_input',error_code='invalid_arguments'))
                except Exception:
                    result=envelope('unavailable',error_code='tool_unavailable')
            end=datetime.now(timezone.utc)
            event={'id':event_id+'-'+str(attempt),'call_id':call_id,'name':name if spec else 'unknown_tool',
                'arguments':self.safe_arguments(parameters),'summary':self.summary(name,result),
                'status':'cached' if cached else 'success' if result['status']=='ok' else 'error',
                'error_code':result['error_code'],'batch':batch,'attempt':attempt,'execution':execution,
                'started_at':start.isoformat(),'ended_at':end.isoformat(),
                'duration_ms':round((time.monotonic()-tick)*1000,3),'executed':not bool(cached)}
            with self.lock:
                self.events.append(event)
                if result['status']=='ok':
                    self.cache[key]=result
                    self.observations[name+':'+json.dumps(parameters,sort_keys=True)]=result['data']
                    if name=='check_return_eligibility':self.verified[parameters['order_id']]=result['data']
            if result['status']!='unavailable':return result
        return result

    @staticmethod
    def summary(name,result):
        if result['status']!='ok':return {'not_found':'Record unavailable','invalid_input':'Invalid tool arguments','unavailable':'Lookup temporarily unavailable'}[result['status']]
        d=result['data']
        if name=='get_customer_orders':return f"{len(d['orders'])} matching orders"
        if name=='check_inventory':return f"Stock: {d['stock']}"
        if name=='check_return_eligibility':return f"{d['eligibility']} · DKK {d['amount']}"
        if name=='calculate_price_difference':return f"Estimated difference: DKK {d['difference']}"
        if name in ('get_shipping_status','get_refund_status'):return 'Status: '+d['status']
        if name=='get_product_details':return f"{len(d['products'])} matching products"
        return 'Owned order verified'

    def dispatch_batch(self,calls,batch):
        workers=min(int(os.getenv('MAX_PARALLEL_TOOLS','4')),len(calls),4)
        # SQLite in-memory uses one shared connection; do not pretend its calls are parallel.
        if self.ctx.store.engine.dialect.name=='sqlite':workers=1
        mode='parallel' if workers>1 else 'sequential'
        def execute(call):
            try:args=json.loads(call.arguments or '{}')
            except (ValueError,TypeError):args=None
            return {'type':'function_call_output','call_id':call.call_id,
                    'output':json.dumps(self.dispatch(call.name,args,batch,mode,call.call_id))}
        if workers==1:return [execute(c) for c in calls]
        parent=otel_context.get_current()
        def wrapped(call):
            token=otel_context.attach(parent)
            try:return execute(call)
            finally:otel_context.detach(token)
        with ThreadPoolExecutor(max_workers=workers) as pool:
            return list(pool.map(wrapped,calls))
