"""Role -> permission mapping. Provisional; see docs/DECISIONS.md (D-09)."""

ALL_PERMISSIONS = {
    "master:read", "product:write", "customer:write", "supplier:write", "warehouse:write", "account:write",
    "purchase:read", "purchase:write", "purchase:approve", "purchase:receive", "purchase:return",
    "sales:read", "sales:read_all", "sales:write", "sales:approve", "sales:ship", "sales:return",
    "inventory:read", "inventory:adjust",
    "finance:read", "finance:write", "finance:void", "finance:opening",
    "cost:view", "credit:override", "audit:view", "user:manage", "dashboard:view",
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
    "sales": {"master:read", "customer:write", "sales:read", "sales:write", "inventory:read", "dashboard:view"},
    "purchaser": {"master:read", "product:write", "supplier:write", "purchase:read", "purchase:write",
                  "sales:read", "sales:read_all",  # 以销定采: purchasers work from approved sales orders
                  "inventory:read", "cost:view", "dashboard:view"},
    "warehouse": {"master:read", "warehouse:write", "purchase:read", "purchase:receive", "purchase:return",
                  "sales:read", "sales:read_all", "sales:ship", "sales:return", "inventory:read",
                  "inventory:adjust"},
    "finance": {"master:read", "account:write", "purchase:read", "sales:read", "sales:read_all",
                "inventory:read", "finance:read", "finance:write", "finance:opening", "cost:view", "dashboard:view", "audit:view"},
}


def permissions_for(role: str) -> set[str]:
    return ROLE_PERMISSIONS.get(role, set())
