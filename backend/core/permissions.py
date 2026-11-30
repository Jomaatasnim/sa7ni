from rest_framework.permissions import SAFE_METHODS, BasePermission


def is_admin(user) -> bool:
    """Admin rights come from the database (is_staff or role=admin), never from a hardcoded list."""
    if not (user and user.is_authenticated and user.is_active):
        return False
    return bool(user.is_staff or getattr(user, "role", "") == "admin")


class IsAdmin(BasePermission):
    def has_permission(self, request, view):
        return is_admin(request.user)


class IsOwnerOrAdminOrReadOnly(BasePermission):
    """Read for everyone allowed to see the object; write only for its author or an admin."""

    def has_object_permission(self, request, view, obj):
        if request.method in SAFE_METHODS:
            return True
        return obj.author_id == getattr(request.user, "id", None) or is_admin(request.user)
