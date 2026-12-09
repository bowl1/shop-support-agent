"""Whitelist-only fixture variants, frozen per session and shared by every validator."""
import json
from functools import lru_cache
from pydantic import BaseModel, ConfigDict, Field
from datetime import date
from .config import DATA_DIR
from .models import Order, Product

ORDER_FIELDS={'status','shipped_at','delivered_at','estimated_delivery_date','tracking_ref',
              'return_shipping_status','return_received_at','refund_status','refund_amount',
              'refund_requested_at','refund_completed_at'}
PRODUCT_FIELDS={'stock'}


class Scenario(BaseModel):
    model_config=ConfigDict(extra='forbid')
    scenario_key: str
    family: str
    title: str
    variant: str
    demo_key: str
    business_as_of: date
    example: str
    target_sku: str | None = None
    overrides: dict = Field(default_factory=dict)


@lru_cache
def scenarios():
    items=[Scenario.model_validate(raw) for raw in json.loads((DATA_DIR/'scenarios.json').read_text())]
    if len({s.scenario_key for s in items}) != len(items):
        raise ValueError('Duplicate scenario keys')
    return {s.scenario_key:s for s in items}


def validate_overrides(store, customer_id, overrides):
    if set(overrides)-{'orders','products','hidden_orders'}:
        raise ValueError('Unknown override group')
    for key,fields in overrides.get('orders',{}).items():
        order=store.get_order(key)
        if not order or order.customer_id!=customer_id or set(fields)-ORDER_FIELDS:
            raise ValueError('Invalid order override')
        Order.model_validate({**order.model_dump(),**fields})
    for key in overrides.get('hidden_orders',[]):
        order=store.get_order(key)
        if not order or order.customer_id!=customer_id:
            raise ValueError('Invalid hidden order')
    for key,fields in overrides.get('products',{}).items():
        product=store.get_product(key)
        if not product or set(fields)-PRODUCT_FIELDS:
            raise ValueError('Invalid product override')
        Product.model_validate({**product.model_dump(),**fields})
    return overrides


class SessionView:
    def __init__(self,store,customer_id,today,overrides=None):
        self.store,self.customer_id,self.today=store,customer_id,today
        self.overrides=overrides or {}

    def own_order(self,order_id):
        order_id=str(order_id).strip().lstrip('#')
        order=self.store.get_order(order_id)
        if not order or order.customer_id!=self.customer_id or order_id in self.overrides.get('hidden_orders',[]):
            return None
        return Order.model_validate({**order.model_dump(),**self.overrides.get('orders',{}).get(order_id,{})})

    def orders(self):
        return [v for o in self.store.orders_by_customer(self.customer_id) if (v:=self.own_order(o.id))]

    def product(self,sku):
        p=self.store.get_product(sku)
        return Product.model_validate({**p.model_dump(),**self.overrides.get('products',{}).get(sku,{})}) if p else None

    def products(self):
        return [self.product(p.sku) for p in self.store.list_products()]
