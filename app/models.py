"""Validated business data shared by seed, scenarios and tools."""
from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field


class Product(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra='forbid')
    sku: str
    name: str
    price: Decimal = Field(ge=0, decimal_places=2)
    stock: int = Field(ge=0)
    is_electrical: bool


class Customer(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra='forbid')
    id: str
    display_name: str
    demo_key: str


class Order(BaseModel):
    model_config = ConfigDict(from_attributes=True, extra='forbid')
    id: str
    customer_id: str
    sku: str
    amount: Decimal = Field(ge=0, decimal_places=2)
    currency: Literal['DKK'] = 'DKK'
    status: Literal['processing','in_transit','delivered','returned','refunded','cancelled']
    ordered_at: datetime
    shipped_at: datetime | None = None
    delivered_at: datetime | None = None
    estimated_delivery_date: date | None = None
    tracking_ref: str | None = None
    return_shipping_status: Literal['not_requested','in_transit','received'] = 'not_requested'
    return_received_at: datetime | None = None
    refund_status: Literal['not_requested','pending','processing','completed','failed'] = 'not_requested'
    refund_amount: Decimal | None = Field(default=None, ge=0, decimal_places=2)
    refund_requested_at: datetime | None = None
    refund_completed_at: datetime | None = None
