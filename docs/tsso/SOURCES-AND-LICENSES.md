# Public sources and license preservation

The checked-out source retains its original LICENSE.md (BSD-3-Clause text,
Copyright (c) 2015-2023 DefectDojo, Inc.). The public 2.40.0 and 2.50.0
LICENSE.md have the same conditions: preserve copyright, conditions and
warranty disclaimer in source distributions; reproduce them with binary
redistributions; no endorsement by the copyright holder/contributors.
No private Pro implementation or company TSSO implementation was obtained.
The new adapter is newly written; no old pipeline or RBAC implementation was
copied wholesale. Keep this provenance and LICENSE.md with any derived work.

Public files inspected:
- https://github.com/DefectDojo/django-DefectDojo/blob/2.40.0/dojo/settings/settings.dist.py
- https://github.com/DefectDojo/django-DefectDojo/blob/2.50.0/dojo/settings/settings.dist.py
- https://github.com/DefectDojo/django-DefectDojo/blob/2.50.0/dojo/pipeline.py
- https://github.com/DefectDojo/django-DefectDojo/blob/2.50.0/dojo/user/urls.py
- https://github.com/DefectDojo/django-DefectDojo/blob/2.50.0/dojo/authorization/authorization.py
- https://github.com/DefectDojo/django-DefectDojo/blob/2.50.0/dojo/authorization/roles_permissions.py
- https://github.com/DefectDojo/django-DefectDojo/blob/3.6.0/LICENSE.md
- https://github.com/DefectDojo/django-DefectDojo/blob/3.6.0/dojo/authorization/query_registrations.py
- https://github.com/DefectDojo/django-DefectDojo/blob/3.6.0/dojo/db_migrations/0268_release_authorization_to_pro.py

Optional dependency: mozilla-django-oidc 5.0.2, MPL-2.0, used by import/subclass;
not vendored or modified. Preserve upstream MPL notices/source obligations if
redistributing it (separate from DefectDojo's BSD license).
- https://pypi.org/project/mozilla-django-oidc/5.0.2/
- https://github.com/mozilla/mozilla-django-oidc
- https://github.com/mozilla/mozilla-django-oidc/blob/main/LICENSE
The installed package metadata lists Django 5.2 compatibility. See the test
lock for exact tested public dependencies; review all dependency licenses for
any eventual distribution. Public old BSD grants permit source reuse under
their conditions; the Pro product's current feature packaging is not a source
license grant to private code.
