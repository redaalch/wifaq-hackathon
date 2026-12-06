from django.conf import settings
from django.contrib.auth.decorators import login_required, permission_required
from django.core.exceptions import PermissionDenied
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods, require_POST, require_safe

from .access import business_member
from .models import BusinessVerification, VerificationDocumentRequest
from .verification import (
    VerificationConflict, decide_case, request_supporting_document, submit_case, submit_supporting_document,
)
from .verification_forms import (
    VerificationApplicationForm, VerificationDocumentRequestForm, VerificationDocumentUploadForm, VerificationReviewForm,
)


def case_documents(case):
    if not settings.DEMO_VERIFICATION_DOCUMENTS or case is None or case.route == BusinessVerification.Route.CIH:
        return [], None
    documents = list(case.document_requests.defer("content"))
    waiting = next((document for document in documents if document.uploaded_at is None), None)
    return documents, waiting if case.status == BusinessVerification.Status.PENDING else None


def render_application(request, membership, case, *, form=None, route=None, upload_form=None, error="", status=200):
    documents, waiting = case_documents(case)
    if waiting is not None and upload_form is None:
        upload_form = VerificationDocumentUploadForm()
    return render(request, "accounts/verification.html", {
        "membership": membership, "case": case, "form": form, "application_route": route,
        "routes": BusinessVerification.Route.choices, "error": error,
        "documents": [document for document in documents if document != waiting],
        "waiting_document": waiting, "upload_form": upload_form,
    }, status=status)


@business_member
@require_http_methods(["GET", "POST"])
def business_verification(request, membership):
    if not membership.is_owner:
        raise PermissionDenied
    cases = membership.business.verification_cases.filter(applicant=request.user)
    case = cases.first()
    open_case = case and case.status in (BusinessVerification.Status.PENDING, BusinessVerification.Status.VERIFIED)
    route = request.GET.get("route", BusinessVerification.Route.RC)
    if route not in BusinessVerification.Route.values:
        route = BusinessVerification.Route.RC
    status, error = 200, ""
    form = None
    if request.method == "POST" or not open_case:
        form = VerificationApplicationForm(request.POST if request.method == "POST" else None, route=route)
    if request.method == "POST":
        if open_case:
            return redirect("business-verification")
        if form.is_valid():
            try:
                submit_case(membership, {"route": route, **form.cleaned_data})
            except VerificationConflict as conflict:
                status, error = 409, str(conflict)
            else:
                return redirect("business-verification")
        else:
            status = 400
    return render_application(request, membership, case, form=form, route=route, error=error, status=status)


@business_member
@require_POST
def upload_verification_document(request, membership, pk):
    if not membership.is_owner:
        raise PermissionDenied
    document = get_object_or_404(
        VerificationDocumentRequest.objects.select_related("case").defer("content"),
        pk=pk, case__business=membership.business, case__applicant=request.user,
        case__status=BusinessVerification.Status.PENDING, uploaded_at__isnull=True,
    )
    form = VerificationDocumentUploadForm(request.POST, request.FILES)
    if not form.is_valid():
        return render_application(request, membership, document.case, upload_form=form, status=400)
    try:
        submit_supporting_document(document, form.cleaned_data["document"])
    except VerificationConflict as conflict:
        document.case.refresh_from_db()
        return render_application(request, membership, document.case, error=str(conflict), status=409)
    return redirect("business-verification")


@business_member
@require_POST
def withdraw_verification(request, membership, pk):
    if not membership.is_owner:
        raise PermissionDenied
    cases = membership.business.verification_cases.filter(pk=pk, applicant=request.user)
    get_object_or_404(cases)
    cases.filter(status=BusinessVerification.Status.PENDING).update(status=BusinessVerification.Status.CANCELED)
    return redirect("business-verification")


def reviewable_cases(reviewer):
    return BusinessVerification.objects.exclude(business__memberships__user=reviewer).exclude(
        applicant=reviewer,
    ).select_related("business", "applicant")


def render_review(request, case, *, form=None, document_form=None, error="", status=200):
    documents, waiting = case_documents(case)
    if form is None and case.status in (BusinessVerification.Status.PENDING, BusinessVerification.Status.VERIFIED):
        form = VerificationReviewForm(case=case)
    if (settings.DEMO_VERIFICATION_DOCUMENTS and case.status == BusinessVerification.Status.PENDING
            and case.route != BusinessVerification.Route.CIH and waiting is None and document_form is None):
        document_form = VerificationDocumentRequestForm(prefix="supporting")
    return render(request, "accounts/review_verification.html", {
        "case": case, "form": form, "error": error, "documents": documents,
        "waiting_document": waiting, "document_form": document_form,
    }, status=status)


@login_required
@permission_required("accounts.review_business_verification", raise_exception=True)
@never_cache
@require_safe
def verification_queue(request):
    cases = reviewable_cases(request.user)
    return render(request, "accounts/verification_queue.html", {
        "verification_cases": cases.filter(status=BusinessVerification.Status.PENDING)[:100],
        "approved_cases": cases.filter(status=BusinessVerification.Status.VERIFIED)[:100],
    })


@login_required
@permission_required("accounts.review_business_verification", raise_exception=True)
@never_cache
@require_http_methods(["GET", "POST"])
def review_verification(request, pk):
    case = get_object_or_404(reviewable_cases(request.user), pk=pk)
    form = None
    status, error = 200, ""
    if case.status in (BusinessVerification.Status.PENDING, BusinessVerification.Status.VERIFIED):
        form = VerificationReviewForm(request.POST if request.method == "POST" else None, case=case)
    if request.method == "POST":
        if form is None:
            return redirect("review-verification", pk=pk)
        if form.is_valid():
            try:
                decide_case(case, request.user, form.cleaned_data)
            except VerificationConflict as conflict:
                status, error = 409, str(conflict)
            else:
                return redirect("review-verification", pk=pk)
        else:
            status = 400
    return render_review(request, case, form=form, error=error, status=status)


@login_required
@permission_required("accounts.review_business_verification", raise_exception=True)
@never_cache
@require_POST
def request_verification_document(request, pk):
    case = get_object_or_404(
        reviewable_cases(request.user).exclude(route=BusinessVerification.Route.CIH),
        pk=pk, status=BusinessVerification.Status.PENDING,
    )
    form = VerificationDocumentRequestForm(request.POST, prefix="supporting")
    if not form.is_valid():
        return render_review(request, case, document_form=form, status=400)
    try:
        request_supporting_document(case, request.user, form.cleaned_data)
    except VerificationConflict as conflict:
        case.refresh_from_db()
        return render_review(request, case, error=str(conflict), status=409)
    return redirect("review-verification", pk=case.pk)


@login_required
@permission_required("accounts.review_business_verification", raise_exception=True)
@never_cache
@require_safe
def download_verification_document(request, pk):
    document = get_object_or_404(
        VerificationDocumentRequest.objects.select_related("case").filter(case__in=reviewable_cases(request.user)),
        pk=pk, uploaded_at__isnull=False,
    )
    response = HttpResponse(document.content, content_type="application/octet-stream")
    response.headers["Content-Disposition"] = f'attachment; filename="{document.case.reference}-{document.kind}.pdf"'
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response
