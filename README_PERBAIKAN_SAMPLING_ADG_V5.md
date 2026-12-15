# Perbaikan Sampling ADG - V5

## Temuan dari ZIP terbaru
1. Migration `0014_siphon_cycle_scoped_accumulation.py` memanggil
   `_delete_constraint_sql()` dengan argumen tidak lengkap. Pada Django 4.2,
   method tersebut memerlukan template SQL, model, dan nama constraint.
2. Histori ADG sudah difilter berdasarkan `cycle_id` dan kolam, tetapi data lama
   yang keliru tertaut ke siklus aktif masih bisa terbaca jika tanggalnya lebih
   lama. Validasi DOC diperlukan untuk mendeteksi reset DOC pada awal siklus.

## Perbaikan
- Memperbaiki pemanggilan SQL penghapusan constraint pada migration 0014.
- Referensi ABW Last harus berasal dari siklus dan kolam yang sama, tanggal
  sebelumnya, serta DOC yang lebih rendah daripada DOC sampling sekarang.
- Import sampling menerapkan aturan DOC yang sama.
- Perintah `recalculate_sampling_adg` mendeteksi penurunan DOC dan menjadikan
  record tersebut baseline baru (ABW Last=0, ADG=0), tanpa menghapus histori.
- Menambahkan regression test untuk data siklus lama yang salah tertaut ke
  siklus aktif.

## Urutan penerapan
Backup source dan database PostgreSQL terlebih dahulu. Setelah deploy:

```bash
python manage.py check
python manage.py test operations.tests_import_sampling --keepdb
python manage.py shell -c "from cultivation.models import CultivationCycle; print(list(CultivationCycle.objects.values('id','name','status')))"
python manage.py recalculate_sampling_adg --cycle-id ID_SIKLUS --dry-run
python manage.py recalculate_sampling_adg --cycle-id ID_SIKLUS
sudo systemctl restart gunicorn
```

Ganti `ID_SIKLUS` dengan ID Siklus 9 yang sebenarnya. Jalankan koreksi tanpa
`--dry-run` hanya setelah memeriksa hasil simulasi.

## Catatan migration
Perubahan migration 0014 memperbaiki jalur pembuatan database baru/test database.
Jika migration 0014 sudah tercatat sebagai applied pada database produksi,
Django tidak menjalankannya ulang. Jika belum applied, versi yang diperbaiki
akan digunakan. Jangan menghapus database produksi atau menghapus baris dari
`django_migrations` secara manual.

## Rumus ADG
Konvensi aplikasi tetap dipertahankan:
`ADG Weekly = (ABW Today - ABW Last) / 7`.
Sampling pertama pada siklus baru menghasilkan ABW Last=0 dan ADG=0.
