# Pengaturan Ambang Evaluasi Salinitas

Dashboard Parameter Harian menggunakan dua nilai konfigurasi dari environment:

- `PARAMETER_SALINITY_MIN_PPT` (default `10`)
- `PARAMETER_SALINITY_MAX_PPT` (default `35`)

Tambahkan atau ubah nilai berikut pada file `.env` di server jika ingin mengubah rentang yang dipakai untuk menghasilkan catatan risiko:

```env
PARAMETER_SALINITY_MIN_PPT=10
PARAMETER_SALINITY_MAX_PPT=35
```

Nilai default dipertahankan sama dengan aturan aplikasi sebelumnya. Angka tersebut adalah ambang evaluasi aplikasi, bukan pernyataan bahwa rentang tersebut merupakan standar biologis universal. Tentukan ambang operasional berdasarkan kondisi tambak, sumber air, aklimatisasi udang, dan arahan teknis budidaya.

Setelah mengubah `.env`, restart service Django/Gunicorn agar konfigurasi dibaca ulang.
