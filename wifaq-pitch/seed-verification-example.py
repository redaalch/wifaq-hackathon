from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.db import transaction

from accounts.models import BusinessVerification, VerificationDocumentRequest
from accounts.verification import request_supporting_document, submit_case


if not settings.DEMO_VERIFICATION_DOCUMENTS or Path(settings.DATABASES["default"]["NAME"]).resolve() == (
    settings.BASE_DIR / "wifaq.sqlite3"
):
    raise RuntimeError("Use an isolated rehearsal database for fictional verification cases.")

users = get_user_model().objects
applicant = users.get(email="sup-middle@example.invalid")
reviewer = users.get(email="reviewer-pitch@example.invalid")

with transaction.atomic():
    if not applicant.membership.business.verification_cases.exists():
        case = submit_case(applicant.membership, {
            "route": BusinessVerification.Route.RC,
            "legal_name": applicant.membership.business.name,
            "registration_number": "DEMO-RC-203",
            "registration_court": "Ifrane (demo)",
        })
        request_supporting_document(case, reviewer, {
            "kind": VerificationDocumentRequest.Kind.REGISTRATION,
            "note": "Attach the fictional Middle Atlas Grocers RC certificate so we can complete the registration check.",
        })
