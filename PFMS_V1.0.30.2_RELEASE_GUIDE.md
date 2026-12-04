# PFMS V1.0.30.2 — Release & Upgrade Guide

## Upgrade dari V1.0.30.1

1. Buat backup lengkap folder aplikasi dan database Google Sheets sebelum mengganti source.
2. Simpan `.streamlit/secrets.toml` milik environment Anda secara terpisah. File tersebut tidak disertakan di ZIP rilis dan jangan ditimpa dengan file contoh.
3. Ekstrak ZIP V1.0.30.2 ke folder deployment baru atau lakukan penggantian source setelah backup. Jangan mengekstrak di atas folder yang berisi file rahasia tanpa memastikan file rahasia tidak tertimpa.
4. Pertahankan konfigurasi environment dan kredensial yang sudah digunakan oleh deployment Anda. `.streamlit/config.toml` dan `.streamlit/secrets.toml.example` disediakan sebagai file konfigurasi/contoh.
5. Pasang dependency dari `requirements.txt` pada virtual environment aplikasi.
6. Jalankan `streamlit run app.py` pada environment staging terlebih dahulu.

## Dampak terhadap data lama

- Tidak ada perubahan header atau schema Google Sheets yang diperlukan.
- Parser Unified Initial Analysis memakai schema/cache version baru. Draft dari parser versi sebelumnya akan diparsing ulang ketika input dan cache key tidak cocok.
- Baris comparable lama tetap mengikuti flag `ai_exclude_from_primary` dan aturan Market Engine yang sudah ada.
- BoQ lama tetap ada di editor. Periksa prioritas, volume, dan harga satuan; nol/kosong sekarang menandai RAB belum lengkap jika item masuk scope.

## Smoke test setelah deploy

1. Buka aplikasi dan pastikan versi tampil `1.0.30.2`.
2. Masukkan laporan awal yang memuat beberapa listing comparable, dengan kutipan harga dan URL yang terpisah. Pastikan seluruh kandidat bernama tetap tampil di preview/editor, dengan jumlah tervalidasi dan pending yang benar.
3. Pastikan kandidat pending tetap `ai_exclude_from_primary=True` dan tidak masuk review AI pasar. Setelah Owner melakukan verifikasi sumber secara manual, barulah flag dapat diubah.
4. Masukkan laporan yang memuat BoQ dengan item terpetakan dan item di luar Pricebook. Pastikan BoQ hanya dimuat satu kali ke Step 4, subtotal priced tetap terlihat, dan item tanpa rate ditandai belum lengkap.
5. Dengan item dalam scope yang tidak memiliki volume atau harga satuan, pastikan MAO/profit/ROI REPAIR tidak tersedia; analisis AS-IS tetap tersedia bila data pasarnya ada.
6. Pastikan ARV yang lebih rendah daripada FMV AS-IS memunculkan status rekonsiliasi dan tidak menghasilkan MAO REPAIR.
7. Pastikan histori, penyimpanan, dan pembacaan Google Sheets berjalan pada salinan database staging.

## Keamanan

Jangan memasukkan `secrets.toml`, `.env`, file service account, token API, atau file kredensial pribadi ke ZIP, Git repository, atau pesan dukungan. ZIP rilis mengecualikan file-file tersebut.
