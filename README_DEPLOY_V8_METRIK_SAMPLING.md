# Deploy Smart Shrimp Farm V8 — Metrik Sampling

## Perubahan
- ADG Actual tetap tidak tersedia (`-`) pada sampling pertama; ADG Accum tetap ditampilkan terpisah.
- SR FR dan rasio Populasi Index/Tebar adalah estimasi, bukan SR aktual terukur. Nilai >100% tetap ditandai sebagai anomali, tidak dipotong.
- Populasi Index kosong tidak lagi diisi otomatis dari Populasi FR. Biomassa Index dan rasio Index menjadi tidak tersedia sampai Populasi Index diinput.
- FCR menjadi FCR interval: `(pakan kumulatif sekarang - sebelumnya) / (biomassa Index sekarang + panen dalam interval - biomassa Index sebelumnya)`.
- FCR tidak ditampilkan untuk sampling pertama, baseline biomassa tidak tersedia, feed kumulatif tidak valid/menurun, atau pertambahan biomassa bersih tidak positif.
- Proyeksi target size tetap berupa proyeksi, bukan perintah/rekomendasi panen parsial.
- Tabel, kartu dashboard, ekspor Excel/PDF, dan konteks AI menggunakan penjelasan metrik yang diperbarui.

## Backup sebelum pemasangan
Backup source code dan PostgreSQL terlebih dahulu. Jangan menimpa `.env`, virtual environment, atau database produksi.

## Pemasangan
Ekstrak ZIP di direktori induk proyek (`/var/www/uen`) agar struktur `smart_shrimp_farm/` menimpa source sesuai folder. ZIP ini tidak membawa file `.env`, virtual environment, repository `.git`, maupun database SQLite/backup.

```bash
cd /var/www/uen/smart_shrimp_farm
source env/bin/activate
python manage.py check
python manage.py migrate
python manage.py test operations.tests_import_sampling --keepdb
```

V8 menambahkan migration 0017 untuk memperbarui metadata help_text FCR saja; tipe kolom dan nilai data tidak berubah.

## Recalculate Siklus 9
Periksa ID siklus terlebih dahulu. Pada database yang diperiksa sebelumnya, Siklus 9 adalah ID 2; verifikasi ulang sebelum menjalankan:

```bash
python manage.py shell -c "from cultivation.models import CultivationCycle; print(list(CultivationCycle.objects.values('id','name','status')))"
python manage.py recalculate_sampling_adg --cycle-id 2 --dry-run
```

Jika preview record, siklus, kolam, DOC, dan ABW Last sudah benar, jalankan:

```bash
python manage.py recalculate_sampling_adg --cycle-id 2
sudo systemctl restart gunicorn
```

Perintah recalculate memanggil `SamplingRecord.save()` berurutan per tanggal sehingga ADG, SR estimasi, biomassa, FCR interval, dan proyeksi dihitung ulang. Siklus lain tidak ikut diproses.

## Catatan interpretasi
- FCR interval membandingkan dua sampling pada siklus dan kolam yang sama. Panen di antara tanggal sampling ditambahkan kembali ke pertambahan biomassa.
- Populasi Index harus diisi/ditetapkan dari metode sampling Index. Sistem tidak mengarang nilai Index dari FR.
- SR aktual membutuhkan pengukuran populasi hidup yang tervalidasi; rasio estimasi populasi terhadap tebar bukan pengganti SR aktual.
- Bila FCR tampil `-`, itu berarti belum ada baseline yang cukup, bukan FCR = 0.
