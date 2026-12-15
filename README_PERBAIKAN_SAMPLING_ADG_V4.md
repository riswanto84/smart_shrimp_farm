# Perbaikan Sampling ADG - V4

## Akar masalah
Pada import template sampling lebar, `preserve_imported_metrics=True` membuat `SamplingRecord.save()`
melewati kalkulasi otomatis. Namun proses import sebelumnya masih mempercayai `ABW Last` dari Excel.
Akibatnya nilai ABW Last dari siklus sebelumnya dapat tersimpan dan menghasilkan ADG negatif.

## Perbaikan
1. Saat import, ABW Last diambil dari sampling terdahulu dengan `cycle` dan `pond` yang sama, serta tanggal lebih awal.
2. ADG Weekly dihitung ulang dari ABW Today dan ABW Last dengan rumus aplikasi `(ABW Today - ABW Last) / 7`.
3. Jika belum ada sampling terdahulu pada siklus aktif, ABW Last dan ADG Weekly diisi 0. Data siklus lama tidak dipakai.
4. Ditambahkan management command untuk memperbaiki record yang telanjur tersimpan dengan ABW Last/ADG salah.
5. Ditambahkan regression test agar kasus lintas siklus tidak terulang.

## Pemasangan
Backup source code dan PostgreSQL terlebih dahulu. Extract ZIP ini, lalu salin source ke direktori aplikasi dengan tetap mempertahankan `.env` dan konfigurasi server.

```bash
cd /var/www/uen/smart_shrimp_farm
source env/bin/activate
python manage.py check
python manage.py test operations.tests_import_sampling
python manage.py recalculate_sampling_adg --dry-run
python manage.py recalculate_sampling_adg
sudo systemctl restart gunicorn
```

Command recalculation hanya memproses record yang memiliki `cycle_id` (record legacy tanpa siklus tidak disentuh). Ia menghitung histori secara terpisah per siklus dan kolam. Untuk membatasi ke satu siklus, gunakan:

```bash
python manage.py recalculate_sampling_adg --cycle-id ID_SIKLUS
```

Setelah deployment dan recalculation, buka kembali menu Data Sampling pada siklus yang benar. ABW Last pada sampling pertama suatu siklus akan menjadi 0 dan ADG Weekly 0; sampling berikutnya memakai ABW dari sampling terdahulu pada siklus yang sama.

## Catatan
Rumus ADG Weekly tetap mengikuti konvensi kode aplikasi saat ini, yaitu pembagi 7. Perbaikan ini khusus mengoreksi sumber ABW Last agar tidak tercampur antar-siklus; tidak mengubah data ABW Today, biomassa, SR, FCR, atau catatan historis lainnya.
