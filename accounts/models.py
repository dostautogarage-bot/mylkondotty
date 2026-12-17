from django.contrib.auth.models import AbstractUser, UserManager as DjangoUserManager
from django.db import models
from django.utils.translation import gettext_lazy as _

from core.utils import clean_text, name_key, whatsapp_digits


class Role(models.TextChoices):
    SUPER_ADMIN = "super_admin", _("Super Admin")
    ADMIN = "admin", _("Admin")
    PANCHAYAT = "panchayat", _("Area Coordinator")
    UNIT = "unit", _("Unit Coordinator")


# Which role a user of a given role is allowed to create / allocate to.
CHILD_ROLE = {
    Role.SUPER_ADMIN: Role.ADMIN,
    Role.ADMIN: Role.PANCHAYAT,
    Role.PANCHAYAT: Role.UNIT,
}
PARENT_ROLE = {child: parent for parent, child in CHILD_ROLE.items()}


class UserManager(DjangoUserManager):
    def create_superuser(self, username, email=None, password=None, **extra_fields):
        extra_fields["role"] = Role.SUPER_ADMIN
        extra_fields.setdefault("full_name", username)
        extra_fields.setdefault("is_staff", False)
        extra_fields.setdefault("is_superuser", False)
        return self.create_user(username, email, password, **extra_fields)


class User(AbstractUser):
    """The single user table for all four roles.

    ``parent`` keeps the fixed hierarchy:
    Super Admin <- Admin <- Area Coordinator <- Unit Coordinator.
    """

    first_name = None
    last_name = None

    full_name = models.CharField(_("Full name"), max_length=150)
    designation = models.CharField(_("Designation"), max_length=100, blank=True)
    photo = models.ImageField(_("Photo"), upload_to="photos/", null=True, blank=True)
    address = models.TextField(_("Address"), blank=True)
    # Normalised "+<country><number>" (see core.utils.normalize_phone); also used for the WhatsApp link.
    phone = models.CharField(_("Phone number"), max_length=20, blank=True)
    role = models.CharField(_("Role"), max_length=20, choices=Role.choices, db_index=True)
    parent = models.ForeignKey(
        "self",
        verbose_name=_("Created by"),
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="children",
        editable=False,
    )
    panchayat = models.ForeignKey(
        "accounts.Panchayat",
        verbose_name=_("Panchayat"),
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="users",
        editable=False,
    )
    unit = models.ForeignKey(
        "accounts.Unit",
        verbose_name=_("Unit"),
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        related_name="coordinators",
        editable=False,
    )
    # Copy of ``unit.name`` kept in sync by save() / Unit.save() so lists and reports need no join.
    unit_name = models.CharField(_("Unit name"), max_length=120, blank=True, editable=False)
    has_admin_readonly = models.BooleanField(
        _("Admin Overview (Read-only)"),
        default=False,
        help_text=_("Grants read-only access to view the Admin dashboard and reports."),
    )
    created_at = models.DateTimeField(auto_now_add=True)

    objects = UserManager()
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        ordering = ["full_name", "username"]
        indexes = [
            models.Index(fields=["role", "parent"]),
            models.Index(fields=["role", "panchayat"]),
        ]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(role__in=[r.value for r in Role]),
                name="user_valid_role",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(role="super_admin", parent__isnull=True)
                    | (~models.Q(role="super_admin") & models.Q(parent__isnull=False))
                ),
                name="user_parent_iff_not_super_admin",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(role__in=["super_admin", "admin"], panchayat__isnull=True)
                    | models.Q(role__in=["panchayat", "unit"], panchayat__isnull=False)
                ),
                name="user_panchayat_for_coordinators_only",
            ),
            models.CheckConstraint(
                condition=~models.Q(role="unit") | ~models.Q(unit_name=""),
                name="user_unit_requires_unit_name",
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(role="unit", unit__isnull=False)
                    | (~models.Q(role="unit") & models.Q(unit__isnull=True))
                ),
                name="user_unit_iff_unit_role",
            ),
        ]

    def __str__(self):
        return self.full_name or self.username

    def save(self, *args, **kwargs):
        self.full_name = clean_text(self.full_name)
        self.unit_name = self.unit.name if self.unit_id else clean_text(self.unit_name)
        super().save(*args, **kwargs)

    # ----------------------------------------------------------- role helpers
    @property
    def is_super_admin(self):
        return self.role == Role.SUPER_ADMIN

    @property
    def is_admin_role(self):
        return self.role == Role.ADMIN

    @property
    def whatsapp_url(self):
        digits = whatsapp_digits(self.phone)
        return f"https://wa.me/{digits}" if digits else ""

    @property
    def is_panchayat_coordinator(self):
        return self.role == Role.PANCHAYAT

    @property
    def is_unit_coordinator(self):
        return self.role == Role.UNIT

    @property
    def child_role(self):
        return CHILD_ROLE.get(self.role)

    @property
    def can_view_reports(self):
        return self.role in (Role.SUPER_ADMIN, Role.ADMIN, Role.PANCHAYAT)

    def is_parent_of(self, other):
        return other.parent_id == self.pk


class Panchayat(models.Model):
    """A panchayat (or municipality). It has no Admin: only coordinators are linked to it, so several
    Area Coordinators (of different Admins) and their Unit Coordinators can belong to the same one."""

    class Kind(models.TextChoices):
        PANCHAYAT = "panchayat", _("Panchayat")
        MUNICIPALITY = "municipality", _("Municipality")

    name = models.CharField(_("Panchayat name"), max_length=120)
    kind = models.CharField(_("Type"), max_length=20, choices=Kind.choices, default=Kind.PANCHAYAT)
    name_key = models.CharField(max_length=120, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["name_key"], name="uniq_panchayat_name"),
        ]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.name = clean_text(self.name)
        self.name_key = name_key(self.name)
        super().save(*args, **kwargs)


class Unit(models.Model):
    """A unit (a ward / local committee) inside one panchayat. Unit Coordinators are assigned to a unit."""

    panchayat = models.ForeignKey(Panchayat, on_delete=models.PROTECT, related_name="units")
    name = models.CharField(_("Unit name"), max_length=120)
    name_key = models.CharField(max_length=120, editable=False)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["panchayat", "name_key"], name="uniq_unit_name_per_panchayat"),
        ]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.name = clean_text(self.name)
        self.name_key = name_key(self.name)
        super().save(*args, **kwargs)
        # Keep the denormalised copy on the coordinators in sync after a rename.
        User.objects.filter(unit_id=self.pk).exclude(unit_name=self.name).update(unit_name=self.name)
