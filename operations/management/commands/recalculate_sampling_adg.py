"""Hitung ulang ABW Last dan ADG per siklus/kolam tanpa mencampur siklus.

Pemakaian:
    python manage.py recalculate_sampling_adg --dry-run
    python manage.py recalculate_sampling_adg
    python manage.py recalculate_sampling_adg --cycle-id 9
"""
from collections import defaultdict
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.db import transaction

from operations.models import SamplingRecord


class Command(BaseCommand):
    help = "Hitung ulang ABW Last dan ADG hanya dari histori siklus yang sama."

    def add_arguments(self, parser):
        parser.add_argument("--cycle-id", type=int, dest="cycle_id")
        parser.add_argument("--dry-run", action="store_true", dest="dry_run")

    def handle(self, *args, **options):
        qs = SamplingRecord.objects.filter(cycle_id__isnull=False).select_related("cycle", "pond")
        if options.get("cycle_id"):
            qs = qs.filter(cycle_id=options["cycle_id"])

        groups = defaultdict(list)
        for row in qs.order_by("cycle_id", "pond_id", "date", "pk"):
            groups[(row.cycle_id, row.pond_id)].append(row)

        changed = []
        for rows in groups.values():
            by_date = defaultdict(list)
            for row in rows:
                by_date[row.date].append(row)

            previous = None
            for sample_date in sorted(by_date):
                same_day_rows = by_date[sample_date]
                previous_abw = Decimal(str(previous.abw_g or 0)) if previous else Decimal("0")
                interval = max((sample_date - previous.date).days, 1) if previous else 0

                # Semua record pada tanggal yang sama memakai sampling dari
                # tanggal sebelumnya, bukan saling menjadi referensi.
                for row in same_day_rows:
                    current_abw = Decimal(str(row.abw_g or 0))
                    row.abw_last_g = previous_abw
                    row.sampling_interval_days = interval
                    row.adg_weekly = (
                        ((current_abw - previous_abw) / Decimal("7")).quantize(Decimal("0.001"))
                        if previous and previous_abw > 0 and current_abw > 0
                        else Decimal("0")
                    )
                    changed.append(row)

                # Untuk tanggal berikutnya, gunakan record terakhir pada tanggal ini.
                previous = same_day_rows[-1]

        if options.get("dry_run"):
            self.stdout.write(self.style.WARNING(
                f"DRY RUN: {len(changed)} record akan diperiksa; tidak ada perubahan disimpan."
            ))
            return

        with transaction.atomic():
            SamplingRecord.objects.bulk_update(
                changed, ["abw_last_g", "sampling_interval_days", "adg_weekly"]
            )

        self.stdout.write(self.style.SUCCESS(
            f"Berhasil menghitung ulang {len(changed)} record sampling. "
            "Histori dipisahkan berdasarkan siklus dan kolam."
        ))
