from django import template

from core.utils import format_range, format_ticket

register = template.Library()


@register.filter
def ticket(value):
    """Ticket number with leading zeros (00001)."""
    return format_ticket(value)


@register.simple_tag
def ticket_range(start, end):
    return format_range(start, end)


@register.filter
def percent(value):
    try:
        return f"{float(value):.1f}"
    except (TypeError, ValueError):
        return "0.0"


@register.filter
def inr(value):
    if value is None:
        return "—"
    return f"₹{value:,.2f}"


@register.filter
def getattribute(obj, name):
    return getattr(obj, name, "")


@register.simple_tag(takes_context=True)
def querystring(context, **kwargs):
    """Current query string with some keys replaced (used by pagination links)."""
    params = context["request"].GET.copy()
    for key, value in kwargs.items():
        if value is None:
            params.pop(key, None)
        else:
            params[key] = value
    return params.urlencode()


@register.simple_tag(takes_context=True)
def page_url(context, param, number):
    """Query string for page ``number`` of the table whose page parameter is ``param`` (other params are kept)."""
    params = context["request"].GET.copy()
    params[param or "page"] = number
    return params.urlencode()


@register.simple_tag
def page_window(page_obj):
    """Page numbers to show: the first, the last and a few around the current page ('…' for gaps)."""
    return list(page_obj.paginator.get_elided_page_range(page_obj.number, on_each_side=2, on_ends=1))


@register.filter
def bs(bound_field):
    """Render a form field with the right Bootstrap 5 class for its widget."""
    widget = bound_field.field.widget
    input_type = getattr(widget, "input_type", "")
    if input_type == "radio":
        css = "btn-check"
    elif input_type == "checkbox":
        css = "form-check-input"
    elif input_type == "select":
        css = "form-select"
    else:
        css = "form-control"
    if bound_field.errors:
        css += " is-invalid"
    existing = widget.attrs.get("class", "")
    return bound_field.as_widget(attrs={"class": f"{existing} {css}".strip()})
