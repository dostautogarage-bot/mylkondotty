from django import forms
from django.utils.translation import gettext_lazy as _

from .models import HeroPoster, SiteSettings


class TicketPriceForm(forms.ModelForm):
    clear_qr_code = forms.BooleanField(
        required=False,
        label=_("Remove current QR code"),
        help_text=_("Check this box to remove the current QR code image."),
    )

    class Meta:
        model = SiteSettings
        fields = [
            "ticket_price", "payment_window_enabled", "account_holder_name", "qr_code", "payment_instructions",
            "whatsapp_receipt_template", "whatsapp_receipt_template_ml",
        ]
        widgets = {
            "ticket_price": forms.NumberInput(attrs={"step": "0.01", "min": "0.01", "inputmode": "decimal"}),
            "payment_window_enabled": forms.CheckboxInput(attrs={"class": "form-check-input"}),
            "account_holder_name": forms.TextInput(attrs={"placeholder": _("e.g. Kondotty Constituency Youth League")}),
            "qr_code": forms.FileInput(attrs={"accept": "image/*", "class": "form-control"}),
            "payment_instructions": forms.Textarea(
                attrs={
                    "rows": 4,
                    "placeholder": _(
                        "Describe how to pay, e.g.:\n1. Scan the QR code using Google Pay / PhonePe / Paytm.\n2. Pay the collected amount.\n3. Note down the UPI Transaction ID / UTR.\n4. Enter the amount and reference note in the form below and send the request."
                    ),
                }
            ),
            "whatsapp_receipt_template": forms.Textarea(
                attrs={
                    "rows": 6,
                    "placeholder": _(
                        "Youth League Kondotty Constituency \nOperational Fund\n\nCoupon Serial Number: {serial}\nRecipient Name: {recipient}\nAmount Received: ₹{amount}\nPayment Date: {date}\nPanchayat: {panchayat}\nUnit: {unit}\n\nThank you for your contribution."
                    ),
                }
            ),
            "whatsapp_receipt_template_ml": forms.Textarea(
                attrs={
                    "rows": 6,
                    "placeholder": _(
                        "യൂത്ത് ലീഗ് കൊണ്ടോട്ടി നിയോജക മണ്ഡലം\nഓപ്പറേഷണൽ ഫണ്ട്\n\nകൂപ്പൺ നമ്പർ: {serial}\nസ്വീകർത്താവിന്റെ പേര്: {recipient}\nലഭിച്ച തുക: ₹{amount}\nതീയതി: {date}\nപഞ്ചായത്ത്: {panchayat}\nയൂണിറ്റ്: {unit}\n\nനിങ്ങളുടെ സംഭാവനയ്ക്ക് നന്ദി."
                    ),
                }
            ),
        }

    def clean_ticket_price(self):
        value = self.cleaned_data.get("ticket_price")
        if value is None:
            raise forms.ValidationError(_("This field is required."))
        return value

    def clean_qr_code(self):
        qr = self.cleaned_data.get("qr_code")
        if qr and hasattr(qr, "size") and qr.size > 5 * 1024 * 1024:
            raise forms.ValidationError(_("Image file is too large (maximum 5 MB)."))
        return qr

    def save(self, commit=True):
        instance = super().save(commit=False)
        if self.cleaned_data.get("clear_qr_code"):
            if instance.qr_code:
                instance.qr_code.delete(save=False)
            instance.qr_code = None
        if commit:
            instance.save()
        return instance


class HeroPosterForm(forms.ModelForm):
    class Meta:
        model = HeroPoster
        fields = ["image", "title", "display_order"]
        widgets = {
            "image": forms.FileInput(attrs={"accept": "image/*", "class": "form-control"}),
            "title": forms.TextInput(attrs={"placeholder": _("Optional caption or title")}),
            "display_order": forms.NumberInput(attrs={"min": "0", "inputmode": "numeric"}),
        }

    def clean_image(self):
        img = self.cleaned_data.get("image")
        if img and hasattr(img, "size") and img.size > 5 * 1024 * 1024:
            raise forms.ValidationError(_("Image file is too large (maximum 5 MB)."))
        return img
