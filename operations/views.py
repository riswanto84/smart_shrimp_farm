import math
import re
from decimal import Decimal, InvalidOperation
from datetime import date, timedelta

from django.shortcuts import render, redirect, get_object_or_404
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Sum, Avg, Count, Max
from django.utils import timezone
from django.urls import reverse
from django.views.decorators.http import require_POST

from accounts.rbac import permission_required
from ponds.models import Pond
from .models import (
    DailyParameter, Treatment, FeedLog, Harvest,
    DailyPondRecord, AncoCheck, SamplingRecord, SiphonRecord, Stocking,
)
from chat_ai.services import ask_ollama, ollama_health
from core.reporting import get_date_range, filter_by_date_range, format_date_range, export_excel, export_pdf, angka
from core.pagination import paginate_queryset
from cultivation.utils import get_selected_cycle, filter_selected_cycle


def _selected_pond(request):
    pond = request.GET.get('pond') or ''
    return pond


def _apply_common_filters(request, qs, date_field='date'):
    date_from, date_to = get_date_range(request)
    qs = filter_by_date_range(qs, date_field, date_from, date_to)
    qs = filter_selected_cycle(request, qs)
    pond = _selected_pond(request)
    if pond:
        qs = qs.filter(pond_id=pond)
    return qs, date_from, date_to, pond


def _pct(value, total):
    try:
        if not total:
            return 0
        return round(float(value or 0) / float(total) * 100, 1)
    except Exception:
        return 0


def _float(value):
    try:
        return float(value or 0)
    except Exception:
        return 0.0


def _harvest_size_number(value):
    """Ambil angka size dari teks panen seperti '118', 'size 50', atau '50/55'."""
    match = re.search(r'\d+(?:[.,]\d+)?', str(value or ''))
    if not match:
        return 0.0
    try:
        return float(match.group(0).replace(',', '.'))
    except (TypeError, ValueError):
        return 0.0


def _is_total_harvest(value):
    """Kenali panen total/final/selesai tanpa mengubah struktur database."""
    text = str(value or '').strip().lower().replace('_', ' ').replace('-', ' ')
    return text in {'total', 'final', 'panen total', 'panen final', 'selesai'}


def _post_decimal(value, default='0'):
    if value in (None, ''):
        return default
    return str(value).replace('.', '').replace(',', '.') if ',' in str(value) else str(value)


def _parse_decimal_input(value, label, errors, required=False, min_value=None):
    """Validasi angka desimal dari form.
    Menerima titik atau koma sebagai pemisah desimal, tetapi menolak huruf/simbol.
    Return Decimal/None dan mengisi dict errors agar user mendapat notifikasi.
    """
    raw = (value or '').strip()
    if not raw:
        if required:
            errors[label] = f'{label} wajib diisi.'
        return None
    normalized = raw.replace(',', '.')
    # Field parameter harian harus angka sederhana, bukan format ribuan bercampur.
    if normalized.count('.') > 1 or any(ch not in '0123456789.-' for ch in normalized):
        errors[label] = f'{label} harus berupa angka. Contoh: 90, 90.5, atau 7.6.'
        return None
    try:
        val = Decimal(normalized)
    except (InvalidOperation, ValueError):
        errors[label] = f'{label} harus berupa angka desimal yang valid.'
        return None
    if min_value is not None and val < Decimal(str(min_value)):
        errors[label] = f'{label} tidak boleh kurang dari {min_value}.'
        return None
    return val


def _parse_int_input(value, label, errors, required=False, min_value=None):
    raw = (value or '').strip()
    if not raw:
        if required:
            errors[label] = f'{label} wajib diisi.'
        return 0
    if not raw.isdigit():
        errors[label] = f'{label} harus berupa bilangan bulat tanpa desimal.'
        return 0
    val = int(raw)
    if min_value is not None and val < min_value:
        errors[label] = f'{label} tidak boleh kurang dari {min_value}.'
    return val


def _parameter_payload(request):
    errors = {}
    data = {
        'pond_id': request.POST.get('pond'),
        'date': request.POST.get('date'),
        'doc': _parse_int_input(request.POST.get('doc'), 'DOC', errors, min_value=0),
        'feed_code': request.POST.get('feed_code', '').strip(),
        'water_in_cm': _parse_decimal_input(request.POST.get('water_in_cm'), 'Air Masuk', errors, min_value=0),
        'weather': request.POST.get('weather', '').strip(),
        'water_level_morning_cm': _parse_decimal_input(request.POST.get('water_level_morning_cm'), 'Tinggi Air Pagi', errors, min_value=0),
        'water_level_evening_cm': _parse_decimal_input(request.POST.get('water_level_evening_cm'), 'Tinggi Air Sore', errors, min_value=0),
        'temperature': _parse_decimal_input(request.POST.get('temperature'), 'Suhu Air', errors, min_value=0),
        'ph_morning': _parse_decimal_input(request.POST.get('ph_morning'), 'pH Pagi', errors, min_value=0),
        'ph_evening': _parse_decimal_input(request.POST.get('ph_evening'), 'pH Sore', errors, min_value=0),
        'do_morning': _parse_decimal_input(request.POST.get('do_morning'), 'DO Pagi', errors, min_value=0),
        'do_night': _parse_decimal_input(request.POST.get('do_night'), 'DO Malam', errors, min_value=0),
        'salinity': _parse_decimal_input(request.POST.get('salinity'), 'Salinitas', errors, min_value=0),
        'alkalinity': _parse_decimal_input(request.POST.get('alkalinity'), 'Alkalinitas', errors, min_value=0),
        'transparency_morning': _parse_decimal_input(request.POST.get('transparency_morning'), 'Kecerahan Pagi', errors, min_value=0),
        'transparency_evening': _parse_decimal_input(request.POST.get('transparency_evening'), 'Kecerahan Sore', errors, min_value=0),
        'feed_kg': _parse_decimal_input(request.POST.get('feed_kg') or '0', 'Pakan Harian', errors, min_value=0) or Decimal('0'),
        'mortality': _parse_int_input(request.POST.get('mortality') or '0', 'Mortalitas', errors, min_value=0),
        'water_color_morning': request.POST.get('water_color_morning', '').strip(),
        'water_color_evening': request.POST.get('water_color_evening', '').strip(),
        'notes': request.POST.get('notes', '').strip(),
    }
    if not data['pond_id']:
        errors['Kolam'] = 'Kolam wajib dipilih.'
    if not data['date']:
        errors['Tanggal'] = 'Tanggal wajib diisi.'
    valid_weather = [choice[0] for choice in DailyParameter.WEATHER_CHOICES]
    if data.get('weather') and data['weather'] not in valid_weather:
        errors['Cuaca'] = 'Cuaca harus dipilih dari daftar yang tersedia.'
    if data.get('feed_code') and len(data['feed_code']) > 80:
        errors['Kode Pakan'] = 'Kode pakan maksimal 80 karakter.'
    # Simpan juga ke field lama agar dashboard lama tetap kompatibel.
    data['water_level_cm'] = data.get('water_level_morning_cm') or data.get('water_level_evening_cm')
    data['transparency'] = data.get('transparency_morning') or data.get('transparency_evening')
    data['water_color'] = data.get('water_color_morning') or data.get('water_color_evening') or ''
    return data, errors


def _parameter_ai_prompt(obj):
    return (
        f"Anda asisten tambak udang vaname. Analisa parameter kolam {obj.pond.name}: "
        f"DOC {obj.doc}, kode pakan {obj.feed_code or '-'}, pakan harian {obj.feed_kg} kg, air masuk {obj.water_in_cm} cm, cuaca {obj.weather or '-'}, "
        f"tinggi air pagi {obj.water_level_morning_cm} cm, tinggi air sore {obj.water_level_evening_cm} cm, "
        f"suhu {obj.temperature}, pH pagi {obj.ph_morning}, pH sore {obj.ph_evening}, DO pagi {obj.do_morning}, "
        f"DO malam {obj.do_night}, salinitas {obj.salinity}, alkalinitas {obj.alkalinity}, "
        f"kecerahan pagi {obj.transparency_morning} cm, kecerahan sore {obj.transparency_evening} cm, "
        f"warna air pagi {obj.water_color_morning}, warna air sore {obj.water_color_evening}. "
        f"Berikan status, risiko, dan rekomendasi singkat."
    )




def _anco_payload(request):
    errors = {}
    valid_statuses = [choice[0] for choice in AncoCheck.STATUS_CHOICES]
    data = {
        'pond_id': request.POST.get('pond'),
        'date': request.POST.get('date'),
        'doc': _parse_int_input(request.POST.get('doc'), 'DOC', errors, min_value=0),
        'feed_code': request.POST.get('feed_code', '').strip(),
        'daily_feed_kg': _parse_decimal_input(request.POST.get('daily_feed_kg') or '0', 'P/H - Pakan Harian', errors, min_value=0) or Decimal('0'),
        'water_in_cm': _parse_decimal_input(request.POST.get('water_in_cm'), 'Air Masuk', errors, min_value=0),
        'weather': request.POST.get('weather', '').strip(),
        'treatment': request.POST.get('treatment', '').strip(),
        'anco1_morning': request.POST.get('anco1_morning', '-'),
        'anco2_morning': request.POST.get('anco2_morning', '-'),
        'anco1_noon': request.POST.get('anco1_noon', '-'),
        'anco2_noon': request.POST.get('anco2_noon', '-'),
        'anco1_evening': request.POST.get('anco1_evening', '-'),
        'anco2_evening': request.POST.get('anco2_evening', '-'),
        'notes': request.POST.get('notes', '').strip(),
    }
    if not data['pond_id']:
        errors['Kolam'] = 'Kolam wajib dipilih.'
    if not data['date']:
        errors['Tanggal'] = 'Tanggal wajib diisi.'
    if data.get('feed_code') and len(data['feed_code']) > 80:
        errors['Kode Pakan'] = 'Kode pakan maksimal 80 karakter.'
    if data.get('weather') and data['weather'] not in [choice[0] for choice in DailyPondRecord.WEATHER_CHOICES]:
        errors['Cuaca'] = 'Cuaca harus dipilih dari daftar yang tersedia.'
    for key in ['anco1_morning','anco2_morning','anco1_noon','anco2_noon','anco1_evening','anco2_evening']:
        if data[key] not in valid_statuses:
            errors[key] = 'Status anco harus H, S, SS, atau Tidak Dicek.'
    return data, errors


def _daily_record_payload(request):
    errors = {}
    data = {
        'pond_id': request.POST.get('pond'),
        'date': request.POST.get('date'),
        'doc': _parse_int_input(request.POST.get('doc') or '0', 'DOC', errors, min_value=0),
        'feed_code': request.POST.get('feed_code', '').strip(),
        'daily_feed_kg': _parse_decimal_input(request.POST.get('daily_feed_kg') or '0', 'Pakan Harian', errors, min_value=0) or Decimal('0'),
        'water_in_cm': _parse_decimal_input(request.POST.get('water_in_cm'), 'Air Masuk', errors, min_value=0),
        'weather': request.POST.get('weather', '').strip(),
        'treatment': request.POST.get('treatment', '').strip(),
        'notes': request.POST.get('notes', '').strip(),
    }
    if not data['pond_id']:
        errors['Kolam'] = 'Kolam wajib dipilih.'
    if not data['date']:
        errors['Tanggal'] = 'Tanggal wajib diisi.'
    if data.get('feed_code') and len(data['feed_code']) > 80:
        errors['Kode Pakan'] = 'Kode pakan maksimal 80 karakter.'
    if data.get('weather') and data['weather'] not in [choice[0] for choice in DailyPondRecord.WEATHER_CHOICES]:
        errors['Cuaca'] = 'Cuaca harus dipilih dari daftar yang tersedia.'
    return data, errors


def _siphon_payload(request):
    errors = {}
    data = {
        'pond_id': request.POST.get('pond'),
        'date': request.POST.get('date'),
        'doc': _parse_int_input(request.POST.get('doc') or '0', 'DOC', errors, min_value=0),
        'dead_count': _parse_int_input(request.POST.get('dead_count') or '0', 'Udang Mati', errors, min_value=0),
        'live_count': _parse_int_input(request.POST.get('live_count') or '0', 'Udang Hidup Ikut Tersiphon', errors, min_value=0),
        'notes': request.POST.get('notes', '').strip(),
    }
    if not data['pond_id']:
        errors['Kolam'] = 'Kolam wajib dipilih.'
    if not data['date']:
        errors['Tanggal'] = 'Tanggal wajib diisi.'
    return data, errors


def _harvest_payload(request):
    errors = {}
    data = {
        'pond_id': request.POST.get('pond'),
        'date': request.POST.get('date'),
        'harvest_type': request.POST.get('harvest_type', 'Parsial').strip() or 'Parsial',
        'size_text': request.POST.get('size_text', '').strip(),
        'total_kg': _parse_decimal_input(request.POST.get('total_kg'), 'Total Kg', errors, required=True, min_value=0),
        'notes': request.POST.get('notes', '').strip(),
    }
    if not data['pond_id']:
        errors['Kolam'] = 'Kolam wajib dipilih.'
    if not data['date']:
        errors['Tanggal'] = 'Tanggal wajib diisi.'
    if data['harvest_type'] not in ['Parsial', 'Total']:
        errors['Jenis Panen'] = 'Jenis panen harus Parsial atau Total.'
    if not data['size_text']:
        errors['Size Udang'] = 'Size udang wajib diisi.'
    if data['size_text'] and len(data['size_text']) > 50:
        errors['Size Udang'] = 'Size udang maksimal 50 karakter.'
    if data['total_kg'] is None:
        data['total_kg'] = Decimal('0')
    return data, errors


def _parameter_risk(obj):
    risk = []
    try:
        if obj.do_morning is not None and obj.do_morning < Decimal('4'):
            risk.append('DO pagi rendah')
        if obj.do_night is not None and obj.do_night < Decimal('4'):
            risk.append('DO malam rendah')
        if obj.ph_morning is not None and (obj.ph_morning < Decimal('7.2') or obj.ph_morning > Decimal('8.5')):
            risk.append('pH pagi di luar ideal')
        if obj.ph_evening is not None and (obj.ph_evening < Decimal('7.2') or obj.ph_evening > Decimal('8.8')):
            risk.append('pH sore di luar ideal')
        salinity_min = Decimal(str(getattr(settings, 'PARAMETER_SALINITY_MIN_PPT', '10')))
        salinity_max = Decimal(str(getattr(settings, 'PARAMETER_SALINITY_MAX_PPT', '35')))
        if obj.salinity is not None and (obj.salinity < salinity_min or obj.salinity > salinity_max):
            risk.append(
                f'Salinitas {obj.salinity} ppt di luar batas konfigurasi '
                f'{salinity_min}-{salinity_max} ppt'
            )
        if obj.mortality and obj.mortality > 20:
            risk.append('Mortalitas meningkat')
    except Exception:
        pass
    if len(risk) >= 2:
        return 'Waspada', ', '.join(risk)
    if len(risk) == 1:
        return 'Perhatian', risk[0]
    return 'Baik', 'Parameter utama dalam rentang aman.'

def _sampling_pond_meta(cycle=None):
    today = timezone.localdate()
    meta = {}
    for pond in Pond.objects.all():
        # Metadata form juga wajib mengikuti siklus aktif agar ABW Last,
        # tebar, dan pakan tidak terbawa dari siklus sebelumnya.
        latest_sample = SamplingRecord.objects.filter(
            pond=pond, cycle_id=getattr(cycle, 'id', None)
        ).order_by('-date', '-pk').first()
        stocking = Stocking.objects.filter(
            pond=pond, cycle_id=getattr(cycle, 'id', None)
        ).order_by('-date', '-pk').first()
        latest_daily = DailyPondRecord.objects.filter(
            pond=pond, cycle_id=getattr(cycle, 'id', None)
        ).order_by('-date', '-pk').first()
        feed_total = DailyPondRecord.objects.filter(
            pond=pond, date__lte=today, cycle_id=getattr(cycle, 'id', None)
        ).aggregate(s=Sum('daily_feed_kg'))['s'] or Decimal('0')
        meta[str(pond.id)] = {
            'last_abw': _float(latest_sample.abw_g if latest_sample else 0),
            'last_date': latest_sample.date.isoformat() if latest_sample else '',
            'stocking_count': int(stocking.seed_count) if stocking else 0,
            'daily_feed_kg': _float(latest_daily.daily_feed_kg if latest_daily else 0),
            'cumulative_feed_kg': _float(feed_total),
            'latest_doc': int(latest_daily.doc) if latest_daily else int(latest_sample.doc) if latest_sample else 0,
        }
    return meta


def _sampling_payload(request):
    errors = {}
    data = {
        'pond_id': request.POST.get('pond'),
        'date': request.POST.get('date'),
        'doc': _parse_int_input(request.POST.get('doc') or '0', 'DOC', errors, min_value=0),
        'sample_weight_g': _parse_decimal_input(request.POST.get('sample_weight_g') or '0', 'Berat SHRIMP', errors, min_value=0) or Decimal('0'),
        'sample_count': _parse_int_input(request.POST.get('sample_count') or '0', 'Jumlah SHRIMP', errors, min_value=0),
        'adg_weekly_target': _parse_decimal_input(request.POST.get('adg_weekly_target') or '0', 'ADG Weekly Target', errors, min_value=0) or Decimal('0'),
        'cumulative_feed_kg': _parse_decimal_input(request.POST.get('cumulative_feed_kg') or '0', 'Pakan Kumulatif', errors, min_value=0) or Decimal('0'),
        'stocking_count': _parse_int_input(request.POST.get('stocking_count') or '0', 'Tebar', errors, min_value=0),
        'daily_feed_kg': _parse_decimal_input(request.POST.get('daily_feed_kg') or '0', 'F/D - Pakan Harian', errors, min_value=0) or Decimal('0'),
        'fr_percent': _parse_decimal_input(request.POST.get('fr_percent') or '0', 'FR (%)', errors, min_value=0) or Decimal('0'),
        'population_index': _parse_int_input(request.POST.get('population_index') or '0', 'Populasi Index', errors, min_value=0),
        'index_score': _parse_decimal_input(request.POST.get('index_score') or '0', 'Index', errors, min_value=0) or Decimal('0'),
        'harvest_estimation': request.POST.get('harvest_estimation', '').strip(),
        'notes': request.POST.get('notes', '').strip(),
    }
    if not data['pond_id']:
        errors['Kolam'] = 'Kolam wajib dipilih.'
    if not data['date']:
        errors['Tanggal'] = 'Tanggal sampling wajib diisi.'
    return data, errors


@login_required
@permission_required('operations.production_dashboard')
@permission_required('operations.production_dashboard')
def growth_prediction_dashboard(request):
    """Prediksi ukuran/ABW per kolam berbasis histori sampling aktual.

    Algoritma bawaan sengaja transparan dan tidak bergantung pada Ollama:
    laju pertumbuhan memakai slope ABW terhadap DOC dari maksimal empat
    sampling terakhir. Jika histori belum cukup, sistem memakai ADG aktual,
    ADG kumulatif, lalu target ADG siklus sebagai fallback.
    """
    selected_cycle = get_selected_cycle(request)

    # Panen pada siklus terpilih menjadi dasar status kolam.
    # Kolam dengan panen Total/Final/Selesai tidak boleh masuk prediksi,
    # sedangkan panen Parsial tetap diproyeksikan dari populasi tersisa.
    harvest_qs = filter_selected_cycle(
        request,
        Harvest.objects.select_related('pond').order_by('date', 'id'),
    )
    completed_pond_ids = {
        row.pond_id
        for row in harvest_qs
        if _is_total_harvest(row.harvest_type)
    }
    # Semua kolam tetap dibaca. Kolam selesai panen masuk ringkasan total siklus
    # menggunakan hasil panen riil, sedangkan kolam aktif diproyeksikan ke DOC target.
    ponds = Pond.objects.all().order_by('name')

    samples_qs = filter_selected_cycle(
        request,
        SamplingRecord.objects.select_related('pond').all(),
    )

    pond_id = request.GET.get('pond') or ''
    try:
        pond_id_int = int(pond_id) if pond_id else None
    except (TypeError, ValueError):
        pond_id_int = None

    target_doc = int(getattr(selected_cycle, 'target_doc', 120) or 120)
    duration_doc = int(getattr(selected_cycle, 'target_duration_days', 135) or 135)
    requested_horizon = request.GET.get('horizon') or str(max(target_doc, 120))
    try:
        horizon_doc = int(requested_horizon)
    except (TypeError, ValueError):
        horizon_doc = max(target_doc, 120)

    # Target DOC diketik manual. Pastikan tidak lebih kecil dari DOC sampling
    # terakhir kolam terpilih dan batasi sampai DOC 250 agar proyeksi tetap wajar.
    horizon_sample_qs = samples_qs
    if pond_id_int:
        horizon_sample_qs = horizon_sample_qs.filter(pond_id=pond_id_int)
    latest_input_doc = int(horizon_sample_qs.aggregate(value=Max('doc')).get('value') or 0)
    minimum_horizon_doc = max(1, latest_input_doc)
    horizon_doc = max(minimum_horizon_doc, min(horizon_doc, 250))
    target_adg = _float(getattr(selected_cycle, 'target_adg', 0.25) or 0.25)
    cycle_start = getattr(selected_cycle, 'start_date', None)

    def unique_doc_samples(pond):
        # Satu titik per DOC: bila ada duplikat impor, pakai record terbaru.
        by_doc = {}
        for sample in samples_qs.filter(pond=pond).order_by('doc', '-date', '-id'):
            doc = int(sample.doc or 0)
            if doc > 0 and doc not in by_doc and _float(sample.abw_g) > 0:
                by_doc[doc] = sample
        return [by_doc[d] for d in sorted(by_doc)]

    def estimate_adg(records):
        recent = records[-4:]
        slopes = []
        for left, right in zip(recent, recent[1:]):
            delta_doc = int(right.doc or 0) - int(left.doc or 0)
            delta_abw = _float(right.abw_g) - _float(left.abw_g)
            if delta_doc > 0 and delta_abw > 0:
                slopes.append(delta_abw / delta_doc)
        if slopes:
            # Rata-rata interval aktual, dengan pembatas untuk meredam outlier input.
            adg = sum(slopes) / len(slopes)
        elif records:
            latest = records[-1]
            latest_actual = _float(latest.adg_weekly)
            adg = latest_actual if 0 < latest_actual <= 0.60 else target_adg
        else:
            adg = target_adg
        return max(0.03, min(adg, 0.60))

    def date_for_doc(doc, latest=None):
        if cycle_start:
            return cycle_start + timedelta(days=max(int(doc) - 1, 0))
        if latest and latest.date:
            return latest.date + timedelta(days=max(int(doc) - int(latest.doc or 0), 0))
        return None

    pond_payloads = []
    all_chart_rows = {}
    milestone_sizes = [100, 80, 70, 60, 50, 40, 30]

    for pond in ponds:
        records = unique_doc_samples(pond)
        pond_harvests = [row for row in harvest_qs if row.pond_id == pond.id]
        total_real_harvest_kg = sum((_float(row.total_kg) for row in pond_harvests), 0.0)
        is_completed = pond.id in completed_pond_ids
        if not records:
            # Kolam selesai panen tetap masuk total siklus meskipun histori sampling
            # tidak tersedia, selama memiliki hasil panen riil.
            if is_completed and total_real_harvest_kg > 0:
                pond_payloads.append({
                    'pond': pond, 'actual': [], 'projection': [], 'latest': None,
                    'latest_doc': 0, 'latest_abw': 0, 'latest_size': 0, 'adg': 0,
                    'fcr': 0, 'population': 0, 'population_at_latest_sampling': 0,
                    'population_before_partial': 0,
                    'partial_harvest_kg_after_sampling': 0,
                    'partial_harvest_population_after_sampling': 0,
                    'mortality_population_after_sampling': 0,
                    'projected_size': 0, 'projected_abw': 0,
                    'projected_biomass_ton': round(total_real_harvest_kg / 1000.0, 3),
                    'real_harvest_ton': round(total_real_harvest_kg / 1000.0, 3),
                    'milestones': [], 'growth_status': 'Selesai panen',
                    'status_class': 'done', 'is_completed': True,
                })
            continue
        latest = records[-1]
        latest_doc = int(latest.doc or 0)
        latest_abw = _float(latest.abw_g)
        latest_size = 1000.0 / latest_abw if latest_abw > 0 else 0
        adg = estimate_adg(records)
        population = int(latest.population_index or latest.population or 0)
        if population <= 0:
            stocking = int(latest.stocking_count or getattr(pond, 'capacity_seed', 0) or 0)
            sr = _float(latest.sr_index_percent)
            if not (0 < sr <= 100):
                fr_sr = _float(latest.estimated_sr)
                sr = fr_sr if 0 < fr_sr <= 100 else _float(getattr(selected_cycle, 'target_sr_percent', 85) or 85)
            population = round(stocking * sr / 100.0) if stocking and sr else 0

        if is_completed:
            actual = []
            for sample in records:
                abw = _float(sample.abw_g)
                size = 1000.0 / abw if abw > 0 else 0
                biomass = _float(sample.biomass_index_kg) or _float(sample.biomass_kg)
                actual.append({'doc': int(sample.doc or 0), 'date': sample.date.strftime('%d %b %Y'),
                    'abw': round(abw, 2), 'size': round(size, 1),
                    'biomass_ton': round(biomass / 1000.0, 3),
                    'adg': round(_float(sample.adg_weekly), 3),
                    'fcr': round(_float(sample.fcr), 3)})
                all_chart_rows.setdefault(int(sample.doc or 0), {'doc': int(sample.doc or 0)})[f'p{pond.id}'] = round(size, 1)
            pond_payloads.append({
                'pond': pond, 'actual': actual, 'projection': [], 'latest': latest,
                'latest_doc': latest_doc, 'latest_abw': round(latest_abw, 2),
                'latest_size': round(latest_size, 1), 'adg': round(adg, 3),
                'fcr': round(_float(latest.fcr), 3), 'population': 0,
                'population_at_latest_sampling': int(latest.population_index or latest.population or 0),
                'population_before_partial': 0, 'partial_harvest_kg_after_sampling': 0,
                'partial_harvest_population_after_sampling': 0,
                'mortality_population_after_sampling': 0, 'projected_size': latest_size,
                'projected_abw': latest_abw,
                'projected_biomass_ton': round(total_real_harvest_kg / 1000.0, 3),
                'real_harvest_ton': round(total_real_harvest_kg / 1000.0, 3),
                'milestones': [], 'growth_status': 'Selesai panen',
                'status_class': 'done', 'is_completed': True,
            })
            continue

        # Kurangi populasi hanya dari panen parsial yang terjadi setelah
        # sampling terbaru. Panen sebelum/di tanggal sampling diasumsikan sudah
        # tercermin pada populasi sampling tersebut.
        partial_harvest_kg = 0.0
        partial_harvest_population = 0
        pond_partial_harvests = [
            row for row in harvest_qs
            if row.pond_id == pond.id
            and not _is_total_harvest(row.harvest_type)
            and row.date > latest.date
        ]
        for harvest in pond_partial_harvests:
            harvest_kg = _float(harvest.total_kg)
            harvest_size = _harvest_size_number(harvest.size_text) or latest_size
            partial_harvest_kg += harvest_kg
            if harvest_kg > 0 and harvest_size > 0:
                partial_harvest_population += round(harvest_kg * harvest_size)

        # Mortalitas yang tercatat setelah sampling terakhir juga harus
        # mengurangi populasi tersisa. Mortalitas pada/before tanggal sampling
        # diasumsikan sudah tercermin dalam nilai populasi sampling terbaru.
        pond_mortality_after_sampling = filter_selected_cycle(
            request,
            SiphonRecord.objects.filter(
                pond=pond,
                date__gt=latest.date,
            ),
        ).aggregate(total=Sum('dead_count')).get('total') or 0
        mortality_population = max(0, int(pond_mortality_after_sampling))

        population_at_latest_sampling = population
        population = max(
            0,
            population - partial_harvest_population - mortality_population,
        )
        latest_fcr = _float(latest.fcr)

        actual = []
        for sample in records:
            abw = _float(sample.abw_g)
            size = 1000.0 / abw if abw > 0 else 0
            biomass = _float(sample.biomass_index_kg) or _float(sample.biomass_kg)
            if biomass <= 0:
                pop = int(sample.population_index or sample.population or 0)
                biomass = pop * abw / 1000.0 if pop and abw else 0
            sample_population = int(sample.population_index or sample.population or 0)
            sample_sr_index = _float(sample.sr_index_percent)
            if sample_sr_index <= 0 and sample_population and int(sample.stocking_count or 0):
                sample_sr_index = sample_population / int(sample.stocking_count) * 100
            actual.append({
                'doc': int(sample.doc or 0),
                'date': sample.date.strftime('%d %b %Y'),
                'abw': round(abw, 2),
                'size': round(size, 1),
                'biomass_ton': round(biomass / 1000.0, 3),
                'adg': round(_float(sample.adg_weekly), 3),
                'fcr': round(_float(sample.fcr), 3),
                'population': sample_population,
                'sr_index': round(sample_sr_index, 2),
                'source': 'Sampling aktual',
            })

        projection = []
        end_doc = max(horizon_doc, latest_doc)
        projection_docs = list(range(latest_doc, end_doc + 1, 7))
        if end_doc not in projection_docs:
            projection_docs.append(end_doc)
        for doc in projection_docs:
            abw = latest_abw + adg * max(doc - latest_doc, 0)
            size = 1000.0 / abw if abw > 0 else 0
            biomass_kg = population * abw / 1000.0 if population else 0
            predicted_date = date_for_doc(doc, latest)
            projected_sr_index = 0.0
            stocking_count = int(latest.stocking_count or 0)
            if stocking_count and population:
                projected_sr_index = population / stocking_count * 100
            row = {
                'doc': doc,
                'date': predicted_date.strftime('%d %b %Y') if predicted_date else '',
                'abw': round(abw, 2),
                'size': round(size, 1),
                'biomass_ton': round(biomass_kg / 1000.0, 3),
                'adg': round(adg, 3),
                'fcr': round(latest_fcr, 3),
                'population': population,
                'sr_index': round(projected_sr_index, 2),
                'source': 'Proyeksi berdasarkan ADG',
            }
            projection.append(row)
            all_chart_rows.setdefault(doc, {'doc': doc})[f'p{pond.id}'] = round(size, 1)

        # Masukkan titik aktual ke grafik perbandingan agar garis dimulai dari data nyata.
        for row in actual:
            all_chart_rows.setdefault(row['doc'], {'doc': row['doc']})[f'p{pond.id}'] = row['size']

        milestones = []
        for target_size in milestone_sizes:
            target_abw = 1000.0 / target_size
            if latest_abw >= target_abw:
                days_needed = 0
                status = 'Tercapai'
            elif adg > 0:
                days_needed = math.ceil((target_abw - latest_abw) / adg)
                status = 'Prediksi'
            else:
                days_needed = None
                status = 'Belum cukup data'
            target_date = latest.date + timedelta(days=days_needed) if days_needed is not None else None
            target_doc_value = latest_doc + days_needed if days_needed is not None else None
            milestones.append({
                'size': target_size,
                'date': target_date,
                'doc': target_doc_value,
                'days': days_needed,
                'status': status,
            })

        harvest_markers = []
        for harvest in [row for row in harvest_qs if row.pond_id == pond.id]:
            if cycle_start:
                harvest_doc = max(0, (harvest.date - cycle_start).days)
            else:
                harvest_doc = latest_doc + (harvest.date - latest.date).days
            harvest_markers.append({
                'doc': int(harvest_doc),
                'date': harvest.date.strftime('%d %b %Y'),
                'type': 'Panen total' if _is_total_harvest(harvest.harvest_type) else 'Panen parsial',
                'weight_kg': round(_float(harvest.total_kg), 2),
                'size': round(_harvest_size_number(harvest.size_text) or 0, 1),
            })
        milestone_markers = [
            {
                'doc': int(item['doc']),
                'date': item['date'].strftime('%d %b %Y') if item.get('date') else '',
                'label': f"Target Size {item['size']}",
                'size': item['size'],
                'status': item['status'],
            }
            for item in milestones if item.get('doc') is not None
        ]
        milestone_markers.append({
            'doc': int(target_doc),
            'date': '',
            'label': f'DOC {target_doc}',
            'size': None,
            'status': 'Target siklus',
        })

        if adg >= target_adg * 1.05:
            growth_status, status_class = 'Lebih cepat dari target', 'good'
        elif adg >= target_adg * 0.85:
            growth_status, status_class = 'Sesuai target', 'normal'
        else:
            growth_status, status_class = 'Perlu perhatian', 'warn'

        target_projection = next((x for x in projection if x['doc'] == end_doc), projection[-1])
        pond_payloads.append({
            'pond': pond,
            'actual': actual,
            'projection': projection,
            'latest': latest,
            'latest_doc': latest_doc,
            'latest_abw': round(latest_abw, 2),
            'latest_size': round(latest_size, 1),
            'adg': round(adg, 3),
            'fcr': round(latest_fcr, 3),
            'population': population,
            'population_at_latest_sampling': population_at_latest_sampling,
            'population_before_partial': max(0, population_at_latest_sampling - mortality_population),
            'partial_harvest_kg_after_sampling': round(partial_harvest_kg, 2),
            'partial_harvest_population_after_sampling': partial_harvest_population,
            'mortality_population_after_sampling': mortality_population,
            'projected_size': target_projection['size'],
            'projected_abw': target_projection['abw'],
            'projected_biomass_ton': target_projection['biomass_ton'],
            'milestones': milestones,
            'harvest_markers': harvest_markers,
            'milestone_markers': milestone_markers,
            'growth_status': growth_status,
            'status_class': status_class,
            'is_completed': False,
            'real_harvest_ton': round(total_real_harvest_kg / 1000.0, 3),
        })

    selected_payload = None
    if pond_payloads:
        selected_payload = next((x for x in pond_payloads if x['pond'].id == pond_id_int), None)
        if selected_payload is None:
            selected_payload = next((x for x in pond_payloads if not x.get('is_completed')), pond_payloads[0])
        pond_id_int = selected_payload['pond'].id

    all_chart = [all_chart_rows[d] for d in sorted(all_chart_rows)]
    all_chart_docs = [row['doc'] for row in all_chart]
    all_series = []
    for payload in pond_payloads:
        # Metadata per titik digunakan oleh tooltip interaktif grafik semua kolam.
        # Titik aktual diprioritaskan apabila DOC aktual dan proyeksi berimpit.
        point_map = {}
        for point in payload.get('projection', []):
            point_map[int(point.get('doc') or 0)] = {
                **point,
                'pond_name': payload['pond'].name,
                'status_pond': 'Selesai panen' if payload.get('is_completed') else 'Aktif',
            }
        for point in payload.get('actual', []):
            point_map[int(point.get('doc') or 0)] = {
                **point,
                'pond_name': payload['pond'].name,
                'status_pond': 'Selesai panen' if payload.get('is_completed') else 'Aktif',
                'source': point.get('source') or 'Sampling aktual',
            }
        all_series.append({
            'key': f"p{payload['pond'].id}",
            'label': payload['pond'].name,
            'status': 'Selesai panen' if payload.get('is_completed') else 'Aktif',
            'rows': [point_map.get(doc) for doc in all_chart_docs],
        })

    active_payloads = [x for x in pond_payloads if not x.get('is_completed')]
    completed_payloads = [x for x in pond_payloads if x.get('is_completed')]
    estimated_active_ton = round(sum(_float(x.get('projected_biomass_ton')) for x in active_payloads), 3)
    real_completed_ton = round(sum(_float(x.get('real_harvest_ton')) for x in completed_payloads), 3)
    # Panen parsial pada kolam aktif sudah mengurangi populasi proyeksi, tetapi hasil
    # panennya tetap harus ditambahkan kembali untuk memperoleh total produksi siklus.
    real_active_harvest_ton = round(sum(_float(x.get('real_harvest_ton')) for x in active_payloads), 3)
    total_real_harvest_ton = round(real_completed_ton + real_active_harvest_ton, 3)
    total_cycle_projection_ton = round(estimated_active_ton + total_real_harvest_ton, 3)
    target_biomass_ton = _float(getattr(selected_cycle, 'target_biomass_ton', 25) or 25)
    target_difference_ton = round(total_cycle_projection_ton - target_biomass_ton, 3)
    target_achievement_percent = round((total_cycle_projection_ton / target_biomass_ton * 100), 1) if target_biomass_ton else 0
    cycle_production_rows = sorted([
        {
            'pond_name': x['pond'].name,
            'status': 'Selesai Panen' if x.get('is_completed') else 'Aktif',
            'real_harvest_ton': round(_float(x.get('real_harvest_ton')), 3),
            'remaining_projection_ton': 0 if x.get('is_completed') else round(_float(x.get('projected_biomass_ton')), 3),
            'total_potential_ton': round(_float(x.get('real_harvest_ton')) + (0 if x.get('is_completed') else _float(x.get('projected_biomass_ton'))), 3),
        } for x in pond_payloads
    ], key=lambda row: row['pond_name'])

    context = {
        'ponds': ponds,
        'pond_payloads': pond_payloads,
        'selected_payload': selected_payload,
        'selected_pond_id': pond_id_int,
        'selected_cycle': selected_cycle,
        'target_doc': target_doc,
        'horizon_doc': horizon_doc,
        'target_adg': target_adg,
        'all_chart': all_chart,
        'all_series': all_series,
        'completed_pond_count': len(completed_pond_ids),
        'active_pond_count': len(active_payloads),
        'estimated_active_ton': estimated_active_ton,
        'total_real_harvest_ton': total_real_harvest_ton,
        'total_cycle_projection_ton': total_cycle_projection_ton,
        'target_biomass_ton': target_biomass_ton,
        'target_difference_ton': target_difference_ton,
        'target_achievement_percent': target_achievement_percent,
        'cycle_production_rows': cycle_production_rows,
    }
    return render(request, 'operations/growth_prediction_dashboard.html', context)


def production_dashboard(request):
    """Dashboard produksi dengan data aktual berdasarkan siklus terpilih.

    Sumber data dibuat berlapis agar dashboard tidak tampak kosong ketika
    modul lama belum diisi, tetapi data ekuivalen sudah tersedia di sampling
    atau cek anco. Record lama dengan ``cycle=NULL`` tetap dibaca melalui
    ``filter_selected_cycle`` selama masa transisi.
    """
    ponds = Pond.objects.all().order_by('name')
    today = timezone.localdate()
    selected_cycle = get_selected_cycle(request)

    def cycle_qs(qs):
        return filter_selected_cycle(request, qs)

    def latest_per_pond(qs):
        result = {}
        for obj in qs.select_related('pond').order_by('pond_id', '-date', '-id'):
            if obj.pond_id not in result:
                result[obj.pond_id] = obj
        return result

    # Sampling terbaru per kolam menjadi dasar KPI, bukan rata-rata seluruh histori.
    sampling_qs = cycle_qs(SamplingRecord.objects.all())
    sampling_map = latest_per_pond(sampling_qs)
    latest_samples = list(sampling_map.values())
    avg_abw = (
        sum((_float(x.abw_g) for x in latest_samples), 0.0) / len(latest_samples)
        if latest_samples else 0
    )
    # SR pada dashboard dipisahkan menjadi dua metode agar pengguna dapat
    # membandingkan estimasi populasi berdasarkan Index dan berdasarkan FCR.
    #
    # SR Index = Populasi Index / Tebar x 100
    # SR FCR   = ((Pakan Kumulatif / FCR) x 1000 / ABW) / Tebar x 100
    def calculate_sr_metrics(sample):
        stocking = _float(getattr(sample, 'stocking_count', 0))
        population_index = _float(getattr(sample, 'population_index', 0))
        raw_abw = (
            _float(getattr(sample, 'sample_weight_g', 0)) / int(getattr(sample, 'sample_count', 0))
            if int(getattr(sample, 'sample_count', 0) or 0) > 0
            else _float(getattr(sample, 'abw_g', 0))
        )
        sr_index = population_index / stocking * 100.0 if stocking > 0 else 0.0

        cumulative_feed = _float(getattr(sample, 'cumulative_feed_kg', 0))
        fcr = _float(getattr(sample, 'fcr', 0))
        biomass_index = _float(getattr(sample, 'biomass_index_kg', 0))
        biomass_fcr = cumulative_feed / fcr if cumulative_feed > 0 and fcr > 0 else biomass_index
        population_fcr = biomass_fcr * 1000.0 / raw_abw if biomass_fcr > 0 and raw_abw > 0 else 0.0
        sr_fcr = population_fcr / stocking * 100.0 if stocking > 0 else 0.0

        sample.dashboard_sr_index = sr_index
        sample.dashboard_sr_fcr = sr_fcr
        sample.dashboard_population_fcr = population_fcr
        sample.dashboard_biomass_fcr = biomass_fcr
        sample.dashboard_sr_index_valid = 0 <= sr_index <= 100
        sample.dashboard_sr_fcr_valid = 0 <= sr_fcr <= 100
        sample.dashboard_sr_index_warning = (
            'Populasi Index melebihi tebar; periksa input.' if sr_index > 100
            else 'Jumlah tebar belum tersedia.' if stocking <= 0 else ''
        )
        sample.dashboard_sr_fcr_warning = (
            'Estimasi populasi dari FCR melebihi tebar; periksa pakan, FCR, ABW, dan tebar.' if sr_fcr > 100
            else 'Jumlah tebar belum tersedia.' if stocking <= 0 else ''
        )
        return sr_index, sr_fcr

    # Gunakan nilai tersimpan bila tersedia. Untuk data lama/import yang belum
    # menyimpan hasil turunan, hitung ulang FCR dan biomassa dari data dasar.
    def effective_sampling_metrics(sample):
        abw = _float(getattr(sample, 'abw_g', 0))

        # Index adalah estimasi populasi/biomassa operasional utama; FR tetap
        # ditampilkan terpisah sebagai estimasi berbasis pakan.
        biomass = _float(getattr(sample, 'biomass_index_kg', 0))
        if biomass <= 0:
            biomass = _float(getattr(sample, 'biomass_kg', 0))

        population = _float(getattr(sample, 'population_index', 0))
        if population <= 0:
            population = _float(getattr(sample, 'population', 0))

        # Fallback terakhir: estimasi populasi hidup dari tebar dan SR.
        if population <= 0:
            stocking = _float(getattr(sample, 'stocking_count', 0))
            sr = _float(getattr(sample, 'sr_index_percent', 0))
            if not (0 < sr <= 100):
                fr_sr = _float(getattr(sample, 'estimated_sr', 0))
                sr = fr_sr if 0 < fr_sr <= 100 else 0
            if stocking > 0 and sr > 0:
                population = stocking * sr / 100.0

        if biomass <= 0 and population > 0 and abw > 0:
            biomass = population * abw / 1000.0

        fcr = _float(getattr(sample, 'fcr', 0))
        cumulative_feed = _float(getattr(sample, 'cumulative_feed_kg', 0))
        biomass_index = _float(getattr(sample, 'biomass_index_kg', 0))
        # FCR kanonik sesuai laporan sampling: Pakan Kumulatif / Biomassa Index.
        if fcr <= 0 and cumulative_feed > 0 and biomass_index > 0:
            fcr = cumulative_feed / biomass_index

        # Atribut runtime untuk digunakan langsung di template dashboard.
        sample.dashboard_biomass_kg = biomass
        sample.dashboard_fcr = fcr
        calculate_sr_metrics(sample)
        return biomass, fcr

    effective_metrics = [effective_sampling_metrics(x) for x in latest_samples]
    fcr_values = [fcr for _, fcr in effective_metrics if fcr > 0]
    avg_fcr = sum(fcr_values, 0.0) / len(fcr_values) if fcr_values else 0
    estimated_biomass = sum((biomass for biomass, _ in effective_metrics), 0.0)

    # Populasi tebar pada Dashboard Produksi berasal langsung dari kapasitas
    # tebar di Master Kolam. Dengan demikian angka pada dashboard selalu sama
    # dengan total kolom `capacity_seed` yang dilihat pengguna di menu Master
    # Kolam, dan tidak berubah hanya karena data sampling/stocking belum diisi.
    #
    # Catatan: ini adalah kapasitas/populasi tebar yang ditetapkan pada master,
    # bukan estimasi populasi hidup dari sampling.
    active_stocking = ponds.aggregate(s=Sum('capacity_seed'))['s'] or 0
    stocking_source = 'Master Kolam'

    # Pakan memakai satu sumber prioritas agar tidak terjadi hitung ganda.
    feed_sources = [
        ('Cek Anco', AncoCheck, 'daily_feed_kg'),
        ('Data Harian', DailyPondRecord, 'daily_feed_kg'),
        ('Log Pakan', FeedLog, 'quantity_kg'),
        ('Parameter Harian', DailyParameter, 'feed_kg'),
        ('Sampling', SamplingRecord, 'daily_feed_kg'),
    ]
    feed_value = Decimal('0')
    feed_date = None
    feed_source = 'Belum ada data'
    feed_is_today = False

    # Coba data hari ini terlebih dahulu sesuai urutan prioritas.
    for source_name, model, field_name in feed_sources:
        qs = cycle_qs(model.objects.filter(date=today))
        value = qs.aggregate(s=Sum(field_name))['s'] or Decimal('0')
        if value:
            feed_value = value
            feed_date = today
            feed_source = source_name
            feed_is_today = True
            break

    # Bila hari ini belum diinput, tampilkan pakan pada tanggal terbaru yang ada.
    if not feed_value:
        latest_candidates = []
        for source_name, model, field_name in feed_sources:
            qs = cycle_qs(model.objects.all())
            latest_obj = qs.order_by('-date', '-id').first()
            if latest_obj:
                latest_candidates.append((latest_obj.date, source_name, model, field_name))
        if latest_candidates:
            feed_date, feed_source, model, field_name = max(latest_candidates, key=lambda x: x[0])
            feed_value = (
                cycle_qs(model.objects.filter(date=feed_date))
                .aggregate(s=Sum(field_name))['s'] or Decimal('0')
            )

    # Alert dan siphon juga wajib mengikuti siklus terpilih.
    siphon_qs = cycle_qs(SiphonRecord.objects.all())
    anco_qs = cycle_qs(AncoCheck.objects.all())
    dead_7d = siphon_qs.filter(date__gte=today - timedelta(days=7)).aggregate(
        s=Sum('dead_count')
    )['s'] or 0
    anco_alerts = anco_qs.filter(
        date__gte=today - timedelta(days=3),
        appetite_status__in=['Nafsu makan turun', 'Ada sisa pakan'],
    ).count()

    siphon_map = latest_per_pond(siphon_qs)
    anco_map = latest_per_pond(anco_qs)
    daily_map = latest_per_pond(cycle_qs(DailyPondRecord.objects.all()))
    parameter_map = latest_per_pond(cycle_qs(DailyParameter.objects.all()))
    feedlog_map = latest_per_pond(cycle_qs(FeedLog.objects.all()))

    # Ringkasan hasil panen per kolam untuk siklus terpilih. Data ini tetap
    # ditampilkan baik untuk kolam yang baru panen parsial maupun yang sudah
    # selesai panen total, sehingga histori produksi tidak hilang dari tabel.
    harvest_map = {}
    harvest_qs = cycle_qs(Harvest.objects.all()).select_related('pond').order_by('pond_id', 'date', 'id')
    for harvest in harvest_qs:
        bucket = harvest_map.setdefault(harvest.pond_id, {
            'total_harvest_kg': Decimal('0'),
            'partial_harvest_kg': Decimal('0'),
            'final_harvest_kg': Decimal('0'),
            'harvest_count': 0,
            'partial_count': 0,
            'final_count': 0,
            'latest_harvest': None,
            'is_completed': False,
        })
        amount = Decimal(str(harvest.total_kg or 0))
        bucket['total_harvest_kg'] += amount
        bucket['harvest_count'] += 1
        bucket['latest_harvest'] = harvest
        if _is_total_harvest(harvest.harvest_type):
            bucket['final_harvest_kg'] += amount
            bucket['final_count'] += 1
            bucket['is_completed'] = True
        else:
            bucket['partial_harvest_kg'] += amount
            bucket['partial_count'] += 1

    # Ringkasan panen untuk kartu utama Dashboard Produksi. Total panen riil
    # mencakup seluruh panen parsial dan panen akhir pada siklus terpilih.
    total_real_harvest_kg = sum(
        (item['total_harvest_kg'] for item in harvest_map.values()),
        Decimal('0'),
    )
    total_partial_harvest_kg = sum(
        (item['partial_harvest_kg'] for item in harvest_map.values()),
        Decimal('0'),
    )
    total_final_harvest_kg = sum(
        (item['final_harvest_kg'] for item in harvest_map.values()),
        Decimal('0'),
    )
    total_harvest_transactions = sum(item['harvest_count'] for item in harvest_map.values())
    total_partial_transactions = sum(item['partial_count'] for item in harvest_map.values())
    harvested_pond_count = sum(1 for item in harvest_map.values() if item['total_harvest_kg'] > 0)

    pond_cards = []
    for pond in ponds:
        sample = sampling_map.get(pond.id)
        daily = daily_map.get(pond.id)
        parameter = parameter_map.get(pond.id)
        anco = anco_map.get(pond.id)
        feedlog = feedlog_map.get(pond.id)

        # Pilih catatan pakan terbaru per kolam dari seluruh sumber.
        feed_options = []
        if anco and _float(anco.daily_feed_kg) > 0:
            feed_options.append((anco.date, anco.daily_feed_kg, 'Cek Anco'))
        if daily and _float(daily.daily_feed_kg) > 0:
            feed_options.append((daily.date, daily.daily_feed_kg, 'Data Harian'))
        if feedlog and _float(feedlog.quantity_kg) > 0:
            feed_options.append((feedlog.date, feedlog.quantity_kg, 'Log Pakan'))
        if parameter and _float(parameter.feed_kg) > 0:
            feed_options.append((parameter.date, parameter.feed_kg, 'Parameter'))
        if sample and _float(sample.daily_feed_kg) > 0:
            feed_options.append((sample.date, sample.daily_feed_kg, 'Sampling'))
        latest_feed = max(feed_options, key=lambda x: x[0]) if feed_options else None

        doc_candidates = [
            (obj.date, obj.doc) for obj in (anco, daily, parameter, sample)
            if obj is not None and getattr(obj, 'doc', None) is not None
        ]
        latest_doc = max(doc_candidates, key=lambda x: x[0])[1] if doc_candidates else None

        pond_area = Decimal(str(pond.area_m2 or 0))
        biomass_fr = Decimal(str(getattr(sample, 'biomass_kg', 0) or 0)) if sample else Decimal('0')
        biomass_index = Decimal(str(getattr(sample, 'biomass_index_kg', 0) or 0)) if sample else Decimal('0')
        cc_fr = (biomass_fr / pond_area).quantize(Decimal('0.01')) if pond_area > 0 else Decimal('0')
        cc_index = (biomass_index / pond_area).quantize(Decimal('0.01')) if pond_area > 0 else Decimal('0')

        harvest_summary = harvest_map.get(pond.id, {
            'total_harvest_kg': Decimal('0'),
            'partial_harvest_kg': Decimal('0'),
            'final_harvest_kg': Decimal('0'),
            'harvest_count': 0,
            'partial_count': 0,
            'final_count': 0,
            'latest_harvest': None,
            'is_completed': False,
        })
        if harvest_summary['is_completed']:
            harvest_status = 'Selesai panen'
            harvest_status_class = 'harvest-complete'
        elif harvest_summary['partial_harvest_kg'] > 0:
            harvest_status = 'Panen parsial'
            harvest_status_class = 'harvest-partial'
        else:
            harvest_status = 'Belum panen'
            harvest_status_class = 'harvest-none'

        pond_cards.append({
            'pond': pond,
            'sample': sample,
            'siphon': siphon_map.get(pond.id),
            'anco': anco,
            'daily': daily,
            'parameter': parameter,
            'latest_feed': latest_feed,
            'latest_doc': latest_doc,
            'cc_fr': cc_fr,
            'cc_index': cc_index,
            'harvest': harvest_summary,
            'harvest_status': harvest_status,
            'harvest_status_class': harvest_status_class,
        })

    # ---------------------------------------------------------------
    # Grafik perkembangan produksi berbasis seluruh histori sampling.
    # Setiap titik merupakan total satu batch/tanggal sampling, dengan satu
    # record terbaru per kolam agar duplikat impor tidak menggandakan nilai.
    # ---------------------------------------------------------------
    history_by_date = {}
    history_seen = set()
    for sample in sampling_qs.select_related('pond').order_by('date', 'pond_id', '-id'):
        key = (sample.date, sample.pond_id)
        if key in history_seen:
            continue
        history_seen.add(key)
        biomass, fcr = effective_sampling_metrics(sample)
        bucket = history_by_date.setdefault(sample.date, {
            'date': sample.date,
            'docs': [], 'biomass_kg': 0.0, 'abw': [], 'adg': [],
            'fcr': [], 'sr_index': [], 'sr_fcr': [], 'population': 0,
        })
        bucket['docs'].append(int(sample.doc or 0))
        bucket['biomass_kg'] += max(biomass, 0.0)
        if _float(sample.abw_g) > 0:
            bucket['abw'].append(_float(sample.abw_g))
        if int(getattr(sample, 'sampling_interval_days', 0) or 0) > 0:
            bucket['adg'].append(_float(sample.adg_weekly))
        if fcr > 0:
            bucket['fcr'].append(fcr)
        sr_index, sr_fcr = calculate_sr_metrics(sample)
        if sr_index > 0:
            bucket['sr_index'].append(sr_index)
        if sr_fcr > 0:
            bucket['sr_fcr'].append(sr_fcr)
        bucket['population'] += int(sample.population_index or sample.population or 0)

    # Satu DOC hanya boleh memiliki satu titik aktual. Apabila terdapat
    # beberapa batch/tanggal pada DOC yang sama, gunakan batch paling baru.
    # Ini mencegah label seperti DOC 50 muncul dua kali dan menjaga urutan
    # grafik tetap kronologis menurut umur budidaya.
    history_by_doc = {}
    for date_value, bucket in sorted(history_by_date.items()):
        avg_doc = round(sum(bucket['docs']) / len(bucket['docs'])) if bucket['docs'] else 0
        if avg_doc <= 0:
            continue
        history_by_doc[avg_doc] = {
            'label': date_value.strftime('%d %b'),
            'date': date_value.isoformat(),
            'doc': avg_doc,
            'biomass_ton': round(bucket['biomass_kg'] / 1000.0, 3),
            'abw': round(sum(bucket['abw']) / len(bucket['abw']), 2) if bucket['abw'] else 0,
            'adg': round(sum(bucket['adg']) / len(bucket['adg']), 3) if bucket['adg'] else 0,
            'fcr': round(sum(bucket['fcr']) / len(bucket['fcr']), 2) if bucket['fcr'] else 0,
            # `sr` dipertahankan sebagai alias SR Index untuk kompatibilitas
            # grafik lama, sedangkan SR FCR tersedia sebagai seri pembanding.
            'sr': round(sum(bucket['sr_index']) / len(bucket['sr_index']), 2) if bucket['sr_index'] else 0,
            'sr_index': round(sum(bucket['sr_index']) / len(bucket['sr_index']), 2) if bucket['sr_index'] else 0,
            'sr_fcr': round(sum(bucket['sr_fcr']) / len(bucket['sr_fcr']), 2) if bucket['sr_fcr'] else 0,
            'population': bucket['population'],
            'size': round(1000.0 / (sum(bucket['abw']) / len(bucket['abw'])), 2) if bucket['abw'] and (sum(bucket['abw']) / len(bucket['abw'])) > 0 else 0,
        }
    biomass_history = [history_by_doc[doc] for doc in sorted(history_by_doc)]

    # ADG untuk proyeksi dihitung dari selisih ABW dibagi interval hari aktual.
    # Sampling pertama tidak mempunyai ADG aktual; proyeksi memakai target ADG
    # siklus sebagai asumsi, bukan ADG kumulatif ABW/DOC.
    def safe_actual_adg(sample):
        current_abw = (
            _float(sample.sample_weight_g) / int(sample.sample_count)
            if int(sample.sample_count or 0) > 0 and _float(sample.sample_weight_g) > 0
            else _float(sample.abw_g)
        )
        last_abw = _float(sample.abw_last_g)
        interval = int(getattr(sample, 'sampling_interval_days', 0) or 0)
        if current_abw <= 0 or last_abw <= 0 or interval <= 0:
            return 0
        calculated = (current_abw - last_abw) / float(interval)
        # Batasi hanya untuk proyeksi; angka aktual pada record tetap disimpan
        # apa adanya agar penurunan ABW tidak disamarkan.
        return calculated if 0 < calculated <= 0.50 else 0

    # KPI ADG menampilkan rata-rata aktual, termasuk nilai negatif bila
    # terukur. Fungsi safe_actual_adg terpisah hanya dipakai untuk proyeksi.
    avg_adg_values = [
        _float(x.adg_weekly) for x in latest_samples
        if int(getattr(x, 'sampling_interval_days', 0) or 0) > 0
    ]
    avg_adg = sum(avg_adg_values) / len(avg_adg_values) if avg_adg_values else 0
    sr_pairs = [calculate_sr_metrics(x) for x in latest_samples]
    avg_sr_index_values = [index for index, _ in sr_pairs if index > 0]
    avg_sr_fcr_values = [fcr_sr for _, fcr_sr in sr_pairs if fcr_sr > 0]
    avg_sr_index = (
        sum(avg_sr_index_values) / len(avg_sr_index_values)
        if avg_sr_index_values else 0
    )
    avg_sr_fcr = (
        sum(avg_sr_fcr_values) / len(avg_sr_fcr_values)
        if avg_sr_fcr_values else 0
    )
    # Alias lama diarahkan ke SR Index agar komponen lama tetap kompatibel.
    avg_sr = avg_sr_index
    current_population = sum(int(x.population_index or x.population or 0) for x in latest_samples)
    # Size adalah jumlah ekor per kilogram. Gunakan ABW rata-rata sampling
    # terakhir per kolam agar konsisten dengan KPI ABW pada dashboard.
    current_size = (1000.0 / avg_abw) if avg_abw > 0 else 0

    # Target produksi berasal dari Master Siklus Budidaya, bukan hardcode.
    target_harvest_ton = _float(getattr(selected_cycle, 'target_biomass_ton', 25)) or 25.0
    target_doc = int(getattr(selected_cycle, 'target_doc', 120) or 120)
    target_size = _float(getattr(selected_cycle, 'target_size', 30)) or 30.0
    target_sr = _float(getattr(selected_cycle, 'target_sr_percent', 85)) or 85.0
    target_fcr = _float(getattr(selected_cycle, 'target_fcr', 1.20)) or 1.20
    target_adg = _float(getattr(selected_cycle, 'target_adg', 0.25)) or 0.25
    # Target populasi hidup tidak lagi diinput manual. Nilainya dihitung
    # otomatis dari total tebar pada sampling terakhir × target SR siklus.
    total_stocking = sum(int(getattr(x, 'stocking_count', 0) or 0) for x in latest_samples)
    target_population = round(total_stocking * target_sr / 100.0) if total_stocking > 0 else 0
    biomass_progress = min((estimated_biomass / 1000.0) / target_harvest_ton * 100.0, 100.0) if target_harvest_ton else 0

    # Proyeksi biomassa hingga target DOC menggunakan ADG aktual dan populasi FR
    # terbaru per kolam. Garis prediksi sengaja dipisahkan dari data aktual.
    latest_doc = max((int(x.doc or 0) for x in latest_samples), default=0)
    projection_docs = []
    if latest_samples and latest_doc:
        next_doc = latest_doc
        while next_doc < target_doc:
            projection_docs.append(next_doc)
            next_doc += 14
        if target_doc not in projection_docs:
            projection_docs.append(target_doc)

    biomass_projection = []
    target_abw_limit = (1000.0 / target_size) if target_size > 0 else 40.0
    target_abw_grams = target_abw_limit
    valid_adgs = [safe_actual_adg(x) for x in latest_samples]
    valid_adgs = sorted(x for x in valid_adgs if x > 0)
    fallback_adg = (
        valid_adgs[len(valid_adgs) // 2]
        if valid_adgs else min(max(target_adg, 0.0), 0.50)
    )

    for projection_doc in projection_docs:
        total_kg = 0.0
        for sample in latest_samples:
            current_abw = (
                _float(sample.sample_weight_g) / int(sample.sample_count)
                if int(sample.sample_count or 0) > 0 and _float(sample.sample_weight_g) > 0
                else _float(sample.abw_g)
            )
            adg = safe_actual_adg(sample) or fallback_adg
            population = int(sample.population_index or sample.population or 0)
            remaining = max(projection_doc - int(sample.doc or 0), 0)
            if current_abw > 0 and population > 0:
                projected_abw = current_abw + adg * remaining
                # Target size pada siklus menjadi batas panen. Ini mencegah
                # proyeksi terus tumbuh sampai 80 ton akibat ADG lama yang salah.
                projected_abw = min(projected_abw, target_abw_limit)
                total_kg += population * projected_abw / 1000.0
        biomass_projection.append({
            'label': f'DOC {projection_doc}',
            'doc': projection_doc,
            # Nilai disimpan sekali dan dipakai bersama oleh card, grafik,
            # tooltip, serta prediksi size (single source of truth).
            'biomass_ton': round(total_kg / 1000.0, 2),
        })

    target_doc_projection_ton = (
        biomass_projection[-1]['biomass_ton'] if biomass_projection else 0
    )

    # Size proyeksi pada target DOC dihitung dari total biomassa proyeksi
    # dibagi populasi hidup terbaru. Rumus: ABW = biomassa(kg)*1000/populasi,
    # lalu Size = 1000/ABW.
    projected_size_doc = 0
    projected_abw_doc = 0
    if biomass_projection and current_population > 0:
        projected_total_kg = _float(target_doc_projection_ton) * 1000.0
        projected_abw_doc = projected_total_kg * 1000.0 / current_population
        projected_size_doc = 1000.0 / projected_abw_doc if projected_abw_doc > 0 else 0

    # Estimasi tanggal target size menggunakan kondisi agregat kolam yang masih
    # aktif. Implementasi lama memakai tanggal TERLAMBAT dari setiap kolam; satu
    # kolam dengan ADG sangat rendah dapat menarik tanggal sampai berbulan-bulan
    # dan menghasilkan estimasi tidak representatif (misalnya April 2027).
    #
    # Metode baru:
    # 1. keluarkan kolam yang sudah panen total;
    # 2. proyeksikan ABW masing-masing sampel hingga hari ini;
    # 3. hitung ABW rata-rata tertimbang populasi Index;
    # 4. gunakan median ADG valid sebagai laju pertumbuhan yang tahan pencilan.
    active_projection_samples = [
        sample for sample in latest_samples
        if not harvest_map.get(sample.pond_id, {}).get('is_completed', False)
    ] or latest_samples
    target_abw = 1000.0 / target_size if target_size > 0 else 0
    weighted_abw_sum = 0.0
    population_weight_sum = 0.0
    size_adgs = []
    for sample in active_projection_samples:
        abw = _float(sample.abw_g)
        adg = safe_actual_adg(sample)
        if abw <= 0:
            continue
        elapsed_days = max((today - sample.date).days, 0) if sample.date else 0
        projected_today_abw = abw + (adg * elapsed_days if adg > 0 else 0)
        population_weight = _float(sample.population_index or sample.population or 0)
        if population_weight <= 0:
            population_weight = 1.0
        weighted_abw_sum += projected_today_abw * population_weight
        population_weight_sum += population_weight
        if adg > 0:
            size_adgs.append(adg)

    current_projection_abw = (
        weighted_abw_sum / population_weight_sum if population_weight_sum > 0 else avg_abw
    )
    size_adgs.sort()
    projection_adg = (
        size_adgs[len(size_adgs) // 2] if size_adgs else fallback_adg
    )
    estimated_size30_date = None
    estimated_size30_days = None
    if target_abw > 0 and current_projection_abw > 0:
        if current_projection_abw >= target_abw:
            estimated_size30_days = 0
            estimated_size30_date = today
        elif projection_adg > 0:
            estimated_size30_days = math.ceil((target_abw - current_projection_abw) / projection_adg)
            estimated_size30_date = today + timedelta(days=max(estimated_size30_days, 0))

    target_doc_date = None
    if selected_cycle and getattr(selected_cycle, 'start_date', None):
        target_doc_date = selected_cycle.start_date + timedelta(days=max(target_doc - 1, 0))
    size_target_after_target_doc = bool(
        estimated_size30_date and target_doc_date and estimated_size30_date > target_doc_date
    )

    # ---------------------------------------------------------------
    # Analisis pakan dari P/H pada menu Cek Anco.
    # Satu tanggal dijumlahkan untuk seluruh kolam, sedangkan data per kolam
    # tetap disediakan agar ketimpangan pemberian pakan mudah dipantau.
    # ---------------------------------------------------------------
    feed_anco_qs = cycle_qs(AncoCheck.objects.all()).select_related('pond')
    feed_daily_rows = list(
        feed_anco_qs.values('date').annotate(
            total_kg=Sum('daily_feed_kg'),
            avg_kg=Avg('daily_feed_kg'),
            pond_count=Count('pond', distinct=True),
        ).order_by('date')
    )

    cumulative_feed = 0.0
    feeding_history = []
    previous_total = None
    for row in feed_daily_rows:
        total_kg = _float(row['total_kg'])
        cumulative_feed += total_kg
        change_kg = total_kg - previous_total if previous_total is not None else 0.0
        change_pct = (change_kg / previous_total * 100.0) if previous_total else 0.0
        feeding_history.append({
            'date': row['date'].isoformat(),
            'label': row['date'].strftime('%d %b'),
            'total_kg': round(total_kg, 2),
            'average_kg': round(_float(row['avg_kg']), 2),
            'cumulative_kg': round(cumulative_feed, 2),
            'pond_count': int(row['pond_count'] or 0),
            'change_kg': round(change_kg, 2),
            'change_pct': round(change_pct, 2),
        })
        previous_total = total_kg

    # Batasi grafik utama agar tetap terbaca, tetapi KPI kumulatif memakai
    # seluruh histori pada siklus terpilih.
    feeding_chart_history = feeding_history[-30:]
    feed_today_total = feeding_history[-1]['total_kg'] if feeding_history else 0
    feed_previous_total = feeding_history[-2]['total_kg'] if len(feeding_history) > 1 else 0
    feed_change_kg = feed_today_total - feed_previous_total if len(feeding_history) > 1 else 0
    feed_change_pct = (feed_change_kg / feed_previous_total * 100.0) if feed_previous_total else 0
    feed_daily_average = cumulative_feed / len(feeding_history) if feeding_history else 0

    latest_feed_date = feed_daily_rows[-1]['date'] if feed_daily_rows else None
    feed_by_pond_rows = list(
        feed_anco_qs.values('pond_id', 'pond__name').annotate(
            total_kg=Sum('daily_feed_kg'),
            avg_kg=Avg('daily_feed_kg'),
            record_count=Count('id'),
        ).order_by('-total_kg', 'pond__name')
    )
    feeding_by_pond = [{
        'pond': row['pond__name'],
        'total_kg': round(_float(row['total_kg']), 2),
        'average_kg': round(_float(row['avg_kg']), 2),
        'days': int(row['record_count'] or 0),
    } for row in feed_by_pond_rows]

    latest_feed_rows = []
    if latest_feed_date:
        latest_feed_rows = list(
            feed_anco_qs.filter(date=latest_feed_date)
            .values('pond__name', 'doc', 'daily_feed_kg', 'appetite_status', 'notes')
            .order_by('pond__name')
        )

    # Gabungkan pakan harian dengan sampling pada tanggal yang sama untuk
    # grafik korelasi. Nilai sampling diagregasi per tanggal sebagaimana grafik
    # produksi sehingga skala tetap konsisten.
    sample_metric_by_date = {item['date']: item for item in biomass_history}
    feeding_performance = []
    for item in feeding_chart_history:
        sample = sample_metric_by_date.get(item['date'])
        feeding_performance.append({
            **item,
            'biomass_ton': sample.get('biomass_ton', 0) if sample else 0,
            'adg': sample.get('adg', 0) if sample else 0,
            'fcr': sample.get('fcr', 0) if sample else 0,
        })

    context = {
        'ponds': ponds,
        'selected_cycle': selected_cycle,
        'biomass_history': biomass_history,
        'biomass_projection': biomass_projection,
        'doc120_projection_ton': target_doc_projection_ton,
        'target_doc': target_doc,
        'target_size': target_size,
        'target_abw_grams': target_abw_grams,
        'target_sr': target_sr,
        'target_fcr': target_fcr,
        'target_adg': target_adg,
        'target_population': target_population,
        'target_harvest_ton': target_harvest_ton,
        'biomass_progress': biomass_progress,
        'avg_adg': avg_adg,
        'avg_sr': avg_sr,
        'avg_sr_index': avg_sr_index,
        'avg_sr_fcr': avg_sr_fcr,
        'sr_index_has_invalid': sr_index_has_invalid,
        'sr_fcr_has_invalid': sr_fcr_has_invalid,
        'current_population': current_population,
        'current_size': current_size,
        'projected_size_doc': projected_size_doc,
        'projected_abw_doc': projected_abw_doc,
        'estimated_size30_date': estimated_size30_date,
        'estimated_size30_days': estimated_size30_days,
        'size_target_after_target_doc': size_target_after_target_doc,
        'target_doc_date': target_doc_date,
        'total_real_harvest_kg': total_real_harvest_kg,
        'total_partial_harvest_kg': total_partial_harvest_kg,
        'total_final_harvest_kg': total_final_harvest_kg,
        'total_harvest_transactions': total_harvest_transactions,
        'total_partial_transactions': total_partial_transactions,
        'harvested_pond_count': harvested_pond_count,
        'feed_today': feed_value,
        'feed_date': feed_date,
        'feed_source': feed_source,
        'feed_is_today': feed_is_today,
        'avg_abw': avg_abw,
        'avg_fcr': avg_fcr,
        'estimated_biomass': estimated_biomass,
        'dead_7d': dead_7d,
        'anco_alerts': anco_alerts,
        'active_stocking': active_stocking,
        'stocking_source': stocking_source,
        'latest_samples': latest_samples[:8],
        'pond_cards': pond_cards,
        'feeding_history': feeding_chart_history,
        'feeding_performance': feeding_performance,
        'feeding_by_pond': feeding_by_pond,
        'latest_feed_rows': latest_feed_rows,
        'latest_feed_date': latest_feed_date,
        'feed_cycle_total': cumulative_feed,
        'feed_daily_average': feed_daily_average,
        'feed_latest_total': feed_today_total,
        'feed_previous_total': feed_previous_total,
        'feed_change_kg': feed_change_kg,
        'feed_change_pct': feed_change_pct,
        'ollama_health': ollama_health(),
    }
    return render(request, 'operations/production_dashboard.html', context)


# ---------------------------------------------------------------------
# Existing Parameter Harian module, retained for compatibility.
# ---------------------------------------------------------------------
def _parameter_queryset(request):
    date_from, date_to = get_date_range(request)
    items = DailyParameter.objects.select_related('pond', 'technician').order_by('-date')
    items = filter_selected_cycle(request, items)
    items = filter_by_date_range(items, 'date', date_from, date_to)
    pond = request.GET.get('pond') or ''
    if pond:
        items = items.filter(pond_id=pond)
    return items, date_from, date_to


def _parameter_rows(items):
    rows = []
    for i in items:
        rows.append([
            i.date.strftime('%d/%m/%Y'), i.pond.name, i.doc,
            i.feed_code, i.water_in_cm, i.weather,
            i.water_level_morning_cm or i.water_level_cm, i.water_level_evening_cm or i.water_level_cm,
            i.temperature, i.ph_morning, i.ph_evening, i.do_morning, i.do_night,
            i.salinity, i.alkalinity,
            i.transparency_morning or i.transparency, i.transparency_evening or i.transparency,
            i.feed_kg, i.mortality,
            i.water_color_morning or i.water_color, i.water_color_evening or i.water_color,
            i.technician.username if i.technician else '-', i.ai_recommendation,
        ])
    return rows




@login_required
@permission_required('operations.parameter_dashboard')
def parameter_dashboard(request):
    items, date_from, date_to = _parameter_queryset(request)
    today = timezone.localdate()
    latest_qs = filter_selected_cycle(
        request,
        DailyParameter.objects.select_related('pond').order_by('pond_id', '-date', '-id'),
    )
    latest_map = {}
    for obj in latest_qs:
        if obj.pond_id not in latest_map:
            latest_map[obj.pond_id] = obj
    latest_items = list(latest_map.values())
    ponds = Pond.objects.all().order_by('name')
    input_today = filter_selected_cycle(
        request, DailyParameter.objects.filter(date=today)
    ).values('pond_id').distinct().count()
    total_ponds = ponds.count()
    not_input_count = max(total_ponds - input_today, 0)
    avg = items.aggregate(
        ph_pagi=Avg('ph_morning'), ph_sore=Avg('ph_evening'),
        do_pagi=Avg('do_morning'), do_malam=Avg('do_night'),
        salinity=Avg('salinity'), transparency=Avg('transparency_morning'),
        feed=Sum('feed_kg'), water_in=Sum('water_in_cm'), mortality=Sum('mortality')
    )
    weather_rows = items.values('weather').annotate(total=Count('id')).order_by('-total')[:5]
    risk_cards = []
    for obj in latest_items[:12]:
        status, reason = _parameter_risk(obj)
        risk_cards.append({'obj': obj, 'status': status, 'reason': reason})
    context = {
        'items': items[:20], 'ponds': ponds, 'date_from': date_from, 'date_to': date_to,
        'input_today': input_today, 'total_ponds': total_ponds, 'not_input_count': not_input_count,
        'avg': avg, 'weather_rows': weather_rows, 'risk_cards': risk_cards,
        'salinity_min_ppt': getattr(settings, 'PARAMETER_SALINITY_MIN_PPT', '10'),
        'salinity_max_ppt': getattr(settings, 'PARAMETER_SALINITY_MAX_PPT', '35'),
    }
    return render(request, 'operations/parameter_dashboard.html', context)


@login_required
@permission_required('operations.parameters')
def parameters(request):
    items, date_from, date_to = _parameter_queryset(request)
    page_obj = paginate_queryset(request, items, per_page=10)
    return render(request, 'operations/parameters.html', {'items': page_obj, 'page_obj': page_obj, 'date_from': date_from, 'date_to': date_to, 'ponds': Pond.objects.all(), 'cycle_is_locked': bool(get_selected_cycle(request) and not get_selected_cycle(request).is_open)})


@login_required
@permission_required('operations.parameters')
def export_parameters_excel(request):
    items, date_from, date_to = _parameter_queryset(request)
    return export_excel(
        'laporan_parameter_harian', 'Laporan Parameter Harian', f'Periode: {format_date_range(date_from, date_to)}',
        ['Tanggal', 'Kolam', 'DOC', 'Kode Pakan', 'Air Masuk Cm', 'Cuaca', 'Tinggi Air Pagi', 'Tinggi Air Sore', 'Suhu', 'pH Pagi', 'pH Sore', 'DO Pagi', 'DO Malam', 'Salinitas', 'Alkalinitas', 'Kecerahan Pagi', 'Kecerahan Sore', 'Pakan Kg', 'Kematian', 'Warna Air Pagi', 'Warna Air Sore', 'Teknisi', 'Rekomendasi AI'],
        _parameter_rows(items),
    )


@login_required
@permission_required('operations.parameters')
def export_parameters_pdf(request):
    items, date_from, date_to = _parameter_queryset(request)
    rows = _parameter_rows(items)
    short_rows = [[r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], r[10], r[12], r[13], r[15], r[16], r[17], r[21], (r[22] or '')[:80]] for r in rows]
    return export_pdf(
        'laporan_parameter_harian', 'Laporan Parameter Harian', f'Periode: {format_date_range(date_from, date_to)}',
        ['Tanggal', 'Kolam', 'DOC', 'Kode', 'Air Masuk', 'Cuaca', 'Tinggi Pagi', 'Tinggi Sore', 'pH Sore', 'DO Malam', 'Salinitas', 'Kecerahan Pagi', 'Kecerahan Sore', 'Pakan', 'Teknisi', 'AI'], short_rows,
    )


@login_required
@permission_required('operations.parameters')
def add_parameter(request):
    ponds = Pond.objects.all()
    if request.method == 'POST':
        payload, errors = _parameter_payload(request)
        if errors:
            for msg in errors.values():
                messages.error(request, msg)
            return render(request, 'operations/parameter_form.html', {
                'ponds': ponds, 'weather_choices': DailyParameter.WEATHER_CHOICES, 'obj': payload, 'errors': errors, 'mode': 'add'
            })
        obj = DailyParameter.objects.create(
            cycle=get_selected_cycle(request, required=True),
            pond_id=payload['pond_id'], technician=request.user, date=payload['date'],
            doc=payload['doc'], feed_code=payload['feed_code'], water_in_cm=payload['water_in_cm'], weather=payload['weather'],
            water_level_cm=payload['water_level_cm'],
            water_level_morning_cm=payload['water_level_morning_cm'],
            water_level_evening_cm=payload['water_level_evening_cm'],
            temperature=payload['temperature'], ph_morning=payload['ph_morning'],
            ph_evening=payload['ph_evening'], do_morning=payload['do_morning'],
            do_night=payload['do_night'], salinity=payload['salinity'],
            alkalinity=payload['alkalinity'], transparency=payload['transparency'],
            transparency_morning=payload['transparency_morning'],
            transparency_evening=payload['transparency_evening'],
            feed_kg=payload['feed_kg'], mortality=payload['mortality'],
            water_color=payload['water_color'],
            water_color_morning=payload['water_color_morning'],
            water_color_evening=payload['water_color_evening'],
            notes=payload['notes']
        )
        if 'analyse' in request.POST:
            obj.ai_recommendation = ask_ollama(_parameter_ai_prompt(obj)); obj.save()
        messages.success(request, 'Parameter harian berhasil disimpan.')
        return redirect('operations:parameters')
    return render(request, 'operations/parameter_form.html', {'ponds': ponds, 'weather_choices': DailyParameter.WEATHER_CHOICES, 'mode': 'add'})


# ---------------------------------------------------------------------
# Operational Core Modules requested for Smart Shrimp Farm.
# ---------------------------------------------------------------------
def _daily_rows(items):
    return [[i.date.strftime('%d/%m/%Y'), i.pond.name, i.doc, i.feed_code, i.daily_feed_kg, i.water_in_cm or '-', i.weather, i.treatment[:80], i.technician.username if i.technician else '-'] for i in items]


@login_required
@permission_required('operations.daily_records')
def daily_records(request):
    items = DailyPondRecord.objects.select_related('pond', 'technician').order_by('-date')
    items, date_from, date_to, pond = _apply_common_filters(request, items)
    total_feed = items.aggregate(s=Sum('daily_feed_kg'))['s'] or 0
    page_obj = paginate_queryset(request, items, per_page=10)
    return render(request, 'operations/daily_records.html', {'items': page_obj, 'page_obj': page_obj, 'date_from': date_from, 'date_to': date_to, 'ponds': Pond.objects.all(), 'total_feed': total_feed})


@login_required
@permission_required('operations.daily_records')
def add_daily_record(request):
    ponds = Pond.objects.all().order_by('name')
    if request.method == 'POST':
        payload, errors = _daily_record_payload(request)
        if errors:
            for msg in errors.values():
                messages.error(request, msg)
            return render(request, 'operations/daily_record_form.html', {
                'ponds': ponds, 'weather_choices': DailyPondRecord.WEATHER_CHOICES, 'obj': payload, 'errors': errors
            })
        DailyPondRecord.objects.update_or_create(
            cycle=get_selected_cycle(request, required=True), pond_id=payload['pond_id'], date=payload['date'],
            defaults={
                'technician': request.user,
                'doc': payload['doc'],
                'feed_code': payload['feed_code'],
                'daily_feed_kg': payload['daily_feed_kg'],
                'water_in_cm': payload['water_in_cm'],
                'weather': payload['weather'],
                'treatment': payload['treatment'],
                'notes': payload['notes'],
            }
        )
        messages.success(request, 'Data harian kolam berhasil disimpan.')
        return redirect('operations:daily_records')
    return render(request, 'operations/daily_record_form.html', {'ponds': ponds, 'weather_choices': DailyPondRecord.WEATHER_CHOICES})


@login_required
@permission_required('operations.daily_records')
def export_daily_records_excel(request):
    items = DailyPondRecord.objects.select_related('pond', 'technician').order_by('-date')
    items, date_from, date_to, pond = _apply_common_filters(request, items)
    return export_excel('laporan_data_harian_kolam', 'Laporan Data Harian Kolam', f'Periode: {format_date_range(date_from, date_to)}', ['Tanggal','Kolam','DOC','Kode Pakan','Pakan Kg','Air Masuk','Cuaca','Treatment','Teknisi'], _daily_rows(items))


@login_required
@permission_required('operations.daily_records')
def export_daily_records_pdf(request):
    items = DailyPondRecord.objects.select_related('pond', 'technician').order_by('-date')
    items, date_from, date_to, pond = _apply_common_filters(request, items)
    rows = _daily_rows(items)
    return export_pdf(
        'laporan_data_harian_kolam', 'Laporan Data Harian Kolam',
        f'Periode: {format_date_range(date_from, date_to)}',
        ['Tanggal', 'Kolam', 'DOC', 'Kode Pakan', 'Pakan (Kg)', 'Air Masuk', 'Cuaca', 'Treatment', 'Teknisi'],
        rows,
    )


@login_required
@permission_required('operations.anco')
def anco_checks(request):
    items = AncoCheck.objects.select_related('pond','technician').order_by('-date')
    items, date_from, date_to, pond = _apply_common_filters(request, items)
    alerts = items.filter(appetite_status__in=['Nafsu makan turun','Ada sisa pakan']).count()
    page_obj = paginate_queryset(request, items, per_page=10)
    return render(request, 'operations/anco_checks.html', {'items': page_obj, 'page_obj': page_obj, 'date_from': date_from, 'date_to': date_to, 'ponds': Pond.objects.all(), 'alerts': alerts})


@login_required
@permission_required('operations.anco')
def add_anco_check(request):
    ponds = Pond.objects.all().order_by('name')
    if request.method == 'POST':
        payload, errors = _anco_payload(request)
        if errors:
            for msg in errors.values():
                messages.error(request, msg)
            return render(request, 'operations/anco_form.html', {
                'ponds': ponds, 'status_choices': AncoCheck.STATUS_CHOICES,
                'weather_choices': DailyPondRecord.WEATHER_CHOICES, 'obj': payload, 'errors': errors, 'mode': 'add'
            })
        cycle = get_selected_cycle(request, required=True)
        defaults = {
            'technician': request.user,
            'doc': payload['doc'],
            'feed_code': payload['feed_code'],
            'daily_feed_kg': payload['daily_feed_kg'],
            'water_in_cm': payload['water_in_cm'],
            'weather': payload['weather'],
            'treatment': payload['treatment'],
            'anco1_morning': payload['anco1_morning'],
            'anco2_morning': payload['anco2_morning'],
            'anco1_noon': payload['anco1_noon'],
            'anco2_noon': payload['anco2_noon'],
            'anco1_evening': payload['anco1_evening'],
            'anco2_evening': payload['anco2_evening'],
            'notes': payload['notes'],
        }

        # Kompatibilitas data lama: sebelum fitur siklus, data unik hanya
        # berdasarkan kolam dan tanggal. Jika data lama belum mempunyai
        # siklus, gunakan kembali record tersebut dan kaitkan ke siklus aktif.
        obj = AncoCheck.objects.filter(
            cycle=cycle, pond_id=payload['pond_id'], date=payload['date']
        ).first()
        if obj is None:
            obj = AncoCheck.objects.filter(
                cycle__isnull=True, pond_id=payload['pond_id'], date=payload['date']
            ).order_by('pk').first()

        created = obj is None
        if created:
            obj = AncoCheck(
                cycle=cycle, pond_id=payload['pond_id'], date=payload['date']
            )
        else:
            obj.cycle = cycle

        for field, value in defaults.items():
            setattr(obj, field, value)
        obj.save()

        if created:
            messages.success(request, 'Cek anco harian berhasil ditambahkan.')
        else:
            messages.success(request, 'Data Cek Anco pada kolam dan tanggal tersebut sudah ada, sehingga diperbarui tanpa membuat data duplikat.')
        return redirect('operations:anco_checks')
    return render(request, 'operations/anco_form.html', {
        'ponds': ponds, 'status_choices': AncoCheck.STATUS_CHOICES, 'weather_choices': DailyPondRecord.WEATHER_CHOICES, 'mode': 'add'
    })


@login_required
@permission_required('operations.anco')
def export_anco_excel(request):
    items = AncoCheck.objects.select_related('pond','technician').order_by('-date')
    items, date_from, date_to, pond = _apply_common_filters(request, items)
    rows = [[
        i.date.strftime('%d/%m/%Y'), i.pond.name, i.feed_code, i.doc, i.daily_feed_kg,
        i.anco1_morning, i.anco2_morning, i.anco1_noon, i.anco2_noon, i.anco1_evening, i.anco2_evening,
        i.water_in_cm, i.weather, i.treatment, i.appetite_status, i.recommendation
    ] for i in items]
    return export_excel(
        'laporan_cek_anco', 'Laporan Cek Anco Harian', f'Periode: {format_date_range(date_from, date_to)}',
        ['Tanggal','Kolam','Kode Pakan','DOC','P/H','A1 Pagi','A2 Pagi','A1 Siang','A2 Siang','A1 Sore','A2 Sore','Air Masuk Cm','Cuaca','Treatment','Status','Rekomendasi'], rows
    )


@login_required
@permission_required('operations.anco')
def export_anco_pdf(request):
    items = AncoCheck.objects.select_related('pond', 'technician').order_by('-date', 'pond__name')
    items, date_from, date_to, pond = _apply_common_filters(request, items)
    rows = []
    alert_count = 0
    for i in items:
        if i.appetite_status in ['Nafsu makan turun', 'Ada sisa pakan']:
            alert_count += 1
        anco_summary = (
            f'Pagi A1:{i.anco1_morning} A2:{i.anco2_morning}\n'
            f'Siang A1:{i.anco1_noon} A2:{i.anco2_noon}\n'
            f'Sore A1:{i.anco1_evening} A2:{i.anco2_evening}'
        )
        rows.append([
            i.date.strftime('%d/%m/%Y'), i.pond.name, i.feed_code or '-', i.doc,
            angka(i.daily_feed_kg, 2), anco_summary,
            f'{angka(i.water_in_cm, 2)} cm' if i.water_in_cm is not None else '-',
            i.weather or '-', i.treatment or '-', i.appetite_status or '-', i.recommendation or '-'
        ])
    total_rows = [['', '', '', '', '', '', '', '', 'Ringkasan', f'{len(rows)} cek', f'{alert_count} alert nafsu makan']]
    return export_pdf(
        'laporan_cek_anco_harian', 'Laporan Cek Anco Harian',
        f'Periode: {format_date_range(date_from, date_to)}',
        ['Tanggal', 'Kolam', 'Kode', 'DOC', 'P/H', 'Cek Anco Pagi/Siang/Sore', 'Air Masuk', 'Cuaca', 'Treatment', 'Status', 'Rekomendasi'],
        rows, total_rows,
    )


def _sampling_rows(items):
    return [[
        i.date.strftime('%d/%m/%Y'), i.pond.name, i.doc,
        i.sample_weight_g, i.sample_count,
        i.abw_last_g, i.abw_g, i.abw_target_g, i.target_size, i.size,
        i.adg_weekly_target, (i.adg_weekly if i.sampling_interval_days else '-'), i.adg_cumulative,
        i.estimated_sr, i.sr_index_percent,
        i.biomass_kg, i.biomass_index_kg, i.fcr,
        i.population, i.population_index,
        i.cumulative_feed_kg, i.stocking_count, i.daily_feed_kg, i.fr_percent, i.index_score,
        i.harvest_estimation, i.notes
    ] for i in items]


@login_required
@permission_required('operations.sampling')
def sampling_records(request):
    items = SamplingRecord.objects.select_related('pond').order_by('-date', 'pk')
    items, date_from, date_to, pond = _apply_common_filters(request, items)
    # Pertahankan formula ABW kondisi terkini: rata-rata satu sampling
    # terbaru dari setiap kolam. Jangan merata-ratakan seluruh histori.
    latest_samples_by_pond = []
    for pond_id in items.values_list('pond_id', flat=True).distinct():
        # Tentukan tanggal sampling paling baru untuk kolam tersebut, lalu
        # gunakan record kanonik (PK paling kecil) bila pernah terbentuk
        # duplikat pada kolam+tanggal yang sama. Tabel juga diurutkan dengan
        # aturan yang sama sehingga nilai kartu selalu sama dengan baris yang
        # ditampilkan kepada pengguna.
        pond_items = items.filter(pond_id=pond_id)
        latest_date = pond_items.order_by('-date').values_list('date', flat=True).first()
        latest_sample = (
            pond_items.filter(date=latest_date).order_by('pk').first()
            if latest_date else None
        )
        if latest_sample is not None:
            latest_samples_by_pond.append(latest_sample)

    avg_abw = (
        sum((Decimal(str(sample.abw_g or 0)) for sample in latest_samples_by_pond), Decimal('0'))
        / Decimal(len(latest_samples_by_pond))
        if latest_samples_by_pond else Decimal('0')
    )
    # FCR pada kartu harus dihitung dari SATU BATCH/TANGGAL sampling
    # terakhir yang sama, sesuai tabel Excel. Jangan mencampur tanggal
    # sampling terakhir yang berbeda antar-kolam karena hasil rata-ratanya
    # dapat berubah (misalnya menjadi 1,12, padahal batch 12/07/2026 = 1,09).
    latest_batch_date = items.order_by('-date').values_list('date', flat=True).first()
    selected_cycle = get_selected_cycle(request)
    latest_batch_samples = []
    if latest_batch_date:
        latest_batch = items.filter(date=latest_batch_date)
        for pond_id in latest_batch.values_list('pond_id', flat=True).distinct():
            pond_batch = latest_batch.filter(pond_id=pond_id)
            sample = None
            if selected_cycle is not None:
                sample = pond_batch.filter(cycle=selected_cycle).order_by('pk').first()
            if sample is None:
                sample = pond_batch.order_by('pk').first()
            if sample is not None:
                latest_batch_samples.append(sample)

    # Hitung FCR kartu dari batch sampling terakhir dengan rumus yang sama
    # seperti Excel: FCR = Pakan Kumulatif / Biomassa Index.
    latest_fcr_values = []
    for sample in latest_batch_samples:
        feed = Decimal(str(sample.cumulative_feed_kg or 0))
        biomass_index = Decimal(str(sample.biomass_index_kg or 0))
        if feed > 0 and biomass_index > 0:
            latest_fcr_values.append(feed / biomass_index)
        elif sample.fcr is not None and Decimal(str(sample.fcr or 0)) > 0:
            # Fallback untuk record lama yang belum memiliki Biomassa Index.
            latest_fcr_values.append(Decimal(str(sample.fcr)))

    avg_fcr = (
        sum(latest_fcr_values, Decimal('0')) / Decimal(len(latest_fcr_values))
        if latest_fcr_values else Decimal('0')
    )

    # ADG pada kartu wajib sama dengan kolom ADG Weekly -> Actual pada
    # baris sampling terbaru tiap kolam. Jangan memakai ADG Accum, target,
    # selisih ABW yang dihitung ulang, maupun seluruh histori sampling.
    latest_adg_actual_values = [
        Decimal(str(sample.adg_weekly))
        for sample in latest_samples_by_pond
        if int(getattr(sample, 'sampling_interval_days', 0) or 0) > 0
    ]
    avg_adg = (
        sum(latest_adg_actual_values, Decimal('0'))
        / Decimal(len(latest_adg_actual_values))
        if latest_adg_actual_values else Decimal('0')
    )
    # Kartu Biomassa FR mengikuti satu BATCH sampling terakhir, bukan
    # sampling terakhir masing-masing kolam yang tanggalnya dapat berbeda.
    # Contoh: jika batch terbaru adalah 12/07/2026, jumlahkan Biomassa FR
    # K1, K2, K3, K5, K6, dan K7 hanya pada tanggal tersebut.
    #
    # Saat masih ada record legacy (cycle=NULL), prioritaskan record yang
    # sudah terikat ke siklus terpilih. Jika terdapat duplikat dalam batch
    # yang sama, gunakan PK terkecil agar konsisten dengan urutan tabel
    # (.order_by('-date', 'pk')).
    biomass = sum(
        (Decimal(str(sample.biomass_kg or 0)) for sample in latest_batch_samples),
        Decimal('0'),
    )

    page_obj = paginate_queryset(request, items, per_page=10)
    # CC pada daftar sampling dihitung dari biomassa masing-masing metode
    # dibagi luas kolam. Nilai ini hanya atribut runtime dan tidak memerlukan
    # perubahan model atau migration.
    for sample in page_obj.object_list:
        pond_area = Decimal(str(sample.pond.area_m2 or 0))
        biomass_fr = Decimal(str(sample.biomass_kg or 0))
        biomass_index = Decimal(str(sample.biomass_index_kg or 0))
        sample.cc_fr = (biomass_fr / pond_area).quantize(Decimal('0.01')) if pond_area > 0 else Decimal('0')
        sample.cc_index = (biomass_index / pond_area).quantize(Decimal('0.01')) if pond_area > 0 else Decimal('0')
        sample.sr_fr_valid = sample.sr_fr_is_valid
        sample.sr_index_valid = sample.sr_index_is_valid

    return render(request, 'operations/sampling_records.html', {
        'items': page_obj, 'page_obj': page_obj, 'date_from': date_from, 'date_to': date_to, 'ponds': Pond.objects.all(),
        'avg_abw': avg_abw, 'avg_fcr': avg_fcr, 'avg_adg': avg_adg, 'avg_adg_count': len(latest_adg_actual_values), 'biomass': biomass
    })


@login_required
@permission_required('operations.sampling')
def add_sampling_record(request):
    ponds = Pond.objects.all().order_by('name')
    if request.method == 'POST':
        payload, errors = _sampling_payload(request)
        if errors:
            for msg in errors.values():
                messages.error(request, msg)
            return render(request, 'operations/sampling_form.html', {
                'ponds': ponds,
                'today': timezone.localdate(),
                'pond_meta': _sampling_pond_meta(get_selected_cycle(request)),
                'errors': errors,
            })
        SamplingRecord.objects.create(
            cycle=get_selected_cycle(request, required=True),
            pond_id=payload['pond_id'],
            date=payload['date'],
            doc=payload['doc'],
            sample_weight_g=payload['sample_weight_g'],
            sample_count=payload['sample_count'],
            adg_weekly_target=payload['adg_weekly_target'],
            cumulative_feed_kg=payload['cumulative_feed_kg'],
            stocking_count=payload['stocking_count'],
            daily_feed_kg=payload['daily_feed_kg'],
            fr_percent=payload['fr_percent'],
            population_index=payload['population_index'],
            index_score=payload['index_score'],
            harvest_estimation=payload['harvest_estimation'],
            notes=payload['notes'],
        )
        messages.success(request, 'Data sampling berhasil disimpan. Semua parameter turunan dari format Excel dihitung otomatis oleh sistem.')
        return redirect('operations:sampling_records')
    return render(request, 'operations/sampling_form.html', {
        'ponds': ponds,
        'today': timezone.localdate(),
        'pond_meta': _sampling_pond_meta(get_selected_cycle(request)),
    })


@login_required
@permission_required('operations.sampling')
def export_sampling_excel(request):
    items = SamplingRecord.objects.select_related('pond').order_by('-date', 'pk')
    items, date_from, date_to, pond = _apply_common_filters(request, items)
    headers = ['Tanggal','Kolam','DOC','SHRIMP Berat (gr)','SHRIMP Jumlah (ekor)','ABW Last','ABW Today','ABW Target','Target Size','Size','ADG Target','ADG Actual','ADG Accum','SR% FR','SR% Index','Biomassa FR','Biomassa Index','FCR','Populasi FR','Populasi Index','Pakan Kumulatif','Tebar','F/D','FR','Index','Estimasi Panen','Catatan']
    return export_excel('laporan_sampling', 'Laporan Sampling Pertumbuhan', f'Periode: {format_date_range(date_from, date_to)}', headers, _sampling_rows(items))


@login_required
@permission_required('operations.sampling')
def export_sampling_pdf(request):
    items = SamplingRecord.objects.select_related('pond').order_by('-date', 'pk')
    items, date_from, date_to, pond = _apply_common_filters(request, items)
    return export_pdf('laporan_sampling', 'Laporan Sampling Pertumbuhan', f'Periode: {format_date_range(date_from, date_to)}', ['Tanggal','Kolam','DOC','ABW','Size','ADG','SR FR','Biomassa','FCR','Estimasi'], [[r[0],r[1],r[2],r[6],r[9],r[11],r[13],r[15],r[17],r[25]] for r in _sampling_rows(items)])


def _siphon_rows(items):
    return [[i.date.strftime('%d/%m/%Y'), i.pond.name, i.doc, i.dead_count, i.live_count, i.daily_total, i.accumulated_total, i.health_indicator, i.notes] for i in items]


@login_required
@permission_required('operations.siphon')
def siphon_records(request):
    items = SiphonRecord.objects.select_related('pond','technician').order_by('-date')
    items, date_from, date_to, pond = _apply_common_filters(request, items)
    dead_total = items.aggregate(s=Sum('dead_count'))['s'] or 0
    daily_total = items.aggregate(s=Sum('daily_total'))['s'] or 0
    risk_count = items.filter(health_indicator__icontains='Risiko').count()
    page_obj = paginate_queryset(request, items, per_page=10)
    return render(request, 'operations/siphon_records.html', {'items': page_obj, 'page_obj': page_obj, 'date_from': date_from, 'date_to': date_to, 'ponds': Pond.objects.all(), 'dead_total': dead_total, 'daily_total': daily_total, 'risk_count': risk_count})


@login_required
@permission_required('operations.siphon')
def add_siphon_record(request):
    ponds = Pond.objects.all().order_by('name')
    if request.method == 'POST':
        payload, errors = _siphon_payload(request)
        if errors:
            for msg in errors.values():
                messages.error(request, msg)
            return render(request, 'operations/siphon_form.html', {
                'ponds': ponds, 'obj': payload, 'errors': errors
            })
        cycle = get_selected_cycle(request, required=True)
        SiphonRecord.objects.update_or_create(
            cycle=cycle, pond_id=payload['pond_id'], date=payload['date'],
            defaults={
                'technician': request.user,
                'doc': payload['doc'],
                'dead_count': payload['dead_count'],
                'live_count': payload['live_count'],
                'notes': payload['notes'],
            }
        )
        messages.success(request, 'Data siphon berhasil disimpan dan indikator kesehatan diperbarui.')
        return redirect('operations:siphon_records')
    return render(request, 'operations/siphon_form.html', {'ponds': ponds})


@login_required
@permission_required('operations.siphon')
def export_siphon_excel(request):
    items = SiphonRecord.objects.select_related('pond','technician').order_by('-date')
    items, date_from, date_to, pond = _apply_common_filters(request, items)
    return export_excel('laporan_siphon', 'Laporan Siphon dan Mortalitas', f'Periode: {format_date_range(date_from, date_to)}', ['Tanggal','Kolam','DOC','Mati','Hidup','Jumlah Harian','Akumulasi','Indikator','Catatan'], _siphon_rows(items))


@login_required
@permission_required('operations.siphon')
def export_siphon_pdf(request):
    items = SiphonRecord.objects.select_related('pond','technician').order_by('-date')
    items, date_from, date_to, pond = _apply_common_filters(request, items)
    return export_pdf('laporan_siphon', 'Laporan Siphon dan Mortalitas', f'Periode: {format_date_range(date_from, date_to)}', ['Tanggal','Kolam','DOC','Mati','Hidup','Total','Akumulasi','Indikator'], [r[:8] for r in _siphon_rows(items)])


# ---------------------------------------------------------------------
# Harvest module.
# ---------------------------------------------------------------------
def _harvest_queryset(request):
    date_from, date_to = get_date_range(request)
    items = Harvest.objects.select_related('pond').order_by('-date')
    items = filter_by_date_range(items, 'date', date_from, date_to)
    pond = request.GET.get('pond') or ''
    if pond:
        items = items.filter(pond_id=pond)
    return items, date_from, date_to


def _harvest_rows(items):
    rows = []
    for i in items:
        rows.append([i.date.strftime('%d/%m/%Y'), i.pond.name, i.harvest_type, i.size_text, float(i.total_kg), i.notes])
    return rows


@login_required
@permission_required('operations.harvests')
def harvests(request):
    items, date_from, date_to = _harvest_queryset(request)
    total_kg = items.aggregate(s=Sum('total_kg'))['s'] or 0
    page_obj = paginate_queryset(request, items, per_page=10)
    return render(request, 'operations/harvests.html', {'items': page_obj, 'page_obj': page_obj, 'date_from': date_from, 'date_to': date_to, 'ponds': Pond.objects.all(), 'total_kg': total_kg})


@login_required
@permission_required('operations.harvests')
def export_harvests_excel(request):
    items, date_from, date_to = _harvest_queryset(request)
    rows = _harvest_rows(items)
    total_kg = items.aggregate(s=Sum('total_kg'))['s'] or 0
    return export_excel('laporan_panen', 'Laporan Panen', f'Periode: {format_date_range(date_from, date_to)}', ['Tanggal', 'Kolam', 'Jenis Panen', 'Size', 'Total Kg', 'Catatan'], rows, [['', '', '', 'TOTAL', float(total_kg), '']])


@login_required
@permission_required('operations.harvests')
def export_harvests_pdf(request):
    items, date_from, date_to = _harvest_queryset(request)
    rows = _harvest_rows(items)
    total_kg = items.aggregate(s=Sum('total_kg'))['s'] or 0
    return export_pdf('laporan_panen', 'Laporan Panen', f'Periode: {format_date_range(date_from, date_to)}', ['Tanggal', 'Kolam', 'Jenis', 'Size', 'Kg', 'Catatan'], rows, [['', '', '', 'TOTAL', total_kg, '']])


@login_required
@permission_required('operations.harvests')
def add_harvest(request):
    ponds = Pond.objects.all()
    if request.method == 'POST':
        payload, errors = _harvest_payload(request)
        if errors:
            for msg in errors.values():
                messages.error(request, msg)
            return render(request, 'operations/harvest_form.html', {'ponds': ponds, 'obj': payload, 'errors': errors})
        Harvest.objects.create(
            cycle=get_selected_cycle(request, required=True),
            pond_id=payload['pond_id'], date=payload['date'], harvest_type=payload['harvest_type'],
            size_text=payload['size_text'], total_kg=payload['total_kg'], notes=payload['notes']
        )
        messages.success(request, 'Data panen berhasil disimpan.')
        return redirect('operations:harvests')
    return render(request, 'operations/harvest_form.html', {'ponds': ponds})


# ---------------------------------------------------------------------
# CRUD helpers - tombol Edit & Hapus untuk semua modul input operasional.
# ---------------------------------------------------------------------

def _detail_value(value, suffix=''):
    if value in (None, ''):
        return '-'
    return f'{value}{suffix}'


def _record_detail_context(obj, title, subtitle, back_url, edit_url, sections, ai_recommendation=''):
    return {
        'obj': obj,
        'title': title,
        'subtitle': subtitle,
        'back_url': back_url,
        'edit_url': edit_url,
        'sections': sections,
        'ai_recommendation': ai_recommendation or '',
    }


@login_required
@permission_required('operations.daily_records')
def daily_record_detail(request, pk):
    obj = get_object_or_404(DailyPondRecord.objects.select_related('pond', 'technician', 'cycle'), pk=pk)
    sections = [
        {'title': 'Identitas Data', 'icon': 'fa-calendar-day', 'rows': [
            ('Tanggal', obj.date.strftime('%d/%m/%Y')), ('Kolam', obj.pond.name),
            ('Siklus Budidaya', obj.cycle.name if obj.cycle else '-'), ('DOC', obj.doc),
            ('Teknisi', obj.technician.get_full_name() or obj.technician.username if obj.technician else '-'),
        ]},
        {'title': 'Operasional Harian', 'icon': 'fa-clipboard-list', 'rows': [
            ('Kode Pakan', obj.feed_code or '-'), ('Pakan Harian', _detail_value(obj.daily_feed_kg, ' kg')),
            ('Air Masuk', _detail_value(obj.water_in_cm, ' cm')), ('Cuaca', obj.weather or '-'),
            ('Treatment', obj.treatment or '-'), ('Catatan', obj.notes or '-'),
        ]},
    ]
    return render(request, 'operations/record_detail.html', _record_detail_context(
        obj, 'Detail Data Harian Kolam', 'Informasi lengkap pencatatan operasional harian.',
        reverse('operations:daily_records'), reverse('operations:edit_daily_record', args=[obj.pk]), sections))


@login_required
@permission_required('operations.parameters')
def parameter_detail(request, pk):
    obj = get_object_or_404(DailyParameter.objects.select_related('pond', 'technician', 'cycle'), pk=pk)
    sections = [
        {'title': 'Identitas Parameter', 'icon': 'fa-calendar-check', 'rows': [
            ('Tanggal', obj.date.strftime('%d/%m/%Y')), ('Kolam', obj.pond.name),
            ('Siklus Budidaya', obj.cycle.name if obj.cycle else '-'), ('DOC', obj.doc),
            ('Teknisi', obj.technician.get_full_name() or obj.technician.username if obj.technician else '-'),
        ]},
        {'title': 'Tinggi & Visual Air', 'icon': 'fa-water', 'rows': [
            ('Tinggi Air Pagi', _detail_value(obj.water_level_morning_cm or obj.water_level_cm, ' cm')),
            ('Tinggi Air Sore', _detail_value(obj.water_level_evening_cm or obj.water_level_cm, ' cm')),
            ('Warna Air Pagi', obj.water_color_morning or obj.water_color or '-'),
            ('Warna Air Sore', obj.water_color_evening or obj.water_color or '-'),
            ('Kecerahan Pagi', _detail_value(obj.transparency_morning or obj.transparency, ' cm')),
            ('Kecerahan Sore', _detail_value(obj.transparency_evening or obj.transparency, ' cm')),
        ]},
        {'title': 'Kualitas Air', 'icon': 'fa-flask-vial', 'rows': [
            ('Suhu Air', _detail_value(obj.temperature, ' °C')), ('pH Pagi', _detail_value(obj.ph_morning)),
            ('pH Sore', _detail_value(obj.ph_evening)), ('DO Pagi', _detail_value(obj.do_morning, ' mg/L')),
            ('DO Malam', _detail_value(obj.do_night, ' mg/L')), ('Salinitas', _detail_value(obj.salinity, ' ppt')),
            ('Alkalinitas', _detail_value(obj.alkalinity, ' mg/L')), ('Catatan', obj.notes or '-'),
        ]},
    ]
    return render(request, 'operations/record_detail.html', _record_detail_context(
        obj, 'Detail Parameter Harian', 'Data parameter lengkap beserta hasil rekomendasi AI Ollama.',
        reverse('operations:parameters'), reverse('operations:edit_parameter', args=[obj.pk]), sections,
        ai_recommendation=obj.ai_recommendation))


@login_required
@permission_required('operations.anco')
def anco_detail(request, pk):
    obj = get_object_or_404(AncoCheck.objects.select_related('pond', 'technician', 'cycle'), pk=pk)
    sections = [
        {'title': 'Identitas Cek Anco', 'icon': 'fa-calendar-check', 'rows': [
            ('Tanggal', obj.date.strftime('%d/%m/%Y')), ('Kolam', obj.pond.name),
            ('Siklus Budidaya', obj.cycle.name if obj.cycle else '-'), ('DOC', obj.doc),
            ('Teknisi', obj.technician.get_full_name() or obj.technician.username if obj.technician else '-'),
        ]},
        {'title': 'Hasil Pemeriksaan Anco', 'icon': 'fa-table-cells', 'rows': [
            ('Pagi - Anco 1', obj.get_anco1_morning_display()), ('Pagi - Anco 2', obj.get_anco2_morning_display()),
            ('Siang - Anco 1', obj.get_anco1_noon_display()), ('Siang - Anco 2', obj.get_anco2_noon_display()),
            ('Sore - Anco 1', obj.get_anco1_evening_display()), ('Sore - Anco 2', obj.get_anco2_evening_display()),
        ]},
        {'title': 'Analisis Nafsu Makan', 'icon': 'fa-chart-line', 'rows': [
            ('Status Nafsu Makan', obj.appetite_status or '-'), ('Rekomendasi', obj.recommendation or '-'),
            ('Treatment', obj.treatment or '-'), ('Catatan', obj.notes or '-'),
        ]},
    ]
    return render(request, 'operations/record_detail.html', _record_detail_context(
        obj, 'Detail Cek Anco Harian', 'Hasil pemeriksaan anco pagi, siang, sore dan rekomendasinya.',
        reverse('operations:anco_checks'), reverse('operations:edit_anco_check', args=[obj.pk]), sections))


@login_required
@permission_required('operations.sampling')
def sampling_detail(request, pk):
    obj = get_object_or_404(SamplingRecord.objects.select_related('pond', 'cycle'), pk=pk)
    pond_area = Decimal(str(obj.pond.area_m2 or 0))
    biomass_fr = Decimal(str(obj.biomass_kg or 0))
    biomass_index = Decimal(str(obj.biomass_index_kg or 0))
    cc_fr = (biomass_fr / pond_area).quantize(Decimal('0.01')) if pond_area > 0 else Decimal('0')
    cc_index = (biomass_index / pond_area).quantize(Decimal('0.01')) if pond_area > 0 else Decimal('0')
    sections = [
        {'title': 'Identitas Sampling', 'icon': 'fa-calendar-check', 'rows': [
            ('Tanggal', obj.date.strftime('%d/%m/%Y')), ('Kolam', obj.pond.name),
            ('Siklus Budidaya', obj.cycle.name if obj.cycle else '-'), ('DOC', obj.doc),
        ]},
        {'title': 'Pertumbuhan Udang', 'icon': 'fa-shrimp', 'rows': [
            ('Berat Sampel', _detail_value(obj.sample_weight_g, ' g')), ('Jumlah Sampel', _detail_value(obj.sample_count, ' ekor')),
            ('ABW Last', _detail_value(obj.abw_last_g, ' g')), ('ABW Today', _detail_value(obj.abw_g, ' g')),
            ('Size', obj.size), ('ADG Mingguan', obj.adg_weekly), ('ADG Kumulatif', obj.adg_cumulative),
        ]},
        {'title': 'Estimasi Produksi', 'icon': 'fa-chart-pie', 'rows': [
            ('Estimasi SR', _detail_value(obj.estimated_sr, ' %')), ('Biomassa FR', _detail_value(obj.biomass_kg, ' kg')),
            ('Biomassa Index', _detail_value(obj.biomass_index_kg, ' kg')), ('CC FR', _detail_value(cc_fr, ' kg/m²')),
            ('CC Index', _detail_value(cc_index, ' kg/m²')), ('Luas Kolam', _detail_value(obj.pond.area_m2, ' m²')),
            ('FCR', obj.fcr), ('Populasi', _detail_value(obj.population, ' ekor')),
            ('Pakan Kumulatif', _detail_value(obj.cumulative_feed_kg, ' kg')), ('Estimasi Panen', obj.harvest_estimation or '-'),
            ('Catatan', obj.notes or '-'),
        ]},
    ]
    return render(request, 'operations/record_detail.html', _record_detail_context(
        obj, 'Detail Data Sampling', 'Informasi lengkap pertumbuhan, biomassa, SR, dan FCR.',
        reverse('operations:sampling_records'), reverse('operations:edit_sampling_record', args=[obj.pk]), sections))


@login_required
@permission_required('operations.siphon')
def siphon_detail(request, pk):
    obj = get_object_or_404(SiphonRecord.objects.select_related('pond', 'technician', 'cycle'), pk=pk)
    sections = [
        {'title': 'Identitas Siphon', 'icon': 'fa-calendar-check', 'rows': [
            ('Tanggal', obj.date.strftime('%d/%m/%Y')), ('Kolam', obj.pond.name),
            ('Siklus Budidaya', obj.cycle.name if obj.cycle else '-'), ('DOC', obj.doc),
            ('Teknisi', obj.technician.get_full_name() or obj.technician.username if obj.technician else '-'),
        ]},
        {'title': 'Hasil Siphon', 'icon': 'fa-shrimp', 'rows': [
            ('Udang Mati', _detail_value(obj.dead_count, ' ekor')), ('Udang Hidup', _detail_value(obj.live_count, ' ekor')),
            ('Jumlah Harian', _detail_value(obj.daily_total, ' ekor')), ('Total Akumulatif', _detail_value(obj.accumulated_total, ' ekor')),
            ('Indikator Kesehatan', obj.health_indicator or '-'), ('Catatan', obj.notes or '-'),
        ]},
    ]
    return render(request, 'operations/record_detail.html', _record_detail_context(
        obj, 'Detail Data Siphon', 'Informasi mortalitas dan indikator kesehatan kolam.',
        reverse('operations:siphon_records'), reverse('operations:edit_siphon_record', args=[obj.pk]), sections))


@login_required
@permission_required('operations.harvests')
def harvest_detail(request, pk):
    obj = get_object_or_404(Harvest.objects.select_related('pond', 'cycle'), pk=pk)
    sections = [
        {'title': 'Detail Panen', 'icon': 'fa-scale-balanced', 'rows': [
            ('Tanggal', obj.date.strftime('%d/%m/%Y')), ('Kolam', obj.pond.name),
            ('Siklus Budidaya', obj.cycle.name if obj.cycle else '-'), ('Jenis Panen', obj.harvest_type),
            ('Size', obj.size_text), ('Total Panen', _detail_value(obj.total_kg, ' kg')), ('Catatan', obj.notes or '-'),
        ]},
    ]
    return render(request, 'operations/record_detail.html', _record_detail_context(
        obj, 'Detail Data Panen', 'Informasi lengkap hasil panen per kolam.',
        reverse('operations:harvests'), reverse('operations:edit_harvest', args=[obj.pk]), sections))

@login_required
@permission_required('operations.daily_records')
def edit_daily_record(request, pk):
    obj = get_object_or_404(DailyPondRecord, pk=pk)
    ponds = Pond.objects.all().order_by('name')
    if request.method == 'POST':
        payload, errors = _daily_record_payload(request)
        if errors:
            for msg in errors.values():
                messages.error(request, msg)
            return render(request, 'operations/daily_record_form.html', {
                'ponds': ponds, 'weather_choices': DailyPondRecord.WEATHER_CHOICES, 'obj': payload, 'errors': errors, 'mode': 'edit'
            })
        obj.pond_id = payload['pond_id']
        obj.date = payload['date']
        obj.cycle = get_selected_cycle(request, required=True)
        obj.technician = request.user
        obj.doc = payload['doc']
        obj.feed_code = payload['feed_code']
        obj.daily_feed_kg = payload['daily_feed_kg']
        obj.water_in_cm = payload['water_in_cm']
        obj.weather = payload['weather']
        obj.treatment = payload['treatment']
        obj.notes = payload['notes']
        obj.save()
        messages.success(request, 'Data harian kolam berhasil diperbarui.')
        return redirect('operations:daily_records')
    return render(request, 'operations/daily_record_form.html', {'ponds': ponds, 'weather_choices': DailyPondRecord.WEATHER_CHOICES, 'obj': obj, 'mode': 'edit'})

@login_required
@permission_required('operations.daily_records')
@require_POST
def delete_daily_record(request, pk):
    get_object_or_404(DailyPondRecord, pk=pk).delete()
    messages.success(request, 'Data harian kolam berhasil dihapus.')
    return redirect('operations:daily_records')

@login_required
@permission_required('operations.anco')
def edit_anco_check(request, pk):
    obj = get_object_or_404(AncoCheck, pk=pk)
    ponds = Pond.objects.all().order_by('name')
    if request.method == 'POST':
        payload, errors = _anco_payload(request)
        if errors:
            for msg in errors.values():
                messages.error(request, msg)
            return render(request, 'operations/anco_form.html', {
                'ponds': ponds, 'status_choices': AncoCheck.STATUS_CHOICES,
                'weather_choices': DailyPondRecord.WEATHER_CHOICES, 'obj': obj, 'errors': errors, 'mode': 'edit'
            })
        obj.pond_id = payload['pond_id']
        obj.date = payload['date']
        obj.cycle = get_selected_cycle(request, required=True)
        obj.technician = request.user
        obj.doc = payload['doc']
        obj.feed_code = payload['feed_code']
        obj.daily_feed_kg = payload['daily_feed_kg']
        obj.water_in_cm = payload['water_in_cm']
        obj.weather = payload['weather']
        obj.treatment = payload['treatment']
        obj.anco1_morning = payload['anco1_morning']
        obj.anco2_morning = payload['anco2_morning']
        obj.anco1_noon = payload['anco1_noon']
        obj.anco2_noon = payload['anco2_noon']
        obj.anco1_evening = payload['anco1_evening']
        obj.anco2_evening = payload['anco2_evening']
        obj.notes = payload['notes']
        obj.save()
        messages.success(request, 'Cek anco berhasil diperbarui sesuai format tabel lapangan.')
        return redirect('operations:anco_checks')
    return render(request, 'operations/anco_form.html', {
        'ponds': ponds, 'status_choices': AncoCheck.STATUS_CHOICES,
        'weather_choices': DailyPondRecord.WEATHER_CHOICES, 'obj': obj, 'mode': 'edit'
    })

@login_required
@permission_required('operations.anco')
@require_POST
def delete_anco_check(request, pk):
    get_object_or_404(AncoCheck, pk=pk).delete()
    messages.success(request, 'Data cek anco berhasil dihapus.')
    return redirect('operations:anco_checks')

@login_required
@permission_required('operations.sampling')
def edit_sampling_record(request, pk):
    obj = get_object_or_404(SamplingRecord, pk=pk)
    ponds = Pond.objects.all().order_by('name')
    if request.method == 'POST':
        payload, errors = _sampling_payload(request)
        if errors:
            for msg in errors.values():
                messages.error(request, msg)
            return render(request, 'operations/sampling_form.html', {
                'ponds': ponds, 'today': timezone.localdate(), 'pond_meta': _sampling_pond_meta(get_selected_cycle(request)),
                'obj': obj, 'mode': 'edit', 'errors': errors
            })
        obj.pond_id = payload['pond_id']
        obj.date = payload['date']
        obj.cycle = get_selected_cycle(request, required=True)
        obj.doc = payload['doc']
        obj.sample_weight_g = payload['sample_weight_g']
        obj.sample_count = payload['sample_count']
        obj.adg_weekly_target = payload['adg_weekly_target']
        obj.cumulative_feed_kg = payload['cumulative_feed_kg']
        obj.stocking_count = payload['stocking_count']
        obj.daily_feed_kg = payload['daily_feed_kg']
        obj.fr_percent = payload['fr_percent']
        obj.population_index = payload['population_index']
        obj.index_score = payload['index_score']
        obj.harvest_estimation = payload['harvest_estimation']
        obj.notes = payload['notes']
        obj.save()
        messages.success(request, 'Data sampling berhasil diperbarui dan dihitung ulang otomatis.')
        return redirect('operations:sampling_records')
    return render(request, 'operations/sampling_form.html', {'ponds': ponds, 'today': timezone.localdate(), 'pond_meta': _sampling_pond_meta(get_selected_cycle(request)), 'obj': obj, 'mode': 'edit'})


@login_required
@permission_required('operations.sampling')
@require_POST
def delete_sampling_record(request, pk):
    get_object_or_404(SamplingRecord, pk=pk).delete()
    messages.success(request, 'Data sampling berhasil dihapus.')
    return redirect('operations:sampling_records')

@login_required
@permission_required('operations.siphon')
def edit_siphon_record(request, pk):
    obj = get_object_or_404(SiphonRecord, pk=pk)
    ponds = Pond.objects.all().order_by('name')
    if request.method == 'POST':
        payload, errors = _siphon_payload(request)
        if errors:
            for msg in errors.values():
                messages.error(request, msg)
            return render(request, 'operations/siphon_form.html', {
                'ponds': ponds, 'obj': payload, 'errors': errors, 'mode': 'edit'
            })
        obj.pond_id = payload['pond_id']
        obj.date = payload['date']
        obj.cycle = get_selected_cycle(request, required=True)
        obj.technician = request.user
        obj.doc = payload['doc']
        obj.dead_count = payload['dead_count']
        obj.live_count = payload['live_count']
        obj.notes = payload['notes']
        obj.save()
        messages.success(request, 'Data siphon berhasil diperbarui dan indikator kesehatan dihitung ulang.')
        return redirect('operations:siphon_records')
    return render(request, 'operations/siphon_form.html', {'ponds': ponds, 'weather_choices': DailyParameter.WEATHER_CHOICES, 'obj': obj, 'mode': 'edit'})

@login_required
@permission_required('operations.siphon')
@require_POST
def delete_siphon_record(request, pk):
    get_object_or_404(SiphonRecord, pk=pk).delete()
    messages.success(request, 'Data siphon berhasil dihapus.')
    return redirect('operations:siphon_records')

@login_required
@permission_required('operations.parameters')
def edit_parameter(request, pk):
    obj = get_object_or_404(DailyParameter, pk=pk)
    ponds = Pond.objects.all()
    if request.method == 'POST':
        payload, errors = _parameter_payload(request)
        if errors:
            for msg in errors.values():
                messages.error(request, msg)
            return render(request, 'operations/parameter_form.html', {
                'ponds': ponds, 'weather_choices': DailyParameter.WEATHER_CHOICES, 'obj': payload, 'errors': errors, 'mode': 'edit'
            })
        obj.pond_id = payload['pond_id']
        obj.technician = request.user
        obj.date = payload['date']
        obj.cycle = get_selected_cycle(request, required=True)
        obj.doc = payload['doc']
        for field in [
            'feed_code', 'water_in_cm', 'weather',
            'water_level_cm', 'water_level_morning_cm', 'water_level_evening_cm',
            'temperature', 'ph_morning', 'ph_evening', 'do_morning', 'do_night',
            'salinity', 'alkalinity', 'transparency', 'transparency_morning', 'transparency_evening',
            'feed_kg', 'mortality', 'water_color', 'water_color_morning', 'water_color_evening', 'notes'
        ]:
            setattr(obj, field, payload[field])
        if 'analyse' in request.POST:
            obj.ai_recommendation = ask_ollama(_parameter_ai_prompt(obj))
        obj.save()
        messages.success(request, 'Parameter harian berhasil diperbarui.')
        return redirect('operations:parameters')
    return render(request, 'operations/parameter_form.html', {'ponds': ponds, 'weather_choices': DailyParameter.WEATHER_CHOICES, 'obj': obj, 'mode': 'edit'})


@login_required
@permission_required('operations.parameters')
@require_POST
def delete_parameter(request, pk):
    get_object_or_404(DailyParameter, pk=pk).delete()
    messages.success(request, 'Parameter harian berhasil dihapus.')
    return redirect('operations:parameters')

@login_required
@permission_required('operations.harvests')
def edit_harvest(request, pk):
    obj = get_object_or_404(Harvest, pk=pk)
    ponds = Pond.objects.all()
    if request.method == 'POST':
        payload, errors = _harvest_payload(request)
        if errors:
            for msg in errors.values():
                messages.error(request, msg)
            return render(request, 'operations/harvest_form.html', {
                'ponds': ponds, 'obj': payload, 'errors': errors, 'mode': 'edit'
            })
        obj.pond_id = payload['pond_id']
        obj.date = payload['date']
        obj.cycle = get_selected_cycle(request, required=True)
        obj.harvest_type = payload['harvest_type']
        obj.size_text = payload['size_text']
        obj.total_kg = payload['total_kg']
        obj.notes = payload['notes']
        obj.save()
        messages.success(request, 'Data panen berhasil diperbarui.')
        return redirect('operations:harvests')
    return render(request, 'operations/harvest_form.html', {'ponds': ponds, 'weather_choices': DailyParameter.WEATHER_CHOICES, 'obj': obj, 'mode': 'edit'})

@login_required
@permission_required('operations.harvests')
@require_POST
def delete_harvest(request, pk):
    get_object_or_404(Harvest, pk=pk).delete()
    messages.success(request, 'Data panen berhasil dihapus.')
    return redirect('operations:harvests')

# ---------------------------------------------------------------------
# Import Excel operasional: Anco, Sampling, Siphon, Parameter Harian
# ---------------------------------------------------------------------
import os
import tempfile
from io import BytesIO
from django.http import HttpResponse
from django.db import DataError, transaction
from accounts.rbac import normalized_roles, is_owner
from .excel_import import parse_workbook, build_template, MODULE_LABELS


def _excel_import_allowed(user):
    if is_owner(user):
        return True
    return 'teknisi' in normalized_roles(user)


def _excel_import_forbidden(request):
    messages.error(request, 'Import Excel hanya dapat digunakan oleh Root, Owner, atau Teknisi.')
    return render(request, 'accounts/forbidden.html', status=403)


def _dec_or_none(value):
    if value in (None, ''): return None
    try: return Decimal(str(value))
    except Exception: return None


def _save_import_rows(request, module, rows, duplicate_mode):
    cycle=get_selected_cycle(request,required=True)
    created=updated=skipped=0
    with transaction.atomic():
        for item in rows:
            if not item.get('valid'): continue
            d=item['data']; lookup={'pond_id':d['pond_id'],'date':d['date']}
            if module in ('anco','sampling','parameter'):
                lookup['cycle']=cycle
            if module=='anco':
                defaults={k:d.get(k) for k in ['doc','feed_code','daily_feed_kg','water_in_cm','weather','treatment','notes','anco1_morning','anco2_morning','anco1_noon','anco2_noon','anco1_evening','anco2_evening']}
                defaults['water_in_cm'] = _dec_or_none(defaults.get('water_in_cm'))
                defaults['technician']=request.user
                obj=AncoCheck.objects.filter(**lookup).first()
                if obj and duplicate_mode=='skip': skipped+=1; continue
                if obj:
                    for k,v in defaults.items(): setattr(obj,k,v)
                    obj.save(); updated+=1
                else:
                    AncoCheck.objects.create(**lookup,**defaults); created+=1
            elif module=='sampling':
                # Normalisasi tipe data sebelum disimpan. Nilai dari session
                # berasal dari JSON sehingga angka Decimal tersimpan sebagai string.
                provided_fields = set(d.get('provided_fields') or [])
                defaults = {
                    'doc': int(d.get('doc') or 0),
                    'sample_weight_g': _dec_or_none(d.get('sample_weight_g')) or Decimal('0'),
                    'sample_count': int(d.get('sample_count') or 0),
                    'abw_last_g': Decimal('0'),  # selalu ditentukan dari histori siklus aktif
                    'abw_g': _dec_or_none(d.get('abw_g')) or Decimal('0'),
                    'abw_target_g': _dec_or_none(d.get('abw_target_g')) or Decimal('0'),
                    'size': _dec_or_none(d.get('size')) or Decimal('0'),
                    'adg_weekly_target': _dec_or_none(d.get('adg_weekly_target')) or Decimal('0'),
                    'adg_weekly': Decimal('0'),  # dihitung ulang di bawah, tidak percaya nilai Excel
                    'adg_cumulative': _dec_or_none(d.get('adg_cumulative')) or Decimal('0'),
                    'estimated_sr': _dec_or_none(d.get('estimated_sr')) or Decimal('0'),
                    'sr_index_percent': _dec_or_none(d.get('sr_index_percent')) or Decimal('0'),
                    'biomass_kg': _dec_or_none(d.get('biomass_kg')) or Decimal('0'),
                    'biomass_index_kg': _dec_or_none(d.get('biomass_index_kg')) or Decimal('0'),
                    'fcr': _dec_or_none(d.get('fcr')) or Decimal('0'),
                    'population': int(d.get('population') or 0),
                    'cumulative_feed_kg': _dec_or_none(d.get('cumulative_feed_kg')) or Decimal('0'),
                    'stocking_count': int(d.get('stocking_count') or 0),
                    'daily_feed_kg': _dec_or_none(d.get('daily_feed_kg')) or Decimal('0'),
                    'fr_percent': _dec_or_none(d.get('fr_percent')) or Decimal('0'),
                    'population_index': int(d.get('population_index') or 0),
                    'index_score': _dec_or_none(d.get('index_score')) or Decimal('0'),
                    'notes': d.get('notes') or '',
                }

                # Jika template ringkas tidak mengirim metrik turunan, biarkan
                # model menghitungnya. Untuk template lebar, metrik lain tetap
                # dipertahankan, tetapi ABW Last dan ADG selalu dihitung dari
                # histori database dalam siklus yang sedang dipilih.
                if not d.get('preserve_imported_metrics'):
                    keep_when_missing = {
                        'abw_g', 'abw_target_g', 'size', 'adg_cumulative',
                        'estimated_sr', 'sr_index_percent', 'biomass_kg',
                        'biomass_index_kg', 'fcr', 'population'
                    }
                    for field in keep_when_missing:
                        if field not in provided_fields:
                            defaults.pop(field, None)

                # Cari sampling terdahulu hanya pada siklus + kolam yang sama.
                # Record pada tanggal yang sama dikecualikan agar proses UPDATE
                # tidak menjadikan dirinya sendiri sebagai histori sebelumnya.
                previous = SamplingRecord.objects.filter(
                    cycle=cycle,
                    pond_id=d['pond_id'],
                    date__lt=d['date'],
                    # Siklus baru dapat memiliki record lama yang salah
                    # tertaut ke cycle aktif. DOC yang lebih tinggi bukan
                    # histori pertumbuhan yang valid untuk DOC sekarang.
                    doc__lt=d['doc'],
                ).order_by('-date', '-pk').first()

                # ABW Today diutamakan dari nilai hasil hitung parser. Jika
                # template ringkas tidak mengirimkannya, hitung dari berat/jumlah.
                current_abw = _dec_or_none(defaults.get('abw_g')) or Decimal('0')
                if current_abw <= 0 and defaults['sample_count'] > 0:
                    current_abw = (
                        defaults['sample_weight_g'] / Decimal(defaults['sample_count'])
                    ).quantize(Decimal('0.01'))
                    defaults['abw_g'] = current_abw

                previous_abw = Decimal(str(previous.abw_g or 0)) if previous else Decimal('0')
                defaults['abw_last_g'] = previous_abw
                defaults['sampling_interval_days'] = (
                    max((date.fromisoformat(d['date']) - previous.date).days, 1)
                    if previous and isinstance(d.get('date'), str)
                    else max((d['date'] - previous.date).days, 1)
                    if previous else 0
                )
                defaults['adg_weekly'] = (
                    ((current_abw - previous_abw) / Decimal(max(int(defaults['sampling_interval_days']), 1))).quantize(Decimal('0.001'))
                    if previous and previous_abw > 0 and current_abw > 0
                    else Decimal('0')
                )

                # Identitas import sampling mencakup siklus. Jangan pernah
                # mengambil/memindahkan/menghapus record dari siklus lain hanya
                # karena kolam dan tanggalnya sama.
                matches = SamplingRecord.objects.filter(
                    cycle=cycle, pond_id=d['pond_id'], date=d['date']
                ).order_by('id')
                obj = matches.first()
                if obj and duplicate_mode == 'skip':
                    skipped += 1
                    continue
                if obj:
                    for k, v in defaults.items():
                        setattr(obj, k, v)
                    obj.cycle = cycle
                    obj._preserve_imported_metrics = bool(d.get('preserve_imported_metrics'))
                    obj.save()
                    updated += 1
                else:
                    obj = SamplingRecord(
                        cycle=cycle,
                        pond_id=d['pond_id'],
                        date=d['date'],
                        **defaults,
                    )
                    obj._preserve_imported_metrics = bool(d.get('preserve_imported_metrics'))
                    obj.save()
                    created += 1
            elif module=='siphon':
                # Identitas siphon mencakup siklus agar histori antarsiklus terpisah.
                obj=SiphonRecord.objects.filter(cycle=cycle, pond_id=d['pond_id'], date=d['date']).first()
                if obj and duplicate_mode=='skip': skipped+=1; continue
                defaults={'cycle':cycle,'technician':request.user,'doc':d['doc'],'dead_count':d['dead_count'],'live_count':d['live_count'],'notes':d.get('notes','')}
                if obj:
                    for k,v in defaults.items(): setattr(obj,k,v)
                    obj.save(); updated+=1
                else:
                    SiphonRecord.objects.create(pond_id=d['pond_id'],date=d['date'],**defaults); created+=1
            elif module=='parameter':
                defaults={'technician':request.user,'doc':d['doc'],'water_level_morning_cm':_dec_or_none(d.get('water_level_morning_cm')),
                    'water_level_evening_cm':_dec_or_none(d.get('water_level_evening_cm')),'ph_morning':_dec_or_none(d.get('ph_morning')),
                    'ph_evening':_dec_or_none(d.get('ph_evening')),'salinity':_dec_or_none(d.get('salinity')),
                    'water_color_morning':d.get('water_color_morning',''),'water_color_evening':d.get('water_color_evening',''),
                    'transparency_morning':_dec_or_none(d.get('transparency_morning')),'transparency_evening':_dec_or_none(d.get('transparency_evening')),
                    'temperature':_dec_or_none(d.get('temperature')),'do_morning':_dec_or_none(d.get('do_morning')),
                    'do_night':_dec_or_none(d.get('do_night')),'alkalinity':_dec_or_none(d.get('alkalinity')),'notes':d.get('notes','')}
                defaults['water_level_cm']=defaults['water_level_morning_cm'] or defaults['water_level_evening_cm']
                defaults['transparency']=defaults['transparency_morning'] or defaults['transparency_evening']
                defaults['water_color']=defaults['water_color_morning'] or defaults['water_color_evening']
                obj=DailyParameter.objects.filter(**lookup).first()
                if obj and duplicate_mode=='skip': skipped+=1; continue
                if obj:
                    for k,v in defaults.items(): setattr(obj,k,v)
                    obj.save(); updated+=1
                else:
                    DailyParameter.objects.create(**lookup,**defaults); created+=1
    return created,updated,skipped


@login_required
def import_excel(request, module):
    if module not in MODULE_LABELS:
        return redirect('operations:production_dashboard')
    if not _excel_import_allowed(request.user):
        return _excel_import_forbidden(request)
    session_key=f'excel_import_{module}'
    rows=request.session.get(session_key,[])
    if request.method=='POST' and request.POST.get('action')=='confirm':
        mode=request.POST.get('duplicate_mode','update')
        try:
            created,updated,skipped=_save_import_rows(request,module,rows,mode)
        except DataError:
            # Seluruh batch berada dalam transaction.atomic(), sehingga tidak ada
            # sebagian baris yang tersimpan bila database menolak nilai numerik.
            messages.error(request, 'Import dibatalkan karena ada nilai numerik yang melebihi kapasitas kolom database. Pastikan migrasi database terbaru sudah dijalankan, lalu ulangi import. Tidak ada baris pada batch ini yang disimpan.')
            target={'anco':'anco_checks','sampling':'sampling_records','siphon':'siphon_records','parameter':'parameters'}[module]
            return redirect(f'operations:import_excel', module=module)
        request.session.pop(session_key,None)
        messages.success(request,f'Import selesai: {created} dibuat, {updated} diperbarui, {skipped} dilewati.')
        target={'anco':'anco_checks','sampling':'sampling_records','siphon':'siphon_records','parameter':'parameters'}[module]
        return redirect(f'operations:{target}')
    if request.method=='POST' and request.FILES.get('excel_file'):
        upload=request.FILES['excel_file']
        if not upload.name.lower().endswith('.xlsx'):
            messages.error(request,'File harus berformat .xlsx')
        else:
            tmp=None
            try:
                with tempfile.NamedTemporaryFile(suffix='.xlsx',delete=False) as fh:
                    for chunk in upload.chunks(): fh.write(chunk)
                    tmp=fh.name
                rows=parse_workbook(module,tmp)
                request.session[session_key]=rows
                request.session.modified=True
            except Exception as exc:
                rows=[]; messages.error(request,f'File tidak dapat dibaca: {exc}')
            finally:
                if tmp and os.path.exists(tmp): os.unlink(tmp)
    valid_count=sum(1 for x in rows if x.get('valid')); error_count=len(rows)-valid_count
    return render(request,'operations/import_excel.html',{'module':module,'module_label':MODULE_LABELS[module],'rows':rows,'valid_count':valid_count,'error_count':error_count})


@login_required
def download_import_template(request,module):
    if module not in MODULE_LABELS:
        return redirect('operations:production_dashboard')
    if not _excel_import_allowed(request.user):
        return _excel_import_forbidden(request)
    wb=build_template(module); stream=BytesIO(); wb.save(stream); stream.seek(0)
    response=HttpResponse(stream.getvalue(),content_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet')
    response['Content-Disposition']=f'attachment; filename="template_import_{module}.xlsx"'
    return response
