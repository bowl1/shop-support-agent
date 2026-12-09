"""Relational business records and isolated runtime state (SQLAlchemy 2)."""
from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4
from sqlalchemy import (JSON, Boolean, CheckConstraint, Date, DateTime, ForeignKey,
    ForeignKeyConstraint, Index, Integer, Numeric, String, Text, UniqueConstraint, Uuid)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

JSONType = JSON().with_variant(JSONB(), 'postgresql')
UUID = Uuid(as_uuid=False)


def utcnow():
    return datetime.now(timezone.utc)


def identifier():
    return str(uuid4())


class Base(DeclarativeBase):
    pass


class CustomerRow(Base):
    __tablename__ = 'customers'
    id: Mapped[str] = mapped_column(UUID, primary_key=True)
    display_name: Mapped[str] = mapped_column(String(200))
    demo_key: Mapped[str] = mapped_column(String(32), unique=True)


class ProductRow(Base):
    __tablename__ = 'products'
    __table_args__ = (CheckConstraint('price >= 0'), CheckConstraint('stock >= 0'))
    sku: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    price: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    stock: Mapped[int] = mapped_column(Integer)
    is_electrical: Mapped[bool] = mapped_column(Boolean)


class OrderRow(Base):
    __tablename__ = 'orders'
    __table_args__ = (CheckConstraint('amount >= 0'), CheckConstraint("currency = 'DKK'"),
        CheckConstraint("status IN ('processing','in_transit','delivered','returned','refunded','cancelled')"),
        CheckConstraint("return_shipping_status IN ('not_requested','in_transit','received')"),
        CheckConstraint("refund_status IN ('not_requested','pending','processing','completed','failed')"),
        CheckConstraint('refund_amount IS NULL OR refund_amount >= 0'))
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    customer_id: Mapped[str] = mapped_column(ForeignKey('customers.id'), index=True)
    sku: Mapped[str] = mapped_column(ForeignKey('products.sku'))
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2))
    currency: Mapped[str] = mapped_column(String(3), default='DKK')
    status: Mapped[str] = mapped_column(String(20))
    ordered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    shipped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    estimated_delivery_date: Mapped[date | None] = mapped_column(Date)
    tracking_ref: Mapped[str | None] = mapped_column(String(80))
    return_shipping_status: Mapped[str] = mapped_column(String(20), default='not_requested')
    return_received_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    refund_status: Mapped[str] = mapped_column(String(20), default='not_requested')
    refund_amount: Mapped[Decimal | None] = mapped_column(Numeric(12, 2))
    refund_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    refund_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class SessionRow(Base):
    __tablename__ = 'sessions'
    id: Mapped[str] = mapped_column(UUID, primary_key=True, default=identifier)
    customer_id: Mapped[str] = mapped_column(ForeignKey('customers.id'))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    foundry_conversation_id: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    scenario_key: Mapped[str] = mapped_column(String(80))
    scenario_overrides: Mapped[dict] = mapped_column(JSONType)
    business_as_of: Mapped[date] = mapped_column(Date)
    safety_escalated: Mapped[bool] = mapped_column(Boolean, default=False)
    request_times: Mapped[list] = mapped_column(JSONType, default=list)


class MessageRow(Base):
    __tablename__ = 'messages'
    __table_args__ = (UniqueConstraint('id', 'session_id'),
                     Index('ix_messages_session_created', 'session_id', 'created_at'),
                     CheckConstraint("role IN ('user','assistant')"))
    id: Mapped[str] = mapped_column(UUID, primary_key=True, default=identifier)
    session_id: Mapped[str] = mapped_column(ForeignKey('sessions.id', ondelete='CASCADE'))
    role: Mapped[str] = mapped_column(String(16))
    content: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    trace_id: Mapped[str | None] = mapped_column(String(64))
    tool_events: Mapped[list] = mapped_column(JSONType, default=list)
    citations: Mapped[list] = mapped_column(JSONType, default=list)
    observations: Mapped[dict] = mapped_column(JSONType, default=dict)


class ProposalRow(Base):
    __tablename__ = 'proposals'
    __table_args__ = (UniqueConstraint('id', 'session_id'),
        ForeignKeyConstraint(['message_id','session_id'], ['messages.id','messages.session_id'], ondelete='CASCADE'),
        Index('ix_proposals_session_status', 'session_id', 'status'),
        CheckConstraint("status IN ('pending_confirmation','executed','cancelled','failed','expired','blocked')"),
        CheckConstraint("action_type IN ('create_return_request','escalate')"))
    id: Mapped[str] = mapped_column(UUID, primary_key=True, default=identifier)
    session_id: Mapped[str] = mapped_column(ForeignKey('sessions.id', ondelete='CASCADE'))
    message_id: Mapped[str] = mapped_column(UUID)
    order_id: Mapped[str | None] = mapped_column(ForeignKey('orders.id'))
    action_type: Mapped[str] = mapped_column(String(40))
    payload: Mapped[dict] = mapped_column(JSONType)
    status: Mapped[str] = mapped_column(String(24))
    validation: Mapped[dict] = mapped_column(JSONType)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)


class ActionRow(Base):
    __tablename__ = 'actions'
    __table_args__ = (ForeignKeyConstraint(['proposal_id','session_id'], ['proposals.id','proposals.session_id'], ondelete='CASCADE'),
        UniqueConstraint('session_id','order_id','action_type'))
    id: Mapped[str] = mapped_column(UUID, primary_key=True, default=identifier)
    proposal_id: Mapped[str] = mapped_column(UUID, unique=True)
    session_id: Mapped[str] = mapped_column(ForeignKey('sessions.id', ondelete='CASCADE'))
    order_id: Mapped[str | None] = mapped_column(ForeignKey('orders.id'))
    action_type: Mapped[str] = mapped_column(String(40))
    idempotency_key: Mapped[str] = mapped_column(String(200), unique=True)
    result: Mapped[dict] = mapped_column(JSONType)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
