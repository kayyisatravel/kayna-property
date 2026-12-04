# PFMS V1.0.30.1 — Patch Notes

## Tujuan
Memperbaiki kegagalan parsing laporan awal terpadu V1.0.30 yang muncul saat Google Gemini SDK memvalidasi response schema Pydantic. Error yang dilaporkan menyebut `exclusiveMinimum` sebagai properti tambahan yang tidak diizinkan.

## Perbaikan
- Mengganti batas schema `gt=0` menjadi `ge=0` agar JSON Schema mengeluarkan `minimum: 0`, yang kompatibel dengan Google GenAI `Schema`.
- Menambahkan `field_validator` Pydantic pada luas objek, luas pembanding, dan harga pembanding. Nilai nol/negatif tetap ditolak saat validasi lokal. Dengan demikian, aturan bisnis tetap strict-positive tanpa mengirim keyword `exclusiveMinimum` ke Gemini.
- Menaikkan `PARSER_SCHEMA_VERSION` menjadi `INITIAL_ANALYSIS_V1.0.30.1` agar cache hasil parsing dari schema lama tidak digunakan ulang.
- Menaikkan `APP_VERSION` menjadi `1.0.30.1` dan memperbarui dokumentasi/tes versi.

## Tidak berubah
- Alur Editor Analisa Awal Terpadu dan pemetaan Langkah 1–4.
- Validasi evidence, URL, fasilitas, risiko, pembanding, dan BoQ.
- Struktur dan header Google Sheets.
- `.streamlit/secrets.toml`, dependencies, dan endpoint Gemini.

## Instalasi
Gunakan patch upgrade dari V1.0.30 ke V1.0.30.1. Backup source sebelum menimpa file. Tidak perlu mengubah API key atau schema database. Restart aplikasi setelah deploy.

## Batas pengujian
Seluruh tes lokal dan kompilasi Python lulus. Google GenAI package dan kredensial deployment tidak tersedia di lingkungan build, sehingga satu uji live parsing di staging tetap wajib.
