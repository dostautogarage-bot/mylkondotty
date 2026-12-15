from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from core.pagination import paginate
from core.permissions import role_required
from accounts.models import Role

from .models import Notification

ALL_ROLES = (Role.SUPER_ADMIN, Role.ADMIN, Role.PANCHAYAT, Role.UNIT)


@role_required(*ALL_ROLES)
def notification_list(request):
    # A user only ever sees their own notifications.
    qs = Notification.objects.filter(recipient_id=request.user.pk).select_related("sender")
    return render(request, "notifications/notification_list.html", {"notifications": paginate(request, qs)})


@role_required(*ALL_ROLES)
@require_POST
def mark_read(request, pk):
    notification = get_object_or_404(Notification, pk=pk, recipient_id=request.user.pk)
    notification.is_read = True
    notification.save(update_fields=["is_read"])
    return redirect("notifications:list")


@role_required(*ALL_ROLES)
@require_POST
def mark_all_read(request):
    Notification.objects.filter(recipient_id=request.user.pk, is_read=False).update(is_read=True)
    messages.success(request, _("All notifications marked as read."))
    return redirect("notifications:list")
