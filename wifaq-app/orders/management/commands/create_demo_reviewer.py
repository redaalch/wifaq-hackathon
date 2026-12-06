from getpass import getpass

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from django.db import IntegrityError, transaction


class Command(BaseCommand):
    help = "Create a local account for dispute or business verification review."

    def add_arguments(self, parser):
        parser.add_argument("username")
        parser.add_argument("--verification", action="store_true", help="Grant business verification review access.")

    def handle(self, *args, **options):
        if options["verification"]:
            if not settings.DEBUG or not settings.BUSINESS_VERIFICATION:
                raise CommandError("Enable local business verification before creating its reviewer.")
            permissions = {"content_type__app_label": "accounts", "codename": "review_business_verification"}
            role = "business verification"
        else:
            if not settings.DEMO_DISPUTES:
                raise CommandError("Dispute review is available in local demo mode.")
            permissions = {"content_type__app_label": "orders", "codename": "review_dispute"}
            role = "dispute"
        user = get_user_model()(username=options["username"])
        if type(user).objects.filter(username=user.username).exists():
            raise CommandError("Choose a username that is not already in use.")
        password = getpass("Password: ")
        if password != getpass("Confirm password: "):
            raise CommandError("The passwords do not match.")
        try:
            user.full_clean(exclude=["password"])
            validate_password(password, user)
        except ValidationError as error:
            raise CommandError(" ".join(error.messages)) from error
        user.set_password(password)
        permission = Permission.objects.get(**permissions)
        try:
            with transaction.atomic():
                user.save()
                user.user_permissions.add(permission)
        except IntegrityError as error:
            raise CommandError("Could not create the reviewer account.") from error
        self.stdout.write(self.style.SUCCESS(f"Created {role} reviewer {user.username}."))
