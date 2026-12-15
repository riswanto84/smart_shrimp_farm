"""Regression test untuk pemetaan kolom template import sampling."""
from datetime import date
from pathlib import Path
from tempfile import NamedTemporaryFile

from django.test import TestCase
from openpyxl import Workbook

from ponds.models import Pond
from operations.excel_import import parse_sampling


class SamplingImportParserTest(TestCase):
    def setUp(self):
        self.pond = Pond.objects.create(code='K1', name='Kolam 1')

    def test_compact_template_columns_are_mapped_by_header(self):
        wb = Workbook()
        ws = wb.active
        ws.title = 'Data Sampling'
        ws.append([
            'Kolam', 'Tanggal', 'DOC', 'Berat SHRIMP (gr)',
            'Jumlah SHRIMP (ekor)', 'ADG Weekly Target',
            'Pakan Kumulatif (Kg)', 'Tebar', 'F/D Pakan Harian',
            'FR (%)', 'Populasi Index', 'Index', 'Catatan',
        ])
        ws.append(['K1', date(2026, 7, 12), 57, 981, 95, 0.25,
                   2077.5, 186386, 89, 4.49, 226000, 0.68, 'Normal'])
        with NamedTemporaryFile(suffix='.xlsx') as fh:
            wb.save(fh.name)
            rows = parse_sampling(fh.name)

        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]['valid'])
        data = rows[0]['data']
        self.assertEqual(data['cumulative_feed_kg'], '2077.5')
        self.assertEqual(data['stocking_count'], 186386)
        self.assertEqual(data['daily_feed_kg'], '89')
        self.assertEqual(data['fr_percent'], '4.49')
        self.assertEqual(data['population_index'], 226000)
        self.assertEqual(data['index_score'], '0.68')


class SamplingCycleIsolationTest(TestCase):
    """Sampling Siklus aktif tidak boleh memakai ABW dari siklus sebelumnya."""

    def setUp(self):
        from cultivation.models import CultivationCycle
        self.pond = Pond.objects.create(code='K-CYCLE', name='Kolam Uji Siklus')
        self.cycle8 = CultivationCycle.objects.create(
            name='Siklus 8', start_date=date(2026, 1, 1), status='completed'
        )
        self.cycle9 = CultivationCycle.objects.create(
            name='Siklus 9', start_date=date(2026, 12, 1), status='active'
        )

    def _sample(self, cycle, sample_date, weight, count):
        from operations.models import SamplingRecord
        return SamplingRecord.objects.create(
            cycle=cycle,
            pond=self.pond,
            date=sample_date,
            doc=30,
            sample_weight_g=weight,
            sample_count=count,
        )

    def test_does_not_use_previous_cycle_as_abw_last(self):
        from operations.models import SamplingRecord
        self._sample(self.cycle8, date(2026, 11, 20), 29.89, 1)

        current = self._sample(self.cycle9, date(2026, 12, 15), 29, 16)

        current.refresh_from_db()
        self.assertEqual(current.abw_last_g, 0)
        self.assertEqual(current.adg_weekly, 0)
        self.assertEqual(
            SamplingRecord.objects.filter(cycle=self.cycle8, pond=self.pond).count(), 1
        )

    def test_uses_previous_sampling_from_same_cycle_only(self):
        self._sample(self.cycle8, date(2026, 12, 1), 29.89, 1)
        self._sample(self.cycle9, date(2026, 12, 8), 24, 16)  # ABW 1.50 g

        current = self._sample(self.cycle9, date(2026, 12, 15), 28.8, 16)  # ABW 1.80 g

        current.refresh_from_db()
        self.assertEqual(current.abw_last_g, 1.50)
        self.assertEqual(current.adg_weekly, 0.043)
