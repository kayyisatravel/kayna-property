# PFMS V1.0.27 — Release Guide & Deployment Smoke Test

## Baseline dan target

- Baseline: PFMS V1.0.26.
- Target: PFMS V1.0.27 — Probabilistic Underwriting & Model Governance.
- Release ini overlay terhadap V1.0.26; tidak perlu memasang patch V1.0.25.3 atau V1.0.26 terpisah.

## File perubahan utama

- `app.py`
- `config.py`
- `core/probabilistic_engine.py`
- `core/valuation_ensemble.py`
- `core/comparable_quality.py`
- `core/underwriting.py`
- `services/gemini_parser.py`
- `reports/report_builder.py`
- `tests/test_v127_probabilistic_engine.py`
- `tests/test_v124_static_app_safety.py`
- `docs/PROBABILISTIC_UNDERWRITING_AND_MODEL_GOVERNANCE_V1.0.27.md`
- `README.md`, `CHANGELOG.md`, release notes

## Cara upgrade

1. Backup repository V1.0.26 yang saat ini berjalan.
2. Ekstrak ZIP upgrade patch ke root repository (`kayna-property`) dengan mempertahankan struktur direktori.
3. Izinkan file dengan nama sama diperbarui.
4. Jangan mengganti atau menghapus `.streamlit/secrets.toml`.
5. Commit dan push ke GitHub, lalu tunggu deployment Streamlit Cloud selesai.
6. Pastikan versi aplikasi menunjukkan `1.0.27`.

Full Source ZIP digunakan untuk instalasi/recovery penuh, bukan untuk mengganti repository yang berisi data/secrets lokal tanpa backup.

## Smoke test setelah deploy

### A. Alur analisis biasa
- Buka analisis objek yang sudah ada.
- Pindah Step 1–4 dan kembali antar-step.
- Pastikan Risk Register, Comparable, RAB, foto survei, dan state form tetap tersedia.
- Jalankan underwriting sekali dan simpan analisis.

### B. Monte Carlo
- Pastikan rentang exit, overrun, holding dan reserve use terlihat pada Step 4.
- Jalankan 5.000 iterasi dengan seed default.
- Jalankan kembali dengan seed sama: hasil harus sama.
- Ubah harga exit / overrun / holding; statistik output dan sensitivitas ROI harus berubah.
- Uji 20.000 iterasi untuk memastikan tidak timeout pada resource Streamlit Cloud.
- Uji objek tanpa exit value: sistem harus menyatakan simulasi belum tersedia, bukan membuat frekuensi.
- Pastikan label UI/memo mengatakan “frekuensi simulasi bersyarat”, bukan probabilitas empiris.

### C. Valuation cross-check
- Tanpa sumber cost/rent: hanya Comparable Market Model muncul.
- Isi nilai tanah, luas referensi, alpha, replacement cost, depreciation dan basis sumber: Cost cross-check muncul dengan power-law land size adjustment.
- Jika ARV hanya berasal dari Owner, pastikan memo menampilkannya sebagai Owner assumption, bukan Comparable Market Model, dan tidak memasukkannya sebagai metode independen dalam median cross-check.
- Ubah alpha dari 0,8 ke 1,0: kontribusi tanah harus berubah menjadi linear; jangan mengartikan alpha 0,8 sebagai koefisien pasar yang telah dipelajari.
- Ingat: power-law ini hanya untuk optional Cost Approach cross-check; primary Comparable Market Engine belum diganti menjadi residual-land-per-listing/size-elasticity model pada rilis ini.
- Isi sewa, biaya operasi, cap rate dan basis sumber: NOI capitalization muncul terpisah.
- Hapus operating expense ratio: income approach tidak boleh dihitung.
- Pastikan sistem tidak membuat weighted average arbitrer.

### D. Duplicate comparable
- Masukkan dua listing dengan URL sama atau alamat/dimensi/harga sangat mirip.
- Pastikan sistem memberi flag review.
- Pastikan baris tidak terhapus otomatis.

### E. Memo
- Unduh Markdown, Word, dan PDF.
- Pastikan tabel Monte Carlo, sensitivitas faktor ROI, valuation cross-check dan disclaimer tampil.
- Pastikan narasi Gemini tidak mengubah angka Python atau menyebut frekuensi Monte Carlo sebagai probabilitas riil.

### F. Persistensi
- Simpan hasil analisis.
- Muat ulang objek.
- Pastikan snapshot hasil probabilistik dan cross-check tetap terbaca.
- Pastikan Google Sheets tidak membuat tab/header baru dan tidak kehilangan data historis.

## Batasan pengujian pengembang

Tes lokal tidak menggantikan pengujian live. Validasi Google Sheets, Streamlit Cloud, dan Gemini API harus dilakukan pada deployment pengguna. Jika terjadi error, kirim traceback lengkap dan file `app.py` dari versi yang sedang dideploy agar patch berikutnya dibuat dari source yang benar.

## Validasi lokal rilis

Automated regression suite: **308 passed**. Seluruh Python files berhasil di-compile; ZIP integrity dan pemeriksaan secrets/cache dilakukan saat packaging.
