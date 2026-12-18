# Perbaikan Import DO Parameter Harian

## Akar masalah
`operations/excel_import.py::parse_parameter()` sebelumnya mengisi `do_morning`
dan `do_night` dengan string kosong secara tetap, sehingga nilai Excel tidak pernah
masuk ke preview/session import.

## Perbaikan
- Membaca kolom `DO Pagi` dan `DO Malam` dari template resmi aplikasi.
- Mendukung alias `DO P` dan `DO M`.
- Mendukung header bertingkat DO dengan subkolom P/M.
- Mengirim nilai numerik sebagai string desimal ke preview dan session.
- Nilai DO non-numerik yang terisi ditandai error, tidak lagi diam-diam dikosongkan.
- Jalur penyimpanan `DailyParameter` sudah memetakan `do_morning` dan `do_night`,
  sehingga tidak diperlukan migrasi database untuk perbaikan ini.

## File berubah
- `operations/excel_import.py`
- `operations/tests_import_parameter.py` (regression tests)

## Deploy
1. Backup source dan database terlebih dahulu.
2. Ganti file `operations/excel_import.py` di server dengan versi dari ZIP.
3. Jalankan:
   `python manage.py check`
   `python manage.py test operations.tests_import_parameter`
4. Restart service Gunicorn.
5. Unduh ulang template Parameter dari aplikasi, isi data DO, lalu upload dan
   pastikan preview menampilkan `do_morning` / `do_night` sebelum konfirmasi.

Tidak ada migration yang diperlukan.
