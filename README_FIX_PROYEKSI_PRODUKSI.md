# Perbaikan Proyeksi Dashboard Produksi

## Perubahan
- Proyeksi sampling tetap dibatasi oleh siklus yang dipilih melalui `filter_selected_cycle`.
  Data Siklus 8 tidak dicampurkan ke Siklus 9.
- ABW proyeksi dihitung dari `sample_weight_g / sample_count` jika keduanya tersedia,
  lalu fallback ke `abw_g`.
- ADG aktual hanya diterima jika ada ABW sebelumnya, interval sampling positif,
  pertumbuhan positif, dan laju tidak lebih dari 0,50 g/hari.
- Jika Siklus terpilih belum mempunyai ADG aktual yang valid, proyeksi memakai
  `target_adg` dari Master Siklus sebagai ASUMSI. Tampilan kini menyebutkan dasar
  proyeksi agar tidak disalahartikan sebagai hasil pengukuran.
- Estimasi tanggal/umur mencapai target size dihitung dengan ABW terkini,
  ADG tertimbang populasi, dan DOC terkini setiap kolam.
- Pembanding target DOC menggunakan DOC tertinggi yang telah berjalan sampai hari ini,
  bukan semata-mata `start_date` siklus yang mungkin tidak sinkron dengan data DOC.
- Dashboard menampilkan estimasi DOC saat target size tercapai, nilai ADG proyeksi,
  dan keterangan apakah memakai ADG aktual atau asumsi target.

## File yang diubah
- `operations/views.py`
- `templates/operations/production_dashboard.html`

## Migrasi
Tidak ada perubahan model/database. Tidak perlu menjalankan `makemigrations` atau `migrate`.

## Deploy aman
1. Backup file yang akan diganti:
   `cp operations/views.py operations/views.py.bak`
   `cp templates/operations/production_dashboard.html templates/operations/production_dashboard.html.bak`
2. Ekstrak ZIP ini di direktori sementara.
3. Salin hanya dua file di atas ke project aktif.
4. Jalankan `python manage.py check`.
5. Restart service Gunicorn.
6. Buka Dashboard Produksi dan periksa keterangan basis estimasi.

## Catatan validitas
Jika baru ada satu sampling pada Siklus 9, belum ada interval untuk menghitung ADG aktual.
Tanggal target size tetap merupakan simulasi dengan `target_adg` Master Siklus, bukan
prediksi yang sudah tervalidasi oleh dua atau lebih sampling pada Siklus 9.
