# Perbaikan Metrik Sampling V7

- ADG Actual dihitung berdasarkan selisih ABW dibagi interval hari aktual antar-sampling pada siklus/kolam yang sama.
- ADG Accum tetap ABW/DOC dan tidak dipakai sebagai pengganti ADG aktual untuk proyeksi.
- SR FR dan SR Index tetap menampilkan estimasi mentah; nilai >100% diberi peringatan, tidak disamarkan menjadi 100%.
- Biomassa FR = F/D / FR × 100; Populasi FR = Biomassa FR × Size.
- Biomassa Index = Populasi Index × ABW / 1000.
- FCR kanonik mengikuti workbook yang digunakan: Pakan Kumulatif / Biomassa Index.
- Estimasi panen dihitung sebagai estimasi tanggal mencapai target size pada Master Siklus, bukan pesan generik "mendekati panen parsial".
- Tidak ada perubahan skema database / migration baru.

Migration 0016 hanya menyelaraskan help_text ADG pada state Django; tidak mengubah tipe/isi kolom produksi.
