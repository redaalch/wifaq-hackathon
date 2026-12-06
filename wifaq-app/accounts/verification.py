from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .models import Business, BusinessVerification, Membership, VerificationDocumentRequest


class VerificationConflict(Exception):
    pass


def verified_authority_cases():
    return BusinessVerification.objects.filter(
        status=BusinessVerification.Status.VERIFIED,
        applicant__is_active=True,
        applicant__membership__business=F("business"),
        applicant__membership__role=Membership.Role.OWNER,
    )


def has_verified_authority(business, *, user=None, lock=False):
    cases = verified_authority_cases().filter(business=business)
    if user is not None:
        cases = cases.filter(applicant=user)
    if lock:
        cases = cases.select_for_update(of=("self",))
    return cases.exists()


@transaction.atomic
def submit_case(membership, fields):
    business = membership.business
    # Serialize submissions on SQLite and row-lock the same business on PostgreSQL.
    Business.objects.filter(pk=business.pk).update(kind=F("kind"))
    active = business.verification_cases.filter(
        status__in=(BusinessVerification.Status.PENDING, BusinessVerification.Status.VERIFIED),
    ).first()
    if active:
        raise VerificationConflict("This business already has an active verification case.")
    return BusinessVerification.objects.create(business=business, applicant=membership.user, **fields)


@transaction.atomic
def decide_case(case, reviewer, fields):
    status = BusinessVerification.Status
    decision = fields["decision"]
    if decision == status.REVOKED:
        source = status.VERIFIED
        updates = {"revoked_at": timezone.now(), "revoked_by": reviewer, "revocation_note": fields["note"]}
    else:
        source = status.PENDING
        updates = {
            "reviewed_at": timezone.now(),
            "reviewed_by": reviewer,
            "review_note": fields["note"],
        }
        if decision == status.VERIFIED:
            if not Membership.objects.filter(
                business=case.business, user=case.applicant, user__is_active=True, role=Membership.Role.OWNER,
            ).exists():
                raise VerificationConflict("The applicant must be an active owner before you can approve the case.")
            updates.update(
                registration_reference=fields["registration_reference"],
                authority_reference=fields["authority_reference"],
                cih_offer_confirmed=fields["cih_offer_confirmed"],
            )
    if not BusinessVerification.objects.filter(pk=case.pk, status=source).update(status=decision, **updates):
        raise VerificationConflict("This case has changed. Reload it before continuing.")


def lock_document_case(case_id):
    if not BusinessVerification.objects.filter(
        pk=case_id, status=BusinessVerification.Status.PENDING,
        route__in=(BusinessVerification.Route.RC, BusinessVerification.Route.RNAE),
    ).update(status=F("status")):
        raise VerificationConflict("This case is no longer open for a supporting document.")


@transaction.atomic
def request_supporting_document(case, reviewer, fields):
    lock_document_case(case.pk)
    if case.document_requests.filter(uploaded_at__isnull=True).exists():
        raise VerificationConflict("This case is already waiting for a document.")
    return VerificationDocumentRequest.objects.create(case=case, requested_by=reviewer, **fields)


@transaction.atomic
def submit_supporting_document(document, content):
    lock_document_case(document.case_id)
    if not VerificationDocumentRequest.objects.filter(pk=document.pk, uploaded_at__isnull=True).update(
        content=content, uploaded_at=timezone.now(),
    ):
        raise VerificationConflict("This request already has a document.")
