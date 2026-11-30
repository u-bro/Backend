from utils.admin_permissions import has_service_permission
from django import forms
from django.contrib import admin
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import IntegrityError, connection
from django.db.models import OuterRef, Subquery
from django.http import HttpResponseRedirect
from django.urls import reverse
from django.contrib.auth.mixins import PermissionRequiredMixin
from django.utils import timezone
from django.conf import settings
from utils.api_client import api_client
from utils.admin_links import user_link
from utils.admin_export import ExcelExportAdminMixin
from utils.admin_stats_admin import EntityStatsAdminMixin
from utils.schema_choices import RIDE_CLASS_CHOICES

from admin_car_photos.models import CarPhoto
from admin_cars.models import Car
from admin_driver_documents.models import DriverDocument
from admin_driver_locations.models import DriverLocation
from admin_ride_drivers_requests.models import RideDriversRequest
from admin_rides.models import Ride
from .models import DriverModerationInfo, DriverProfile, DriverProfileModeration


class DriverProfileAdminForm(forms.ModelForm):
    classes_allowed = forms.MultipleChoiceField(
        label="Разрешённые классы",
        choices=RIDE_CLASS_CHOICES,
        required=True,
        widget=forms.CheckboxSelectMultiple,
    )

    class Meta:
        model = DriverProfile
        fields = "__all__"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        classes_allowed = getattr(self.instance, "classes_allowed", None)
        if isinstance(classes_allowed, list):
            self.initial["classes_allowed"] = classes_allowed

    def clean_user_id(self):
        user_id = self.cleaned_data.get("user_id")
        if user_id is None:
            return user_id

        existing = (
            DriverProfile.objects.filter(user_id=user_id)
            .exclude(pk=getattr(self.instance, "pk", None))
            .only("id")
            .first()
        )
        if existing:
            raise ValidationError(
                f"Профиль водителя для пользователя №{user_id} уже существует (id профиля: {existing.id})."
            )
        return user_id

    def clean_classes_allowed(self):
        order = {value: index for index, (value, _label) in enumerate(RIDE_CLASS_CHOICES)}
        return sorted(set(self.cleaned_data["classes_allowed"]), key=order.__getitem__)


class DriverProfileChangelistForm(forms.ModelForm):
    classes_allowed = forms.MultipleChoiceField(
        label="Разрешённые классы",
        choices=RIDE_CLASS_CHOICES,
        required=True,
        widget=forms.CheckboxSelectMultiple,
    )

    class Meta:
        model = DriverProfile
        fields = ("status", "approved", "classes_allowed")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        classes_allowed = getattr(self.instance, "classes_allowed", None)
        if isinstance(classes_allowed, list):
            self.initial["classes_allowed"] = classes_allowed

    def clean_classes_allowed(self):
        order = {value: index for index, (value, _label) in enumerate(RIDE_CLASS_CHOICES)}
        return sorted(set(self.cleaned_data["classes_allowed"]), key=order.__getitem__)


@admin.register(DriverModerationInfo)
class DriverModerationInfoAdmin(EntityStatsAdminMixin, admin.ModelAdmin):
    list_display = (
        "id",
        "code",
        "message",
        "created_at",
    )
    search_fields = ("code", "message")


class DriverProfileModerationInline(admin.TabularInline):
    model = DriverProfileModeration
    extra = 0
    autocomplete_fields = ("driver_moderation_info",)
    fields = ("driver_moderation_info", "created_at")
    readonly_fields = ("created_at",)

    def has_add_permission(self, request, obj=None):
        return has_service_permission(request.user, f"{self.opts.app_label}.add_{self.opts.model_name}", ("Admin", "Operator"))

    def has_delete_permission(self, request, obj=None):
        return has_service_permission(request.user, f"{self.opts.app_label}.delete_{self.opts.model_name}", ("Admin", "Operator"))


@admin.register(DriverProfileModeration)
class DriverProfileModerationAdmin(EntityStatsAdminMixin, admin.ModelAdmin):
    list_display = (
        "id",
        "driver_profile",
        "driver_moderation_info",
        "created_at",
    )
    list_filter = ("driver_moderation_info",)
    search_fields = ("driver_profile__id", "driver_profile__user_id", "driver_moderation_info__code")
    autocomplete_fields = ("driver_profile", "driver_moderation_info")


@admin.register(DriverProfile)
class DriverProfileAdmin(ExcelExportAdminMixin, EntityStatsAdminMixin, admin.ModelAdmin):
    export_title = "Водители"
    export_filename = "drivers"
    export_fields = (
        ("id", "Номер профиля"), ("user_id", "Номер пользователя"),
        ("_user_phone", "Телефон"), ("last_name", "Фамилия"),
        ("first_name", "Имя"), ("middle_name", "Отчество"),
        ("_user_email", "Электронная почта"), ("_user_city", "Город"),
        ("status", "Статус профиля"), ("approved", "Одобрен"),
        ("_user_active", "Пользователь активен"),
        ("classes_allowed", "Разрешённые классы"), ("current_class", "Текущий класс"),
        ("experience_years", "Стаж вождения в годах"),
        ("rating_avg", "Средний рейтинг"), ("rating_count", "Количество оценок"),
        ("ride_count", "Количество поездок"), ("created_at", "Дата регистрации"),
        ("approved_at", "Дата одобрения"),
    )

    def prepare_export_queryset(self, queryset):
        from admin_users.models import User

        users = User.objects.filter(id=OuterRef("user_id"))
        return queryset.annotate(
            _user_phone=Subquery(users.values("phone")[:1]),
            _user_email=Subquery(users.values("email")[:1]),
            _user_city=Subquery(users.values("city")[:1]),
            _user_active=Subquery(users.values("is_active")[:1]),
        )

    def export_value(self, obj, field):
        if field == "classes_allowed":
            labels = dict(RIDE_CLASS_CHOICES)
            return ", ".join(labels.get(value, value) for value in (obj.classes_allowed or []))
        return super().export_value(obj, field)

    form = DriverProfileAdminForm
    inlines = (DriverProfileModerationInline,)
    list_display = (
        "id",
        "user_id_link",
        "user_phone",
        "display_name",
        "first_name",
        "last_name",
        "status",
        "allowed_classes_display",
        "moderation_reasons",
        "approved",
        "user_is_active",
        "rating_avg",
        "created_at",
        "updated_at",
    )
    list_per_page = 25
    list_editable = ()
    list_filter = ("approved", "status")
    search_fields = ("user_id", "first_name", "last_name", "_user_phone")
    actions = ["approve_drivers", "reject_drivers", "block_drivers", "unblock_drivers"]

    readonly_fields = ('id', 'created_at', 'updated_at', 'approved_at')

    @admin.display(description="Номер пользователя", ordering="user_id")
    def user_id_link(self, obj):
        return user_link(obj.user_id)

    @admin.display(description="Разрешённые классы")
    def allowed_classes_display(self, obj):
        labels = dict(RIDE_CLASS_CHOICES)
        return ", ".join(labels.get(value, value) for value in (obj.classes_allowed or [])) or "—"

    def change_view(self, request, object_id, form_url="", extra_context=None):
        url = reverse("driver-moderation-detail", args=[object_id])
        return HttpResponseRedirect(f"{url}?from=profiles")

    def get_changelist_form(self, request, **kwargs):
        kwargs["form"] = DriverProfileChangelistForm
        return super().get_changelist_form(request, **kwargs)

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        try:
            from admin_users.models import User
            phone_sq = User.objects.filter(id=OuterRef("user_id")).values("phone")[:1]
            return qs.annotate(_user_phone=Subquery(phone_sq))
        except Exception:
            return qs

    @admin.display(description="ФИО")
    def display_name(self, obj):
        name_parts = [p for p in [getattr(obj, 'first_name', None), getattr(obj, 'last_name', None)] if p]
        return " ".join(name_parts) if name_parts else f"Водитель {obj.id}"

    def user_phone(self, obj):
        phone = getattr(obj, "_user_phone", None)
        if phone:
            return phone
        try:
            from admin_users.models import User
            user = User.objects.filter(id=obj.user_id).only("phone").first()
            return getattr(user, "phone", None) or ""
        except Exception:
            return ""
    user_phone.short_description = "Телефон"

    def moderation_reasons(self, obj):
        try:
            items = obj.moderation_info.all()
            return ", ".join(str(i) for i in items)
        except Exception:
            return ""
    moderation_reasons.short_description = "Замечания к профилю"

    def get_readonly_fields(self, request, obj=None):
        readonly = list(self.readonly_fields)
        if obj and obj.approved:
            readonly.extend([
                'first_name', 'last_name', 'middle_name', 'birth_date', 'photo_url',
                'license_number', 'license_category', 'license_issued_at',
                'license_expires_at', 'experience_years', 'classes_allowed',
                'current_class', 'current_car_id', 'status', 'approved', 'approved_by',
            ])
        return readonly

    def has_add_permission(self, request): 
        return has_service_permission(request.user, f"{self.opts.app_label}.add_{self.opts.model_name}", ("Admin", "Operator"))

    def has_change_permission(self, request, obj=None):  
        return has_service_permission(request.user, f"{self.opts.app_label}.change_{self.opts.model_name}", ("Admin", "Operator"))

    def has_delete_permission(self, request, obj=None):  
        return has_service_permission(request.user, f"{self.opts.app_label}.delete_{self.opts.model_name}", ("Admin",))

    def user_is_active(self, obj):  
        try:
            from admin_users.models import User
            user = User.objects.filter(id=obj.user_id).first()
            return "Активен" if user and user.is_active else "Заблокирован"
        except:
            return "Неизвестно"
    user_is_active.short_description = "Статус пользователя"

    def save_model(self, request, obj, form, change):
        try:
            if not change:
                obj.rating_avg = settings.DRIVER_PROFILE_INITIAL_RATING_AVG
                obj.rating_count = settings.DRIVER_PROFILE_INITIAL_RATING_COUNT
            if obj.status == DriverProfile.STATUS_APPROVED:
                if not obj.classes_allowed:
                    form.add_error("classes_allowed", "Выберите хотя бы один класс.")
                    return
                obj.current_class = obj.classes_allowed[-1]
                obj.approved = True
                if not obj.approved_at:
                    obj.approved_at = timezone.now()
            elif obj.status == "rejected":
                obj.approved = False
            super().save_model(request, obj, form, change)
            if not change and obj.pk:
                DriverLocation.objects.get_or_create(
                    driver_profile_id=obj.pk,
                    defaults={"status": "offline"},
                )
            return
        except IntegrityError:
            existing = DriverProfile.objects.filter(user_id=getattr(obj, "user_id", None)).only("id").first()
            if existing:
                form.add_error(
                    "user_id",
                    ValidationError(
                        f"Профиль водителя для пользователя №{obj.user_id} уже существует (id профиля: {existing.id})."
                    ),
                )
                return
            raise

    def delete_model(self, request, obj):
        self._delete_related_records(obj)
        super().delete_model(request, obj)

    def delete_queryset(self, request, queryset):
        for obj in queryset:
            self._delete_related_records(obj)
        super().delete_queryset(request, queryset)

    def _delete_related_records(self, obj):
        car_ids = list(Car.objects.filter(driver_profile_id=obj.pk).values_list("id", flat=True))

        DriverLocation.objects.filter(driver_profile_id=obj.pk).delete()
        DriverDocument.objects.filter(driver_profile_id=obj.pk).delete()
        RideDriversRequest.objects.filter(driver_profile_id=obj.pk).delete()
        DriverProfileModeration.objects.filter(driver_profile_id=obj.pk).delete()
        Ride.objects.filter(driver_profile_id=obj.pk).update(driver_profile_id=None)
        with connection.cursor() as cursor:
            cursor.execute("DELETE FROM driver_ratings WHERE driver_profile_id = %s", [obj.pk])

        if car_ids:
            CarPhoto.objects.filter(car_id__in=car_ids).delete()
            RideDriversRequest.objects.filter(car_id__in=car_ids).delete()
            Car.objects.filter(id__in=car_ids).delete()

    @admin.action(description="Одобрить водителей")
    def approve_drivers(self, request, queryset):
        if not has_service_permission(request.user, f"{self.opts.app_label}.change_{self.opts.model_name}", ("Admin", "Operator")):
            self.message_user(request, "Недостаточно прав для этого действия", messages.ERROR)
            return

        count = 0
        approved_by = self._resolve_backend_user_id(request)
        for driver in queryset:
            if not driver.classes_allowed:
                self.message_user(
                    request,
                    f"Водитель {driver.id}: перед одобрением выберите хотя бы один класс",
                    messages.ERROR,
                )
                continue
            if api_client.moderate_driver(driver.id, "approved", [], approved_by, driver.updated_at, driver.classes_allowed):
                count += 1
        self.message_user(request, f"Одобрено водителей: {count}", messages.SUCCESS)

    @admin.action(description="Отклонить заявки водителей")
    def reject_drivers(self, request, queryset):
        if not has_service_permission(request.user, f"{self.opts.app_label}.change_{self.opts.model_name}", ("Admin", "Operator")):
            self.message_user(request, "Недостаточно прав для этого действия", messages.ERROR)
            return
            
        count = 0
        approved_by = self._resolve_backend_user_id(request)
        for driver in queryset:
            reason_ids = list(driver.moderation_info.values_list("id", flat=True))
            if api_client.moderate_driver(driver.id, "rejected", reason_ids, approved_by, driver.updated_at):
                count += 1
        self.message_user(request, f"Отклонено заявок водителей: {count}", messages.SUCCESS)

    @admin.action(description="Заблокировать водителей")
    def block_drivers(self, request, queryset):  
        if not has_service_permission(request.user, "admin_users.change_user", ("Admin",)):
            self.message_user(request, "Блокировать водителей может только администратор", messages.ERROR)
            return
            
        count = 0
        for driver in queryset:
            from admin_users.models import User
            user = User.objects.filter(id=driver.user_id).first()
            if user:
                user.is_active = False
                user.save()
                count += 1
        self.message_user(request, f"Заблокировано водителей: {count}", messages.SUCCESS)

    @admin.action(description="Разблокировать водителей")
    def unblock_drivers(self, request, queryset): 
        if not has_service_permission(request.user, "admin_users.change_user", ("Admin",)):
            self.message_user(request, "Разблокировать водителей может только администратор", messages.ERROR)
            return
            
        count = 0
        for driver in queryset:
            from admin_users.models import User
            user = User.objects.filter(id=driver.user_id).first()
            if user:
                user.is_active = True
                user.save()
                count += 1
        self.message_user(request, f"Разблокировано водителей: {count}", messages.SUCCESS)
