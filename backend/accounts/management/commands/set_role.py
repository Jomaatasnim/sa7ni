"""Promote or demote a user: python manage.py set_role someone@example.com admin [--staff]"""

from django.core.management.base import BaseCommand, CommandError

from accounts.models import User


class Command(BaseCommand):
    help = "Set a user's SA7NI role (admin = can edit/hide/delete any recipe)."

    def add_arguments(self, parser):
        parser.add_argument("email")
        parser.add_argument("role", choices=[r.value for r in User.Role])
        parser.add_argument("--staff", action="store_true", help="Also allow access to the Django admin.")

    def handle(self, email, role, staff=False, **opts):
        user = User.objects.filter(email__iexact=email.strip(), is_placeholder=False).first()
        if user is None:
            raise CommandError(f"No user with email {email!r}.")
        user.role = role
        if staff:
            user.is_staff = True
        if role == User.Role.MEMBER:
            user.is_staff = False if not user.is_superuser else user.is_staff
        user.save(update_fields=["role", "is_staff"])
        self.stdout.write(self.style.SUCCESS(f"{user.email}: role={user.role} staff={user.is_staff}"))
