# PFMS V1.0.30.5 — ChatGPT Direct Intake & Price Reference Sync

- ChatGPT can return a canonical JSON block bracketed by `<<<PFMS_V1.0.30.5_DATA_START>>>` and `<<<PFMS_V1.0.30.5_DATA_END>>>`; PFMS validates it directly in Python without calling Gemini for a second extraction pass.
- Use `PFMS_CHATGPT_PROMPT_TEMPLATE_V1.0.30.5.txt` for screenshot-first KPKNL analysis with Owner-supplied coordinates.
- External SSH/HSPK/AHSP/quotation rates are stored separately as reference rates with their own source unit; rates do not enter effective RAB until the unit and cited amount match the BoQ and Owner explicitly reviews and approves them. SSH material-only rates cannot be used as installed-work rates.
- Python remains the single source of truth for effective renovation cost and all underwriting calculations.

# PFMS V1.0.30.3 — Property Identity, Immutable Intake Archive & Form Restore

V1.0.30.3 strengthens data lineage and reload integrity. Every physical asset keeps its `property_id`; each auction/relisting event receives a stable `auction_event_id`; each underwriting run retains a separate `analysis_id`; and each Unified Initial Analysis archive receives an immutable content-addressed `intake_id`. The archive links the exact pasted source, complete AI extraction/Preview for Steps 1–4, Owner apply status/mode/warnings, and the reviewed operational inputs used by Python. When a property is loaded, the latest linked archive is restored and prior saved intake versions can be selected for preview without overwriting operational Step 1–4 data unless the Owner explicitly applies them. Form restoration now captures editable `na_*` fields, restores survey/structure details and Risk Register data, and excludes transient Streamlit buttons/uploads. A conservative duplicate-identity gate blocks a new analysis when certificate number, auction URL, matching lot+address, or exact unit name+unit-specific address identifies an existing physical property. Google Sheets receives additive `INITIAL_ANALYSIS_INTAKES` and `AUCTION_EVENTS` tabs plus trailing Risk Register columns; existing data tabs and rows are not replaced. Python remains the underwriting source of truth; Gemini only extracts and interprets source information.

# KAYNA PROPERTY MANAGEMENT SYSTEM

**Current release: V1.0.30.3**

V1.0.30 adds a unified initial-analysis intake: Owner pastes one complete research/underwriting narrative, Gemini extracts structured data for existing Steps 1–4 in one logical request, and Python validates evidence, normalizes units, protects unverified claims, applies deterministic Pricebook rates, and prepares a reviewable draft. Cache keys include the parser schema and model; recent session results and the existing DOCUMENTS extraction store prevent redundant calls. Owner approval remains required before applying parsed data.

# PFMS V1.0.30.3 — Persistence Governance & Property Identity

- One physical property retains one `property_id`; each underwriting refresh receives a new `analysis_id`.
- Added conservative duplicate checking before creating a new property, including exact unit-specific address + exact name when certificate/URL/lot code is unavailable. Name alone never triggers a match.
- Added `INITIAL_ANALYSIS_INTAKES` immutable archive: exact pasted source, source hash, full AI extraction, Preview for Steps 1–4, evidence/conflicts/warnings, apply status/mode, and Owner-reviewed Python inputs are linked by `property_id` + `auction_event_id` + `analysis_id`. Intake IDs are content-addressed, so changed source/reviewed inputs create a new archive version rather than overwriting the previous one.
- Loading a saved property restores the latest linked preview and allows browsing earlier intake versions; switching archived preview does not alter operational Step 1–4 fields until Owner explicitly applies it.
- Editable form-state snapshot restores fields added in newer versions, including facade AI/manual text, survey notes, building age, Owner visual structure assessment, structure assessment notes, Risk Register fields and location intelligence snapshot.
- Expanded Risk Register persistence to retain exit discount, holding delay, impact basis and hard-stop confirmation in dedicated columns and the complete payload.
- Corrected decimal restoration helper and excluded transient action-button state from persisted form snapshots.
- Existing records without an intake archive cannot recover the exact original pasted narrative retroactively; they continue to load their saved structured inputs.
- Additive Google Sheets migration only: create `INITIAL_ANALYSIS_INTAKES` and append new Risk Register columns. No credentials or `.streamlit/secrets.toml` are modified.

# PFMS V1.0.30.2 — Comparable Review, Unified BoQ & Underwriting Cost Gate

V1.0.30.2 retains every named comparable candidate in the existing editor, but only candidates with matching listing evidence, price proof and individually linked URL are active in valuation. Pending candidates remain visibly flagged and excluded from the Market Engine. The unified BoQ is the Step 4 source of truth; the legacy second Gemini pass is skipped when it is already present. Missing/zero prices or volumes keep RAB incomplete and block REPAIR profit/ROI, stress test, Monte Carlo and MAO, while the independent AS-IS analysis remains available. A calculated ARV below FMV AS-IS also triggers a mandatory review gate. No Google Sheets schema migration is required.

# PFMS V1.0.30.1 — Unified Initial Analysis Intake Schema Compatibility Fix

V1.0.30.1 is a compatibility patch for V1.0.30. It fixes Gemini response-schema validation for the unified initial-analysis parser while preserving strict local validation that property/comparable areas and comparable prices must be positive. Existing input workflow, field mapping, cache design and Google Sheets schema are unchanged.


V1.0.30 builds on V1.0.29 Location Intelligence & Risk-Adjusted Underwriting. It adds one narrative editor that maps auction/property identity, survey/location/risk, market comparables, Buyer Demand and BoQ into the existing four-step workflow. Existing editors remain available for review and correction. The parser does not confirm legal status, occupancy, structure safety, route distances, verified transactions or financial risk adjustments without matching source evidence. It does not migrate Google Sheets headers or overwrite `.streamlit/secrets.toml`.

PFMS menyusun studi kelayakan properti lelang dengan tiga peran: Python menghitung biaya/ROI/MAO/skenario secara deterministik; Gemini Flash bertindak sebagai Analis Senior yang menafsirkan trade-off, risiko, blind spot dan opsi; Owner tetap mengambil keputusan final. Status referensi model, Bid Readiness, dan keputusan Owner ditampilkan terpisah.

Data pasar yang terbatas, akses interior yang belum tersedia, RAB yang belum terukur, atau dana yang baru akan tersedia dapat dimasukkan sebagai asumsi/allowance dan diuji melalui skenario. Angka provisional diberi label; data tidak disamarkan menjadi fakta terverifikasi. Tanpa dasar exit value yang defensible, sistem tidak akan mengarang ROI/MAO. Lihat `docs/AI_FEASIBILITY_COPILOT_V1.0.25.2.md` dan `docs/KAYNA_FLIP_UNDERWRITING_POLICY_V1.0.25.2.md`.

Source mempertahankan alur empat langkah, automatic ranking V1.0.25, histori dan skema Google Sheets. V1.0.26 adalah Financial Stress Test & BEP dan V1.0.27 adalah Probabilistic Underwriting; fitur Auction Lifecycle dan Same-Property/Relist belum termasuk.

# PFMS V1.0.24 — Runtime Stability & Sequential Auction Analysis

V1.0.24 memperbaiki deklarasi helper date picker agar tersedia sebelum authentication/page routing, menambahkan static scan untuk global reference yang belum didefinisikan/diimpor, serta memperkuat perpindahan langkah Analisis Objek Lelang. Pengguna mengisi 4 langkah berurutan (Data Lelang & Legal → Survei & Risiko → Pembanding → Biaya & RAB); tombol Analisa/Update Data hanya tampil pada langkah terakhir ketika data wajib sudah lengkap.

Informasi pelunasan ditampilkan sebagai estimasi internal lima hari kerja Senin–Jumat setelah tanggal menang aktual. Sebelum menang, tanggal dari jadwal lelang hanya simulasi. Sistem tidak lagi membawa kalender hari libur tahunan di dalam kode; pengumuman/konfirmasi KPKNL tetap menjadi acuan resmi.

# PFMS V1.0.22 — Kebijakan Underwriting Kayna Property

V1.0.22 menetapkan kebijakan flipping Kayna Property: minimum Project ROI all-in 20%, target 30%, profit bersih minimum Rp50.000.000, target holding period 90 hari, dan batas maksimum 180 hari. Tidak ada batas maksimum ROI. Quick Sale ARV menjadi dasar actionable Maximum Bid; Base ARV dan Upper ARV hanya analisis sensitivitas. Lihat `docs/KAYNA_FLIP_UNDERWRITING_POLICY_V1.0.22.md`.

# Kayna Property Management System (PFMS) — V1.0.21

Aplikasi Streamlit untuk underwriting rumah lelang, keputusan bidding, pengelolaan properti yang dimenangkan, dan pencatatan track record sampai aset terjual.

**Prinsip utama: SELL FIRST BEFORE BUYING.** Python menjadi sumber kebenaran semua kalkulasi; Gemini membantu ekstraksi dan review. Google Sheets menjadi database utama.

## V1.0.21 — Complete Investor Financial Schedules & Executive Dashboard

- The proposal includes detailed total capital to pre-sale, cash requirement/risk reserve, and sale cost/net proceeds/profitability matrices for the limit, middle and upper bid scenarios.
- The initial screen is a branded Kayna Property Management System dashboard with auction/deposit deadlines, active-project budget exposure, physical renovation progress, and actionable project alerts.
- Dashboard summaries use cached Google Sheets rows and local Python calculations; no additional Gemini calls or worksheet migrations are introduced.
- Active-project progress is duration-weighted from explicit work-item status and displays tracking coverage; payments are not treated as completion evidence.
- Proposal tables preserve the cleaner V1.0.18-style layout and all metric grids remain within four columns.

## V1.0.20 — Proposal Investasi Properti & Accurate Renovation Progress

- Investor-facing document title is now **Proposal Investasi Properti**. Tables use the cleaner V1.0.18-style layout with V1.0.19 navy styling and minimum 11 pt fonts.
- Comparable table uses full address, asking price, LT/LB and URL/source without duplicate address columns. Bid/capital and sale-profitability tables use numeric bid amounts as the first column.
- RAB includes a full-Rupiah subtotal per work item, a total row, and fast/base/slow duration per task from the same estimator used by the overall renovation schedule.
- Active project renovation progress is duration-weighted from physical work-item status, with explicit tracking coverage. Unupdated data shows “Belum diperbarui”, not a misleading 0%; payment is not evidence of physical completion.
- Portfolio appendix differentiates active and completed projects, including actual closing proceeds, selling costs, net profit and realized ROI.

## V1.0.17 — Deterministic Sidoarjo Pricebook, RAB Subtotals & Investor Memo

- Renovation scope identification remains AI-assisted, but unit prices used in financial calculations are now deterministic Python pricebook rates. Gemini is explicitly instructed not to generate unit rates; unmatched scopes remain visibly unpriced until a manual quotation/override is supplied.
- User-entered manual price overrides are locked across subsequent recalculations and parser passes. Matched pricebook rows record a version and as-of date; any Gemini rate is retained only as a cross-check note and never changes the calculation.
- Added Sidoarjo 2026 SSH component anchors to the UI. The pricebook is an internal installed-work screening allowance (materials + labour), not an official all-in SSH/HSPK rate. The official SHS references selected material components; AHSP provides the methodology for labour/material/equipment coefficients and cost build-up. See `docs/PRICEBOOK_RAB_AUCTION_DATES_INVESTMENT_MEMO_V1.0.17.md`.
- The RAB shows item-level low/base/high unit rates and line subtotals, plus grouped subtotals per work package. Totals are recalculated in Python after a user edit.
- Auction date and deposit deadline are populated from the uploaded official auction notice, with separate evidence quotes and document provenance. No relative-date guessing is performed. This is document parsing, not a live KPKNL API crawler. A prior document cached under the older extraction schema is parsed once again.
- Investment Memo is available in Word and Markdown. It contains an executive summary, auction data/evidence, property/legal/survey, market comparables, detailed RAB with subtotals, capital and return scenarios, bid strategy, risk register, funding, and due diligence. Filenames include the property name and lot code.
- Memo generation is local Python from the analysis snapshot: no additional Gemini request and no large binary document added to Google Sheets.
- Existing user dashboard customization is preserved; all metric layouts remain at no more than four columns.

## V1.0.16 — Scope Deduplication, Durable Sheets Payloads & Practical Market Estimates

- Explicit user BoQ rows are authoritative. Generated Python/AI rows that overlap the same work surface or task are removed with an audit reason; distinct protection, inspection, waterproofing and repair work remain separate.
- Site cleanup is distinguished from site protection. If BoQ includes debris/old-item removal only, the generic preparation allowance is re-scoped to protection and preparation; if the BoQ already includes both, the generated pack is suppressed.
- Large JSON snapshots are compressed and, when still above the safe single-cell size, stored in 40,000-character chunks on an additive `PAYLOAD_CHUNKS` tab. Reads transparently reassemble and checksum-verify the original snapshot; partial writes can be repaired on retry.
- Comparable parsing accepts escaped Markdown numbering (`1\.`), exact URLs and portal root domains. Root-domain sources remain usable for an indicative estimate but are not treated as verified individual listing pages.
- The market engine separates indicative valuation from the final GO audit gate: three valid cash-market comparables can produce an indicative range; READY/GO-grade evidence still requires at least five individual listing URLs with a captured date and sufficient data-quality index.
- Comparables can use Haversine straight-line distance or a manually entered distance in metres. Administrative village/district borders do not disqualify a nearby property.
- Primary/developer listings, secondary/resale listings and unknown market segments receive different weights. Over-credit/take-over schemes are kept separately and are not blended into cash asking-price comparables.
- All dashboard and result metric rows use no more than four columns; the customised active-project realised-budget metric remains intact.

## V1.0.15 — Auction-Grade RAB Allowances & Geographic Comparable Valuation

- Every explicit user BoQ row with a valid quantity and unit remains in the underwriting allowance, including hidden interior/MEP work; hidden items are marked low-confidence rather than silently excluded.
- Python fills matching missing AI rates from a transparent Surabaya–Sidoarjo screening catalogue with low/base/high rates. Unit/quantity mismatches remain unpriced; all catalogue rates are screening assumptions, not vendor quotations or an official HSPK schedule.
- Separate hidden-condition reserve is included when the interior has not been inspected. It is configurable and must not be confused with the ordinary renovation contingency.
- Duplicate visual guidance is suppressed where the user BoQ already budgets the same canopy frame, fence painting, roof, damp-wall, cleaning, facade or floor scope. Distinct inspection allowances remain.
- Comparable relevance is driven by coordinates and Haversine straight-line distance, not village/district/project-name boundaries. A nearby listing 500m across an administrative border remains eligible and receives the highest proximity tier.
- Comparable similarity considers land/building area, bedrooms, bathrooms, road width, orientation, certificate, access and condition; the user or reviewed AI may enter an explicit adjustment percentage before weighted-median reconciliation.
- All dashboard/result metric grids are limited to four columns; the user's customised dashboard metric for active-project realised budget is preserved.

## V1.0.13 — User BoQ Pricing Reliability & Analysis-to-Active Integration

- Preserve detailed user BoQ rows and match Gemini unit rates by stable item code or exact normalized work-item name.
- Add an optional one-call Gemini price-only pass for missing user BoQ rates; quantity, unit and scope are unchanged.
- Separate assumption-based interior/MEP works from visible/confirmed base RAB items.
- Show geometry mismatch warnings without rewriting property area facts or scaling user quantities.
- When a stored analyzed prospect becomes WON/ACTIVE, seed an opening project budget from the analysis snapshot using the actual winning price if no manual budget already exists.
- Preserve pre-bid decision and cash as historical evidence; display current liquidity separately from Investor Cashflow.
- Existing Google Sheets tab names and financial formulae are preserved.

## V1.0.12 — RAB Evidence Guardrails & Auction Bid Logic Audit

- Renovation category follows the user's primary category statement; a conditional warning that defects could later require heavy renovation does not reclassify the current property by itself.
- Local front-canopy roof, damp-wall, carport rabat, fence and facade-refresh scopes are separated to prevent overlapping work from being priced twice. Unknown dimensions remain blank until measured.
- Structural replacement, whole-roof replacement, interior damage and occupancy status are not inferred from a facade photo. Interior and occupancy uncertainties are presented for inspection/confirmation.
- Partial priced RAB values are explicitly labelled as subtotals, never a complete budget. Every item retained in the base budget must have a measured quantity and conservative unit price before GO.
- Bidding tiers are anchored at the auction limit. A target-ROI ceiling below the limit is displayed only as a theoretical diagnostic, never as an actionable bid. Without a confirmed auction increment, legal bid and walk-away remain blank.
- Occupancy reporting is grounded in the user's survey field; the AI is explicitly prevented from interpreting belongings, plants, cloths or dark interiors as proof of occupancy/vacancy.
- Unit-rate estimates are disclosed as generic screening estimates unless a current official/local price book or verified contractor quotations are provided.

## V1.0.11 — Financial Ledger Safety & Condition-Driven Renovation RAB

- Dashboard now shows total active-project budget, paid actual, unpaid commitment and remaining forecast, including a per-property budget breakdown.
- Paid transaction history can be corrected through a dedicated form. The same transaction is updated, the before/after state is audited, and linked commitment/forecast balances are reconciled.
- New/edit transaction, budget, milestone, progress and closing operations require a clear user confirmation before saving.
- Budget and commitment/forecast editing sections are collapsed by default; visible tables are read-only unless the user intentionally opens an edit/add section.
- Date fields for auction, deposit/payment deadlines, SHGB expiry, survey, milestones, comparable publication dates and date found use date pickers; unknown dates remain empty rather than guessed.
- Renovation RAB is selected from described defects and visual evidence, not just the category label. Local canopy/roof damage, damp walls, carport cracks, fence and cleanup may produce specific line items.
- Interior unknowns are shown as inspection priorities and separate scenario ranges; they are not claimed as visible damage or silently added to base RAB.

## V1.0.10 — Guided Project Finance Input & Auction-Win Conversion

- Realisasi historis dan budget tidak lagi diisi melalui dataframe editor. Pengguna memilih Kategori → Subkategori → Item/Lingkup, lalu mengisi nominal dan tanggal melalui formulir.
- Tabel realisasi dan budget di Properti Aktif menjadi tampilan saja; budget yang ada tetap dapat dipilih dan diubah melalui formulir khusus.
- Tanggal pembayaran dan jatuh tempo menggunakan date picker.
- Database & History menampilkan nama properti, alamat, kode lot, dan Property ID pada pilihan objek.
- Prospect yang berhasil dimenangkan dapat dipindahkan menjadi WON dengan mencatat harga menang, tanggal, dan deposit. Snapshot analisis sebelumnya tetap dipertahankan dan objek muncul pada Properti Aktif.
- WON menandakan berhasil menang lelang; setelah mulai dikelola melalui halaman Properti Aktif, status dapat berubah menjadi ACTIVE.

## V1.0.9 — Project Onboarding, Ledger & AI-Assisted Market Review

- Daftarkan proyek yang sudah dimenangkan atau diperoleh sebelum PFMS digunakan tanpa membuat underwriting historis palsu.
- Catat pembayaran nyata pada `COST_ACTUALS`, dan pisahkan budget, komitmen belum dibayar, forecast tersisa, serta cadangan risiko.
- Pantau Budget vs Actual per item pekerjaan; pembayaran dapat ditautkan ke item budget dan mengurangi saldo komitmen atau forecast yang dipilih.
- Komitmen belum dibayar di proyek aktif mengurangi kas siap investasi secara otomatis. Jangan input komitmen yang sama kembali sebagai Cashflow Event.
- Gemini dapat meninjau hingga 20 comparable yang diberikan pengguna, menilai kecocokan/gap/outlier dan menyarankan penyesuaian terbatas. Saran harus ditinjau dan diterapkan pengguna; Python tetap menghitung ARV.
- Data comparable yang sedikit masih dapat menghasilkan ARV indikatif dengan rentang dan haircut ketidakpastian lebih besar. Data minim tidak boleh diubah menjadi kepastian palsu.
- Tidak ada live web search otomatis di fitur evaluasi AI ini: pengguna memasukkan listing/narasi/URL yang dimiliki. Gemini tidak membuat harga transaksi, URL atau fakta yang hilang.

## Fitur V1

- Upload PDF/screenshot pengumuman lelang; Gemini 3.5 Flash-Lite mengekstrak metadata dan menilai kondisi fasad dalam satu panggilan terstruktur.
- Hasil ekstraksi otomatis mengisi field Streamlit. Data yang tidak ditemukan tetap kosong; pengguna memeriksa dan mengoreksi sebelum analisis.
- Form survei, status hunian, biaya dan waktu penguasaan, unggahan foto survei, dan risk register terpandu dengan preset risiko serta mitigasi yang dapat diedit.
- Draft RAB renovasi per pekerjaan dibuat dengan satu klik Gemini berdasarkan screenshot/PDF pengumuman, maksimal lima foto survei, deskripsi kondisi terkini dan data luas/lokasi. Harga satuan konservatif diisi sebagai estimasi indikatif, tetap dapat diedit dan wajib disetujui pengguna.
- Comparable pasar: tempel narasi beberapa listing (judul bernomor + bullet) lalu klik **Parse narasi dengan Gemini AI**. AI mengelompokkan setiap properti menjadi satu baris tabel terstruktur; CSV/TSV dan `st.data_editor` tetap tersedia sebagai alternatif. Listing divalidasi, dideduplikasi, diberi bobot kesetaraan/kebaruan, lalu dihitung menjadi conservative/base/optimistic ARV.
- Data comparable yang tidak disebutkan (misalnya LB, kondisi, akses, URL langsung, tanggal publikasi) tetap kosong dan menurunkan confidence; tidak diisi tebakan. Nama portal/sumber yang disebut pengguna disimpan sebagai provenance. Untuk GO final, lima comparable harus memiliki URL listing langsung dan tanggal ditemukan; portal name saja hanya cukup untuk valuasi indikatif.
- Analisis parsial tetap dapat dijalankan dengan data KPKNL seadanya. Sistem menghitung biaya yang sudah bisa dihitung; bila ARV belum tersedia, profit/ROI dibiarkan null dan status HOLD. Bila data pasar yang tersedia sudah menunjukkan ceiling bid di bawah limit, sistem dapat menampilkan DO NOT BID/Walk Away meski belum memenuhi gate GO.
- Financial engine Python: bea lelang, BPHTB, PNBP/BPN/roya/admin, penguasaan, renovasi, contingency, holding, biaya penjualan, profit, ROI proyek dan annualized ROI.
- Tangga bidding mengikuti Kebijakan Flipping Kayna terbaru: Project ROI all-in minimum 20%, target 30%, profit bersih minimum Rp50 juta, target durasi 90 hari dan maksimum 180 hari. Tidak ada batas maksimum ROI. Maximum Bid dihitung dari Quick Sale ARV dan wajib memenuhi seluruh gate; Base/Upper ARV hanya sensitivitas.
- Investor cashflow: real cash diinput user, outflow mendatang hanya mengurangi kapasitas bila dikonfirmasi user, cadangan likuiditas 10–20%.
- Simpan semua keputusan (GO, CONDITIONAL GO, HOLD, DO NOT BID) sebagai opportunity dan snapshot analisis.
- Lifecycle aset WON/ACTIVE/SOLD, milestones, biaya aktual, closing, dan track record.
- Google Sheets CRUD dengan normalisasi seluruh sel (NaN/Inf/pd.NA/NaT menjadi kosong/null), cache pembacaan 300 detik, manual refresh, batch append dan retry/backoff untuk error sementara.
- Gemini schema menggunakan model Pydantic dengan properti tetap (tidak memakai dynamic dictionary `additionalProperties`) agar kompatibel dengan Gemini Developer API.
- Optional Google Drive archive untuk dokumen dan foto.

## Struktur proyek

```text
property-flipper-management-system/
├── app.py
├── config.py
├── core/
│   ├── calculator.py
│   ├── decision_engine.py
│   ├── lifecycle.py
│   ├── liquidity.py
│   ├── market_engine.py
│   ├── maximum_bid.py
│   ├── risk_engine.py
│   ├── underwriting.py
│   └── utils.py
├── services/
│   ├── comparable_importer.py
│   └── gemini_parser.py
├── storage/
│   ├── drive_storage.py
│   └── gsheets_db.py
├── reports/report_builder.py
├── templates/property-flipper-gsheets-template.xlsx
├── tests/
├── requirements.txt
└── .streamlit/
    ├── config.toml
    └── secrets.toml.example
```

## A. Menjalankan di Windows

Disarankan Python 3.11 atau 3.12.

1. Ekstrak ZIP ke folder lokal.
2. Buka PowerShell di folder proyek.
3. Buat virtual environment dan install dependencies:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

4. Salin `.streamlit/secrets.toml.example` menjadi `.streamlit/secrets.toml`.
5. Isi konfigurasi `APP_PASSWORD`, Gemini, Google Sheets, dan service account seperti bagian berikut.
6. Jalankan:

```powershell
streamlit run app.py
```

Jika Google Sheets belum dikonfigurasi, aplikasi masuk mode sesi sementara. Data lokal tidak dijamin tersimpan setelah sesi/browser/app berakhir. Untuk penggunaan nyata, konfigurasikan Google Sheets.

## B. Menyiapkan Google Sheets

1. Buat atau pilih Google Cloud project.
2. Aktifkan **Google Sheets API**. Aktifkan **Google Drive API** hanya jika ingin arsip dokumen/foto ke Drive.
3. Buat Service Account di Google Cloud Console → IAM & Admin → Service Accounts.
4. Buat JSON key untuk service account. Simpan file JSON secara aman; jangan commit ke GitHub.
5. Buat Google Spreadsheet kosong atau impor `templates/property-flipper-gsheets-template.xlsx` ke Google Sheets.
6. Salin Spreadsheet ID dari URL. Contoh URL: `https://docs.google.com/spreadsheets/d/SPREADSHEET_ID/edit`.
7. Bagikan spreadsheet kepada `client_email` milik Service Account dengan akses **Editor**.
8. Jika memakai Google Drive archive, buat folder Drive, bagikan folder ke email Service Account sebagai Editor, lalu isi `DRIVE_FOLDER_ID`.
9. Isi `SPREADSHEET_ID` dan object `google_service_account` di Streamlit Secrets.

Saat aplikasi pertama kali terhubung, `gsheets_db.py` akan membuat tab yang belum ada dan menyiapkan header. Jika memakai template, nama tab dan urutan header jangan diubah.

### Batas Google Sheets API

Aplikasi memakai cache 300 detik, tombol Refresh Data, batch append untuk beberapa baris comparable/risk, dan exponential backoff pada 429/5xx. Batas standar Google Sheets API adalah 300 read/write request per menit per project dan 60 per menit per user per project. Batch request dihitung satu request. Ini bukan izin untuk membuat polling agresif; pertahankan manual refresh dan hindari refresh berulang.

## C. Menyiapkan Gemini API

1. Buka Google AI Studio: https://aistudio.google.com/apikey
2. Buat API key untuk Google Cloud project yang digunakan.
3. Masukkan API key di `GEMINI_API_KEY` pada Secrets.
4. Gunakan model default `gemini-3.5-flash-lite`.

Versi V1 sengaja menggunakan satu model saja tanpa fallback otomatis agar konsumsi kuota dapat dikendalikan. Model hanya dipanggil saat tombol Parse, Review Investasi atau Review Portfolio ditekan. Ekstraksi dokumen disimpan berdasarkan hash di tab DOCUMENTS agar file identik dapat memakai cache database setelah analisis disimpan.

Penanganan error:
- 429: berhenti tanpa retry otomatis; periksa RPM/TPM/RPD di AI Studio.
- 503/500/502/504: retry terbatas dengan jeda meningkat, lalu tampilkan error.
- Tidak ada Google Search grounding otomatis pada konfigurasi Free Tier V1. Comparable dimasukkan manual oleh pengguna.

**Privasi:** jangan unggah NIK, nomor rekening, tanda tangan, nomor telepon pribadi atau data sensitif debitur yang tidak diperlukan. Free Tier Google AI Studio dapat memiliki ketentuan penggunaan data untuk peningkatan produk; periksa ketentuan terbaru sebelum mengirim dokumen sensitif.

## D. Streamlit Community Cloud dan GitHub

1. Buat repository GitHub (disarankan private).
2. Upload seluruh isi folder proyek, termasuk folder `.streamlit` tetapi **jangan** mengunggah `secrets.toml` yang asli. File `.gitignore` sudah mengecualikannya.
3. Buka https://share.streamlit.io/ dan masuk dengan GitHub.
4. Pilih **Create app**.
5. Pilih repository, branch `main`, dan main file path `app.py`.
6. Deploy.
7. Buka **App settings → Secrets**, lalu tempel isi secrets TOML.
8. Reboot aplikasi setelah mengubah secrets atau dependencies.

`APP_PASSWORD` wajib diisi. Aplikasi akan mengunci akses bila password belum diatur. Gunakan password kuat dan jangan membagikannya.

## E. Contoh Streamlit Secrets

Lihat `.streamlit/secrets.toml.example`. Bentuknya:

```toml
APP_PASSWORD = "GANTI_PASSWORD_KUAT"
GEMINI_API_KEY = "API_KEY_GOOGLE_AI_STUDIO"
GEMINI_MODEL = "gemini-3.5-flash-lite"
SPREADSHEET_ID = "ID_GOOGLE_SPREADSHEET"
DRIVE_FOLDER_ID = "ID_FOLDER_DRIVE_OPSIONAL"

[google_service_account]
type = "service_account"
project_id = "PROJECT_ID"
private_key_id = "PRIVATE_KEY_ID"
private_key = "-----BEGIN PRIVATE KEY-----\n...\n-----END PRIVATE KEY-----\n"
client_email = "SERVICE_ACCOUNT_EMAIL"
client_id = "CLIENT_ID"
auth_uri = "https://accounts.google.com/o/oauth2/auth"
token_uri = "https://oauth2.googleapis.com/token"
auth_provider_x509_cert_url = "https://www.googleapis.com/oauth2/v1/certs"
client_x509_cert_url = "URL_CERTIFICATE"
```

Jangan pernah menaruh API key/private key pada `app.py`, GitHub, screenshot atau laporan yang dibagikan.

## F. Cara menggunakan aplikasi

1. Isi **Investor Cashflow** dengan real cash aktual, persentase cadangan 10–20%, dan kemungkinan outflow mendatang yang memang Anda perkirakan. Hanya outflow yang dikonfirmasi yang mengurangi kas siap investasi.
2. Buka **New Auction Analysis**, buat objek baru, upload pengumuman KPKNL dan klik **Parse dengan Gemini AI**. Periksa seluruh field hasil parsing; nilai kosong harus diisi hanya bila Anda mempunyai sumber.
3. Lengkapi survei, status okupansi, biaya/timing penguasaan, risk register, legal verification dan foto survei.
4. Paste narasi minimal lima listing terbaru, satu listing per judul bernomor beserta bullet detailnya, lalu klik **Parse narasi dengan Gemini AI**. Periksa tabel hasilnya. AI tidak membuat URL atau tanggal publikasi yang tidak ada. Sumber portal (misalnya Rumah123/Pinhome) dapat dipakai sebagai provenance awal; tambahkan URL langsung dan tanggal iklan bila tersedia. CSV/TSV terstruktur dan editor manual juga didukung. Listing dengan LB/kondisi/akses tidak tercantum tetap dapat dipakai sebagai indikasi dengan penalti confidence; properti hitung tanah dapat tidak memiliki LB.
5. Isi RAB, durasi, holding, biaya lain, dan pastikan checkbox estimasi biaya telah ditinjau.
6. Klik **ANALISIS SEKARANG**. Hasil Python menampilkan ARV, modal, profit, ROI, tier bidding dan blockers.
7. Klik **SIMPAN / UPDATE ANALISIS KE DATABASE**. Semua status tersimpan, bukan hanya GO.
8. Jika menang lelang, buka **Database & History**, ubah lifecycle menjadi WON, dan isi harga menang. Aset akan muncul di **Active Properties**.
9. Catat pengeluaran aktual, milestone, tanggal, progres dan bukti. Tandai SOLD setelah harga closing dan seluruh biaya aktual sudah dicatat.
10. Buka **Closed Projects & Track Record** untuk melihat profit/ROI aktual dan durasi.

## G. Kebijakan perhitungan yang ditanam pada V1

- Kebijakan underwriting terbaru (V1.0.22): minimum Project ROI all-in 20%, target 30%, profit bersih minimum Rp50 juta, durasi ideal 90 hari, batas maksimum 180 hari. ROI di atas target tidak dibatasi.
- Project ROI all-in = profit bersih setelah biaya penjualan dibagi total biaya proyek termasuk biaya penjualan. ROI modal pra-penjualan tersedia hanya sebagai indikator diagnostik.
- Conservative ARV menjadi dasar utama maximum bid.
- Asking aktif dan marked-sold yang belum terverifikasi mendapat negotiation discount; transaksi terverifikasi tidak.
- Quick-sale discount default 5% dari base ARV.
- Bea lelang pembeli default 2% sebagai asumsi awal untuk lelang eksekusi yang sesuai; harus diverifikasi per jenis lelang.
- BPHTB default 5%; basis dan NPOPTKP mengikuti konfigurasi wilayah/eligibilitas dan wajib diverifikasi. NPOPTKP tidak digunakan bila pengguna belum mengonfirmasi syarat perolehan.
- PNBP/BPN 2,5 juta + roya 1 juta + administrasi lain 4 juta sebagai default estimasi yang dapat diubah. Jasa notaris/PPAT akuisisi default 0 karena pengguna mengurus BPN sendiri.
- Selling default: PPh Final 2,5%, agen 2,5%, porsi AJB/PPAT penjual 1%, misc 5 juta; semua dapat diubah dan harus diverifikasi terhadap transaksi aktual.
- Risk reserve meningkatkan cash requirement, bukan biaya profit sampai risiko benar-benar terjadi.
- Deposit adalah kebutuhan likuiditas pra-lelang dan dikreditkan terhadap pelunasan bila aturan lot menyatakan demikian; jangan mencatatnya dua kali dalam biaya aktual.
- Max bid dicari dengan numerical search dan pembulatan increment. Walk-away dimulai satu increment di atas maximum bid.

Lihat `docs/CALCULATION_RULES.md` untuk uraian formula, `docs/DATA_DICTIONARY.md` untuk struktur database, `docs/USER_GUIDE.md` untuk alur penggunaan, `docs/COMPARABLE_AI_PARSER.md` untuk cara memasukkan narasi listing, dan `docs/DEPLOYMENT_SMOKE_TEST.md` untuk pengujian deployment. Riwayat perubahan ada di `CHANGELOG.md`. Panduan Project Onboarding dan Ledger: `docs/PROJECT_ONBOARDING_AND_LEDGER_V1.0.9.md`; panduan input ledger bertahap: `docs/GUIDED_PROJECT_FINANCE_INPUT_V1.0.10.md`; kebijakan valuasi berbantuan AI: `docs/ARV_AI_ASSISTED_VALUATION_V1.0.9.md`.

## H. Pengujian

Jalankan:

```powershell
pytest -q
python -m compileall -q .
```

Suite pengujian V1.0.11 mencakup 103 unit test, termasuk kompresi/dekompresi payload JSON Google Sheets, diagnostik API write, pemulihan field form, estimator RAB, schema Gemini, ROI, maximum bid dan decision gate. Ikuti `docs/DEPLOYMENT_SMOKE_TEST.md` untuk verifikasi integrasi akun setelah deploy.

## I. Catatan V1.0.4 — parser comparable

- Heading `**1. [Nama listing](URL)**` dan `**2. Nama listing**` kini dikenali sebagai blok terpisah.
- Satu listing dapat memiliki banyak bullet; bullet tidak dipecah menjadi baris properti.
- Schema Gemini menggunakan key JSON ringkas dan `max_output_tokens=4096`; input lebih dari lima listing diproses dalam batch maksimum empat.
- URL portal diambil dari teks asli per blok. URL Google Knowledge Panel `kgmid` tidak dianggap sebagai URL listing. URL portal kategori/venue tetap perlu diperiksa apakah mengarah ke iklan individual.
- Jika Gemini tetap berhenti dengan `MAX_TOKENS` atau JSON tidak lengkap, parser menolak keseluruhan hasil dan tidak mengisi tabel dengan data parsial.

## J. Batasan yang diketahui

- Belum ada scraping otomatis situs KPKNL.
- V1 tidak mengandalkan automatic web search untuk comparable. User mencari listing dan menempelkan narasi; Gemini hanya menstrukturkan teks yang diberikan, bukan memverifikasi bahwa listing masih aktif atau benar.
- Integrasi Google Sheets/Gemini/Drive harus diuji dengan akun dan credentials milik Anda saat deployment. Unit tests lokal tidak membuktikan bahwa cloud credentials sudah benar.
- Jika Google Sheets tidak dikonfigurasi, mode lokal hanya session memory dan bukan arsip permanen.
- Foto/dokumen binary diarsipkan permanen hanya bila `DRIVE_FOLDER_ID` dan akses Drive dikonfigurasi. Tanpa itu, aplikasi mencatat metadata dan hash serta memberi peringatan.
- Estimasi pajak, lelang, legal, BPN, dan waktu pengosongan bukan pendapat hukum atau kepastian biaya. Verifikasi pengumuman, peraturan terkini, KPKNL, BPN dan ahli terkait sebelum transaksi.

## Lisensi dan tanggung jawab

Aplikasi ini adalah alat bantu internal untuk underwriting. Keputusan pembelian tetap tanggung jawab investor. Jangan memperlakukan hasil AI sebagai appraisal, pendapat hukum, atau jaminan profit.


## K. Catatan V1.0.6 — form restore dan renovation estimator

- Memuat objek tersimpan kini menggabungkan `input_data`, `latest_analysis`, dan struktur `latest_analysis.inputs` sebagai fallback. Field kamar tidur/mandi, tipe properti, jumlah lantai, lebar/akses jalan, kondisi fisik, kategori RAB, dan luas tapak dipulihkan bila tersedia; nilai yang memang tidak ada dibersihkan agar tidak terbawa dari objek sebelumnya.
- RAB mengambil konteks tipe properti, LT/LB, jumlah lantai, luas tapak bila diketahui, jumlah kamar tidur/mandi, kondisi umum, deskripsi, lebar dan jenis akses. Konteks akses dipakai untuk catatan mobilisasi/harga satuan, bukan mengubah volume tanpa dasar.
- Kategori Auto dengan kondisi belum diketahui hanya menyarankan inspeksi/persiapan, bukan menganggap renovasi ringan. Kategori kosmetik eksplisit mewajibkan scope persiapan, dinding dan plafon; kategori lain memakai scope per kategori.
- Koefisien volume diberi label allowance screening dan confidence. Luas atap memakai luas tapak aktual atau estimasi LB/jumlah lantai; dinding memakai rentang 2,5–3,0 × LB dengan titik tengah heuristic yang mempertimbangkan jumlah kamar tidur; perbaikan lokal ringan menggunakan rentang lokal ber-confidence rendah; pekerjaan struktur tidak dihitung otomatis tanpa engineer.
- `Luas tapak lantai dasar` menjadi field opsional untuk memperbaiki estimasi luas atap, terutama bangunan bertingkat.
- Seluruh baris RAB wajib yang tidak dikembalikan AI ditambahkan sebagai placeholder tanpa harga; RAB menjadi parsial dan GO diblokir sampai ditinjau/dilengkapi.


## V1.0.7 — Google Sheets payload protection
Long JSON snapshots are gzip-compressed and base64-encoded when stored in Sheets; the repository transparently decompresses them when reading. This protects `PROPERTIES.payload_json` and `ANALYSIS_HISTORY.payload_json` against the 50,000-character-per-cell limit. Ordinary strings are not silently truncated; oversized text is rejected with the tab/column name. Google API write errors now show the returned HTTP status and message where available.


## L. Catatan V1.0.7 — Perlindungan payload Google Sheets

Google Sheets membatasi isi satu sel sekitar 50.000 karakter. Snapshot analisis yang disimpan dalam `PROPERTIES.payload_json` dapat membesar karena menyimpan input, comparable, RAB, risk register dan hasil kalkulasi. Mulai V1.0.7, JSON panjang dikompresi dengan gzip/base64 dan otomatis didekompresi saat dibaca. Tidak ada perubahan nama tab atau header. Jangan menurunkan versi aplikasi ke V1.0.6 setelah data terkompresi baru ditulis, karena versi lama belum mengenali marker kompresi.

Jika Google API tetap menolak penulisan, UI menampilkan HTTP status dan pesan Google yang lebih spesifik beserta tab/range. Periksa pesan itu sebelum retry. Simpan analisis menulis ke beberapa tab secara berurutan dan Google Sheets tidak menyediakan transaksi lintas-tab; setelah kegagalan, periksa Database & History sebelum menekan simpan ulang.

## BoQ input formats (V1.0.14)

The RAB description box accepts either Markdown pipe tables (`|`) or a table copied directly from Excel/Google Sheets (tab-separated columns). The header must contain **Item Pekerjaan**, **Estimasi Volume**, and **Satuan**. A preview shows how many rows PFMS detected before Gemini is called. User-provided quantities are preserved and are not resized from property LT/LB or inferred from photographs.


## V1.0.23 — KPKNL date workflow and payment deadline

- Auction and deposit dates are prefilled into editable date pickers from uploaded KPKNL notices, without an additional confirmation checkbox.
- Payment deadline is derived from the auction date using the applicable PMK 122/2023 working-day rule; explicit KPKNL deadlines take precedence.
- The auction-date and payment-deadline evidence/basis is carried into the saved analysis and Investment Proposal.
- Fixed the missing `bid_reference_status` import that caused a NameError on the Bidding Ladder.


V1.0.25.2.1 memperbaiki kompatibilitas tipe data seluruh editor Risiko, Pembanding dan RAB untuk data legacy/kolom kosong; tidak memigrasikan skema Google Sheets. Lihat `PFMS_V1.0.25.2.1_RELEASE_GUIDE.md`.


## V1.0.27 — Probabilistic Underwriting & Model Governance

- Add reproducible Monte Carlo simulation at auction limit and model bid ceiling using Owner-editable triangular distributions for exit, renovation overrun, holding period and reserve use.
- Report P10/P50/P90 outputs, simulated result frequencies, and Spearman rank sensitivity drivers; frequencies are conditional on assumptions and are not calibrated real-world probabilities.
- Add transparent valuation triangulation for comparable market, land + depreciated replacement cost with explicit reference land area/size elasticity, and NOI capitalization; no arbitrary weighted average and rental value is not treated as end-user sale value. Owner-entered ARV is kept separate from independent comparable evidence.
- Add potential duplicate comparable detection that flags for Owner review without auto-deleting listings.
- Defer Bayesian posterior, Kalman trend, conformal prediction and survival analysis until Kayna has structured local outcome/time-series data. See `docs/PROBABILISTIC_UNDERWRITING_AND_MODEL_GOVERNANCE_V1.0.27.md`.


## V1.0.30.2 — Comparable Review, Unified BoQ & Underwriting Cost Gate

- Keep all named comparable candidates in the existing Comparable Editor. Only fully evidence-linked candidates are eligible for the primary Market Engine; pending records keep candidate prices/notes for Owner review and are automatically excluded from primary valuation.
- Use structured BoQ from Unified Initial Analysis as the Step 4 source of truth. Do not parse or send the same BoQ through the legacy Gemini RAB flow again.
- Unrecognized/missing AI priority labels default to `Disarankan` so extracted rows do not silently disappear from the base RAB; explicit `Bersyarat` and excluded priorities remain excluded until Owner review.
- Display priced subtotal and unpriced list separately. A blank/zero quantity or unit price is incomplete, not zero cost. REPAIR underwriting is gated until required baseline scope is quantified and priced.
- Suppress REPAIR profit, ROI, stress test, Monte Carlo, and MAO when the RAB is incomplete; preserve AS-IS exit calculations as a separate route.
- Flag ARV below FMV AS-IS as a valuation hierarchy conflict and block REPAIR MAO until comparable pools/condition bases are reconciled.
- No Google Sheets header/schema migration, new dependency, or credential-file change.

## V1.0.30.1 — Unified Intake Gemini Schema Compatibility Fix

This patch removes unsupported JSON Schema `exclusiveMinimum` keywords from the unified initial-analysis Gemini response schema. Pydantic continues to enforce strictly positive land/building areas and comparable prices locally, so the schema compatibility fix does not permit zero or negative values into a validated extraction. The parser schema version is incremented to invalidate drafts cached under the previous schema. No Google Sheets migration or additional API call is introduced.

## V1.0.30 — Unified Initial Analysis Intake & Intelligent Field Mapping

- Add one long-form Initial Analysis Editor in the Auction Analysis workflow. A single structured Gemini extraction maps available data into the existing Step 1–4 property, survey/location/risk, comparable, and renovation editors.
- Add strict Pydantic structured output and Python evidence normalization. Currency, dates, ranges, distance units, time units, comparable asking prices, source URLs, numeric Risk Register effects and renovation quantities are checked against the submitted source before they can populate decision-driving fields.
- Add explicit buyer-demand extraction (personas, motivations, key selling points, positioning, affordability notes and buyer objections) into the existing location/intelligence context.
- Keep analyst AS-IS/AFTER-REPAIR ranges as Owner reference guidance; they are not substituted for Python FMV/ARV outputs. Existing auction notice parsing remains available as a separate official-document cross-check.
- Add preview, validation warnings, conflicts, unmapped comparable review and two apply modes: fill blanks/merge or replace related draft fields. Existing manual editors remain authoritative after Owner review.
- Apply deterministic Python regional Pricebook rates to recognized BoQ rows; unknown work items remain unpriced until Owner quotation/manual pricing. Gemini does not set unit costs.
- Add cache keys based on report text hash, parser schema version and model. Store structured extraction cache in the existing DOCUMENTS tab using its existing extraction_json field; raw report text is not persisted by this feature. Show actual attempt/token metadata returned by the API when available.
- Cache/review metadata is retained in the existing property/analysis payload. No Google Sheets tab/header/schema migration, no new Python dependency, and no changes to `.streamlit/secrets.toml`.
- Regression suite: 350 passed (see release validation file for final run). Live Streamlit, Google Sheets and Gemini API deployment were not tested in this local runtime.

## V1.0.29 — Location Intelligence & Risk-Adjusted Underwriting

- Parse existing Owner location notes into flood/drainage, heavy-traffic and access-risk findings; explicit Owner market tier and area-character statements; facility categories and adjacent distance/time expressions; buyer-persona signals; and infrastructure catalysts.
- Facility distances and travel-time values are extracted only when explicitly written near the facility name. They remain labelled as Owner-note evidence, not independently verified route distance or travel time.
- Link location-risk findings to existing Risk Register rows. Unlinked or unassessed findings create Bid Readiness review items without automatically vetoing the Owner or inventing price/time adjustments.
- Add optional Risk Register fields for exit-price discount, additional holding months and written impact basis. Discounts compound across active risks; delays sum. Quantitative impacts are applied only when a written basis is supplied; resolved/mitigated rows do not apply.
- Apply basis-backed discounts to the AS-IS FMV and AFTER-REPAIR ARV indications, preserve raw market values for audit, and recompute limit-to-FMV after adjustment.
- Apply Risk Register holding delay to total holding months, holding cost, cash requirement, Buyer-Aware Exit scenarios, stress tests, Monte Carlo holding assumptions and maximum bid calculations.
- Expand Markdown, DOCX and PDF reporting with Owner location evidence and before/after risk-adjusted exit values. Update Gemini to use structured Location Intelligence and six Buyer-Aware Exit scenarios without replacing Python numbers.
- New risk-impact fields remain in existing property/analysis JSON payloads. The normalized `RISK_REGISTER` sheet header is unchanged.
- Regression suite: 328 passed. Python compilation and Markdown/DOCX/PDF integration checks passed locally. Live Streamlit, Google Sheets and Gemini API were not tested in this environment.

## V1.0.28 — Buyer-Aware Exit Intelligence

- Reuse the existing property coordinates, comparable editor, survey notes and photos. Owner provides only one additional optional location/facilities/environment note. The comparable table is intended for around 10 unique nearby listings; duplicates remain subject to Owner review.
- Add two exit strategies: AS-IS and AFTER REPAIR. Each has Fast, Base and Optimistic cases with Python-calculated closing-price indications, marketing-time assumptions, total holding, renovation budget, net profit and all-in Project ROI.
- Add strategy-specific bid references, BEP/stress-test outputs and Monte Carlo simulation at the auction limit for both strategies. Monte Carlo remains conditional on entered distributions; it does not validate the underlying ARV.
- Gemini interprets market positioning, plausible buyers, substitute choices and strategy trade-offs from Owner notes and comparable evidence. It may not invent facility distances, local demographics, buyer affordability or closing prices.
- Time-to-sell is initially a planning assumption derived from the existing Owner selling-months input; it is not an empirically calibrated Days-on-Market forecast.
- No Google Sheets header/schema change and no new third-party dependency. See `PFMS_V1.0.28_RELEASE_GUIDE.md`.
