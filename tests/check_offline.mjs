#!/usr/bin/env node
// فحوص رجوع ثابتة (بلا اعتماديات): تمنع عودة أي اعتماد على CDN وتتحقق من اكتمال
// التخزين المسبق وسلامة النسخ المحلية للمكتبات. التشغيل: node tests/check_offline.mjs
import { readFileSync, existsSync, readdirSync, statSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';

const ROOT = join(dirname(fileURLToPath(import.meta.url)), '..');
const read = p => readFileSync(join(ROOT, p), 'utf8');
const failures = [];
let checks = 0;
const check = (ok, msg) => { checks++; if (!ok) failures.push(msg); };

const html = read('index.html');
const sw = read('sw.js');

// 1) لا روابط خارجية في التطبيق ولا في Service Worker
for (const [name, src] of [['index.html', html], ['sw.js', sw]]) {
  const ext = src.match(/https?:\/\/[^\s"'`)<]+/g) || [];
  check(ext.length === 0, `${name}: روابط خارجية: ${ext.join(', ')}`);
  check(!/cdn\.|jsdelivr|unpkg|cdnjs/i.test(src), `${name}: إشارة إلى CDN`);
}

// 2) قائمة التخزين المسبق في sw.js
const listOf = name => {
  const m = sw.match(new RegExp(`const ${name} = \\[([\\s\\S]*?)\\];`));
  return m ? [...m[1].matchAll(/'([^']+)'/g)].map(x => x[1]) : [];
};
const CORE = listOf('CORE');
const LIBS = listOf('LIBS');
check(CORE.length > 0 && LIBS.length > 0, 'sw.js: تعذّر قراءة CORE/LIBS');
for (const p of [...CORE, ...LIBS]) {
  if (p === './') continue;
  check(existsSync(join(ROOT, p)), `sw.js يخزّن ملفاً غير موجود: ${p}`);
}
for (const p of ['./index.html', './manifest.webmanifest']) check(CORE.includes(p), `CORE ينقصه ${p}`);

// 3) كل مسار محلي يستخدمه index.html موجود ومخزّن مسبقاً
const scriptSrcs = [...html.matchAll(/<script[^>]*\ssrc="([^"]+)"/g)].map(m => m[1]);
check(scriptSrcs.length === 4, `عدد سكربتات المكتبات غير متوقع: ${scriptSrcs.length}`);
for (const s of scriptSrcs) {
  check(s.startsWith('./libs/'), `سكربت غير محلي: ${s}`);
  check(LIBS.includes(s), `سكربت غير مخزّن مسبقاً في sw.js: ${s}`);
}
const libRefs = [...html.matchAll(/LIB\("([^"]+)"\)/g)].map(m => m[1]);
const need = {
  'pdfjs/pdf.worker.min.js': 'عامل PDF.js',
  'tesseract/worker.min.js': 'عامل Tesseract',
  'tesseract-core/': 'مجلد نواة Tesseract',
  'tessdata/4.0.0_best_int': 'مجلد بيانات العربية'
};
for (const [ref, label] of Object.entries(need)) check(libRefs.includes(ref), `index.html لا يضبط مسار ${label} محلياً (${ref})`);
for (const ref of libRefs) {
  const p = './libs/' + ref;
  check(existsSync(join(ROOT, p)), `مسار LIB غير موجود: ${p}`);
  if (statSync(join(ROOT, p)).isFile()) check(LIBS.includes(p), `ملف LIB غير مخزّن مسبقاً: ${p}`);
}

// 4) Tesseract: oem=1 (LSTM فقط) يختار أحد متغيري النواة حسب دعم SIMD — كلاهما لازم
check(/Tesseract\.createWorker\("ara",1,TESS_OPTS\)/.test(html), 'createWorker يجب أن يمرر oem=1 و TESS_OPTS');
check(/workerBlobURL:!1/.test(html), 'TESS_OPTS يجب أن يعطّل workerBlobURL ليُحمَّل العامل من نفس الموقع');
for (const f of ['tesseract-core-simd-lstm.wasm.js', 'tesseract-core-lstm.wasm.js'])
  check(LIBS.includes('./libs/tesseract-core/' + f), `متغير نواة WASM غير مخزّن: ${f}`);
check(LIBS.includes('./libs/tessdata/4.0.0_best_int/ara.traineddata.gz'), 'بيانات العربية غير مخزّنة مسبقاً');

// 5) سلوك Service Worker
check(/k\.startsWith\(PREFIX\) && k !== CACHE/.test(sw), 'activate يجب أن يحذف فقط مخازن هذا التطبيق (PREFIX)');
check(/const PREFIX = 'maktab-pdf-'/.test(sw), 'بادئة المخزن تغيّرت — ستبقى المخازن القديمة');
check(/url\.origin !== self\.location\.origin\) return/.test(sw), 'sw.js يجب ألا يعترض الطلبات الخارجية');
check(/type: 'status'/.test(sw) && /id="offlineStatus"/.test(html), 'عرض حالة التجهيز للعمل دون اتصال مفقود');

// 6) سلامة النسخ المحلية وتراخيصها
const sums = read('libs/SHA256SUMS').trim().split('\n').map(l => l.split(/\s+\*?/));
const listed = new Set();
for (const [hash, file] of sums) {
  listed.add(file);
  const p = join(ROOT, 'libs', file);
  check(existsSync(p), `SHA256SUMS يذكر ملفاً غير موجود: ${file}`);
  if (existsSync(p)) check(createHash('sha256').update(readFileSync(p)).digest('hex') === hash, `بصمة مختلفة: libs/${file}`);
}
for (const p of LIBS) check(listed.has(p.replace('./libs/', '')), `ملف مكتبة بلا بصمة في SHA256SUMS: ${p}`);
for (const d of readdirSync(join(ROOT, 'libs'), { withFileTypes: true }).filter(e => e.isDirectory()))
  check(readdirSync(join(ROOT, 'libs', d.name)).some(f => /^LICENSE/i.test(f)), `libs/${d.name} بلا ملف ترخيص`);

if (failures.length) {
  console.error(`FAIL ${failures.length}/${checks}`);
  failures.forEach(f => console.error(' - ' + f));
  process.exit(1);
}
console.log(`OK ${checks} checks`);
