from datetime import datetime, timezone as datetime_timezone
from io import BytesIO
from unittest.mock import Mock, patch

from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.db import connection
from django.test import RequestFactory, TransactionTestCase
from django.urls import reverse
from openpyxl import load_workbook

from admin_drivers.models import DriverProfile
from utils.admin_export import excel_response
from .models import User


class ExcelExportTests(TransactionTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.created_models = []
        with connection.schema_editor() as editor:
            existing = connection.introspection.table_names()
            for model in (User, DriverProfile):
                if model._meta.db_table not in existing:
                    editor.create_model(model)
                    cls.created_models.append(model)

    @classmethod
    def tearDownClass(cls):
        with connection.schema_editor() as editor:
            for model in reversed(cls.created_models):
                editor.delete_model(model)
        super().tearDownClass()

    def setUp(self):
        DriverProfile.objects.all().delete()
        User.objects.all().delete()
        self.factory = RequestFactory()
        self.model_admin = admin.site._registry[User]

    def request(self, model=User, params=None, allowed=True):
        opts = model._meta
        url = reverse(f"admin:{opts.app_label}_{opts.model_name}_export_excel")
        request = self.factory.get(url, params or {})
        request.user = Mock(is_active=True, is_staff=True, is_superuser=allowed)
        request.user.has_perm.return_value = allowed
        request.user.groups.filter.return_value.exists.return_value = allowed
        return request

    def read(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertIn(".xlsx", response["Content-Disposition"])
        content = b"".join(response.streaming_content)
        response.close()
        workbook = load_workbook(BytesIO(content))
        self.addCleanup(workbook.close)
        return workbook.active

    def create_user(self, index, **kwargs):
        return User.objects.create(
            phone=f"+7000000{index:04d}", role_id=1, **kwargs
        )

    def test_export_all_filtered_pages(self):
        for index in range(30):
            self.create_user(index, first_name="Анна", is_active=True)
        self.create_user(31, first_name="Анна", is_active=False)
        self.create_user(32, first_name="Борис", is_active=True)
        request = self.request(params={"q": "Анна", "is_active__exact": "1", "p": "2"})
        sheet = self.read(self.model_admin.export_excel_view(request))
        self.assertEqual(sheet.max_row, 31)
        self.assertEqual(sheet["D2"].value, "Анна")
        self.assertEqual(sheet.freeze_panes, "A2")
        self.assertEqual(sheet.auto_filter.ref, "A1:L31")

    def test_selected_records_only_and_no_deferred_field_queries(self):
        user = self.create_user(1, email="anna@example.com", city="Ульяновск")
        self.create_user(2)
        request = self.request()
        queryset = self.model_admin.get_queryset(request).filter(pk=user.pk)
        with self.assertNumQueries(1):
            sheet = self.read(self.model_admin.export_selected_excel(request, queryset))
        self.assertEqual(sheet.max_row, 2)
        self.assertEqual(sheet["F2"].value, "anna@example.com")
        self.assertEqual(sheet["G2"].value, "Ульяновск")

    def test_denied_permission_for_view_and_action(self):
        request = self.request(allowed=False)
        with self.assertRaises(PermissionDenied):
            self.model_admin.export_excel_view(request)
        with self.assertRaises(PermissionDenied):
            self.model_admin.export_selected_excel(request, User.objects.all())
        self.assertNotIn("export_selected_excel", self.model_admin.get_actions(request))

    def test_view_only_permission_can_export(self):
        request = self.request(allowed=False)
        request.user.has_perm.side_effect = lambda permission: permission == "admin_users.view_user"
        self.assertIn("export_selected_excel", self.model_admin.get_actions(request))
        sheet = self.read(self.model_admin.export_excel_view(request))
        self.assertEqual(sheet.max_row, 1)

    def test_drivers_include_contacts_without_n_plus_one(self):
        user = self.create_user(1, city="Ульяновск", email="driver@example.com")
        DriverProfile.objects.create(
            user_id=user.pk, first_name="Иван", status="approved",
            approved=True, classes_allowed=["light", "pro"], rating_avg="4.50",
        )
        DriverProfile.objects.create(user_id=99999, status="waiting_register")
        model_admin = admin.site._registry[DriverProfile]
        request = self.request(DriverProfile)
        with self.assertNumQueries(1):
            sheet = self.read(model_admin.export_selected_excel(request, DriverProfile.objects.order_by("id")))
        self.assertEqual(sheet.max_row, 3)
        self.assertEqual(sheet["C2"].value, user.phone)
        self.assertEqual(sheet["G2"].value, user.email)
        self.assertEqual(sheet["H2"].value, user.city)
        self.assertEqual(sheet["J2"].value, "Да")
        self.assertEqual(sheet["L2"].value, "Лайт, Про")
        self.assertEqual(sheet["O2"].value, 4.5)
        self.assertIsNone(sheet["C3"].value)

    def test_text_safety_and_timezone(self):
        sheet = self.read(excel_response(
            "Клиенты", "clients", ["Имя", "Телефон", "Дата", "Пусто"],
            [["=1+1\x00", "+70001234567", datetime(2026, 1, 1, tzinfo=datetime_timezone.utc), None]],
        ))
        self.assertEqual(sheet["A2"].value, "=1+1")
        self.assertEqual(sheet["A2"].data_type, "s")
        self.assertEqual(sheet["B2"].value, "+70001234567")
        self.assertEqual(sheet["B2"].data_type, "s")
        self.assertEqual(sheet["C2"].value, datetime(2026, 1, 1, 3))

    def test_button_preserves_search_and_filter(self):
        request = self.request(params={"q": "Анна", "is_active__exact": "1"})
        from utils.admin_stats_admin import EntityStatsAdminMixin
        with patch.object(EntityStatsAdminMixin, "changelist_view") as parent:
            self.model_admin.changelist_view(request)
        url = parent.call_args.kwargs["extra_context"]["excel_export_url"]
        self.assertIn("is_active__exact=1", url)
        self.assertIn("q=", url)

    def test_driver_export_respects_phone_search_and_status(self):
        user = self.create_user(1)
        DriverProfile.objects.create(user_id=user.pk, status="approved", approved=True)
        DriverProfile.objects.create(user_id=user.pk, status="waiting_register", approved=False)
        request = self.request(DriverProfile, {"q": user.phone, "approved__exact": "1"})
        sheet = self.read(admin.site._registry[DriverProfile].export_excel_view(request))
        self.assertEqual(sheet.max_row, 2)
        self.assertEqual(sheet["C2"].value, user.phone)
