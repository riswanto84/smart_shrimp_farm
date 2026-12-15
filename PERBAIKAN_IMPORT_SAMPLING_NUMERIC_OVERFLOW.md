# Perbaikan Import Sampling: Numeric Field Overflow

## Perubahan
- `SamplingRecord.population`, `population_index`, dan `stocking_count` menggunakan `PositiveBigIntegerField` agar aman untuk jumlah populasi/tebar skala tambak.
- Migration `operations.0015_sampling_population_bigint` mengubah tipe kolom database yang sudah ada.
- Proses konfirmasi import menangani `DataError` dan mengembalikan pengguna ke halaman import dengan pesan yang jelas. Batch tetap atomic sehingga tidak tersimpan sebagian jika database menolak nilai.

## Langkah deploy
1. Backup database PostgreSQL terlebih dahulu.
2. Upload/ganti source code dengan versi ini.
3. Aktifkan virtual environment proyek.
4. Jalankan:

   ```bash
   python manage.py migrate operations 0015
   python manage.py showmigrations operations
   ```

5. Pastikan migration `0015_sampling_population_bigint` bertanda `[X]`.
6. Restart service aplikasi (Gunicorn/systemd sesuai konfigurasi server).
7. Ulangi import template sampling.

Jangan menghapus atau mengubah data sampling historis. Migration ini hanya memperbesar kapasitas kolom jumlah populasi dan tebar.

## Verifikasi lokal
`python -m compileall -q operations` berhasil. `python manage.py check` belum dapat dijalankan pada lingkungan pembuat arsip karena Django tidak terpasang di lingkungan tersebut; jalankan pemeriksaan tersebut di virtual environment server/proyek setelah source code dipasang.
