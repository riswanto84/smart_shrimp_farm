# Import Sampling — Validasi dan Hitung Ulang Metrik

Saat import laporan sampling, input dasar dari workbook tetap dibaca. Metrik turunan dihitung ulang oleh model agar konsisten dan tidak membawa nilai yang salah dari siklus sebelumnya.

Input dasar: tanggal, kolam, DOC, berat/jumlah sampel, target ADG, pakan kumulatif, tebar, F/D, FR, Populasi Index, dan Index.

Metrik yang dihitung ulang: ABW Last/Today, Size, ADG Actual, ADG Accum, SR estimasi FR/Index, Biomassa FR/Index, Populasi FR, FCR, dan estimasi target size. FCR memakai tambahan pakan per interval dibagi pertambahan biomassa Index dan hasil panen pada interval.
