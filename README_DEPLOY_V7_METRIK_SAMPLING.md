# Deploy Smart Shrimp Farm V7 — Metrik Sampling

## Isi perbaikan
- ADG Actual dihitung dari selisih ABW dibagi interval hari aktual antar-sampling.
- ADG Accum (ABW/DOC) tidak lagi dipakai sebagai pengganti ADG Actual pada proyeksi.
- SR FR dan SR Index di atas 100% tetap ditampilkan sebagai angka estimasi mentah, tetapi diberi peringatan; tidak diklaim sebagai SR biologis.
- Populasi dan biomassa Index menjadi basis utama estimasi operasional/proyeksi. Nilai FR tetap tersedia sebagai estimasi pembanding.
- FCR interval menggunakan tambahan pakan dan pertambahan biomassa tervalidasi.
- Estimasi panen menggunakan target size dan target ADG pada Master Siklus; bukan pesan generik "mendekati panen parsial".
- Import laporan lebar menghitung ulang metrik turunan dari input dasar.
- Tidak ada perubahan kolom database. Migration 0016 hanya menyelaraskan metadata help_text ADG.

## Pemasangan aman
1. Backup source code dan PostgreSQL sebelum mengganti file.
2. Extract ZIP dari `/var/www/uen` agar folder `smart_shrimp_farm/` menimpa source lama.
3. Jangan menimpa `.env`, `smart_shrimp_farm/settings.py` lokal, virtual environment `env/`, database SQLite lokal, folder `media/`, atau `staticfiles/`.
4. Jalankan:

```bash
cd /var/www/uen/smart_shrimp_farm
source env/bin/activate
python manage.py check
python manage.py migrate
python manage.py test operations.tests_import_sampling --keepdb
```

## Koreksi record Siklus 9
Pastikan ID siklus terlebih dahulu:

```bash
python manage.py shell -c "from cultivation.models import CultivationCycle; print(list(CultivationCycle.objects.values('id','name','status')))"
```

Di database yang sebelumnya ditunjukkan, Siklus 9 memiliki ID 2. Pastikan kembali sebelum menjalankan:

```bash
python manage.py recalculate_sampling_adg --cycle-id 2 --dry-run
```

Periksa bahwa hanya record Siklus 9 yang terdaftar dan ABW Last/ADG sesuai tanggal serta DOC. Jika benar, jalankan:

```bash
python manage.py recalculate_sampling_adg --cycle-id 2
sudo systemctl restart gunicorn
```

Command koreksi hanya memproses siklus yang dipilih. Jangan jalankan tanpa `--cycle-id` jika tidak ingin menghitung ulang semua siklus.
