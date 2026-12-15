"""Hitung ulang metrik sampling per siklus/kolam tanpa mencampur siklus.

Pemakaian:
    python manage.py recalculate_sampling_adg --dry-run
    python manage.py recalculate_sampling_adg
    python manage.py recalculate_sampling_adg --cycle-id 9
"""
from decimal import Decimal

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from operations.models import SamplingRecord
from cultivation.models import CultivationCycle


class Command(BaseCommand):
    help = "Hitung ulang ADG, biomassa, estimasi populasi, FCR interval, dan proyeksi dari histori siklus yang sama."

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

        rows = list(qs.order_by("cycle_id", "pond_id", "date", "pk"))
        changed = []
        grouped_previous = {}
        for row in rows:
            key = (row.cycle_id, row.pond_id)
            previous = grouped_previous.get(key)
            valid_previous = (
                previous
                if previous and previous.date < row.date and int(previous.doc or 0) < int(row.doc or 0)
                else None
            )
            current_abw = Decimal(str(row.sample_weight_g or 0)) / Decimal(int(row.sample_count)) if row.sample_count else Decimal(str(row.abw_g or 0))
            previous_abw = Decimal(str(valid_previous.abw_g or 0)) if valid_previous else Decimal("0")
            interval = max((row.date - valid_previous.date).days, 1) if valid_previous else 0
            adg = (
                ((current_abw - previous_abw) / Decimal(interval)).quantize(Decimal("0.001"))
                if valid_previous and previous_abw > 0 and current_abw > 0
                else Decimal("0")
            )
            row.abw_last_g = previous_abw
            row.sampling_interval_days = interval
            row.adg_weekly = adg
            changed.append(row)

            # Simpan row terakhir per tanggal. Record dengan DOC turun menjadi
            # baseline baru, sehingga data lama yang salah tertaut tidak dipakai.
            if previous is None or row.date >= previous.date:
                grouped_previous[key] = row

        if options.get("dry_run"):
            self.stdout.write(self.style.WARNING(
                f"DRY RUN: {len(changed)} record akan diperiksa; tidak ada perubahan disimpan."
            ))
            for row in changed[:50]:
                self.stdout.write(
                    f"ID={row.pk} | Siklus={row.cycle_id} | Kolam={row.pond_id} | "
                    f"Tanggal={row.date} | DOC={row.doc} | ABW Last={row.abw_last_g} | "
                    f"ABW Today={row.abw_g} | Interval={row.sampling_interval_days} hari | "
                    f"ADG Actual={row.adg_weekly}"
                )
            if len(changed) > 50:
                self.stdout.write(f"... {len(changed) - 50} record lainnya tidak ditampilkan.")
            return

        # Gunakan model.save() agar ADG, SR, biomassa, FCR, dan estimasi target
        # dihitung dengan satu aturan yang sama. Urutan tanggal memastikan
        # histori sebelumnya telah diperbarui sebelum record berikutnya.
        with transaction.atomic():
            for row in rows:
                row.save()

        self.stdout.write(self.style.SUCCESS(
            f"Berhasil menghitung ulang {len(rows)} record sampling. "
            "ADG, SR estimasi, biomassa, FCR interval, dan proyeksi dihitung ulang per siklus/kolam."
        ))
