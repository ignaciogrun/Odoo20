{
    "name": "Club Budget",
    "summary": "Build the yearly budget, record its approval and compare it with actual income and costs",
    "description": """
Yearly budgets for Odoo Community. The treasurer plans an amount for each income
and expense account, records the board's approval, and then sees next to each
line what Odoo has actually recorded, what is left and what needs attention.
An approved budget is locked: changing it takes a reason, which is kept in its
history. This module only reads accounting data: it never creates or changes
journal entries.
""",
    "version": "20.0.1.0.0",
    "category": "Accounting/Accounting",
    "author": "Ignacio Grunwaldt",
    "license": "LGPL-3",
    "depends": ["account", "mail"],
    "data": [
        "security/ir.access.csv",
        "report/club_budget_report.xml",
        "wizard/club_budget_revise_views.xml",
        "views/club_budget_views.xml",
    ],
    "installable": True,
    "application": False,
}
