"""Excel exports for the admin's filtered lists and selected records."""

from datetime import datetime
from tempfile import SpooledTemporaryFile

from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, HttpResponseRedirect
from django.contrib.admin.options import IncorrectLookupParameters
from django.urls import path, reverse
from django.utils import timezone
from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter


def excel_response(title, filename, headers, rows):
    workbook = Workbook(write_only=True)
    sheet = workbook.create_sheet(title)
    sheet.freeze_panes = "A2"
    for index, header in enumerate(headers, 1):
        sheet.column_dimensions[get_column_letter(index)].width = min(40, max(18, len(header) + 2))

    def cell(value, header=False):
        if isinstance(value, bool):
            value = "Да" if value else "Нет"
        if isinstance(value, datetime) and timezone.is_aware(value):
            value = timezone.localtime(value).replace(tzinfo=None)
        if isinstance(value, str):
            value = ILLEGAL_CHARACTERS_RE.sub("", value)
        result = WriteOnlyCell(sheet, value=value)
        if isinstance(value, str):
            # Names and phones must never become formulas or lose leading zeros.
            result.data_type = "s"
        if isinstance(value, datetime):
            result.number_format = "DD.MM.YYYY HH:MM"
        if header:
            result.font = Font(bold=True, color="FFFFFF")
            result.fill = PatternFill("solid", fgColor="245C81")
        return result

    sheet.append([cell(value, header=True) for value in headers])
    count = 1
    for row in rows:
        sheet.append([cell(value) for value in row])
        count += 1
    sheet.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{count}"
    output = SpooledTemporaryFile(max_size=8 * 1024 * 1024, mode="w+b")
    try:
        workbook.save(output)
        output.seek(0)
    except Exception:
        output.close()
        raise
    response = FileResponse(
        output,
        as_attachment=True,
        filename=f"{filename}_{timezone.localdate():%Y-%m-%d}.xlsx",
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Cache-Control"] = "no-store"
    return response


class ExcelExportAdminMixin:
    change_list_template = "admin/excel_change_list.html"
    export_fields = ()
    export_title = "Клиенты"
    export_filename = "clients"

    def get_urls(self):
        return [
            path(
                "export-excel/",
                self.admin_site.admin_view(self.export_excel_view),
                name=f"{self.opts.app_label}_{self.opts.model_name}_export_excel",
            ),
        ] + super().get_urls()

    def changelist_view(self, request, extra_context=None):
        context = dict(extra_context or {})
        if self.has_view_or_change_permission(request):
            url = reverse(f"admin:{self.opts.app_label}_{self.opts.model_name}_export_excel")
            context["excel_export_url"] = f"{url}?{request.GET.urlencode()}"
        return super().changelist_view(request, extra_context=context)

    def get_actions(self, request):
        actions = super().get_actions(request)
        if self.has_view_or_change_permission(request):
            actions["export_selected_excel"] = (
                type(self).export_selected_excel,
                "export_selected_excel",
                "Выгрузить выбранные записи в Excel",
            )
        return actions

    def export_excel_view(self, request):
        if not self.has_view_or_change_permission(request):
            raise PermissionDenied
        try:
            changelist = self.get_changelist_instance(request)
        except IncorrectLookupParameters:
            return HttpResponseRedirect(reverse(f"admin:{self.opts.app_label}_{self.opts.model_name}_changelist"))
        return self.export_selected_excel(request, changelist.queryset)

    @admin.action(description="Выгрузить выбранные записи в Excel")
    def export_selected_excel(self, request, queryset):
        if not self.has_view_or_change_permission(request):
            raise PermissionDenied
        fields = self.export_fields
        headers = [label for field, label in fields]
        # Clear .only() from the users list to avoid one query per deferred field.
        queryset = self.prepare_export_queryset(queryset.defer(None))

        def rows():
            for obj in queryset.iterator(chunk_size=1000):
                yield [self.export_value(obj, field) for field, label in fields]

        return excel_response(self.export_title, self.export_filename, headers, rows())

    def prepare_export_queryset(self, queryset):
        return queryset

    def export_value(self, obj, field):
        display = getattr(obj, f"get_{field}_display", None)
        return display() if display else getattr(obj, field, None)
