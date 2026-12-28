import csv
from datetime import date, datetime, time, timezone
from io import BytesIO, StringIO

from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.test import SimpleTestCase, TestCase
from django.test.utils import override_settings
from django.urls import reverse
from openpyxl import load_workbook

from report_builder.models import DisplayField, FilterField, Format, Report
from report_builder.utils import localize_datetime
from report_builder_demo.demo_models.models import Person


@override_settings(TIME_ZONE='Europe/Moscow')
class TestLocalizeDatetime(SimpleTestCase):
    def test_converts_aware_datetime_to_current_time_zone(self):
        localized_value = localize_datetime(datetime(2026, 11, 1, 5, 45, tzinfo=timezone.utc))

        self.assertEqual(localized_value.isoformat(), '2026-11-01T08:45:00+03:00')

    def test_keeps_other_values_unchanged(self):
        for value in (datetime(2026, 11, 1, 5, 45), date(2026, 11, 1), time(5, 45), '05:45', 5, None):
            with self.subTest(value=value):
                self.assertIs(localize_datetime(value), value)


@override_settings(TIME_ZONE='Europe/Moscow', REPORT_BUILDER_ASYNC_REPORT=False)
class TestReportTimeZone(TestCase):
    def setUp(self):
        self.client.force_login(get_user_model().objects.create_superuser(username='admin', password='test'))
        self.report = Report.objects.create(root_model=ContentType.objects.get_for_model(Person), name='People')
        self.name_field = self.create_display_field('first_name', position=0)
        self.datetime_field = self.create_display_field('birth_date', position=1)
        self.create_person('Ekaterina', datetime(2026, 11, 1, 5, 45, 25, tzinfo=timezone.utc))

    def create_display_field(self, field_name, position):
        return DisplayField.objects.create(
            report=self.report,
            field=field_name,
            field_verbose=field_name,
            name=field_name,
            position=position,
        )

    def create_person(self, first_name, birth_date):
        return Person.objects.create(
            first_name=first_name,
            last_name='Smith',
            birth_date=birth_date,
            last_modifed=date(2026, 11, 1),
            hammer_time=time(5, 45),
        )

    def use_datetime_format(self):
        self.datetime_field.display_format = Format.objects.create(name='Time Format', string='{:%d.%m.%Y %H:%M}')
        self.datetime_field.save()

    def group_by_name(self):
        self.name_field.group = True
        self.name_field.save()

    def get_preview_rows(self):
        return self.client.get(reverse('generate_report', args=[self.report.id])).json()['data']

    def get_csv_rows(self):
        response = self.client.get(reverse('report_download_file', args=[self.report.id, 'csv']))
        return list(csv.reader(StringIO(response.content.decode())))[1:]

    def get_xlsx_rows(self):
        response = self.client.get(reverse('report_download_file', args=[self.report.id, 'xlsx']))
        return [list(row) for row in load_workbook(BytesIO(response.content)).active.values][1:]

    def test_preview_shows_local_time(self):
        self.assertEqual(self.get_preview_rows(), [['Ekaterina', '2026-11-01T08:45:25+03:00']])

    def test_exports_show_local_time(self):
        expected_rows = [['Ekaterina', '2026-11-01 08:45:25+03:00']]

        self.assertEqual(self.get_csv_rows(), expected_rows)
        self.assertEqual(self.get_xlsx_rows(), expected_rows)

    def test_display_format_uses_local_time(self):
        self.use_datetime_format()
        expected_rows = [['Ekaterina', '01.11.2026 08:45']]

        self.assertEqual(self.get_preview_rows(), expected_rows)
        self.assertEqual(self.get_csv_rows(), expected_rows)
        self.assertEqual(self.get_xlsx_rows(), expected_rows)

    def test_grouped_report_shows_local_time(self):
        self.group_by_name()

        self.assertEqual(self.get_preview_rows(), [['Ekaterina', '2026-11-01T08:45:25+03:00']])
        self.assertEqual(self.get_csv_rows(), [['Ekaterina', '2026-11-01 08:45:25+03:00']])

    def test_displayed_date_matches_filter_near_midnight(self):
        self.create_person('Before midnight', datetime(2026, 10, 31, 20, 30, tzinfo=timezone.utc))
        self.create_person('After midnight', datetime(2026, 10, 31, 21, 30, tzinfo=timezone.utc))
        FilterField.objects.create(
            report=self.report,
            field='birth_date',
            field_verbose='birth_date',
            filter_type='gte',
            filter_value='2026-11-01 00:00',
        )
        self.use_datetime_format()
        expected_rows = [['After midnight', '01.11.2026 00:30'], ['Ekaterina', '01.11.2026 08:45']]

        self.assertCountEqual(self.get_preview_rows(), expected_rows)
        self.assertCountEqual(self.get_csv_rows(), expected_rows)

    def test_date_time_and_empty_values_stay_unchanged(self):
        self.create_display_field('last_modifed', position=2)
        self.create_display_field('hammer_time', position=3)
        Person.objects.update(birth_date=None)

        self.assertEqual(self.get_preview_rows(), [['Ekaterina', None, '2026-11-01', '05:45:00']])
        self.assertEqual(self.get_csv_rows(), [['Ekaterina', 'None', '2026-11-01', '05:45:00']])
