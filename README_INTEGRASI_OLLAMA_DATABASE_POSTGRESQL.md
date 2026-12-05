# Integrasi Smart Shrimp AI dengan PostgreSQL

## Status implementasi

Chat AI memakai Ollama `/api/chat` dengan tool calling. Tool dijalankan di Django melalui ORM dan bersifat read-only. Ollama tidak menerima kredensial PostgreSQL dan tidak diberi kemampuan menjalankan SQL.

## Data yang dapat dibaca

- Siklus budidaya dan target siklus
- Master kolam, data tebar
- Parameter harian dan kualitas air
- Cek anco dan data pakan harian
- Sampling: ABW, size, ADG, FCR, SR, populasi, biomassa, FR dan index
- Siphon, mortalitas, treatment dan panen
- Ringkasan produksi
- Ringkasan laba rugi melalui mesin P&L aplikasi
- Utang dan piutang per siklus

## Isolasi siklus

Setiap pesan baru memakai siklus yang dipilih pada topbar aplikasi, bukan siklus lama yang tersimpan pada percakapan. Pilihan kolam pada composer membatasi data pada kolam tersebut; pilihan kosong menghapus filter kolam. Tool selalu dipaksa memakai ID siklus dari Django. Jika siklus belum dipilih, queryset siklus dikosongkan dan AI tidak boleh mengambil data lintas siklus.

## Konfigurasi VPS

Atur variabel berikut pada `.env` VPS (gunakan IP Tailscale Mac yang menjalankan Ollama):

```env
DEBUG=False
OLLAMA_URL=http://100.123.107.40:11434
OLLAMA_MODEL=llama3.1:8b
OLLAMA_CONNECT_TIMEOUT=10
OLLAMA_READ_TIMEOUT=300
```

Jangan menaruh password PostgreSQL atau API key di prompt AI. Pastikan port Ollama hanya dapat dijangkau melalui jaringan tepercaya/Tailscale; jangan membuka 11434 ke internet publik.

## Restart dan verifikasi

```bash
python manage.py check
python manage.py test chat_ai
sudo systemctl restart smartshrimp
sudo systemctl status smartshrimp --no-pager
```

## Contoh pertanyaan

- Analisis kondisi seluruh kolam pada siklus yang sedang dipilih.
- Bandingkan ABW, ADG, FCR, SR, dan biomassa semua kolam.
- Tampilkan tren kualitas air 7 hari terakhir.
- Berapa total pakan 30 hari terakhir dan sumber catatannya?
- Apa rekomendasi pemantauan berdasarkan data anco dan sampling terbaru?
- Buat ringkasan keuangan siklus ini.

AI hanya memberikan analisis dan rekomendasi. Tidak ada tool untuk menambah, mengubah, atau menghapus data aplikasi.
