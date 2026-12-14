"""Role checks for the Collections domain."""

ADMIN_ROLES = ["administrátor"]


def is_admin(ctx) -> bool:
    """Return whether the current user has a valid administrator role."""
    user = ctx.user
    roles = user.get("roles") if isinstance(user, dict) else getattr(user, "roles", None)
    return any(
        role.get("valid", True) and (role.get("roletype") or {}).get("name") in ADMIN_ROLES
        for role in roles or []
    )
