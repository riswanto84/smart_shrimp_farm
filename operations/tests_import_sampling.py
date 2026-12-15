"""Regression test untuk pemetaan kolom template import sampling."""
from datetime import date
from decimal import Decimal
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

    def _sample(self, cycle, sample_date, weight, count, doc=30):
        from operations.models import SamplingRecord
        return SamplingRecord.objects.create(
            cycle=cycle,
            pond=self.pond,
            date=sample_date,
            doc=doc,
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
        self._sample(self.cycle9, date(2026, 12, 8), 24, 16, doc=23)  # ABW 1.50 g, DOC 23

        current = self._sample(self.cycle9, date(2026, 12, 15), 28.8, 16)  # ABW 1.80 g

        current.refresh_from_db()
        self.assertEqual(current.abw_last_g, 1.50)
        self.assertEqual(current.adg_weekly, Decimal("0.043"))


    def test_ignores_higher_doc_record_even_if_mislabeled_with_active_cycle(self):
        # Simulasikan data Siklus 8 yang salah tertaut ke Siklus 9:
        # tanggalnya lebih lama, tetapi DOC-nya jauh lebih tinggi.
        from operations.models import SamplingRecord
        SamplingRecord.objects.create(
            cycle=self.cycle9, pond=self.pond, date=date(2026, 12, 1),
            doc=120, sample_weight_g=Decimal('29.89'), sample_count=1,
        )
        current = SamplingRecord.objects.create(
            cycle=self.cycle9,
            pond=self.pond,
            date=date(2026, 12, 15),
            doc=30,
            sample_weight_g=Decimal('29.00'),
            sample_count=16,
        )
        current.refresh_from_db()
        # DOC record sebelumnya sama dengan DOC sekarang, jadi tidak valid
        # sebagai pertumbuhan sebelumnya.
        self.assertEqual(current.abw_last_g, Decimal('0'))
        self.assertEqual(current.adg_weekly, Decimal('0'))


class SamplingAdgRecalculationCommandTest(TestCase):
    def setUp(self):
        from cultivation.models import CultivationCycle
        from ponds.models import Pond
        self.pond = Pond.objects.create(code='K-ADG', name='Kolam Uji ADG')
        self.cycle8 = CultivationCycle.objects.create(
            name='Siklus 8 ADG', start_date=date(2026, 1, 1), status='completed'
        )
        self.cycle9 = CultivationCycle.objects.create(
            name='Siklus 9 ADG', start_date=date(2026, 12, 1), status='active'
        )

    def test_recalculation_never_uses_previous_cycle(self):
        from django.core.management import call_command
        from operations.models import SamplingRecord

        old = SamplingRecord.objects.create(
            cycle=self.cycle8, pond=self.pond, date=date(2026, 11, 20),
            doc=100, sample_weight_g=Decimal('29.89'), sample_count=1,
        )
        first = SamplingRecord.objects.create(
            cycle=self.cycle9, pond=self.pond, date=date(2026, 12, 8),
            doc=23, sample_weight_g=Decimal('24.00'), sample_count=16,
        )
        second = SamplingRecord.objects.create(
            cycle=self.cycle9, pond=self.pond, date=date(2026, 12, 15),
            doc=30, sample_weight_g=Decimal('28.80'), sample_count=16,
        )
        # Simulasikan nilai lama yang salah akibat import versi sebelumnya.
        SamplingRecord.objects.filter(pk=second.pk).update(
            abw_last_g=Decimal('29.89'), adg_weekly=Decimal('-4.011')
        )

        call_command('recalculate_sampling_adg', cycle_id=self.cycle9.pk)

        first.refresh_from_db()
        second.refresh_from_db()
        old.refresh_from_db()
        self.assertEqual(first.abw_last_g, Decimal('0'))
        self.assertEqual(first.adg_weekly, Decimal('0'))
        self.assertEqual(second.abw_last_g, Decimal('1.50'))
        self.assertEqual(second.adg_weekly, Decimal('0.043'))
        self.assertEqual(old.abw_g, Decimal('29.89'))


    def test_recalculation_resets_when_doc_drops_inside_same_cycle(self):
        from django.core.management import call_command
        from operations.models import SamplingRecord

        # Record DOC 120 salah tertaut ke Siklus 9, lalu Siklus 9 dimulai DOC 30.
        contaminated = SamplingRecord.objects.create(
            cycle=self.cycle9, pond=self.pond, date=date(2026, 12, 1),
            doc=120, sample_weight_g=Decimal('29.89'), sample_count=1,
        )
        current = SamplingRecord.objects.create(
            cycle=self.cycle9, pond=self.pond, date=date(2026, 12, 15),
            doc=30, sample_weight_g=Decimal('29.00'), sample_count=16,
        )
        SamplingRecord.objects.filter(pk=current.pk).update(
            abw_last_g=Decimal('29.89'), adg_weekly=Decimal('-4.011')
        )

        call_command('recalculate_sampling_adg', cycle_id=self.cycle9.pk)

        current.refresh_from_db()
        contaminated.refresh_from_db()
        self.assertEqual(current.abw_last_g, Decimal('0'))
        self.assertEqual(current.adg_weekly, Decimal('0'))
        # Histori lama tidak dihapus atau diubah nilai ABW-nya.
        self.assertEqual(contaminated.abw_g, Decimal('29.89'))


class SamplingMetricsConsistencyTest(TestCase):
    """Rumus sampling harus konsisten dengan workbook dan memberi flag anomali."""

    def setUp(self):
        from cultivation.models import CultivationCycle
        self.pond = Pond.objects.create(code='K-METRIC', name='Kolam Uji Metrik')
        self.cycle = CultivationCycle.objects.create(
            name='Siklus Metrik', start_date=date(2026, 12, 1), status='active',
            target_size=30, target_adg=Decimal('0.25'), target_doc=120,
        )

    def test_sampling_derived_metrics_match_wide_excel_report(self):
        from operations.models import SamplingRecord
        sample = SamplingRecord.objects.create(
            cycle=self.cycle, pond=self.pond, date=date(2026, 12, 15), doc=30,
            sample_weight_g=Decimal('29.00'), sample_count=16,
            cumulative_feed_kg=Decimal('375'), stocking_count=200000,
            daily_feed_kg=Decimal('28'), fr_percent=Decimal('6.78'),
            population_index=200000, index_score=Decimal('0.48'),
        )
        sample.refresh_from_db()
        self.assertEqual(sample.abw_g, Decimal('1.81'))
        self.assertEqual(sample.size, Decimal('551.72'))
        self.assertEqual(sample.biomass_kg, Decimal('412.98'))
        self.assertEqual(sample.population, 227851)
        self.assertEqual(sample.estimated_sr, Decimal('113.93'))
        self.assertEqual(sample.biomass_index_kg, Decimal('362.50'))
        self.assertEqual(sample.sr_index_percent, Decimal('100.00'))
        self.assertEqual(sample.fcr, Decimal("0.000"))  # sampling pertama belum punya interval FCR
        self.assertFalse(sample.sr_fr_is_valid)
        self.assertTrue(sample.sr_index_is_valid)
        self.assertIn('melebihi jumlah tebar', sample.sr_fr_warning)
        sample.population_index = 250000
        sample.save()
        sample.refresh_from_db()
        self.assertFalse(sample.sr_index_is_valid)
        self.assertIn('melebihi jumlah tebar', sample.sr_index_warning)
        self.assertIn('Size 30/kg diproyeksikan', sample.harvest_estimation)
        self.assertNotIn('panen parsial', sample.harvest_estimation.lower())

    def test_adg_uses_actual_interval_days_not_fixed_seven_days(self):
        from operations.models import SamplingRecord
        SamplingRecord.objects.create(
            cycle=self.cycle, pond=self.pond, date=date(2026, 12, 1), doc=16,
            sample_weight_g=Decimal('24'), sample_count=16,
        )
        current = SamplingRecord.objects.create(
            cycle=self.cycle, pond=self.pond, date=date(2026, 12, 15), doc=30,
            sample_weight_g=Decimal('33.6'), sample_count=16,
        )
        current.refresh_from_db()
        self.assertEqual(current.abw_last_g, Decimal('1.50'))
        self.assertEqual(current.sampling_interval_days, 14)
        self.assertEqual(current.adg_weekly, Decimal('0.043'))

    def test_first_sampling_has_no_actual_adg_and_uses_cycle_target_for_projection(self):
        from operations.models import SamplingRecord
        sample = SamplingRecord.objects.create(
            cycle=self.cycle, pond=self.pond, date=date(2026, 12, 15), doc=30,
            sample_weight_g=Decimal('29'), sample_count=16,
        )
        sample.refresh_from_db()
        self.assertEqual(sample.abw_last_g, Decimal('0'))
        self.assertEqual(sample.adg_weekly, Decimal('0'))
        self.assertGreater(sample.adg_cumulative, Decimal('0'))
        self.assertIn('target ADG siklus', sample.harvest_estimation)

    def test_imported_derived_values_are_recalculated_from_base_inputs(self):
        from operations.models import SamplingRecord
        sample = SamplingRecord(
            cycle=self.cycle, pond=self.pond, date=date(2026, 12, 15), doc=30,
            sample_weight_g=Decimal('29'), sample_count=16,
            cumulative_feed_kg=Decimal('375'), stocking_count=200000,
            daily_feed_kg=Decimal('28'), fr_percent=Decimal('6.78'),
            population_index=200000,
            estimated_sr=Decimal('5'), biomass_kg=Decimal('1'),
            biomass_index_kg=Decimal('1'), fcr=Decimal('99'), population=100,
            harvest_estimation='Sudah mendekati target panen parsial.',
        )
        sample._preserve_imported_metrics = True
        sample.save()
        sample.refresh_from_db()
        self.assertEqual(sample.estimated_sr, Decimal('113.93'))
        self.assertEqual(sample.biomass_kg, Decimal('412.98'))
        self.assertEqual(sample.biomass_index_kg, Decimal('362.50'))
        self.assertEqual(sample.fcr, Decimal("0.000"))  # sampling pertama belum punya interval FCR
        self.assertNotIn('mendekati target panen parsial', sample.harvest_estimation.lower())

    def test_interval_fcr_uses_feed_delta_biomass_gain_and_partial_harvest(self):
        from operations.models import SamplingRecord, Harvest
        first = SamplingRecord.objects.create(
            cycle=self.cycle, pond=self.pond, date=date(2026, 12, 1), doc=16,
            sample_weight_g=Decimal("24"), sample_count=16,
            cumulative_feed_kg=Decimal("100"), stocking_count=200000,
            population_index=200000,
        )
        first.refresh_from_db()
        self.assertEqual(first.biomass_index_kg, Decimal("300.00"))
        self.assertEqual(first.fcr, Decimal("0.000"))

        Harvest.objects.create(
            cycle=self.cycle, pond=self.pond, date=date(2026, 12, 10),
            harvest_type="Parsial", size_text="500", total_kg=Decimal("20"),
        )
        second = SamplingRecord.objects.create(
            cycle=self.cycle, pond=self.pond, date=date(2026, 12, 15), doc=30,
            sample_weight_g=Decimal("32"), sample_count=16,
            cumulative_feed_kg=Decimal("250"), stocking_count=200000,
            population_index=200000,
        )
        second.refresh_from_db()
        # (250-100) kg pakan / (400 kg biomassa + 20 kg panen - 300 kg awal)
        self.assertEqual(second.biomass_index_kg, Decimal("400.00"))
        self.assertEqual(second.fcr, Decimal("1.250"))

    def test_missing_population_index_is_not_filled_from_fr_estimate(self):
        from operations.models import SamplingRecord
        sample = SamplingRecord.objects.create(
            cycle=self.cycle, pond=self.pond, date=date(2026, 12, 15), doc=30,
            sample_weight_g=Decimal("29"), sample_count=16,
            daily_feed_kg=Decimal("28"), fr_percent=Decimal("6.78"),
            stocking_count=200000, population_index=0,
        )
        sample.refresh_from_db()
        self.assertGreater(sample.population, 0)
        self.assertEqual(sample.population_index, 0)
        self.assertEqual(sample.biomass_index_kg, Decimal("0.00"))
        self.assertEqual(sample.sr_index_percent, Decimal("0.00"))
        self.assertFalse(sample.sr_index_is_valid)
        self.assertIn("belum diinput", sample.sr_index_warning)

