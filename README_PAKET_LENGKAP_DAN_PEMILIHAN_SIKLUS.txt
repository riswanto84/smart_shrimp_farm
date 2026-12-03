SMART SHRIMP FARM — PAKET SOURCE CODE LENGKAP

Paket ini berisi keseluruhan source code aplikasi dari arsip proyek yang diberikan,
dengan integrasi fitur pemilihan siklus budidaya dan isolasi data siklus.

PERUBAHAN TERINTEGRASI
1. Dropdown pemilihan siklus ditampilkan untuk semua pengguna yang sudah login.
2. Endpoint pemilihan siklus dapat dipakai pengguna yang sudah login.
3. Pilihan siklus disimpan pada session browser masing-masing pengguna.
4. Queryset model yang memiliki field cycle_id tidak menampilkan data jika tidak ada
   siklus yang terpilih; jika ada siklus, data dibatasi ke siklus tersebut.
5. Daftar Parameter Harian, status terakhir per kolam, dan hitungan input hari ini
   mengikuti siklus yang dipilih.
6. Kolom salinitas dan keterangan evaluasi salinitas pada Dashboard Parameter Harian
   dipertahankan dari source terbaru yang diberikan.

FILE PENTING YANG SUDAH TERSEDIA
- operations/models.py
- sales/models.py
- seluruh aplikasi Django, templates, static, migrations, dan konfigurasi proyek.

PENTING TENTANG ERROR ModuleNotFoundError: No module named 'operations.models'
File operations/models.py tersedia dalam paket ini. Error tersebut dapat muncul
jika folder project yang dijalankan tidak berisi package operations pada tingkat
yang sama dengan manage.py, atau jika folder yang diekstrak bukan root project.

CARA MENGGUNAKAN PAKET LENGKAP
1. Buat backup folder source proyek aktif.
2. Ekstrak folder smart_shrimp_farm dari ZIP.
3. Pastikan manage.py, operations/, sales/, cultivation/, dan folder konfigurasi
   berada pada satu tingkat di dalam folder smart_shrimp_farm.
4. Jangan menimpa file .env atau database produksi. Keduanya sengaja tidak
   disertakan di ZIP demi melindungi kredensial dan data operasional.
5. Gunakan virtual environment dan dependency yang sudah dipakai proyek:
     source venv/bin/activate
     python manage.py check
6. Jika check berhasil, restart service aplikasi.

GIT (jika ingin mengganti source di repository)
- Backup source dan database terlebih dahulu.
- Salin isi folder source hasil ekstraksi ke working tree repository.
- Pertahankan .env, db.sqlite3, media/uploads, dan file konfigurasi produksi.
- Periksa `git status` sebelum commit agar file rahasia/database tidak ikut terunggah.

BATAS PENGUJIAN
Pemeriksaan sintaks Python untuk file yang diubah dan integritas ZIP telah dilakukan.
Belum dilakukan pengujian runtime penuh dengan database/dependency produksi.
Paket ini tidak menyertakan .env, database SQLite, backup database, atau .git.
