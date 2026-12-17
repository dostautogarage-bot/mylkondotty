import uuid

from django import forms
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from core.models import SiteSettings
from core.utils import clean_text, normalize_phone, parse_number_list

from accounts.models import Role, User

from .models import Recipient
from .services import MAX_TICKETS_PER_ENTRY


class CollectionDateMixin(forms.Form):
    collected_on = forms.DateField(
        label=_("Collection date"), widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
        input_formats=["%Y-%m-%d"],
    )

    def clean_collected_on(self):
        value = self.cleaned_data["collected_on"]
        if value > timezone.localdate():
            raise forms.ValidationError(_("The collection date cannot be in the future."))
        return value


class RecipientFieldsMixin(forms.Form):
    name = forms.CharField(label=_("Recipient name"), max_length=150)
    phone = forms.CharField(label=_("Phone number"), max_length=20, widget=forms.TextInput(attrs={"type": "tel", "inputmode": "tel", "autocomplete": "off"}))
    whatsapp = forms.CharField(label=_("WhatsApp number"), max_length=20, widget=forms.TextInput(attrs={"type": "tel", "inputmode": "tel", "autocomplete": "off"}))

    def _clean_required_text(self, field):
        value = clean_text(self.cleaned_data[field])
        if not value:
            raise forms.ValidationError(_("This field is required."))
        return value

    def clean_name(self):
        return self._clean_required_text("name")

    def clean_phone(self):
        return normalize_phone(self.cleaned_data["phone"])

    def clean_whatsapp(self):
        return normalize_phone(self.cleaned_data["whatsapp"])

    def recipient_data(self):
        c = self.cleaned_data
        return {k: c[k] for k in ("name", "phone", "whatsapp")}


class AmountDisplayMixin(forms.Form):
    """Shows the configured fixed price (read-only). The server never accepts an amount."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.price = SiteSettings.current_price()


class CouponChoiceMixin(forms.Form):
    """Either pick exact coupon numbers from the coordinator's books, or just a quantity (lowest first)."""

    quantity = forms.IntegerField(
        label=_("Number of coupons"), min_value=1, max_value=MAX_TICKETS_PER_ENTRY, initial=1, required=False,
        widget=forms.NumberInput(attrs={"inputmode": "numeric"}),
    )
    coupon_numbers = forms.CharField(
        label=_("Coupon numbers (optional)"), required=False,
        help_text=_("Pick any available coupons from your books, e.g. 12, 15-17. Leave empty to use the next available coupons."),
        widget=forms.TextInput(attrs={"inputmode": "text", "autocomplete": "off", "data-coupon-numbers": ""}),
    )

    def clean_coupon_numbers(self):
        raw = self.cleaned_data.get("coupon_numbers") or ""
        if not raw.strip():
            return []
        try:
            numbers = parse_number_list(raw, limit=MAX_TICKETS_PER_ENTRY)
        except ValueError:
            raise forms.ValidationError(
                _("Enter valid coupon numbers (at most %(n)s per entry), e.g. 12, 15-17.") % {"n": MAX_TICKETS_PER_ENTRY}
            )
        return numbers

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get("coupon_numbers") and not cleaned.get("quantity") and "coupon_numbers" not in self.errors \
                and "quantity" not in self.errors:
            self.add_error("quantity", _("Enter the number of coupons or the coupon numbers."))
        return cleaned


class CollectionCreateForm(RecipientFieldsMixin, CouponChoiceMixin, CollectionDateMixin, AmountDisplayMixin):
    submission_key = forms.UUIDField(widget=forms.HiddenInput, initial=uuid.uuid4)

    field_order = [
        "name", "phone", "whatsapp",
        "quantity", "coupon_numbers", "collected_on", "submission_key",
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["submission_key"].initial = uuid.uuid4()
        self.fields["collected_on"].initial = timezone.localdate


class SuperCollectionCreateForm(CollectionCreateForm):
    """Super Admin records an entry on behalf of any Unit Coordinator."""

    unit_coordinator = forms.ModelChoiceField(label=_("Unit Coordinator"), queryset=User.objects.none())
    field_order = [
        "unit_coordinator", "name", "phone", "whatsapp",
        "quantity", "coupon_numbers", "collected_on", "submission_key",
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        field = self.fields["unit_coordinator"]
        field.queryset = User.objects.filter(role=Role.UNIT).select_related("panchayat").order_by("unit_name")
        field.label_from_instance = lambda u: f"{u.unit_name} — {u.full_name} ({u.panchayat})"


class RecipientEditForm(RecipientFieldsMixin):
    pass



class AddTicketForm(CouponChoiceMixin, CollectionDateMixin, AmountDisplayMixin):
    """Extra coupons for an existing recipient (recipient chosen by the server, never the form)."""

    submission_key = forms.UUIDField(widget=forms.HiddenInput, initial=uuid.uuid4)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["submission_key"].initial = uuid.uuid4()
        self.fields["collected_on"].initial = timezone.localdate


class CollectionEditForm(RecipientFieldsMixin, CollectionDateMixin, AmountDisplayMixin):
    field_order = ["name", "phone", "whatsapp", "collected_on"]


class MoneySubmissionForm(forms.Form):
    """A Unit Coordinator asks an Admin to approve a money hand-over."""

    amount = forms.DecimalField(
        label=_("Amount to submit"), min_value=1, max_digits=10, decimal_places=2,
        widget=forms.NumberInput(attrs={"inputmode": "decimal", "step": "0.01"}),
    )
    note = forms.CharField(
        label=_("Payment / Transaction ID / UTR"),
        max_length=200,
        required=True,
        widget=forms.TextInput(attrs={"placeholder": _("Enter UPI Transaction ID or UTR number")}),
        help_text=_("Enter the transaction reference or UTR number from your payment app."),
    )
    payment_screenshot = forms.ImageField(
        label=_("Payment proof screenshot"),
        required=True,
        widget=forms.FileInput(attrs={"accept": "image/*", "class": "form-control"}),
        help_text=_("Upload a screenshot of your UPI/Bank payment receipt (maximum 5 MB)."),
    )
    submission_key = forms.UUIDField(widget=forms.HiddenInput, initial=uuid.uuid4)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["submission_key"].initial = uuid.uuid4()

    def clean_note(self):
        val = clean_text(self.cleaned_data.get("note"))
        if not val:
            raise forms.ValidationError(_("This field is required."))
        return val

    def clean_payment_screenshot(self):
        screenshot = self.cleaned_data.get("payment_screenshot")
        if screenshot and hasattr(screenshot, "size") and screenshot.size > 5 * 1024 * 1024:
            raise forms.ValidationError(_("Image file is too large (maximum 5 MB)."))
        return screenshot
