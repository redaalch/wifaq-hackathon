from django.conf import settings
from django.contrib.auth import views as auth
from django.contrib.auth.password_validation import password_validators_help_texts
from django.urls import path
from django.views.generic import TemplateView

from accounts import settings_views as account_settings
from accounts.help_views import guest_help, help_assistant
from accounts import views as accounts
from accounts import verification_views as verification
from accounts.forms import AccountPasswordResetForm, SignInForm
from banking import views as banking
from marketplace import membership_views, views as marketplace
from orders import dispute_views as disputes
from orders import handoff_views as handoffs
from orders import views as orders

sign_in = auth.LoginView.as_view(template_name="accounts/login.html", authentication_form=SignInForm)

urlpatterns = [
    path("", accounts.home, name="home"),
    path("how-it-works/", TemplateView.as_view(template_name="public/how_it_works.html"), name="how-it-works"),
    path("about/", TemplateView.as_view(template_name="public/about.html"), name="about"),
    path("terms/", TemplateView.as_view(template_name="public/terms.html"), name="terms"),
    path("privacy/", TemplateView.as_view(template_name="public/privacy.html"), name="privacy"),
    path("workspace/", accounts.workspace, name="workspace"),
    path("settings/", account_settings.account_settings, name="account-settings"),
    path("settings/images/<slug:kind>/", account_settings.account_image, name="account-image"),
    path("signup/", accounts.signup, name="signup"),
    path("signup/password-checks/", accounts.signup_password_checks, name="signup-password-checks"),
    path("login/", sign_in, name="login"),
    path("login/username/", sign_in, name="login-username"),
    path("logout/", auth.LogoutView.as_view(), name="logout"),
    path("password/reset/", auth.PasswordResetView.as_view(
        template_name="accounts/password_reset.html",
        form_class=AccountPasswordResetForm,
        subject_template_name="accounts/password_reset_subject.txt",
        email_template_name="accounts/password_reset_email.txt",
        extra_context={"title": "Reset password"},
    ), name="password_reset"),
    path("password/reset/sent/", auth.PasswordResetDoneView.as_view(
        template_name="accounts/password_reset.html",
        extra_context={"title": "Check your email", "reset_step": "sent"},
    ), name="password_reset_done"),
    path("password/reset/<uidb64>/<token>/", auth.PasswordResetConfirmView.as_view(
        template_name="accounts/password_reset.html",
        extra_context={
            "title": "Choose a new password",
            "reset_step": "confirm",
            "password_rules": password_validators_help_texts(),
            "password_rules_open": True,
        },
    ), name="password_reset_confirm"),
    path("password/reset/complete/", auth.PasswordResetCompleteView.as_view(
        template_name="accounts/password_reset.html",
        extra_context={"title": "Password updated", "reset_step": "complete"},
    ), name="password_reset_complete"),
    path("directory/", marketplace.directory, name="directory"),
    path("membership/", membership_views.supplier_membership, name="supplier-membership"),
    path("membership/checkout/<uuid:pk>/", membership_views.supplier_membership_checkout, name="supplier-membership-checkout"),
    path("membership/checkout/<uuid:pk>/redirect/", membership_views.supplier_membership_handoff, name="supplier-membership-handoff"),
    path("membership/checkout/<uuid:pk>/gateway/", membership_views.supplier_membership_gateway, name="supplier-membership-gateway"),
    path("listings/new/", marketplace.create_listing, name="create-listing"),
    path("listings/<int:pk>/", marketplace.listing_detail, name="listing"),
    path("listings/<int:pk>/photo/", marketplace.listing_photo, name="listing-photo"),
    path("suppliers/<int:pk>/", marketplace.supplier_profile, name="supplier-profile"),
    path("suppliers/<int:pk>/reviews/", marketplace.supplier_reviews, name="supplier-reviews"),
    path("suppliers/<int:pk>/photo/", marketplace.supplier_photo, name="supplier-photo"),
    path("suppliers/<int:pk>/logo/", marketplace.supplier_logo, name="supplier-logo"),
    path("suppliers/me/edit/", marketplace.edit_supplier_profile, name="edit-supplier-profile"),
    path("orders/", orders.order_list, name="orders"),
    path("orders/request/<int:listing_id>/", orders.request_order, name="request-order"),
    path("orders/<uuid:pk>/", orders.order_detail, name="order"),
    path("orders/<uuid:pk>/respond/", orders.respond_to_order, name="order-response"),
    path("orders/<uuid:pk>/delivery/report/", orders.report_delivery, name="delivery-report"),
    path("orders/<uuid:pk>/delivery/respond/", orders.respond_to_delivery, name="delivery-response"),
    path("orders/<uuid:pk>/delivery/qr/", handoffs.issue_delivery_code, name="delivery-qr"),
    path("orders/<uuid:pk>/delivery/check-in/", handoffs.delivery_check_in, name="delivery-check-in"),
]

if settings.BUSINESS_VERIFICATION:
    urlpatterns += [
        path("verification/", verification.business_verification, name="business-verification"),
        path("verification/<uuid:pk>/withdraw/", verification.withdraw_verification, name="withdraw-verification"),
        path("support/verification/", verification.verification_queue, name="verification-queue"),
        path("support/verification/<uuid:pk>/", verification.review_verification, name="review-verification"),
    ]
    if settings.DEMO_VERIFICATION_DOCUMENTS:
        urlpatterns += [
            path("verification/documents/<uuid:pk>/upload/", verification.upload_verification_document,
                 name="upload-verification-document"),
            path("support/verification/<uuid:pk>/request-document/", verification.request_verification_document,
                 name="request-verification-document"),
            path("support/verification/documents/<uuid:pk>/download/", verification.download_verification_document,
                 name="download-verification-document"),
        ]

if settings.DEMO_MODE:
    urlpatterns += [
        path("help/", help_assistant, name="help-assistant"),
        path("help/guest/", guest_help, name="guest-help"),
    ]

if settings.DEMO_BANKING:
    urlpatterns += [
        path("banking/", banking.wallet, name="banking"),
        path("billing/", banking.billing, name="billing"),
        path("banking/verify/", banking.verify, name="banking-verify"),
        path("banking/top-ups/<int:pk>/", banking.top_up_checkout, name="top-up-checkout"),
        path("banking/top-ups/<int:pk>/redirect/", banking.top_up_handoff, name="top-up-handoff"),
        path("banking/top-ups/<int:pk>/gateway/", banking.top_up_gateway, name="top-up-gateway"),
        path("banking/payouts/<uuid:pk>/", banking.supplier_payout, name="supplier-payout"),
        path("orders/<uuid:pk>/payment/reserve/", banking.reserve, name="payment-reserve"),
        path("orders/<uuid:pk>/payment/approve/", banking.approve, name="payment-approve"),
        path("orders/<uuid:pk>/rating/", orders.rate_supplier, name="rate-supplier"),
    ]

if settings.DEMO_DISPUTES:
    urlpatterns += [
        path("orders/<uuid:pk>/dispute/", disputes.order_dispute, name="order-dispute"),
        path("orders/<uuid:pk>/dispute/upload/", disputes.upload_dispute_video, name="dispute-upload"),
        path("orders/<uuid:pk>/dispute/video/<slug:side>/", disputes.participant_video, name="dispute-video"),
        path("orders/<uuid:pk>/dispute/reply/", disputes.participant_message, name="dispute-reply"),
        path("support/disputes/", disputes.support_disputes, name="support-disputes"),
        path("support/disputes/<int:pk>/claim/", disputes.claim_dispute, name="support-claim-dispute"),
        path("support/disputes/<int:pk>/", disputes.support_dispute, name="support-dispute"),
        path("support/disputes/<int:pk>/video/<slug:side>/", disputes.reviewer_video, name="support-dispute-video"),
    ]
    if settings.DEMO_BANKING:
        urlpatterns += [
            path("support/disputes/<int:pk>/resolve/", disputes.support_resolution, name="support-resolve-dispute"),
        ]
