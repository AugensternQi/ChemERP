"""Role -> permission mapping. Provisional; see docs/DECISIONS.md (D-09)."""

ALL_PERMISSIONS = {
    "master:read", "product:write", "customer:write", "supplier:write", "warehouse:write", "account:write",
    "purchase:read", "purchase:write", "purchase:approve", "purchase:receive", "purchase:return",
    "sales:read", "sales:read_all", "sales:price", "sales:write", "sales:approve", "sales:ship", "sales:return",
    "inventory:read", "inventory:adjust", "inventory:reserve", "quality:read", "quality:write", "quality:release", "logistics:write",
    "finance:read", "finance:write", "finance:void", "finance:opening",
    "cost:view", "profit:view", "charge:write", "credit:override", "audit:view", "user:manage", "dashboard:view",
}

ROLE_LABELS = {
    "admin": "系统管理员",
    "manager": "总经理",
    "sales": "销售员",
    "purchaser": "采购员",
    "warehouse": "仓管员",
    "finance": "财务",
}

ROLE_PERMISSIONS: dict[str, set[str]] = {
    "admin": set(ALL_PERMISSIONS),
    "manager": ALL_PERMISSIONS - {"user:manage"},
    "sales": {"master:read", "customer:write", "sales:read", "sales:price", "sales:write", "inventory:read",
              "inventory:reserve", "quality:read", "quality:write", "dashboard:view"},
    # Purchasers see sales demand (quantities, customer, dates) through /api/procurement/demand only — never
    # customer selling prices or order profit (D-19). They record late freight on receipts (charge:write).
    "purchaser": {"master:read", "product:write", "supplier:write", "purchase:read", "purchase:write",
                  "inventory:read", "cost:view", "charge:write", "quality:read", "quality:write", "dashboard:view"},
    # Warehouse staff ship sales orders but do not see selling prices (no sales:price).
    "warehouse": {"master:read", "warehouse:write", "purchase:read", "purchase:receive", "purchase:return",
                  "sales:read", "sales:read_all", "sales:ship", "sales:return", "inventory:read",
                  "inventory:adjust", "inventory:reserve", "quality:read", "quality:write", "quality:release",
                  "logistics:write"},
    "finance": {"master:read", "account:write", "purchase:read", "sales:read", "sales:read_all", "sales:price",
                "inventory:read", "finance:read", "finance:write", "finance:opening", "cost:view", "profit:view",
                "charge:write", "dashboard:view", "audit:view"},
}


def permissions_for(role: str) -> set[str]:
    return ROLE_PERMISSIONS.get(role, set())
