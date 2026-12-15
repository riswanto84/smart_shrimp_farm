# Perbaikan Metrik Sampling V8

- ADG Actual ditampilkan kosong/strip jika belum ada sampling pembanding; ADG Accum tetap merupakan ABW/DOC dengan asumsi berat awal nol.
- SR FR dan SR Index diperlakukan sebagai estimasi rasio populasi terhadap tebar, bukan SR aktual terukur. Populasi Index kosong tidak lagi diisi otomatis dari Populasi FR.
- Biomassa Index hanya dihitung dari Populasi Index yang diinput; tidak fallback diam-diam ke metode FR.
- FCR dihitung per interval: (pakan kumulatif sekarang - sebelumnya) / (biomassa Index sekarang + hasil panen pada interval - biomassa Index sebelumnya). FCR tidak tersedia untuk sampling pertama atau data yang tidak cukup.
- Estimasi panen tetap proyeksi menuju target size siklus, bukan instruksi panen parsial.
- Dashboard, tabel, ekspor dan ringkasan menggunakan basis metrik yang sama.

Migration 0017 hanya memperbarui metadata help_text field FCR; tidak mengubah tipe/kapasitas kolom atau nilai data. Jalankan `python manage.py migrate` dan regression test sebelum koreksi data produksi.
