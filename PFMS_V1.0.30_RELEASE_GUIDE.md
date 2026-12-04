# PFMS V1.0.30 — Release & Upgrade Guide

## Jalur upgrade

Gunakan `pfms-v1.0.30-unified-intake-upgrade-patch.zip` untuk upgrade dari V1.0.29. Gunakan full source ZIP hanya untuk instalasi baru atau bila ingin mengganti direktori source secara keseluruhan.

## Sebelum upgrade

1. Backup repository/source V1.0.29 dan data Google Sheets.
2. Pastikan deployment saat ini menggunakan V1.0.29.
3. Simpan `.streamlit/secrets.toml` secara terpisah. File ini tidak ada di paket.
4. Jangan mengubah header/tab Google Sheets; V1.0.30 tidak membutuhkan migrasi schema.

## Pemasangan patch

1. Extract patch di atas source V1.0.29 dengan mempertahankan struktur direktori.
2. Tinjau `PFMS_V1.0.30_PATCH_MANIFEST.txt` untuk daftar file yang berubah.
3. Pastikan `.streamlit/secrets.toml` milik deployment tetap berada di tempatnya.
4. Commit/push source sesuai workflow deployment Anda.
5. Pastikan konfigurasi `GEMINI_API_KEY` dan `GEMINI_MODEL` tetap tersedia melalui environment/secrets yang sudah digunakan.

## Smoke test staging yang disarankan

1. Buka menu Analisa Objek Lelang.
2. Tempel laporan Jade Sudimoro H1-35 yang disertakan Owner (atau laporan sejenis yang memiliki data lelang, fasilitas, pembanding, risiko, Buyer Demand dan BoQ).
3. Klik `Parse laporan → Langkah 1–4`.
4. Pastikan preview menampilkan data properti, risiko, facilities, comparables, buyer demand dan BoQ.
5. Pastikan data fasilitas 8,0 km dan 20 menit tetap dipisah ke dua field; tidak dihitung rata-rata.
6. Pastikan asking listing tidak berubah menjadi transaksi terverifikasi.
7. Pastikan harga/listing tanpa kutipan sumber yang cocok tampil di unmapped review, bukan di valuasi utama.
8. Pastikan URL tidak dipasangkan otomatis bila domain, bukti listing, atau kedekatannya dengan kutipan tidak konsisten.
9. Terapkan mode isi kolom kosong; periksa Langkah 1–4.
10. Coba parsing ulang laporan identik dan pastikan cache mencegah permintaan Gemini baru.
11. Jalankan analisis Python dan periksa FMV/ARV, Risk Register, RAB, likuiditas, MAO dan Bid Readiness.
12. Uji parser PDF pengumuman lelang resmi secara terpisah untuk memastikan tanggal/klausul KPKNL tetap bisa dicocokkan.

## Prinsip keselamatan data

- Hasil parsing selalu berstatus draft sampai Owner menerapkan dan meninjau.
- Jangan menganggap status hunian, legalitas, atau keselamatan struktur sudah terverifikasi hanya karena terdapat narasi atau foto.
- Diskon exit dan tambahan holding tidak diterapkan tanpa angka serta dasar tertulis di Risk Register.
- Jangan menggunakan estimasi analis dalam laporan sebagai hasil final FMV/ARV tanpa pembandingan Python.

## Batas validasi lokal

Regression dan compile checks dijalankan lokal. Streamlit tidak tersedia di lingkungan build ini; karena itu verifikasi rendering UI, Google Sheets credentials, dan panggilan Gemini produksi harus dilakukan pada staging sebelum digunakan untuk bidding.
