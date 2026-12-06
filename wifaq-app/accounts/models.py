import uuid

from django.conf import settings
from django.db import models


class Business(models.Model):
    class Kind(models.TextChoices):
        SHOP = "shop", "Shop"
        SUPPLIER = "supplier", "Supplier"

    name = models.CharField(max_length=120)
    city = models.CharField(max_length=80)
    kind = models.CharField(max_length=8, choices=Kind.choices)

    def __str__(self):
        return self.name


class Membership(models.Model):
    class Role(models.TextChoices):
        OWNER = "owner", "Owner"
        RECEIVER = "receiver", "Receiver"

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="membership")
    business = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="memberships")
    role = models.CharField(max_length=12, choices=Role.choices, default=Role.OWNER)

    @property
    def is_owner(self):
        return self.role == self.Role.OWNER


class MemberAvatar(models.Model):
    membership = models.OneToOneField(Membership, on_delete=models.CASCADE)
    image = models.BinaryField()


class BusinessLogo(models.Model):
    business = models.OneToOneField(Business, on_delete=models.CASCADE)
    image = models.BinaryField()


class BusinessVerification(models.Model):
    class Route(models.TextChoices):
        RC = "rc", "Registered business (RC)"
        RNAE = "rnae", "Auto-entrepreneur (RNAE)"
        CIH = "cih", "Existing CIH business customer"

    class Status(models.TextChoices):
        PENDING = "pending", "Under review"
        CHANGES = "changes", "Changes requested"
        VERIFIED = "verified", "Business and authority checked"
        REVOKED = "revoked", "Verification withdrawn"
        CANCELED = "canceled", "Request withdrawn"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    business = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="verification_cases")
    applicant = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+",
    )
    route = models.CharField(max_length=4, choices=Route.choices)
    legal_name = models.CharField(max_length=120)
    registration_number = models.CharField(max_length=48, blank=True)
    registration_court = models.CharField(max_length=80, blank=True)
    ice = models.CharField(max_length=15, blank=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.PENDING)
    submitted_at = models.DateTimeField(auto_now_add=True)
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+",
    )
    reviewed_at = models.DateTimeField(null=True, blank=True)
    registration_reference = models.CharField(max_length=100, blank=True)
    authority_reference = models.CharField(max_length=100, blank=True)
    cih_offer_confirmed = models.BooleanField(default=False)
    review_note = models.CharField(max_length=300, blank=True)
    revoked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+",
    )
    revoked_at = models.DateTimeField(null=True, blank=True)
    revocation_note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-submitted_at", "pk"]
        permissions = [("review_business_verification", "Can review business verification")]
        constraints = [
            models.UniqueConstraint(
                fields=["business"],
                condition=models.Q(status__in=["pending", "verified"]),
                name="one_active_business_verification",
            ),
            models.CheckConstraint(
                condition=~models.Q(status="verified") | (
                    ~models.Q(registration_reference="") & ~models.Q(authority_reference="")
                ),
                name="verified_case_has_evidence_references",
            ),
            models.CheckConstraint(
                condition=models.Q(cih_offer_confirmed=False) | models.Q(route="cih"),
                name="business_verification_cih_offer_route",
            ),
        ]

    @property
    def reference(self):
        return f"BV-{self.id.hex[:8].upper()}"


class VerificationDocumentRequest(models.Model):
    class Kind(models.TextChoices):
        REGISTRATION = "registration", "Business registration"
        AUTHORITY = "authority", "Authority to act"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    case = models.ForeignKey(BusinessVerification, on_delete=models.CASCADE, related_name="document_requests")
    kind = models.CharField(max_length=12, choices=Kind.choices)
    note = models.CharField(max_length=300, blank=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, related_name="+")
    requested_at = models.DateTimeField(auto_now_add=True)
    uploaded_at = models.DateTimeField(null=True, blank=True)
    content = models.BinaryField(null=True, editable=False)

    class Meta:
        ordering = ["-requested_at", "pk"]
        constraints = [
            models.UniqueConstraint(fields=["case"], condition=models.Q(uploaded_at__isnull=True),
                                    name="one_open_verification_document_request"),
        ]

    @property
    def label(self):
        if self.kind == self.Kind.AUTHORITY:
            return "Proof of authority to act"
        if self.case.route == BusinessVerification.Route.RC:
            return "RC extract or registration certificate"
        return "Auto-entrepreneur registration certificate"


class HelpQuota(models.Model):
    scope = models.CharField(max_length=32, primary_key=True)
    day = models.DateField()
    requests = models.PositiveIntegerField(default=0)
