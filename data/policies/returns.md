# Returns — version 1.2
## R-1: Return period
Single-item, quantity-one delivered orders qualify for return requests within 14 calendar days of delivery, inclusive. Delivery day is day 0. Use the Europe/Copenhagen business date. The backend determines eligibility and amount. Other cases need manual review.
## R-2: Refund after inspection
A return request requires customer confirmation. The order's original transaction amount in DKK is the refund ceiling, not a payment. Refunds require return receipt and inspection. Recording a request does not issue a refund or return label.
## R-3: Missing information
Ask which order when the customer has multiple orders. Never guess. Collect needed details before proposing an action.
## R-4: Refund processing time
After the returned item has been received, the refund is processed within 5 business days (Monday to Friday; this demo does not count public holidays). Before the return is received, no refund date can be given. If the 5 business days have passed and the refund is not completed, offer manual review. Do not invent payout dates.
## R-5: Exchange conditions and price estimates
An exchange for the same product requires the target item to be in stock. An exchange for a different model requires the original order to be within the return period (R-1), a confirmed target SKU and stock. The price difference is the target product's current price minus the original order's transaction amount; it is an estimate, not a payment or refund commitment. Exchanges are not executed in this demo; out-of-stock items or cases outside the return period need a refund check or manual review.
