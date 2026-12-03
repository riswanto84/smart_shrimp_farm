PERBAIKAN SINKRONISASI PAKAN CEK ANCO -> PARAMETER HARIAN

Perubahan:
1. Parameter Harian membaca nilai P/H dari AncoCheck berdasarkan tanggal, kolam, dan siklus budidaya yang sama.
2. Jika tidak ada catatan Cek Anco yang cocok, nilai DailyParameter.feed_kg lama tetap menjadi fallback.
3. Tabel Parameter Harian menampilkan kolom Pakan (kg).
4. Export Excel dan PDF menggunakan nilai pakan yang sama karena memakai _parameter_rows.
5. Dashboard Parameter Harian menjumlahkan nilai pakan hasil sinkronisasi.
6. Detail Parameter Harian menampilkan pakan harian yang berasal dari Cek Anco.
7. Filter siklus budidaya diterapkan pada daftar/laporan Parameter Harian.

Tidak ada perubahan model atau migrasi database.

Catatan: Sinkronisasi dilakukan saat data ditampilkan/diekspor, tidak menimpa nilai pakan asli yang tersimpan pada DailyParameter maupun AncoCheck.
