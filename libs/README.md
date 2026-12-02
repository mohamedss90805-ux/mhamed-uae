# المكتبات المحلية (libs/)

نسخ محلية من المكتبات التي كان التطبيق يحمّلها من jsDelivr، **بنفس الإصدارات المثبتة سابقاً
وبايتات مطابقة** لما يقدّمه الـCDN (تم التحقق بمقارنة SHA-256 عند الإضافة). يخزّنها
`sw.js` مسبقاً فتعمل كل الأدوات — بما فيها القراءة الضوئية العربية — بلا اتصال بعد اكتمال التجهيز.

| المجلد | الحزمة (npm) | الإصدار | الملفات | الترخيص |
|---|---|---|---|---|
| `pdfjs/` | `pdfjs-dist` | 3.11.174 | `build/pdf.min.js`، `build/pdf.worker.min.js` | Apache-2.0 |
| `pdf-lib/` | `pdf-lib` | 1.17.1 | `dist/pdf-lib.min.js` | MIT |
| `jszip/` | `jszip` | 3.10.1 | `dist/jszip.min.js` | MIT أو GPLv3 (اختياري) |
| `tesseract/` | `tesseract.js` | 5.1.1 | `dist/tesseract.min.js`، `dist/worker.min.js` (+ ملفات LICENSE.txt المرافقة) | Apache-2.0 |
| `tesseract-core/` | `tesseract.js-core` | 5.1.1 | `tesseract-core-simd-lstm.wasm.js`، `tesseract-core-lstm.wasm.js` | Apache-2.0 |
| `tessdata/4.0.0_best_int/` | `@tesseract.js-data/ara` | 1.0.0 | `4.0.0_best_int/ara.traineddata.gz` | Apache-2.0 (بيانات tesseract-ocr/tessdata_best) |

بصمات كل الملفات في [`SHA256SUMS`](SHA256SUMS)، ويتحقق منها `node tests/check_offline.mjs`.

## لماذا متغيرا نواة WASM فقط؟
التطبيق يستدعي `Tesseract.createWorker("ara", 1, TESS_OPTS)` (محرك LSTM فقط، وهو الافتراضي
نفسه سابقاً). مع تمرير مجلد في `corePath` يختار tesseract.js 5.1.1 تلقائياً
`tesseract-core-simd-lstm.wasm.js` إن دعم الجهاز SIMD، وإلا `tesseract-core-lstm.wasm.js`.
ملفات `*.wasm.js` تتضمن WASM داخلها فلا حاجة لملفات `.wasm` منفصلة. المتغيران غير‑LSTM
(نحو 9.4 م.ب إضافية) لا يُستخدمان، فلم يُضمّنا لتقليل حجم التنزيل الأول.

## المسارات المضبوطة صراحة في `index.html`
- `PDFJS.GlobalWorkerOptions.workerSrc` ← `libs/pdfjs/pdf.worker.min.js`
- `TESS_OPTS.workerPath` ← `libs/tesseract/worker.min.js` (مع `workerBlobURL: false`)
- `TESS_OPTS.corePath` ← `libs/tesseract-core/`
- `TESS_OPTS.langPath` ← `libs/tessdata/4.0.0_best_int` (مع `gzip: true`)

## التحديث لاحقاً
1. `npm pack <package>@<version>` لكل حزمة، ونسخ الملفات أعلاه نفسها مع ملف الترخيص.
2. تحديث هذا الجدول، وإعادة توليد البصمات:
   `cd libs && find . -type f ! -name SHA256SUMS ! -name README.md | sed 's|^\./||' | sort | xargs sha256sum > SHA256SUMS`
3. تغيير `VERSION` في `sw.js` حتى يُعاد التخزين لدى المستخدمين.
4. تشغيل `node tests/check_offline.mjs` و`python3 tests/e2e_offline.py`.
