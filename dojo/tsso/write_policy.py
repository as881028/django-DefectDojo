"""Opt-in restrictions layered over existing product membership, never grants."""
from django.conf import settings

from dojo.tsso.rbac import role_for


def is_managed(user):
    # Enrollment survives removal of the final role. Admin paths stay unchanged.
    return bool(
        getattr(settings, "TSSO_WRITE_GUARD_ENABLED", False)
        and user and user.is_authenticated
        and not user.is_staff and not user.is_superuser
        and user.pk in getattr(settings, "TSSO_WRITE_GUARD_USERS", ()),
    )


def product_action_allowed(user, product_id, action):
    if not is_managed(user) or action == "view":
        return True
    return bool(user.is_active and role_for(user, product_id) == "Editor")


def is_known_read(permission):
    name = permission if isinstance(permission, str) else getattr(permission, "name", "")
    return name == "view" or name.endswith(("_View", "_View_History"))


def restrict_product_queryset(queryset, product_lookup, user, permission, action):
    """Intersect an existing membership query; never grant access or load DB rows."""
    if not is_managed(user):
        return queryset
    if action == "view":
        return queryset if is_known_read(permission) else queryset.none()
    if action not in {"edit", "add", "import"} or not user.is_active:
        return queryset.none()
    product_ids = [
        product_id for (user_id, product_id), role in getattr(settings, "TSSO_PRODUCT_ROLES", {}).items()
        if user_id == user.pk and role == "Editor"
    ]
    return queryset.filter(**{f"{product_lookup}__in": product_ids})
