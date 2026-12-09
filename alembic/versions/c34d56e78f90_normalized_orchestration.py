"""Normalize v1.1 state without discarding conversations or business amounts.

Single-product orders are preserved. Multi-product orders are split into stable
suffixed IDs with their original total allocated across the constituent products.
"""
from datetime import datetime, date, time, timezone, timedelta
from decimal import Decimal
from uuid import uuid5, NAMESPACE_URL, UUID
from alembic import op
import sqlalchemy as sa

revision='c34d56e78f90'
down_revision='b23c45d67e89'
branch_labels=None
depends_on=None


def uid(key):
    return str(uuid5(NAMESPACE_URL,key))


def timestamp(value):
    return datetime.combine(value,time(12),timezone.utc) if value else None


def upgrade():
    bind=op.get_bind()
    meta=sa.MetaData()
    old={n:sa.Table(n,meta,autoload_with=bind) for n in ('customers','products','orders','order_lines','chat_sessions')}
    data={n:[dict(r) for r in bind.execute(sa.select(t)).mappings()] for n,t in old.items()}
    # Validate before performing any DDL. Quantity >1 needs a dedicated migration.
    if any(l['qty']!=1 for l in data['order_lines']):
        raise RuntimeError('Cannot normalize quantity>1 without a separate migration')
    for name in ('chat_sessions','order_lines','orders','products','customers'):
        op.rename_table(name,'v11_'+name)
    # PostgreSQL keeps index names after table rename; make room for the new schema.
    inspector=sa.inspect(bind)
    for name in ('customers','products','orders','order_lines','chat_sessions'):
        pk=inspector.get_pk_constraint('v11_'+name).get('name')
        indexes={i['name'] for i in inspector.get_indexes('v11_'+name)}
        if pk:indexes.add(pk)
        for index in indexes:
            op.execute(sa.text('ALTER INDEX "'+index+'" RENAME TO "v11_'+index+'"'))
    op.execute('\nCREATE TABLE customers (\n\tid UUID NOT NULL, \n\tdisplay_name VARCHAR(200) NOT NULL, \n\tdemo_key VARCHAR(32) NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE (demo_key)\n)\n\n')
    op.execute('\nCREATE TABLE products (\n\tsku VARCHAR(32) NOT NULL, \n\tname VARCHAR(200) NOT NULL, \n\tprice NUMERIC(12, 2) NOT NULL, \n\tstock INTEGER NOT NULL, \n\tis_electrical BOOLEAN NOT NULL, \n\tPRIMARY KEY (sku), \n\tCHECK (price >= 0), \n\tCHECK (stock >= 0)\n)\n\n')
    op.execute("\nCREATE TABLE orders (\n\tid VARCHAR(64) NOT NULL, \n\tcustomer_id UUID NOT NULL, \n\tsku VARCHAR(32) NOT NULL, \n\tamount NUMERIC(12, 2) NOT NULL, \n\tcurrency VARCHAR(3) NOT NULL, \n\tstatus VARCHAR(20) NOT NULL, \n\tordered_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tshipped_at TIMESTAMP WITH TIME ZONE, \n\tdelivered_at TIMESTAMP WITH TIME ZONE, \n\testimated_delivery_date DATE, \n\ttracking_ref VARCHAR(80), \n\treturn_shipping_status VARCHAR(20) NOT NULL, \n\treturn_received_at TIMESTAMP WITH TIME ZONE, \n\trefund_status VARCHAR(20) NOT NULL, \n\trefund_amount NUMERIC(12, 2), \n\trefund_requested_at TIMESTAMP WITH TIME ZONE, \n\trefund_completed_at TIMESTAMP WITH TIME ZONE, \n\tPRIMARY KEY (id), \n\tCHECK (amount >= 0), \n\tCHECK (currency = 'DKK'), \n\tCHECK (status IN ('processing','in_transit','delivered','returned','refunded','cancelled')), \n\tCHECK (return_shipping_status IN ('not_requested','in_transit','received')), \n\tCHECK (refund_status IN ('not_requested','pending','processing','completed','failed')), \n\tCHECK (refund_amount IS NULL OR refund_amount >= 0), \n\tFOREIGN KEY(customer_id) REFERENCES customers (id), \n\tFOREIGN KEY(sku) REFERENCES products (sku)\n)\n\n")
    op.execute('CREATE INDEX ix_orders_customer_id ON orders (customer_id)')
    op.execute('\nCREATE TABLE sessions (\n\tid UUID NOT NULL, \n\tcustomer_id UUID NOT NULL, \n\ttoken_hash VARCHAR(64) NOT NULL, \n\tfoundry_conversation_id VARCHAR(200), \n\tcreated_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\texpires_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tscenario_key VARCHAR(80) NOT NULL, \n\tscenario_overrides JSONB NOT NULL, \n\tbusiness_as_of DATE NOT NULL, \n\tsafety_escalated BOOLEAN NOT NULL, \n\trequest_times JSONB NOT NULL, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(customer_id) REFERENCES customers (id), \n\tUNIQUE (token_hash)\n)\n\n')
    op.execute('CREATE INDEX ix_sessions_expires_at ON sessions (expires_at)')
    op.execute("\nCREATE TABLE messages (\n\tid UUID NOT NULL, \n\tsession_id UUID NOT NULL, \n\trole VARCHAR(16) NOT NULL, \n\tcontent TEXT NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\ttrace_id VARCHAR(64), \n\ttool_events JSONB NOT NULL, \n\tcitations JSONB NOT NULL, \n\tobservations JSONB NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE (id, session_id), \n\tCHECK (role IN ('user','assistant')), \n\tFOREIGN KEY(session_id) REFERENCES sessions (id) ON DELETE CASCADE\n)\n\n")
    op.execute('CREATE INDEX ix_messages_session_created ON messages (session_id, created_at)')
    op.execute("\nCREATE TABLE proposals (\n\tid UUID NOT NULL, \n\tsession_id UUID NOT NULL, \n\tmessage_id UUID NOT NULL, \n\torder_id VARCHAR(64), \n\taction_type VARCHAR(40) NOT NULL, \n\tpayload JSONB NOT NULL, \n\tstatus VARCHAR(24) NOT NULL, \n\tvalidation JSONB NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tupdated_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tPRIMARY KEY (id), \n\tUNIQUE (id, session_id), \n\tFOREIGN KEY(message_id, session_id) REFERENCES messages (id, session_id) ON DELETE CASCADE, \n\tCHECK (status IN ('pending_confirmation','executed','cancelled','failed','expired','blocked')), \n\tCHECK (action_type IN ('create_return_request','escalate')), \n\tFOREIGN KEY(session_id) REFERENCES sessions (id) ON DELETE CASCADE, \n\tFOREIGN KEY(order_id) REFERENCES orders (id)\n)\n\n")
    op.execute('CREATE INDEX ix_proposals_session_status ON proposals (session_id, status)')
    op.execute('\nCREATE TABLE actions (\n\tid UUID NOT NULL, \n\tproposal_id UUID NOT NULL, \n\tsession_id UUID NOT NULL, \n\torder_id VARCHAR(64), \n\taction_type VARCHAR(40) NOT NULL, \n\tidempotency_key VARCHAR(200) NOT NULL, \n\tresult JSONB NOT NULL, \n\tcreated_at TIMESTAMP WITH TIME ZONE NOT NULL, \n\tPRIMARY KEY (id), \n\tFOREIGN KEY(proposal_id, session_id) REFERENCES proposals (id, session_id) ON DELETE CASCADE, \n\tUNIQUE (session_id, order_id, action_type), \n\tUNIQUE (proposal_id), \n\tFOREIGN KEY(session_id) REFERENCES sessions (id) ON DELETE CASCADE, \n\tFOREIGN KEY(order_id) REFERENCES orders (id), \n\tUNIQUE (idempotency_key)\n)\n\n')
    newmeta=sa.MetaData()
    tables={n:sa.Table(n,newmeta,autoload_with=bind) for n in ('customers','products','orders','sessions','messages','proposals','actions')}
    customer_ids={c['id']:uid('hygge-customer:'+c['id']) for c in data['customers']}
    for c in data['customers']:
        bind.execute(tables['customers'].insert().values(id=customer_ids[c['id']],display_name=c['name'],demo_key=c['id']))
    for p in data['products']:
        bind.execute(tables['products'].insert().values(**p))
    for o in data['orders']:
        lines=sorted([l for l in data['order_lines'] if l['order_id']==o['id']],key=lambda l:l['id'])
        if not lines:raise RuntimeError('Order has no item')
        total=Decimal(o['total'])
        base=sum(Decimal(l['unit_price']) for l in lines)
        allocated=Decimal('0')
        for i,line in enumerate(lines):
            amount=(total*Decimal(line['unit_price'])/base).quantize(Decimal('.01')) if i<len(lines)-1 and base else total-allocated
            allocated+=amount
            bind.execute(tables['orders'].insert().values(id=o['id']+('-'+str(i+1) if i else ''),
                customer_id=customer_ids[o['customer_id']],sku=line['sku'],amount=amount,currency='DKK',status=o['status'],
                ordered_at=timestamp(o['order_date']),shipped_at=timestamp(o['shipped_date']),delivered_at=timestamp(o['delivered_date']),
                tracking_ref=o['tracking_number'],return_shipping_status='not_requested',refund_status='not_requested'))
        assert allocated==total
    now=datetime.now(timezone.utc)
    defaults={'C01':'return_recent','C02':'refund_received','C11':'multi_orders','C16':'exchange_lamp','C17':'replacement_stock'}
    for oldsession in data['chat_sessions']:
        state=oldsession['state'];sid=oldsession['id']
        created=oldsession['expires_at']-timedelta(hours=24)
        bind.execute(tables['sessions'].insert().values(id=sid,customer_id=customer_ids[oldsession['customer_id']],
            token_hash=oldsession['token_hash'],created_at=created,expires_at=oldsession['expires_at'],
            scenario_key=defaults.get(oldsession['customer_id'],'legacy'),scenario_overrides={},business_as_of=date(2026,12,1),
            safety_escalated=state.get('safety_escalated',False),request_times=state.get('requests',[])))
        written=set()
        for i,m in enumerate(state.get('messages',[])):
            mid=m['message_id']
            bind.execute(tables['messages'].insert().values(id=mid,session_id=sid,role=m['role'],content=m['reply'],
                created_at=created+timedelta(milliseconds=i),trace_id=m.get('trace_id'),
                tool_events=[{**e,'execution':'legacy','started_at':None,'ended_at':None,'duration_ms':None,'batch':0} for e in m.get('tool_events',[])],
                citations=m.get('citations',[]),observations={}))
            proposal=m.get('proposal')
            if not proposal or proposal['id'] in written:continue
            p=state.get('proposals',{}).get(proposal['id'],proposal)
            written.add(p['id'])
            payload={k:p[k] for k in ('sku','amount','currency') if k in p}
            if p['type']=='create_return_request':payload['reason']='return'
            bind.execute(tables['proposals'].insert().values(id=p['id'],session_id=sid,message_id=mid,order_id=p.get('order_id'),
                action_type=p['type'],payload=payload,status=p['status'],validation={'migrated_from':'1.1'},
                created_at=datetime.fromtimestamp(p.get('created_at',created.timestamp()),timezone.utc),updated_at=now))
            if p['status']=='executed':
                bind.execute(tables['actions'].insert().values(id=p.get('action_id') or uid('hygge-action:'+p['id']),
                    proposal_id=p['id'],session_id=sid,order_id=p.get('order_id'),action_type=p['type'],
                    idempotency_key=p['id'],result={'message':p.get('result','Previously recorded request.')},created_at=now))
    # Every old record has been copied before removing the retired storage structures.
    for name in ('chat_sessions','order_lines','orders','products','customers'):
        op.drop_table('v11_'+name)


def downgrade():
    raise RuntimeError('The normalized schema cannot be downgraded automatically; restore a prior database snapshot instead.')
