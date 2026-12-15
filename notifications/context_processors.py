def unread_notifications(request):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    from .models import Notification

    return {"unread_notification_count": Notification.objects.filter(recipient_id=user.pk, is_read=False).count()}
