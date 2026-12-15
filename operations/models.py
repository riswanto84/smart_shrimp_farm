from decimal import Decimal, InvalidOperation
from datetime import timedelta, date as date_class, datetime as datetime_class
from math import ceil

from django.db import models
from django.contrib.auth.models import User
from django.utils import timezone
from django.utils.dateparse import parse_date
from ponds.models import Pond
from cultivation.models import CultivationCycle


def _date_value(value):
    """Pastikan DateField dari form (string YYYY-MM-DD) menjadi date object.
    Ini mencegah error saat field date dipakai untuk operasi tanggal seperti + timedelta.
    """
    if isinstance(value, datetime_class):
        return value.date()
    if isinstance(value, date_class):
        return value
    if isinstance(value, str):
        parsed = parse_date(value)
        if parsed:
            return parsed
    return timezone.localdate()


def _d(value, default='0'):
    try:
        if value in (None, ''):
            return Decimal(default)
        return Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return Decimal(default)


class Stocking(models.Model):
    cycle = models.ForeignKey(CultivationCycle, on_delete=models.PROTECT, null=True, blank=True, related_name='%(class)s_records')
    pond = models.ForeignKey(Pond, on_delete=models.CASCADE)
    date = models.DateField()
    seed_count = models.IntegerField()
    hatchery = models.CharField(max_length=100, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ['-date']

    def __str__(self):
        return f'{self.pond} - {self.seed_count:,} ekor'.replace(',', '.')


class DailyParameter(models.Model):
    cycle = models.ForeignKey(CultivationCycle, on_delete=models.PROTECT, null=True, blank=True, related_name='%(class)s_records')
    pond=models.ForeignKey(Pond,on_delete=models.CASCADE)
    technician=models.ForeignKey(User,on_delete=models.SET_NULL,null=True,blank=True)
    WEATHER_CHOICES = [
        ('Cerah', 'Cerah'), ('Berawan', 'Berawan'), ('Hujan', 'Hujan'),
        ('Panas', 'Panas'), ('Angin Kencang', 'Angin Kencang'),
    ]
    date=models.DateField()
    doc=models.IntegerField(default=0)
    feed_code=models.CharField(max_length=80, blank=True)
    water_in_cm=models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    weather=models.CharField(max_length=30, choices=WEATHER_CHOICES, blank=True)
    water_level_cm=models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)  # kompatibilitas data lama
    water_level_morning_cm=models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    water_level_evening_cm=models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    temperature=models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    ph_morning=models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)
    ph_evening=models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)
    do_morning=models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)
    do_night=models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True)
    salinity=models.DecimalField(max_digits=5, decimal_places=2, null=True, blank=True)
    alkalinity=models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    transparency=models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)  # kompatibilitas data lama
    transparency_morning=models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    transparency_evening=models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    feed_kg=models.DecimalField(max_digits=8, decimal_places=2, default=0)
    mortality=models.IntegerField(default=0)
    water_color=models.CharField(max_length=80, blank=True)  # kompatibilitas data lama
    water_color_morning=models.CharField(max_length=80, blank=True)
    water_color_evening=models.CharField(max_length=80, blank=True)
    notes=models.TextField(blank=True)
    ai_recommendation=models.TextField(blank=True)
    created_at=models.DateTimeField(auto_now_add=True)

    @property
    def water_level_display(self):
        pagi = self.water_level_morning_cm if self.water_level_morning_cm is not None else self.water_level_cm
        sore = self.water_level_evening_cm if self.water_level_evening_cm is not None else self.water_level_cm
        return pagi, sore

    @property
    def transparency_display(self):
        pagi = self.transparency_morning if self.transparency_morning is not None else self.transparency
        sore = self.transparency_evening if self.transparency_evening is not None else self.transparency
        return pagi, sore


class Treatment(models.Model):
    cycle = models.ForeignKey(CultivationCycle, on_delete=models.PROTECT, null=True, blank=True, related_name='%(class)s_records')
    pond=models.ForeignKey(Pond,on_delete=models.CASCADE); date=models.DateField(); name=models.CharField(max_length=120); dose=models.CharField(max_length=80,blank=True); notes=models.TextField(blank=True)


class FeedLog(models.Model):
    cycle = models.ForeignKey(CultivationCycle, on_delete=models.PROTECT, null=True, blank=True, related_name='%(class)s_records')
    pond=models.ForeignKey(Pond,on_delete=models.CASCADE); date=models.DateField(); feed_name=models.CharField(max_length=100); quantity_kg=models.DecimalField(max_digits=8, decimal_places=2)


class Harvest(models.Model):
    cycle = models.ForeignKey(CultivationCycle, on_delete=models.PROTECT, null=True, blank=True, related_name='%(class)s_records')
    pond=models.ForeignKey(Pond,on_delete=models.CASCADE); date=models.DateField(); harvest_type=models.CharField(max_length=30, default='Parsial'); size_text=models.CharField(max_length=50); total_kg=models.DecimalField(max_digits=10, decimal_places=2); notes=models.TextField(blank=True)


class DailyPondRecord(models.Model):
    cycle = models.ForeignKey(CultivationCycle, on_delete=models.PROTECT, null=True, blank=True, related_name='%(class)s_records')
    WEATHER_CHOICES = [
        ('Cerah', 'Cerah'), ('Berawan', 'Berawan'), ('Hujan', 'Hujan'),
        ('Panas', 'Panas'), ('Angin Kencang', 'Angin Kencang'),
    ]
    pond = models.ForeignKey(Pond, on_delete=models.CASCADE, related_name='daily_records')
    technician = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    date = models.DateField(default=timezone.localdate)
    doc = models.PositiveIntegerField(default=0)
    feed_code = models.CharField(max_length=80, blank=True)
    daily_feed_kg = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    water_in_cm = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    weather = models.CharField(max_length=30, choices=WEATHER_CHOICES, blank=True)
    treatment = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date', 'pond__name']
        unique_together = [('pond', 'date')]

    def __str__(self):
        return f'{self.date} - {self.pond} - DOC {self.doc}'


class AncoCheck(models.Model):
    cycle = models.ForeignKey(CultivationCycle, on_delete=models.PROTECT, null=True, blank=True, related_name='%(class)s_records')
    STATUS_CHOICES = [
        ('H', 'Habis'),
        ('S', 'Sisa'),
        ('SS', 'Sisa Sedikit'),
        ('-', 'Tidak Dicek'),
    ]
    pond = models.ForeignKey(Pond, on_delete=models.CASCADE, related_name='anco_checks')
    technician = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    date = models.DateField(default=timezone.localdate)
    doc = models.PositiveIntegerField(default=0)
    feed_code = models.CharField(max_length=80, blank=True)
    daily_feed_kg = models.DecimalField(max_digits=10, decimal_places=2, default=0)  # P/H pada format lapangan
    water_in_cm = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    weather = models.CharField(max_length=30, choices=DailyPondRecord.WEATHER_CHOICES, blank=True)
    treatment = models.TextField(blank=True)
    anco1_morning = models.CharField(max_length=2, choices=STATUS_CHOICES, default='-')
    anco2_morning = models.CharField(max_length=2, choices=STATUS_CHOICES, default='-')
    anco1_noon = models.CharField(max_length=2, choices=STATUS_CHOICES, default='-')
    anco2_noon = models.CharField(max_length=2, choices=STATUS_CHOICES, default='-')
    anco1_evening = models.CharField(max_length=2, choices=STATUS_CHOICES, default='-')
    anco2_evening = models.CharField(max_length=2, choices=STATUS_CHOICES, default='-')
    appetite_status = models.CharField(max_length=80, blank=True)
    recommendation = models.TextField(blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date', 'pond__name']
        constraints = [
            models.UniqueConstraint(
                fields=['cycle', 'pond', 'date'],
                name='unique_anco_per_cycle_pond_date',
            ),
        ]

    def save(self, *args, **kwargs):
        statuses = [self.anco1_morning, self.anco2_morning, self.anco1_noon, self.anco2_noon, self.anco1_evening, self.anco2_evening]
        ss = statuses.count('SS')
        s = statuses.count('S')
        h = statuses.count('H')
        if ss >= 2:
            self.appetite_status = 'Nafsu makan turun'
            self.recommendation = 'Kurangi pakan 15–25%, cek DO malam, pH, suhu, dan indikasi penyakit.'
        elif s >= 2:
            self.appetite_status = 'Ada sisa pakan'
            self.recommendation = 'Evaluasi pakan berikutnya, kurangi 5–10% jika tren berulang.'
        elif h >= 4:
            self.appetite_status = 'Nafsu makan baik'
            self.recommendation = 'Pakan dapat dipertahankan, kenaikan bertahap bila sampling mendukung.'
        else:
            self.appetite_status = 'Normal'
            self.recommendation = 'Pantau pola anco berikutnya.'
        super().save(*args, **kwargs)

    def __str__(self):
        return f'Cek Anco {self.pond} - {self.date}'


class SamplingRecord(models.Model):
    cycle = models.ForeignKey(CultivationCycle, on_delete=models.PROTECT, null=True, blank=True, related_name='%(class)s_records')
    pond = models.ForeignKey(Pond, on_delete=models.CASCADE, related_name='sampling_records')
    date = models.DateField(default=timezone.localdate)
    doc = models.PositiveIntegerField(default=0)

    # Kolom Excel: SHRIMP
    sample_weight_g = models.DecimalField(max_digits=10, decimal_places=2, default=0, help_text='SHRIMP - Berat sampel total dalam gram')
    sample_count = models.PositiveIntegerField(default=0, help_text='SHRIMP - Jumlah sampel dalam ekor')

    # Kolom Excel: ABW, Size, ADG
    abw_last_g = models.DecimalField(max_digits=8, decimal_places=2, default=0, help_text='ABW Last, otomatis dari sampling sebelumnya')
    abw_g = models.DecimalField(max_digits=8, decimal_places=2, default=0, help_text='ABW Today = Berat / Jumlah')
    abw_target_g = models.DecimalField(max_digits=8, decimal_places=2, default=0, help_text='ABW Target = ABW Last + Target ADG x interval hari')
    target_size = models.DecimalField(max_digits=8, decimal_places=2, default=0, help_text='Target Size = 1000 / ABW Target')
    size = models.DecimalField(max_digits=8, decimal_places=2, default=0, help_text='Size = 1000 / ABW Today')
    adg_weekly_target = models.DecimalField(max_digits=8, decimal_places=3, default=0, help_text='ADG Weekly Target')
    adg_weekly = models.DecimalField(max_digits=8, decimal_places=3, default=0, help_text='ADG Actual = (ABW Today - ABW Last) / interval hari aktual')
    adg_cumulative = models.DecimalField(max_digits=8, decimal_places=3, default=0, help_text='ADG Accum = ABW Today / DOC')
    sampling_interval_days = models.PositiveIntegerField(default=0, help_text='Interval hari dari sampling sebelumnya')

    # Kolom Excel: Estimasi, Biomassa, FCR, Populasi
    estimated_sr = models.DecimalField(max_digits=8, decimal_places=2, default=0, help_text='Estimasi SR% FR = Populasi FR / Tebar x 100')
    sr_index_percent = models.DecimalField(max_digits=8, decimal_places=2, default=0, help_text='Estimasi SR% Index = Populasi Index / Tebar x 100')
    biomass_kg = models.DecimalField(max_digits=12, decimal_places=2, default=0, help_text='Biomassa FR = F/D / FR x 100')
    biomass_index_kg = models.DecimalField(max_digits=12, decimal_places=2, default=0, help_text='Biomassa Index = Populasi Index / Size')
    fcr = models.DecimalField(max_digits=8, decimal_places=3, default=0, help_text='FCR interval = pakan interval / (kenaikan biomassa Index + panen interval); kosong jika belum ada pembanding')
    population = models.PositiveBigIntegerField(default=0, help_text='Populasi FR = Biomassa FR x Size')
    population_index = models.PositiveBigIntegerField(default=0, help_text='Populasi Index')

    # Kolom Excel: Pakan Kumulatif, Tebar, F/D, FR, Index
    cumulative_feed_kg = models.DecimalField(max_digits=12, decimal_places=2, default=0, help_text='Pakan Kumulatif KG')
    stocking_count = models.PositiveBigIntegerField(default=0, help_text='Tebar')
    daily_feed_kg = models.DecimalField(max_digits=10, decimal_places=2, default=0, help_text='F/D - Pakan harian')
    fr_percent = models.DecimalField(max_digits=8, decimal_places=2, default=0, help_text='FR%')
    index_score = models.DecimalField(max_digits=8, decimal_places=3, default=0, help_text='Index')

    harvest_estimation = models.CharField(max_length=160, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date', 'pond__name']

    @property
    def sr_fr_is_valid(self):
        """SR FR adalah estimasi berbasis pakan; >100% menandakan input tidak konsisten."""
        value = Decimal(str(self.estimated_sr or 0))
        return bool(self.stocking_count and self.population > 0) and Decimal("0") < value <= Decimal("100")

    @property
    def sr_index_is_valid(self):
        """SR Index hanya valid pada rentang 0–100% terhadap jumlah tebar."""
        value = Decimal(str(self.sr_index_percent or 0))
        return bool(self.stocking_count and self.population_index > 0) and Decimal("0") < value <= Decimal("100")

    @property
    def sr_fr_warning(self):
        if not self.stocking_count:
            return "Jumlah tebar belum tersedia; estimasi rasio populasi FR tidak dapat dihitung."
        if self.population <= 0:
            return "Estimasi populasi FR belum tersedia; periksa F/D dan FR."
        if Decimal(str(self.estimated_sr or 0)) > Decimal("100"):
            return "Estimasi populasi FR melebihi jumlah tebar. Periksa F/D, FR, dan data tebar; angka ini bukan SR aktual."
        return "Estimasi berbasis FR, bukan SR aktual terukur."

    @property
    def sr_index_warning(self):
        if not self.stocking_count:
            return "Jumlah tebar belum tersedia; estimasi rasio populasi Index tidak dapat dihitung."
        if self.population_index <= 0:
            return "Populasi Index belum diinput; estimasi SR Index tidak tersedia."
        if Decimal(str(self.sr_index_percent or 0)) > Decimal("100"):
            return "Populasi Index melebihi jumlah tebar. Periksa input Populasi Index dan data tebar."
        return "Estimasi berbasis Populasi Index, bukan SR aktual terukur."

    def _build_harvest_estimation(self, raw_abw):
        """Estimasi tanggal mencapai target size siklus, bukan rekomendasi panen."""
        cycle = self.cycle if self.cycle_id else None
        target_size = _d(getattr(cycle, "target_size", None), "30") if cycle else Decimal("30")
        target_adg = _d(getattr(cycle, "target_adg", None), "0.25") if cycle else Decimal("0.25")
        target_doc = int(getattr(cycle, "target_doc", 0) or 0) if cycle else 0

        if target_size <= 0 or raw_abw <= 0:
            return "Belum dapat diproyeksikan: target size atau ABW belum tersedia."

        target_abw = Decimal("1000") / target_size
        if raw_abw >= target_abw:
            return (
                f"Target size {target_size:g} ekor/kg tercapai. "
                "Evaluasi panen berdasarkan harga, kesehatan udang, dan kondisi pasar."
            )

        # Gunakan ADG aktual antar-sampling bila tersedia. Pada sampling pertama,
        # gunakan target ADG siklus sebagai asumsi proyeksi yang dinyatakan jelas.
        adg = _d(self.adg_weekly)
        basis = "ADG aktual"
        if adg <= 0:
            adg = target_adg
            basis = "target ADG siklus"
        if adg <= 0:
            return "Belum dapat diproyeksikan: ADG aktual dan target ADG belum tersedia."

        days_needed = max(ceil(float((target_abw - raw_abw) / adg)), 0)
        estimated_date = self.date + timedelta(days=days_needed)
        estimated_doc = int(self.doc or 0) + days_needed
        adg_text = f"{adg:.3f}".replace(".", ",")
        message = (
            f"Size {target_size:g}/kg diproyeksikan DOC {estimated_doc} "
            f"({estimated_date.strftime('%d/%m/%Y')}), asumsi {basis} {adg_text} g/hari. "
            "Proyeksi, bukan rekomendasi panen."
        )
        if target_doc and estimated_doc > target_doc:
            message += f" Lewat target DOC {target_doc}."
        return message

    def save(self, *args, **kwargs):
        self.date = _date_value(self.date)

        # ABW dan Size dihitung dari berat/jumlah dengan presisi penuh.
        weight = _d(self.sample_weight_g)
        count = int(self.sample_count or 0)
        raw_abw = (weight / Decimal(count)) if count > 0 else Decimal("0")
        self.abw_g = raw_abw.quantize(Decimal("0.01")) if raw_abw else Decimal("0")
        self.size = (Decimal("1000") / raw_abw).quantize(Decimal("0.01")) if raw_abw else Decimal("0")

        # ABW Last wajib berasal dari kolam + siklus yang sama, tanggal lebih
        # awal, dan DOC lebih rendah. Record pada tanggal sama tidak menjadi
        # referensi; DOC turun menandakan baseline siklus/reset baru.
        previous = SamplingRecord.objects.filter(
            pond_id=self.pond_id,
            cycle_id=self.cycle_id,
            date__lt=self.date,
            doc__lt=self.doc,
        ).exclude(pk=self.pk).order_by("-date", "-pk").first()
        if previous:
            self.abw_last_g = _d(previous.abw_g)
            self.sampling_interval_days = max((self.date - previous.date).days, 1)
        else:
            self.abw_last_g = Decimal("0")
            self.sampling_interval_days = 0

        interval = int(self.sampling_interval_days or 0)
        if previous and interval > 0 and self.abw_last_g > 0 and self.abw_g > 0:
            self.adg_weekly = ((_d(self.abw_g) - _d(self.abw_last_g)) / Decimal(interval)).quantize(Decimal("0.001"))
        else:
            self.adg_weekly = Decimal("0")

        if previous and self.adg_weekly_target:
            self.abw_target_g = (_d(self.abw_last_g) + (_d(self.adg_weekly_target) * Decimal(interval))).quantize(Decimal("0.01"))
            self.target_size = (Decimal("1000") / _d(self.abw_target_g, "1")).quantize(Decimal("0.01")) if self.abw_target_g else Decimal("0")
        else:
            self.abw_target_g = Decimal("0")
            self.target_size = Decimal("0")

        self.adg_cumulative = (_d(self.abw_g) / Decimal(int(self.doc))).quantize(Decimal("0.001")) if self.doc and self.abw_g else Decimal("0")

        # Ambil tebar/pakan dari sumber operasional pada siklus yang sama hanya
        # jika nilai tidak disediakan pada record sampling.
        stocking = Stocking.objects.filter(
            pond_id=self.pond_id, date__lte=self.date, cycle_id=self.cycle_id
        ).order_by("-date", "-pk").first()
        if stocking and not self.stocking_count:
            self.stocking_count = stocking.seed_count

        daily_qs = DailyPondRecord.objects.filter(
            pond_id=self.pond_id, date__lte=self.date, cycle_id=self.cycle_id
        )
        if not self.cumulative_feed_kg:
            feed_total = daily_qs.aggregate(total=models.Sum("daily_feed_kg"))["total"] or Decimal("0")
            self.cumulative_feed_kg = feed_total
        if not self.daily_feed_kg:
            latest_feed = daily_qs.order_by("-date", "-pk").first()
            if latest_feed:
                self.daily_feed_kg = latest_feed.daily_feed_kg or Decimal("0")

        # Biomassa FR = F/D ÷ FR% × 100. Ini estimasi berbasis pakan,
        # bukan hitungan populasi hidup hasil sampling langsung.
        daily_feed = _d(self.daily_feed_kg)
        fr_percent = _d(self.fr_percent)
        if daily_feed > 0 and fr_percent > 0:
            self.biomass_kg = (daily_feed / fr_percent * Decimal("100")).quantize(Decimal("0.01"))
        else:
            self.biomass_kg = Decimal("0")

        raw_size = Decimal("1000") / raw_abw if raw_abw > 0 else Decimal("0")
        self.population = int((_d(self.biomass_kg) * raw_size).quantize(Decimal("1"))) if self.biomass_kg > 0 and raw_size > 0 else 0
        self.estimated_sr = (
            (_d(self.population) / Decimal(int(self.stocking_count)) * Decimal("100")).quantize(Decimal("0.01"))
            if self.stocking_count else Decimal("0")
        )

        # Populasi Index adalah input mandiri. Jangan mengisi otomatis dari
        # Populasi FR karena kedua metode berbeda dan fallback dapat membuat
        # SR Index tampak 100% tanpa data Index yang benar-benar diinput.
        self.biomass_index_kg = (
            (_d(self.population_index) * raw_abw / Decimal("1000")).quantize(Decimal("0.01"))
            if self.population_index and raw_abw > 0 else Decimal("0")
        )
        self.sr_index_percent = (
            (_d(self.population_index) / Decimal(int(self.stocking_count)) * Decimal("100")).quantize(Decimal("0.01"))
            if self.stocking_count and self.population_index > 0 else Decimal("0")
        )

        # FCR interval menggunakan pakan tambahan sejak sampling sebelumnya
        # dibagi pertambahan biomassa Index ditambah biomassa yang dipanen
        # selama interval. Pada sampling pertama / data dasar tidak lengkap,
        # FCR sengaja 0 (ditampilkan '-') agar tidak menyajikan rasio semu.
        self.fcr = Decimal("0")
        if (
            previous
            and self.biomass_index_kg > 0
            and _d(previous.biomass_index_kg) > 0
            and _d(previous.cumulative_feed_kg) > 0
        ):
            feed_delta = _d(self.cumulative_feed_kg) - _d(previous.cumulative_feed_kg)
            harvest_kg = Harvest.objects.filter(
                pond_id=self.pond_id,
                cycle_id=self.cycle_id,
                date__gt=previous.date,
                date__lte=self.date,
            ).aggregate(total=models.Sum("total_kg"))["total"] or Decimal("0")
            biomass_gain = (
                _d(self.biomass_index_kg) + _d(harvest_kg) - _d(previous.biomass_index_kg)
            )
            if feed_delta >= 0 and biomass_gain > 0:
                self.fcr = (feed_delta / biomass_gain).quantize(Decimal("0.001"))

        # Estimasi selalu dihitung ulang; teks impor lama seperti "mendekati
        # panen parsial" tidak dipercaya sebagai keputusan panen.
        self.harvest_estimation = self._build_harvest_estimation(raw_abw)

        if kwargs.get("update_fields") is not None:
            kwargs["update_fields"] = set(kwargs["update_fields"]) | {
                "date", "abw_last_g", "abw_g", "abw_target_g", "target_size", "size",
                "adg_weekly", "adg_cumulative", "sampling_interval_days", "estimated_sr",
                "sr_index_percent", "biomass_kg", "biomass_index_kg", "fcr", "population",
                "population_index", "cumulative_feed_kg", "stocking_count", "daily_feed_kg",
                "harvest_estimation",
            }
        super().save(*args, **kwargs)

    def __str__(self):
        return f'Sampling {self.pond} - DOC {self.doc}'


class SiphonRecord(models.Model):
    cycle = models.ForeignKey(CultivationCycle, on_delete=models.PROTECT, null=True, blank=True, related_name='%(class)s_records')
    pond = models.ForeignKey(Pond, on_delete=models.CASCADE, related_name='siphon_records')
    technician = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True)
    date = models.DateField(default=timezone.localdate)
    doc = models.PositiveIntegerField(default=0)
    dead_count = models.PositiveIntegerField(default=0)
    live_count = models.PositiveIntegerField(default=0)
    daily_total = models.PositiveIntegerField(default=0)
    accumulated_total = models.PositiveIntegerField(default=0)
    health_indicator = models.CharField(max_length=120, blank=True)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-date', 'pond__name']
        constraints = [
            models.UniqueConstraint(
                fields=['cycle', 'pond', 'date'],
                name='uniq_siphon_cycle_pond_date',
            ),
        ]

    @classmethod
    def _recalculate_group(cls, cycle_id, pond_id):
        """Hitung ulang akumulasi hanya dalam satu siklus dan satu kolam."""
        qs = cls.objects.filter(pond_id=pond_id, cycle_id=cycle_id).order_by('date', 'pk')
        running_total = 0
        for record in qs.only('pk', 'daily_total', 'accumulated_total'):
            running_total += record.daily_total or 0
            if record.accumulated_total != running_total:
                cls.objects.filter(pk=record.pk).update(accumulated_total=running_total)

    def save(self, *args, **kwargs):
        old_group = None
        if self.pk:
            old = type(self).objects.filter(pk=self.pk).values('cycle_id', 'pond_id').first()
            if old:
                old_group = (old['cycle_id'], old['pond_id'])

        self.daily_total = (self.dead_count or 0) + (self.live_count or 0)
        if self.dead_count >= 100:
            self.health_indicator = 'Risiko tinggi - mortalitas meningkat'
        elif self.dead_count >= 30:
            self.health_indicator = 'Waspada - pantau kualitas air dan anco'
        elif self.dead_count > 0:
            self.health_indicator = 'Normal terkendali'
        else:
            self.health_indicator = 'Aman'

        # update_or_create() dapat meneruskan update_fields. Pastikan field
        # turunan ikut tersimpan sebelum perhitungan ulang membaca database.
        if kwargs.get('update_fields') is not None:
            kwargs['update_fields'] = set(kwargs['update_fields']) | {
                'daily_total', 'accumulated_total', 'health_indicator'
            }

        # Simpan dahulu, lalu hitung ulang seluruh urutan agar edit tanggal,
        # perubahan kolam/siklus, dan input mundur tidak merusak saldo kumulatif.
        super().save(*args, **kwargs)
        new_group = (self.cycle_id, self.pond_id)
        if old_group and old_group != new_group:
            type(self)._recalculate_group(*old_group)
        type(self)._recalculate_group(*new_group)
        self.refresh_from_db(fields=['daily_total', 'accumulated_total', 'health_indicator'])

    def delete(self, *args, **kwargs):
        group = (self.cycle_id, self.pond_id)
        result = super().delete(*args, **kwargs)
        type(self)._recalculate_group(*group)
        return result

    def __str__(self):
        return f'Siphon {self.pond} - {self.date}'
