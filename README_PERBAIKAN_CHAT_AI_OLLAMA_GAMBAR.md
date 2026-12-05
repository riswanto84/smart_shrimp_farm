# Perbaikan Chat AI Ollama: lampiran gambar + AI Tools PostgreSQL

Perubahan:
- `chat_ai/services.py`
  - Menampilkan isi respons error dari Ollama, bukan hanya HTTP 400.
  - Analisis gambar memakai model vision `OLLAMA_VISION_MODEL` dan hanya mengirim system prompt ringkas + pesan user terakhir + gambar.
  - Menghapus opsi `think` yang tidak diperlukan agar kompatibel dengan versi Ollama/model lebih luas.
  - Menambahkan `tool_name` pada balasan role `tool`.
- `chat_ai/ai_tools.py`
  - Menormalkan schema nullable menjadi JSON Schema yang lebih kompatibel dengan tool parser Ollama.
  - Query database tetap melalui Django ORM dan tetap read-only.

## Cara menerapkan

1. Backup project dan database terlebih dahulu.
2. Salin folder `chat_ai` hasil ZIP ini ke project lokal/server, atau minimal ganti:
   - `chat_ai/services.py`
   - `chat_ai/ai_tools.py`
3. Pastikan `.env` menggunakan nama variabel yang dibaca `settings.py`:
   - `OLLAMA_URL=http://localhost:11434` jika Ollama berjalan pada mesin yang sama dengan Django.
   - `OLLAMA_MODEL=llama3.1:8b`
   - `OLLAMA_VISION_MODEL=qwen2.5vl:7b`
4. Pastikan kedua model tersedia pada host Ollama:
   `ollama list`
5. Jalankan pemeriksaan:
   `python manage.py check`
6. Restart Django (runserver/gunicorn sesuai cara menjalankan aplikasi).
7. Uji chat teks, pertanyaan database, lalu unggah satu gambar kecil.

Catatan:
- Jika Django berjalan di mesin berbeda dari Ollama, `localhost` menunjuk ke mesin Django, bukan Mac/server Ollama. Gunakan alamat Tailscale Ollama pada `OLLAMA_URL` dan pastikan akses jaringan/port 11434 diizinkan.
- Jangan membuka port Ollama ke internet publik. Batasi ke localhost atau jaringan privat/Tailscale.
- ZIP ini tidak menyertakan virtualenv, database, media, staticfiles, atau repository `.git`; data pengguna dan lingkungan instalasi tidak ditimpa.
