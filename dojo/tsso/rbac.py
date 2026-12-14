"""
Experimental manual roles for ONE product-description operation surface only.

This does not restrict DefectDojo's existing UI/API. Do not use it to claim
site-wide read-only access. No automatic group or membership synchronization.
"""

import json

from django.conf import settings
from django.http import HttpResponse, HttpResponseNotAllowed, JsonResponse
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404
from django.utils.html import format_html
from django.views.decorators.csrf import csrf_protect


def scoped_products(user):
    from dojo.authorization.query_registrations import authorized_product_id_set  # noqa: PLC0415 - load ORM only for enabled requests
    from dojo.models import Product  # noqa: PLC0415 - load ORM only for enabled requests

    products = Product.objects.all()
    if user.is_staff or user.is_superuser:
        return products
    return products.filter(pk__in=authorized_product_id_set(user.pk))


def role_for(user, product_id):
    if not user.is_authenticated or not user.is_active:
        return None
    if user.is_staff or user.is_superuser:
        return "Editor"
    # Explicit manual (user PK, product PK) -> role. No IdP claims used.
    role = getattr(settings, "TSSO_PRODUCT_ROLES", {}).get((user.pk, product_id))
    return role if role in {"Viewer", "Editor"} else None


@csrf_protect
def product_description(request, product_id):
    if not getattr(settings, "TSSO_RBAC_POC_ENABLED", False):
        return HttpResponse(status=404)
    if request.method not in {"GET", "POST", "PATCH"}:
        return HttpResponseNotAllowed(["GET", "POST", "PATCH"])
    product_id = int(product_id)
    role = role_for(request.user, product_id)
    if role is None:
        return HttpResponse(status=403)
    product = get_object_or_404(scoped_products(request.user), pk=product_id)
    if request.method != "GET":
        if role != "Editor":
            return HttpResponse(status=403)
        try:
            values = json.loads(request.body) if request.method == "PATCH" else request.POST
            description = values.get("description")
        except (ValueError, AttributeError):
            return HttpResponse(status=400)
        if not isinstance(description, str) or len(description) > 10000:
            return HttpResponse(status=400)
        product.description = description
        product.save(update_fields=["description"])
    if "application/json" in request.headers.get("Accept", "") or request.method == "PATCH":
        return JsonResponse({"id": product.pk, "description": product.description, "role": role})
    token = get_token(request)
    form = (
        format_html(
            '<form method="post"><input type="hidden" name="csrfmiddlewaretoken" value="{}">'
            '<textarea name="description">{}</textarea><button>Save</button></form>',
            token,
            product.description,
        )
        if role == "Editor"
        else ""
    )
    return HttpResponse(
        format_html(
            "<h1>Product description PoC</h1><p>Roles apply only to this page/API, not the rest of DefectDojo.</p>"
            "<p>{}</p><p>{}</p>{}",
            role,
            product.description,
            form,
        ),
    )
