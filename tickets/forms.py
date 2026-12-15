from django import forms
from django.utils.translation import gettext_lazy as _

from core.utils import parse_number_list

from .models import BOOK_SIZE


class BookAssignForm(forms.Form):
    """Books to give to the target account. The target comes from the URL and is re-validated server side."""

    books = forms.CharField(
        label=_("Books to assign"),
        help_text=_("Book numbers or ranges, e.g. 1-10, 15, 20-22."),
        widget=forms.TextInput(attrs={"inputmode": "text", "autocomplete": "off", "data-book-input": ""}),
    )

    def clean_books(self):
        try:
            numbers = parse_number_list(self.cleaned_data["books"], limit=100000)
        except ValueError:
            raise forms.ValidationError(_("Enter valid book numbers, e.g. 1-10, 15."))
        if not numbers:
            raise forms.ValidationError(_("This field is required."))
        return numbers


class TotalCouponsForm(forms.Form):
    total_coupons = forms.IntegerField(
        label=_("Total coupons"),
        min_value=BOOK_SIZE,
        widget=forms.NumberInput(attrs={"inputmode": "numeric", "step": BOOK_SIZE, "min": BOOK_SIZE}),
        help_text=_("Must be a multiple of %(n)s: coupons are generated in books of %(n)s.") % {"n": BOOK_SIZE},
    )
