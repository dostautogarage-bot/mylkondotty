from django import forms
from django.utils.translation import gettext_lazy as _

from .models import SiteSettings


class TicketPriceForm(forms.ModelForm):
    class Meta:
        model = SiteSettings
        fields = ["ticket_price"]
        widgets = {"ticket_price": forms.NumberInput(attrs={"step": "0.01", "min": "0.01", "inputmode": "decimal"})}

    def clean_ticket_price(self):
        value = self.cleaned_data.get("ticket_price")
        if value is None:
            raise forms.ValidationError(_("This field is required."))
        return value
