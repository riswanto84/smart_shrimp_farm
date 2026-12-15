"""Hitung ulang ABW Last dan ADG per siklus/kolam tanpa mencampur siklus.

Pemakaian:
    python manage.py recalculate_sampling_adg --dry-run
    python manage.py recalculate_sampling_adg
    python manage.py recalculate_sampling_adg --cycle-id 9
"""
from collections import defaultdict
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from operations.models import SamplingRecord
from cultivation.models import CultivationCycle


class Command(BaseCommand):
    help = "Hitung ulang ABW Last dan ADG hanya dari histori siklus yang sama."

    def add_arguments(self, parser):
        parser.add_argument("--cycle-id", type=int, dest="cycle_id")
        parser.add_argument("--dry-run", action="store_true", dest="dry_run")

    def handle(self, *args, **options):
        qs = SamplingRecord.objects.filter(cycle_id__isnull=False).select_related("cycle", "pond")
        if options.get("cycle_id") is not None:
            cycle_id = options["cycle_id"]
            if not CultivationCycle.objects.filter(pk=cycle_id).exists():
                raise CommandError(
                    f"Siklus dengan ID {cycle_id} tidak ditemukan. "
                    "Periksa ID dengan: python manage.py shell -c "
                    "\"from cultivation.models import CultivationCycle; "
                    "print(list(CultivationCycle.objects.values('id','name','status')))\""
                )
            qs = qs.filter(cycle_id=cycle_id)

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
                # Referensi harus berasal dari siklus/kolam yang sama DAN
                # DOC sebelumnya harus lebih rendah. Syarat DOC ini juga
                # melindungi data jika record Siklus 8 telanjur memiliki
                # cycle_id Siklus 9 akibat import lama.
                valid_previous = (
                    previous
                    if previous and int(previous.doc or 0) < int(same_day_rows[0].doc or 0)
                    else None
                )
                previous_abw = (
                    Decimal(str(valid_previous.abw_g or 0))
                    if valid_previous else Decimal("0")
                )
                interval = (
                    max((sample_date - valid_previous.date).days, 1)
                    if valid_previous else 0
                )

                # Semua record pada tanggal yang sama memakai sampling
                # sebelumnya yang valid, bukan saling menjadi referensi.
                for row in same_day_rows:
                    current_abw = Decimal(str(row.abw_g or 0))
                    row.abw_last_g = previous_abw
                    row.sampling_interval_days = interval
                    row.adg_weekly = (
                        ((current_abw - previous_abw) / Decimal("7")).quantize(Decimal("0.001"))
                        if valid_previous and previous_abw > 0 and current_abw > 0
                        else Decimal("0")
                    )
                    changed.append(row)

                # Jika DOC turun/ulang, jadikan baris ini baseline baru.
                # Sampling berikutnya hanya boleh membandingkan DOC yang naik.
                previous = same_day_rows[-1]

        if options.get("dry_run"):
            self.stdout.write(self.style.WARNING(
                f"DRY RUN: {len(changed)} record akan diperiksa; tidak ada perubahan disimpan."
            ))
            for row in changed[:50]:
                self.stdout.write(
                    f"ID={row.pk} | Siklus={row.cycle_id} | Kolam={row.pond_id} | "
                    f"Tanggal={row.date} | DOC={row.doc} | ABW Last={row.abw_last_g} | "
                    f"ABW Today={row.abw_g} | ADG Weekly={row.adg_weekly}"
                )
            if len(changed) > 50:
                self.stdout.write(f"... {len(changed) - 50} record lainnya tidak ditampilkan.")
            return

        with transaction.atomic():
            SamplingRecord.objects.bulk_update(
                changed, ["abw_last_g", "sampling_interval_days", "adg_weekly"]
            )

        self.stdout.write(self.style.SUCCESS(
            f"Berhasil menghitung ulang {len(changed)} record sampling. "
            "Histori dipisahkan berdasarkan siklus dan kolam."
        ))
