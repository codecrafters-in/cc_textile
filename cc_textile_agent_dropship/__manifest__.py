{
    "name": "CodeCrafters Textile Agent Ship-to-Customer",
    "summary": "Bill the agent, ship to the buyer: buyer's pricelist + agent commission in one order.",
    "description": """
Agent Ship-to-Customer (drop-ship via commission agent)
=======================================================

Supports the flow where an **agent** places an order, the **bill/invoice is raised
on the agent**, but the goods **ship to the buyer's location**, and:

* the **pricelist** is the **buyer's** (taken from the delivery partner's customer
  type when the ordering Customer — the agent — has no customer type); and
* the **agent still earns commission** (driven by the sale order's Agent field when
  the billing partner has no agent link).

Everything is an *additive fallback*: normal orders (Customer = buyer with a
customer type and an agent link) compute pricelist and commission exactly as before.
""",
    "version": "19.0.1.0.0",
    "category": "Sales/Sales",
    "author": "CodeCrafters",
    "license": "LGPL-3",
    "depends": [
        "cc_textile_agent_commission",
    ],
    "data": [],
    "application": False,
    "installable": True,
}
