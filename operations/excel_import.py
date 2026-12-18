"""Parser dan template Excel operasional Smart Shrimp Farm.

Mendukung format sederhana aplikasi dan format lapangan teknisi:
- sampling: blok berulang dengan header Kolam/Tanggal/DOC/SHRIMP
- siphon: satu sheet per kolam (K1, K2, dst.)
- parameter: satu tanggal untuk banyak kolam dengan nilai P/S
- anco: tabel status H/S/SS/-
"""
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import re

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill, Border, Side
from openpyxl.utils import get_column_letter

from ponds.models import Pond


MODULE_LABELS = {
    'anco': 'Cek Anco Harian',
    'sampling': 'Data Sampling',
    'siphon': 'Data Siphon',
    'parameter': 'Parameter Harian',
}


def _text(value):
    return '' if value is None else str(value).strip()


def _key(value):
    return re.sub(r'[^a-z0-9]+', '', _text(value).lower())


def _decimal(value, default=None):
    if value in (None, '', '-'):
        return default
    if isinstance(value, (int, float, Decimal)):
        return Decimal(str(value))
    raw = _text(value).replace(' ', '').replace(',', '.')
    try:
        return Decimal(raw)
    except (InvalidOperation, ValueError):
        return default


def _integer(value, default=0):
    dec = _decimal(value)
    return int(dec) if dec is not None else default


def _date(value):
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raw = _text(value)
    for fmt in ('%d/%m/%Y', '%d/%m/%y', '%Y-%m-%d', '%d-%m-%Y'):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def _pair(value):
    """Terima 79, 79/80, 79-80, atau P79 S80."""
    if value in (None, '', '-'):
        return None, None
    if isinstance(value, (int, float, Decimal)):
        d = _decimal(value)
        return d, None
    raw = _text(value).replace(',', '.')
    nums = re.findall(r'-?\d+(?:\.\d+)?', raw)
    if not nums:
        return None, None
    first = _decimal(nums[0])
    second = _decimal(nums[1]) if len(nums) > 1 else None
    return first, second


def find_pond(value):
    raw = _text(value)
    if not raw:
        return None
    normalized = _key(raw)
    candidates = list(Pond.objects.all())
    for pond in candidates:
        if normalized in {_key(pond.code), _key(pond.name)}:
            return pond
    match = re.search(r'(\d+)', raw)
    if match:
        n = match.group(1)
        for pond in candidates:
            if n in {_text(pond.code).lstrip('Kk'), re.sub(r'\D', '', pond.name)}:
                return pond
    return None


def _result(row_no, data=None, error=''):
    return {'row': row_no, 'data': data or {}, 'error': error, 'valid': not bool(error)}


def parse_sampling(path):
    """Baca template sampling ringkas maupun laporan sampling lebar.

    Format lebar memakai dua baris header, misalnya:
    ``ADG Weekly (Gr/Day)`` pada baris atas dan ``Actual`` pada baris bawah.
    Nilai Actual tersebut disimpan sebagai ``adg_weekly`` dan tidak dihitung
    ulang oleh model ketika proses import dikonfirmasi.
    """
    wb = load_workbook(path, data_only=True)
    rows = []

    direct_aliases = {
        'pond': {'kolam', 'pond', 'kodekolam'},
        'date': {'tanggal', 'date', 'tgl'},
        'doc': {'doc'},
        'sample_weight_g': {'beratshrimpgr', 'beratshrimp', 'shrimpberatgr', 'beratsampelgr', 'beratsampel'},
        'sample_count': {'jumlahshrimpekor', 'jumlahshrimp', 'shrimpjumlahekor', 'jumlahsampel', 'jumlahsampelekor'},
        'abw_last_g': {'abwlast', 'lastabw'},
        'abw_g': {'abwtoday', 'abwtodaygr', 'abwgrtoday'},
        'abw_target_g': {'abwtarget', 'targetabw'},
        'size': {'sizepcskg', 'size'},
        'adg_weekly_target': {'adgweeklytarget', 'adgtarget', 'targetadg'},
        'adg_weekly': {'adgweeklyactual', 'adgactual', 'actualadg'},
        'adg_cumulative': {'adgaccumgrday', 'adgaccum', 'adgcumulative'},
        'estimated_sr': {'estimasitodaysrfr', 'srfr', 'estimatedsr'},
        'sr_index_percent': {'estimasitodaysrindex', 'srindex', 'srindexpercent'},
        'biomass_kg': {'biomasskgfr', 'biomassafr', 'biomassfr'},
        'biomass_index_kg': {'biomasskgindex', 'biomassaindex', 'biomassindex'},
        'fcr': {'fcr'},
        'population': {'populasifr', 'populationfr'},
        'cumulative_feed_kg': {'pakankumulatifkg', 'pakankumulatif', 'pakankomulatif', 'cumulativefeedkg', 'cumulativefeed'},
        'stocking_count': {'tebar', 'jumlahtebar', 'stocking', 'stockingcount'},
        'daily_feed_kg': {'fdpakanharian', 'fd', 'pakanharian', 'pakanhariankg', 'dailyfeedkg'},
        'fr_percent': {'fr', 'frpersen', 'frpercent'},
        'population_index': {'populasiindex', 'populationindex'},
        'index_score': {'index', 'indeks', 'indexscore'},
        'notes': {'catatan', 'notes', 'keterangan'},
    }

    def find_direct(normalized):
        mapping = {}
        for field, names in direct_aliases.items():
            for name in names:
                if name in normalized:
                    mapping[field] = normalized[name]
                    break
        return mapping

    def wide_mapping(ws, header_row):
        """Bangun mapping dari dua baris header laporan lebar."""
        top = [ws.cell(header_row, c).value for c in range(1, ws.max_column + 1)]
        sub = [ws.cell(header_row + 1, c).value for c in range(1, ws.max_column + 1)]
        mapping = {}
        parent = ''
        for idx, (top_value, sub_value) in enumerate(zip(top, sub), start=1):
            top_key = _key(top_value)
            sub_key = _key(sub_value)
            if top_key:
                parent = top_key

            # Kolom langsung pada baris atas.
            if top_key in {'kolam', 'pond'}: mapping['pond'] = idx
            elif top_key in {'tanggal', 'date', 'tgl'}: mapping['date'] = idx
            elif top_key == 'doc': mapping['doc'] = idx
            elif top_key in {'fcr'}: mapping['fcr'] = idx
            elif top_key in {'pakankomulatif', 'pakankumulatif', 'pakankumulatifkg'}: mapping['cumulative_feed_kg'] = idx

            # Laporan teknisi memakai header bertingkat: grup "Pakan" di baris
            # atas dan "Komulatif (kg)" di subheader. Kenali pasangan ini agar
            # kolom Pakan Kumulatif tidak bergeser ke kolom Tebar/F-D.
            if parent.startswith('pakan') and any(token in sub_key for token in ('komulatif', 'kumulatif', 'cumulative')):
                mapping['cumulative_feed_kg'] = idx
            elif top_key in {'tebar', 'jumlahtebar'}: mapping['stocking_count'] = idx
            elif top_key in {'fd', 'fdpakanharian'}: mapping['daily_feed_kg'] = idx
            elif top_key in {'fr', 'frpersen'}: mapping['fr_percent'] = idx
            elif top_key in {'index', 'indeks'}: mapping['index_score'] = idx
            elif top_key in {'catatan', 'notes', 'keterangan'}: mapping['notes'] = idx

            # Kolom turunan berdasarkan grup header.
            if parent.startswith('shrimp'):
                if sub_key.startswith('berat'): mapping['sample_weight_g'] = idx
                elif sub_key.startswith('jumlah'): mapping['sample_count'] = idx
            elif parent.startswith('abw'):
                if sub_key == 'last': mapping['abw_last_g'] = idx
                elif sub_key in {'today', 'todaygr', 'todayg'}: mapping['abw_g'] = idx
                elif sub_key == 'target': mapping['abw_target_g'] = idx
            elif parent.startswith('size'):
                mapping['size'] = idx
            elif parent.startswith('adgweekly'):
                if sub_key == 'target': mapping['adg_weekly_target'] = idx
                elif sub_key == 'actual': mapping['adg_weekly'] = idx
            elif parent.startswith('adgaccum'):
                mapping['adg_cumulative'] = idx
            elif parent.startswith('estimasi'):
                if sub_key in {'srfr', 'fr'}: mapping['estimated_sr'] = idx
                elif sub_key in {'srindex', 'index'}: mapping['sr_index_percent'] = idx
            elif parent.startswith('biomassa') or parent.startswith('biomass'):
                if sub_key == 'fr': mapping['biomass_kg'] = idx
                elif sub_key == 'index': mapping['biomass_index_kg'] = idx
            elif parent.startswith('populasi'):
                if sub_key == 'fr': mapping['population'] = idx
                elif sub_key.startswith('index'): mapping['population_index'] = idx
        return mapping

    def append_data(ws, r, col):
        pond_raw = ws.cell(r, col['pond']).value
        date_raw = ws.cell(r, col['date']).value
        doc_raw = ws.cell(r, col['doc']).value
        weight_raw = ws.cell(r, col['sample_weight_g']).value
        count_raw = ws.cell(r, col['sample_count']).value

        if all(v in (None, '') for v in (pond_raw, date_raw, doc_raw, weight_raw, count_raw)):
            return False
        if _key(pond_raw) in {'kolam', 'total'}:
            return False

        pond = find_pond(pond_raw)
        dt = _date(date_raw)
        doc = _integer(doc_raw, -1)
        weight = _decimal(weight_raw)
        count = _integer(count_raw, -1)

        errors = []
        if not pond: errors.append(f'Kolam {pond_raw!s} tidak ditemukan')
        if not dt: errors.append('Tanggal tidak valid')
        if doc < 0: errors.append('DOC tidak valid')
        if weight is None or weight <= 0: errors.append('Berat SHRIMP harus > 0')
        if count <= 0: errors.append('Jumlah SHRIMP harus > 0')

        def value(field):
            c = col.get(field)
            return ws.cell(r, c).value if c else None

        # ADG Actual tidak dipercaya sebagai angka bebas dari Excel.
        # ABW Last dan ADG tidak boleh dipercaya dari workbook karena parser
        # belum mengetahui siklus aktif. Keduanya dihitung ulang saat konfirmasi
        # import berdasarkan histori database siklus + kolam yang dipilih.
        abw_last = Decimal('0')
        abw_today = _decimal(value('abw_g'), Decimal('0'))
        adg_actual = Decimal('0')

        data = {
            'pond_id': pond.id if pond else None,
            'pond': pond.name if pond else _text(pond_raw),
            'date': dt.isoformat() if dt else '',
            'doc': max(doc, 0),
            'sample_weight_g': str(weight or 0),
            'sample_count': max(count, 0),
            'abw_last_g': str(abw_last),
            'abw_g': str(abw_today),
            'abw_target_g': str(_decimal(value('abw_target_g'), Decimal('0'))),
            'size': str(_decimal(value('size'), Decimal('0'))),
            'adg_weekly_target': str(_decimal(value('adg_weekly_target'), Decimal('0'))),
            'adg_weekly': str(adg_actual),
            'has_adg_weekly': True,
            'adg_cumulative': str(_decimal(value('adg_cumulative'), Decimal('0'))),
            'estimated_sr': str(_decimal(value('estimated_sr'), Decimal('0'))),
            'sr_index_percent': str(_decimal(value('sr_index_percent'), Decimal('0'))),
            'biomass_kg': str(_decimal(value('biomass_kg'), Decimal('0'))),
            'biomass_index_kg': str(_decimal(value('biomass_index_kg'), Decimal('0'))),
            'fcr': str(_decimal(value('fcr'), Decimal('0'))),
            'population': max(_integer(value('population'), 0), 0),
            'population_index': max(_integer(value('population_index'), 0), 0),
            'cumulative_feed_kg': str(_decimal(value('cumulative_feed_kg'), Decimal('0'))),
            'stocking_count': max(_integer(value('stocking_count'), 0), 0),
            'daily_feed_kg': str(_decimal(value('daily_feed_kg'), Decimal('0'))),
            'fr_percent': str(_decimal(value('fr_percent'), Decimal('0'))),
            'index_score': str(_decimal(value('index_score'), Decimal('0'))),
            'notes': _text(value('notes')),
            # Template lebar membawa seluruh metrik final. Template ringkas hanya
            # membawa data dasar sehingga metrik harus dihitung ulang oleh model.
            'preserve_imported_metrics': any(
                field in col for field in (
                    'abw_last_g', 'abw_g', 'abw_target_g', 'size',
                    'adg_weekly', 'adg_cumulative', 'estimated_sr',
                    'biomass_kg', 'fcr', 'population'
                )
            ),
            'provided_fields': sorted(col.keys()),
        }
        rows.append(_result(f'{ws.title}!{r}', data, '; '.join(errors)))
        return True

    for ws in wb.worksheets:
        r = 1
        while r <= ws.max_row:
            normalized = {
                _key(ws.cell(r, c).value): c
                for c in range(1, ws.max_column + 1)
                if _key(ws.cell(r, c).value)
            }
            direct = find_direct(normalized)

            # Template ringkas: seluruh header berada pada satu baris.
            if {'pond', 'date', 'doc', 'sample_weight_g', 'sample_count'}.issubset(direct):
                rr = r + 1
                while rr <= ws.max_row:
                    first = ws.cell(rr, direct['pond']).value
                    if first in (None, ''):
                        break
                    if _key(first) == 'kolam':
                        break
                    append_data(ws, rr, direct)
                    rr += 1
                r = max(rr, r + 1)
                continue

            # Laporan lebar: header grup pada baris r, subheader pada r+1.
            if {'kolam', 'tanggal', 'doc'}.issubset(normalized) and r < ws.max_row:
                wide = wide_mapping(ws, r)
                if {'pond', 'date', 'doc', 'sample_weight_g', 'sample_count'}.issubset(wide):
                    rr = r + 2
                    while rr <= ws.max_row:
                        first = ws.cell(rr, wide['pond']).value
                        if first in (None, ''):
                            break
                        if _key(first) == 'kolam':
                            break
                        append_data(ws, rr, wide)
                        rr += 1
                    r = max(rr, r + 1)
                    continue
            r += 1

    return rows

def parse_siphon(path):
    wb = load_workbook(path, data_only=True)
    rows = []
    for ws in wb.worksheets:
        sheet_pond = find_pond(ws.title)
        header_row = None
        colmap = {}
        for r in range(1, min(ws.max_row, 30) + 1):
            vals = [_key(ws.cell(r, c).value) for c in range(1, ws.max_column + 1)]
            if 'tanggal' in vals and 'doc' in vals:
                header_row = r
                colmap = {v: i + 1 for i, v in enumerate(vals) if v}
                break
        if not header_row:
            continue
        for r in range(header_row + 1, ws.max_row + 1):
            dt = _date(ws.cell(r, colmap.get('tanggal', 1)).value)
            if not dt:
                continue
            pond_raw = ws.cell(r, colmap.get('kolam', 0)).value if colmap.get('kolam') else ws.title
            pond = find_pond(pond_raw) or sheet_pond
            doc = _integer(ws.cell(r, colmap.get('doc', 2)).value, -1)
            dead = _integer(ws.cell(r, colmap.get('mati', 3)).value, 0)
            live = _integer(ws.cell(r, colmap.get('hidup', 4)).value, 0)
            errors=[]
            if not pond: errors.append(f'Kolam {pond_raw!s} tidak ditemukan')
            if doc < 0: errors.append('DOC tidak valid')
            if dead < 0 or live < 0: errors.append('Mati/Hidup tidak boleh negatif')
            data={'pond_id': pond.id if pond else None, 'pond': pond.name if pond else _text(pond_raw),
                  'date': dt.isoformat(), 'doc': max(doc,0), 'dead_count': max(dead,0),
                  'live_count': max(live,0), 'notes': ''}
            rows.append(_result(f'{ws.title}!{r}', data, '; '.join(errors)))
    return rows


def _find_sheet_date(ws):
    for r in range(1, min(ws.max_row, 20)+1):
        for c in range(1, min(ws.max_column, 12)+1):
            if _key(ws.cell(r,c).value) == 'tanggal':
                for cc in range(c+1, min(ws.max_column, c+4)+1):
                    dt=_date(ws.cell(r,cc).value)
                    if dt: return dt
    return None


def parse_parameter(path):
    """Baca parameter harian dari template aplikasi dan format lapangan.

    Mendukung header satu baris (DO Pagi/DO Malam) dan header bertingkat
    (DO dengan subkolom P/M). Nilai DO tidak boleh dibuang diam-diam.
    """
    wb = load_workbook(path, data_only=True)
    rows = []

    for ws in wb.worksheets:
        sheet_date = _find_sheet_date(ws)
        header = None
        colmap = {}

        # Temukan baris header utama.
        for r in range(1, min(ws.max_row, 40) + 1):
            vals = [_key(ws.cell(r, c).value) for c in range(1, ws.max_column + 1)]
            if 'doc' in vals and 'kolam' in vals and any(
                v == 'ph' or v.startswith('ph') for v in vals
            ):
                header = r
                for i, value in enumerate(vals, 1):
                    if value:
                        colmap[value] = i
                break

        if not header:
            continue

        data_start = header + 1

        # Header bertingkat: misalnya kolom DO digabung di baris utama,
        # lalu subheader P dan M berada tepat di bawahnya.
        subheader_row = header + 1
        for c in range(1, ws.max_column + 1):
            parent = _key(ws.cell(header, c).value)
            child = _key(ws.cell(subheader_row, c).value)
            if parent in ('do', 'dissolvedoxygen') and child:
                if child in ('p', 'pagi', 'morning'):
                    colmap['dopagi'] = c
                    colmap['dop'] = c
                elif child in ('m', 'malam', 'night'):
                    colmap['domalam'] = c
                    colmap['dom'] = c
                data_start = max(data_start, header + 2)

        # Beberapa workbook memakai sel header DO yang digabung melintasi
        # dua kolom; nilai DO berada di subheader P dan M.
        for merged in ws.merged_cells.ranges:
            if merged.min_row == header and merged.max_row == header:
                parent = _key(ws.cell(header, merged.min_col).value)
                if parent in ('do', 'dissolvedoxygen'):
                    for c in range(merged.min_col, merged.max_col + 1):
                        child = _key(ws.cell(subheader_row, c).value)
                        if child in ('p', 'pagi', 'morning'):
                            colmap['dopagi'] = colmap['dop'] = c
                        elif child in ('m', 'malam', 'night'):
                            colmap['domalam'] = colmap['dom'] = c
                    data_start = max(data_start, header + 2)

        def col(*names):
            # Exact alias match lebih diutamakan agar "do" tidak tertukar
            # dengan "doc" dan header lain yang kebetulan mengandung teks sama.
            for name in names:
                key = _key(name)
                if key in colmap:
                    return colmap[key]
            # Header template aplikasi menambahkan keterangan P/S pada satu
            # kolom gabungan, misalnya "Tinggi Air P/S" atau "pH P/S".
            # Prefix matching hanya untuk nama field spesifik, bukan "do".
            for name in names:
                key = _key(name)
                if len(key) >= 4:
                    for header_key, column_index in colmap.items():
                        if header_key.startswith(key):
                            return column_index
            return None

        def cell_value(row, column, default=None):
            return ws.cell(row, column).value if column else default

        do_morning_col = col('do pagi', 'dopagi', 'do morning', 'domorning',
                             'do p', 'dop', 'do1')
        do_night_col = col('do malam', 'domalam', 'do night', 'donight',
                           'do m', 'dom', 'do2')
        temperature_col = col('suhu', 'temperature')

        for r in range(data_start, ws.max_row + 1):
            pond_raw = cell_value(r, col('kolam', 'no') or 1)
            pond = find_pond(pond_raw)
            if not pond_raw:
                continue

            doc = _integer(cell_value(r, col('doc') or 2), -1)
            dt = _date(cell_value(r, col('tanggal'))) if col('tanggal') else sheet_date
            wl_m, wl_e = _pair(cell_value(r, col('tinggi air p/s', 'tinggi air', 'tinggiair') or 3))
            ph_m, ph_e = _pair(cell_value(r, col('ph p/s', 'ph') or 4))
            color_raw = _text(cell_value(r, col('warna air p/s', 'warna air', 'warnaair') or 6))
            color_m, color_e = color_raw, ''
            if '/' in color_raw:
                parts = [x.strip() for x in color_raw.split('/', 1)]
                color_m, color_e = parts[0], parts[1]
            tr_m, tr_e = _pair(cell_value(r, col('kecerahan p/s', 'kecerahan') or 7))

            do_morning_raw = cell_value(r, do_morning_col)
            do_night_raw = cell_value(r, do_night_col)
            do_morning = _decimal(do_morning_raw, '')
            do_night = _decimal(do_night_raw, '')
            temperature = _decimal(cell_value(r, temperature_col), '')

            errors = []
            if not pond:
                errors.append(f'Kolam {pond_raw!s} tidak ditemukan')
            if not dt:
                errors.append('Tanggal tidak ditemukan/tidak valid')
            if doc < 0:
                errors.append('DOC tidak valid')
            if do_morning_raw not in (None, '') and do_morning == '':
                errors.append('DO Pagi harus berupa angka')
            if do_night_raw not in (None, '') and do_night == '':
                errors.append('DO Malam harus berupa angka')

            data = {
                'pond_id': pond.id if pond else None,
                'pond': pond.name if pond else _text(pond_raw),
                'date': dt.isoformat() if dt else '',
                'doc': max(doc, 0),
                'water_level_morning_cm': str(wl_m) if wl_m is not None else '',
                'water_level_evening_cm': str(wl_e) if wl_e is not None else '',
                'ph_morning': str(ph_m) if ph_m is not None else '',
                'ph_evening': str(ph_e) if ph_e is not None else '',
                'salinity': str(_decimal(cell_value(r, col('salinitas') or 5), '')),
                'water_color_morning': color_m,
                'water_color_evening': color_e,
                'transparency_morning': str(tr_m) if tr_m is not None else '',
                'transparency_evening': str(tr_e) if tr_e is not None else '',
                'temperature': str(temperature) if temperature != '' else '',
                'do_morning': str(do_morning) if do_morning != '' else '',
                'do_night': str(do_night) if do_night != '' else '',
                'alkalinity': str(_decimal(cell_value(r, col('alkalinitas', 'alkalinity')), '')),
                'notes': _text(cell_value(r, col('catatan', 'notes'))),
            }
            rows.append(_result(f'{ws.title}!{r}', data, '; '.join(errors)))

    return rows


def parse_anco(path):
    wb=load_workbook(path,data_only=True)
    rows=[]
    aliases={
        'pagi1':'anco1_morning','pagia1':'anco1_morning','pagianco1':'anco1_morning',
        'pagi2':'anco2_morning','pagia2':'anco2_morning','pagianco2':'anco2_morning',
        'siang1':'anco1_noon','sianga1':'anco1_noon','sianganco1':'anco1_noon',
        'siang2':'anco2_noon','sianga2':'anco2_noon','sianganco2':'anco2_noon',
        'sore1':'anco1_evening','sorea1':'anco1_evening','soreanco1':'anco1_evening',
        'sore2':'anco2_evening','sorea2':'anco2_evening','soreanco2':'anco2_evening',
    }
    valid={'H','S','SS','-'}
    for ws in wb.worksheets:
        header=None; cols={}
        for r in range(1,min(ws.max_row,30)+1):
            vals=[_key(ws.cell(r,c).value) for c in range(1,ws.max_column+1)]
            if 'tanggal' in vals and 'doc' in vals and any('pagi' in v for v in vals):
                header=r; cols={v:i+1 for i,v in enumerate(vals) if v}; break
        if not header: continue
        def getcol(*names):
            for n in names:
                if n in cols:return cols[n]
            return None
        for r in range(header+1,ws.max_row+1):
            dt=_date(ws.cell(r,getcol('tanggal') or 1).value)
            if not dt: continue
            pond_raw=ws.cell(r,getcol('kolam','no') or 2).value
            pond=find_pond(pond_raw)
            water_col=getcol('airmasukcm','airmasuk','waterincm','waterin')
            weather_col=getcol('cuaca','weather')
            data={'pond_id':pond.id if pond else None,'pond':pond.name if pond else _text(pond_raw),
                  'date':dt.isoformat(),'doc':_integer(ws.cell(r,getcol('doc') or 3).value,0),
                  'feed_code':_text(ws.cell(r,getcol('kodepakan') or 0).value) if getcol('kodepakan') else '',
                  'daily_feed_kg':str(_decimal(ws.cell(r,getcol('ph','pakanharian','pakanhariankg') or 0).value,Decimal('0'))) if getcol('ph','pakanharian','pakanhariankg') else '0',
                  'water_in_cm':str(_decimal(ws.cell(r,water_col).value,Decimal('0'))) if water_col else '',
                  'weather':_text(ws.cell(r,weather_col).value) if weather_col else '',
                  'treatment':_text(ws.cell(r,getcol('treatment') or 0).value) if getcol('treatment') else '',
                  'notes':_text(ws.cell(r,getcol('catatan','notes') or 0).value) if getcol('catatan','notes') else ''}
            errors=[]
            if not pond: errors.append(f'Kolam {pond_raw!s} tidak ditemukan')
            for alias,field in aliases.items():
                c=getcol(alias)
                if c:
                    status=_text(ws.cell(r,c).value).upper() or '-'
                    if status not in valid: errors.append(f'{alias}: status harus H/S/SS/-')
                    data[field]=status if status in valid else '-'
            for field in set(aliases.values()): data.setdefault(field,'-')
            rows.append(_result(f'{ws.title}!{r}',data,'; '.join(errors)))
    return rows


PARSERS={'sampling':parse_sampling,'siphon':parse_siphon,'parameter':parse_parameter,'anco':parse_anco}


def parse_workbook(module,path):
    return PARSERS[module](path)


def build_template(module):
    wb=Workbook(); ws=wb.active; ws.title=MODULE_LABELS[module][:31]
    if module=='sampling':
        headers=['Kolam','Tanggal','DOC','Berat SHRIMP (gr)','Jumlah SHRIMP (ekor)','ADG Weekly Target','Pakan Kumulatif (Kg)','Tebar','F/D Pakan Harian','FR (%)','Populasi Index','Index','Catatan']
        example=['K1',date.today(),30,245,88,0.25,449.8,186386,33,6.51,225000,0.5,'']
    elif module=='siphon':
        headers=['Tanggal','Kolam','DOC','Mati','Hidup','Catatan']; example=[date.today(),'K1',30,0,2,'']
    elif module=='parameter':
        headers=['Tanggal','Kolam','DOC','Tinggi Air P/S','pH P/S','Salinitas','Warna Air P/S','Kecerahan P/S','Suhu','DO Pagi','DO Malam','Alkalinitas','Catatan']
        example=[date.today(),'K1',30,'90/91','7.6/7.8',28,'C/CH','35/30',28,4.5,5.0,120,'']
    else:
        # Template mengikuti seluruh data input pada tabel Cek Anco Harian.
        # Status nafsu makan dan rekomendasi tidak dimasukkan karena dihitung
        # otomatis oleh model dari enam status anco.
        headers=['Tanggal','Kolam','Kode Pakan','DOC','P/H','Pagi A1','Pagi A2','Siang A1','Siang A2','Sore A1','Sore A2','Air Masuk (cm)','Cuaca','Treatment','Catatan']
        example=[date.today(),'K1','6003',30,85,'H','H','H','H','SS','H',3,'Cerah','','']
    ws.append(headers); ws.append(example)
    fill=PatternFill('solid',fgColor='0B3568'); font=Font(color='FFFFFF',bold=True)
    thin=Side(style='thin',color='D9E4F2')
    for cell in ws[1]: cell.fill=fill; cell.font=font; cell.alignment=Alignment(horizontal='center'); cell.border=Border(bottom=thin)
    for i,h in enumerate(headers,1): ws.column_dimensions[get_column_letter(i)].width=max(14,min(28,len(h)+4))
    ws.freeze_panes='A2'; ws.auto_filter.ref=ws.dimensions
    return wb
