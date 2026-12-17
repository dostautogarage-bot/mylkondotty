from django import forms
from django.contrib.auth.forms import AuthenticationForm
from django.utils.translation import gettext_lazy as _

from core.utils import clean_text, normalize_phone

from .models import Panchayat, Role, Unit, User


class LoginForm(AuthenticationForm):
    username = forms.CharField(
        label=_("Username"),
        widget=forms.TextInput(attrs={"autofocus": True, "autocomplete": "username", "class": "form-control form-control-lg"}),
    )
    password = forms.CharField(
        label=_("Password"),
        strip=False,
        widget=forms.PasswordInput(attrs={"autocomplete": "current-password", "class": "form-control form-control-lg"}),
    )
    error_messages = {
        "invalid_login": _("Invalid username or password."),
        "inactive": _("This account is inactive."),
    }


class ContactFieldsMixin(forms.Form):
    """Details collected for every account: designation (required), address and phone
    (the phone is also the WhatsApp number)."""

    designation = forms.CharField(label=_("Designation"), max_length=100)
    phone = forms.CharField(
        label=_("Phone number"), max_length=20,
        widget=forms.TextInput(attrs={"type": "tel", "inputmode": "tel", "autocomplete": "off"}),
    )
    address = forms.CharField(label=_("Address"), widget=forms.Textarea(attrs={"rows": 3}))

    def clean_designation(self):
        value = clean_text(self.cleaned_data["designation"])
        if not value:
            raise forms.ValidationError(_("This field is required."))
        return value

    def clean_phone(self):
        return normalize_phone(self.cleaned_data["phone"])

    def clean_address(self):
        value = clean_text(self.cleaned_data["address"])
        if not value:
            raise forms.ValidationError(_("This field is required."))
        return value


class AccountCreateForm(ContactFieldsMixin):
    """Shared fields for creating a subordinate (Admin / Area Coordinator / Unit Coordinator)."""

    full_name = forms.CharField(label=_("Full name"), max_length=150)
    username = forms.CharField(label=_("Username"), max_length=150)
    password = forms.CharField(label=_("Initial password"), strip=False, widget=forms.PasswordInput(render_value=False, attrs={"autocomplete": "new-password"}))
    field_order = ["full_name", "designation", "phone", "address", "username", "password"]

    def clean_full_name(self):
        value = clean_text(self.cleaned_data["full_name"])
        if not value:
            raise forms.ValidationError(_("This field is required."))
        return value


class PanchayatCoordinatorCreateForm(AccountCreateForm):
    has_admin_readonly = forms.BooleanField(
        label=_("Admin Overview (Read-only)"),
        help_text=_("Allow this Area Coordinator to view the Admin dashboard and reports in read-only mode."),
        required=False,
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )
    panchayat = forms.ModelChoiceField(label=_("Existing panchayat"), queryset=Panchayat.objects.none(), required=False, empty_label=_("— Select existing panchayat —"))
    new_panchayat_name = forms.CharField(label=_("Or create a new panchayat / municipality"), max_length=120, required=False)
    new_panchayat_kind = forms.ChoiceField(
        label=_("Type of the new one"), choices=Panchayat.Kind.choices, initial=Panchayat.Kind.PANCHAYAT, required=False
    )
    field_order = [
        "full_name", "designation", "phone", "address", "username", "password",
        "panchayat", "new_panchayat_name", "new_panchayat_kind", "has_admin_readonly",
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["panchayat"].queryset = Panchayat.objects.order_by("name")

    def clean(self):
        cleaned = super().clean()
        existing = cleaned.get("panchayat")
        new_name = clean_text(cleaned.get("new_panchayat_name"))
        cleaned["new_panchayat_name"] = new_name
        if existing and new_name:
            raise forms.ValidationError(_("Choose an existing panchayat or enter a new name, not both."))
        if not existing and not new_name:
            raise forms.ValidationError(_("Select an existing panchayat or enter a new panchayat name."))
        return cleaned


class UnitChoiceMixin(forms.Form):
    """Pick an existing unit of the coordinator's panchayat, or type a new unit name."""

    unit = forms.ModelChoiceField(label=_("Unit"), queryset=Unit.objects.none(), required=False, empty_label=_("— Select unit —"))
    new_unit_name = forms.CharField(label=_("Or create a new unit"), max_length=120, required=False)

    def set_unit_queryset(self, panchayat):
        # Only units of this panchayat can be chosen: submitted ids outside it are invalid choices.
        self.fields["unit"].queryset = Unit.objects.filter(panchayat=panchayat) if panchayat else Unit.objects.none()

    def clean(self):
        cleaned = super().clean()
        existing = cleaned.get("unit")
        new_name = clean_text(cleaned.get("new_unit_name"))
        cleaned["new_unit_name"] = new_name
        if existing and new_name:
            raise forms.ValidationError(_("Choose an existing unit or enter a new name, not both."))
        if not existing and not new_name:
            raise forms.ValidationError(_("Select an existing unit or enter a new unit name."))
        return cleaned


class UnitCoordinatorCreateForm(UnitChoiceMixin, AccountCreateForm):
    """Asks for the panchayat / municipality and the unit. A Unit Coordinator always sits in the
    panchayat of their Area Coordinator, so the panchayat choice is limited to that one."""

    panchayat = forms.ModelChoiceField(label=_("Panchayat / Municipality"), queryset=Panchayat.objects.none())
    field_order = ["full_name", "designation", "phone", "address", "username", "password", "panchayat", "unit", "new_unit_name"]

    def __init__(self, *args, panchayat=None, **kwargs):
        super().__init__(*args, **kwargs)
        if panchayat is not None:
            self.fields["panchayat"].queryset = Panchayat.objects.filter(pk=panchayat.pk)
            self.fields["panchayat"].empty_label = None
            self.fields["panchayat"].initial = panchayat.pk
        self.set_unit_queryset(panchayat)


class _ParentChoice(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.full_name} ({obj.panchayat})" if obj.panchayat_id else obj.full_name


class SuperPanchayatCoordinatorCreateForm(PanchayatCoordinatorCreateForm):
    """Super Admin creates a Area Coordinator on behalf of any Admin."""

    admin = _ParentChoice(label=_("Admin"), queryset=User.objects.filter(role=Role.ADMIN).order_by("full_name"))
    field_order = [
        "admin", "full_name", "designation", "phone", "address", "username", "password",
        "panchayat", "new_panchayat_name", "new_panchayat_kind", "has_admin_readonly",
    ]


class SuperUnitCreateForm(UnitCoordinatorCreateForm):
    """Super Admin creates a Unit Coordinator on behalf of any Area Coordinator."""

    parent = _ParentChoice(
        label=_("Area Coordinator"),
        queryset=User.objects.filter(role=Role.PANCHAYAT).select_related("panchayat").order_by("full_name"),
    )
    field_order = [
        "parent", "full_name", "designation", "phone", "address", "username", "password",
        "panchayat", "unit", "new_unit_name",
    ]

    def __init__(self, *args, **kwargs):
        kwargs.pop("panchayat", None)
        super().__init__(*args, panchayat=None, **kwargs)
        self.fields["panchayat"].queryset = Panchayat.objects.order_by("name")
        # Any unit may be submitted; clean() makes sure it belongs to the chosen panchayat.
        self.fields["unit"].queryset = Unit.objects.select_related("panchayat").order_by("panchayat__name", "name")
        self.fields["unit"].label_from_instance = lambda u: f"{u.name} — {u.panchayat.name}"

    def clean(self):
        cleaned = super().clean()
        parent, panchayat, unit = cleaned.get("parent"), cleaned.get("panchayat"), cleaned.get("unit")
        if parent and panchayat and panchayat.pk != parent.panchayat_id:
            raise forms.ValidationError(_("The Area Coordinator belongs to a different panchayat / municipality."))
        if panchayat and unit and unit.panchayat_id != panchayat.pk:
            raise forms.ValidationError(_("Select a unit from this panchayat."))
        return cleaned



class AccountEditForm(ContactFieldsMixin):
    full_name = forms.CharField(label=_("Full name"), max_length=150)
    username = forms.CharField(label=_("Username"), max_length=150)
    field_order = ["full_name", "designation", "phone", "address", "username"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Accounts created before these details existed can still be saved; new details are validated if given.
        for name in ("phone", "address"):
            self.fields[name].required = False

    def clean_phone(self):
        raw = (self.cleaned_data.get("phone") or "").strip()
        return normalize_phone(raw) if raw else ""

    def clean_address(self):
        return clean_text(self.cleaned_data.get("address"))

    def clean_full_name(self):
        value = clean_text(self.cleaned_data["full_name"])
        if not value:
            raise forms.ValidationError(_("This field is required."))
        return value


class PanchayatAccountEditForm(AccountEditForm):
    has_admin_readonly = forms.BooleanField(
        label=_("Admin Overview (Read-only)"),
        help_text=_("Allow this Area Coordinator to view the Admin dashboard and reports in read-only mode."),
        required=False,
        widget=forms.CheckboxInput(attrs={"class": "form-check-input"}),
    )
    field_order = ["full_name", "designation", "phone", "address", "username", "has_admin_readonly"]


class UnitAccountEditForm(UnitChoiceMixin, AccountEditForm):
    field_order = ["full_name", "designation", "phone", "address", "username", "unit", "new_unit_name"]

    def __init__(self, *args, panchayat=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.set_unit_queryset(panchayat)


class UnitForm(forms.Form):
    name = forms.CharField(label=_("Unit name"), max_length=120)

    def clean_name(self):
        value = clean_text(self.cleaned_data["name"])
        if not value:
            raise forms.ValidationError(_("This field is required."))
        return value


class SuperUnitForm(UnitForm):
    """Super Admin / Admin picks the panchayat the new unit belongs to."""

    panchayat = forms.ModelChoiceField(label=_("Panchayat"), queryset=Panchayat.objects.none())
    field_order = ["panchayat", "name"]

    def __init__(self, *args, panchayats=None, **kwargs):
        super().__init__(*args, **kwargs)
        qs = panchayats if panchayats is not None else Panchayat.objects.none()
        self.fields["panchayat"].queryset = qs.order_by("name")


class PasswordResetForm(forms.Form):
    new_password = forms.CharField(label=_("New password"), strip=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))


class PanchayatForm(forms.Form):
    kind = forms.ChoiceField(label=_("Type"), choices=Panchayat.Kind.choices, initial=Panchayat.Kind.PANCHAYAT)
    name = forms.CharField(label=_("Name"), max_length=120)

    def clean_name(self):
        value = clean_text(self.cleaned_data["name"])
        if not value:
            raise forms.ValidationError(_("This field is required."))
        return value


MAX_IMAGE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB


class UserPhotoForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ["photo"]
        widgets = {
            "photo": forms.FileInput(attrs={"accept": "image/*", "class": "form-control"}),
        }

    def clean_photo(self):
        photo = self.cleaned_data.get("photo")
        if photo and hasattr(photo, "size") and photo.size > MAX_IMAGE_SIZE_BYTES:
            raise forms.ValidationError(_("Image file is too large (maximum 5 MB)."))
        return photo


