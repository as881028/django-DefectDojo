from django.conf import settings
from django.db import models


class TSSOIdentity(models.Model):
    issuer = models.CharField(max_length=512)
    subject = models.CharField(max_length=255)
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=("issuer", "subject"), name="tsso_unique_issuer_subject"),
        ]
