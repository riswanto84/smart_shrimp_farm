# Form Data Sampling — Rumus yang Dipakai Aplikasi

## Input lapangan
- Kolam, Tanggal, DOC
- SHRIMP Berat (gram) dan Jumlah (ekor)
- ADG Weekly Target
- Pakan Kumulatif (kg), Tebar (ekor)
- F/D / Pakan Harian (kg), FR (%), Populasi Index (ekor), Index

## Rumus turunan
- ABW Today = Berat / Jumlah (presisi penuh untuk kalkulasi)
- Size Today = 1000 / ABW Today
- ABW Last = sampling sebelumnya pada siklus dan kolam yang sama, dengan tanggal lebih awal dan DOC lebih rendah
- Interval Sampling = selisih tanggal sampling (hari)
- ADG Actual = (ABW Today − ABW Last) / Interval Sampling (hari); sampling pertama dalam siklus bernilai 0 / belum tersedia
- ADG Accum = ABW Today / DOC (indikator kumulatif, bukan ADG antar-sampling)
- ABW Target = ABW Last + (ADG Target × Interval Sampling)
- Biomassa FR = F/D / FR × 100
- Populasi FR = Biomassa FR × Size Today
- SR FR estimasi = Populasi FR / Tebar × 100
- Biomassa Index = Populasi Index × ABW Today / 1000
- SR Index estimasi = Populasi Index / Tebar × 100
- FCR = Pakan Kumulatif / Biomassa Index (mengikuti workbook sampling yang dipakai)

## Validasi
- SR FR dan SR Index adalah estimasi metode, bukan pengukuran SR biologis langsung.
- Nilai SR estimasi di atas 100% tidak dipotong diam-diam; aplikasi memberi peringatan untuk memeriksa Tebar, F/D, FR, dan Populasi Index.
- Estimasi target size menggunakan target size dan target ADG pada Master Siklus. Jika ADG aktual antar-sampling belum tersedia, target ADG dipakai sebagai asumsi dan ditandai pada keterangan.
- Estimasi target size bukan rekomendasi panen parsial. Keputusan panen tetap mempertimbangkan harga, kesehatan udang, dan kondisi pasar.
