# Perbaikan Pakan pada Laporan Parameter Harian

## Perubahan
- Laporan Parameter Harian (PDF dan Excel) kini mengambil nilai pakan P/H dari Cek Anco Harian.
- Pencocokan dilakukan berdasarkan kolam, tanggal, dan siklus budidaya yang sama.
- Prioritas sumber: Cek Anco -> Data Harian Kolam -> nilai `feed_kg` Parameter Harian.
- Nilai dari beberapa sumber tidak dijumlahkan, untuk mencegah pakan terhitung ganda.
- Kode pakan juga menggunakan kode dari Cek Anco/Data Harian jika kode di Parameter Harian kosong.

## File yang diubah
- `operations/views.py` pada fungsi `_parameter_rows`.

## Catatan
Perubahan ini hanya memengaruhi nilai yang disusun untuk laporan PDF/Excel. Tidak ada perubahan model, database, atau migrasi.
