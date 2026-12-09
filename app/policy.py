"""Deterministic rules; policy retrieval never replaces these business checks."""
from datetime import timedelta
from functools import lru_cache
from zoneinfo import ZoneInfo
import yaml
from .config import DATA_DIR


@lru_cache
def rules():
    return yaml.safe_load((DATA_DIR/'policy_rules.yaml').read_text())


def business_date(value):
    if value.tzinfo is None:
        value = value.replace(tzinfo=ZoneInfo('UTC'))
    return value.astimezone(ZoneInfo(rules()['business_timezone'])).date()


def add_workdays(start, count):
    result = start
    while count:
        result += timedelta(days=1)
        if result.weekday() < 5:
            count -= 1
    return result


def eligibility(order, today, reason):
    days = (today-business_date(order.delivered_at)).days if order.delivered_at else None
    eligible = order.status == 'delivered' and days is not None and 0 <= days <= rules()['return_days']
    status = 'eligible' if eligible else 'ineligible'
    policy_id = 'R-1'
    explanation = 'Within the return period.' if eligible else 'This order is outside the ordinary return conditions.'
    missing = []
    if reason == 'defective':
        policy_id = 'W-1'
        if not eligible:
            status = 'needs_review'
        explanation = 'A return request can be prepared within the return period; other quality cases require manual review.'
    elif reason == 'cancel':
        status = 'needs_review' if order.status == 'processing' else 'ineligible'
        policy_id = 'S-4'
        explanation = ('An unshipped order can be referred for cancellation review; cancellation is not executed here.'
                       if order.status == 'processing' else 'The shipment has started; cancellation cannot be promised. Follow the delivery/return process.')
    elif reason == 'exchange':
        policy_id = 'R-5'
        explanation = 'Check target stock and price before explaining exchange conditions. Exchanges are not executed here.'
    deadline = business_date(order.delivered_at)+timedelta(days=rules()['return_days']) if order.delivered_at else None
    return {'order_id':order.id,'sku':order.sku,'reason':reason,'eligibility':status,
            'eligible':status=='eligible','amount':f'{order.amount:.2f}','currency':order.currency,
            'policy_id':policy_id,'policy_version':rules()['version'],'deadline':str(deadline) if deadline else None,
            'days_since_delivery':days,'explanation':explanation,'missing_information':missing}
