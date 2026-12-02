#!/usr/bin/env python3
"""اختبار شامل للعمل دون اتصال (Playwright + Chrome) بملفات اصطناعية تُولَّد أثناء التشغيل فقط.

المراحل:
  A) ملف تعريف متصفح نظيف، مع حجب كل المواقع الخارجية على مستوى DNS ومراقبة الطلبات؛
     انتظار «جاهز للعمل دون اتصال» والتحقق من أن المخازن القديمة لهذا التطبيق فقط حُذفت.
  B) انقطاع حقيقي: إيقاف خادم الموقع نهائياً + وضع المتصفح دون اتصال، ثم إغلاق المتصفح
     وإعادة فتحه بنفس الملف الشخصي وإعادة فتح الرابط.
  C) تشغيل كل الأدوات دون اتصال بمعالجة PDF فعلية، بما فيها القراءة الضوئية العربية.

التشغيل:  python3 tests/e2e_offline.py [--chrome /usr/bin/google-chrome] [--out DIR]
المتطلبات: pip install playwright  (ومتصفح Chrome/Chromium)
"""
import argparse, base64, functools, http.server, io, json, os, socket, sys, tempfile, threading, time, urllib.request, zipfile
from pathlib import Path
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
RESULTS = []


def record(name, ok, detail=""):
    RESULTS.append({"test": name, "ok": bool(ok), "detail": detail})
    print(("PASS " if ok else "FAIL ") + name + (f" — {detail}" if detail else ""), flush=True)


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass


def start_server(port):
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", port), functools.partial(Quiet, directory=str(ROOT)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def free_port():
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close(); return p


# ---------- ملفات اصطناعية ----------
OCR_LINES = ["مكتب المستندات", "اختبار القراءة الضوئية", "السلام عليكم"]


def make_fixtures(p, chrome, d: Path):
    b = p.chromium.launch(executable_path=chrome, headless=True, args=["--no-sandbox"])
    pg = b.new_page()
    font = "font-family:'DejaVu Sans','FreeSerif',sans-serif"
    pages = "".join(
        f'<section style="page-break-after:always;padding:60px;{font}"><h1>صفحة اختبار {i}</h1>'
        f'<p>هذا ملف اصطناعي للاختبار فقط.</p><p>MARKER-PAGE-{i}</p></section>' for i in (1, 2, 3))
    pg.set_content(f'<html dir="rtl"><body style="margin:0">{pages}</body></html>')
    pg.pdf(path=str(d / "text.pdf"), format="A4")
    pg.set_viewport_size({"width": 1200, "height": 700})
    lines = "".join(f'<div style="margin:28px 0">{l}</div>' for l in OCR_LINES)
    pg.set_content(f'<html dir="rtl"><body style="margin:0;background:#fff;color:#000;{font};font-size:64px;'
                   f'padding:40px 60px;font-weight:bold">{lines}</body></html>')
    pg.screenshot(path=str(d / "scan.png"))
    pg.screenshot(path=str(d / "photo.jpg"), type="jpeg", quality=85)
    png64 = base64.b64encode((d / "scan.png").read_bytes()).decode()
    pg.set_content(f'<html><body style="margin:0"><img style="width:100%" src="data:image/png;base64,{png64}"></body></html>')
    pg.pdf(path=str(d / "scan.pdf"), format="A4", landscape=True)
    b.close()


# ---------- أدوات مساعدة داخل الصفحة ----------
JS_PAGES = "async b=>(await PDFLib.PDFDocument.load(Uint8Array.from(atob(b),c=>c.charCodeAt(0)))).getPageCount()"
JS_TEXT = """async b=>{const d=await pdfjsLib.getDocument({data:Uint8Array.from(atob(b),c=>c.charCodeAt(0))}).promise;
let s='';for(let i=1;i<=d.numPages;i++){s+=(await (await d.getPage(i)).getTextContent()).items.map(x=>x.str).join(' ')+'\\n'}return s}"""
JS_RENDER = """async ([b,n])=>{const d=await pdfjsLib.getDocument({data:Uint8Array.from(atob(b),c=>c.charCodeAt(0))}).promise;
const pg=await d.getPage(n),vp=pg.getViewport({scale:1}),c=document.createElement('canvas');c.width=Math.round(vp.width);c.height=Math.round(vp.height);
await pg.render({canvasContext:c.getContext('2d'),viewport:vp}).promise;return {w:c.width,h:c.height,px:Array.from(c.getContext('2d').getImageData(0,0,c.width,c.height).data.filter((_,i)=>i%4===0))}}"""


def b64(data):
    return base64.b64encode(data).decode()


def download(page, click_selector, timeout=120000):
    with page.expect_download(timeout=timeout) as dl:
        page.click(click_selector)
    d = dl.value
    return d.suggested_filename, Path(d.path()).read_bytes()


def open_tool(page, tid):
    page.evaluate(f"goHome();openTool('{tid}')")


def wait_ready(page, timeout_s):
    t0, seen = time.time(), []
    while time.time() - t0 < timeout_s:
        st = page.evaluate("(()=>{const e=document.querySelector('#offlineStatus');return e?[e.dataset.state||'',e.textContent]:['','']})()")
        if not seen or seen[-1] != st:
            seen.append(st)
        if st[0] in ("ok", "err"):
            return st, seen
        time.sleep(0.25)
    return seen[-1] if seen else ["", ""], seen


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--chrome", default="/usr/bin/google-chrome")
    ap.add_argument("--out", default=None, help="مجلد لحفظ لقطات الشاشة والنتائج")
    args = ap.parse_args()
    work = Path(tempfile.mkdtemp(prefix="maktab-e2e-"))
    out = Path(args.out) if args.out else work
    out.mkdir(parents=True, exist_ok=True)
    fx = work / "fixtures"; fx.mkdir()
    profile = work / "profile"
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    external, failed_local = [], []
    # حجب كل أسماء النطاقات الخارجية على مستوى DNS داخل المتصفح (يشمل العمال وService Worker)
    chrome_args = ["--no-sandbox", "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1"]

    with sync_playwright() as p:
        make_fixtures(p, args.chrome, fx)
        record("fixtures: synthetic files generated", all((fx / f).stat().st_size > 0 for f in ["text.pdf", "scan.pdf", "scan.png", "photo.jpg"]))

        def watch(ctx):
            def on_req(r):
                if not r.url.startswith(base) and not r.url.startswith(("data:", "blob:")):
                    external.append(r.url)
            ctx.on("request", on_req)
            ctx.on("requestfailed", lambda r: failed_local.append(r.url) if r.url.startswith(base) else None)

        # ===== A) متصفح نظيف + حجب الخارج =====
        httpd = start_server(port)
        ctx = p.chromium.launch_persistent_context(str(profile), executable_path=args.chrome, headless=True,
                                                   args=chrome_args, accept_downloads=True, viewport={"width": 900, "height": 1000})
        watch(ctx)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        # بذر مخزن قديم لهذا التطبيق ومخزن لتطبيق آخر على نفس النطاق قبل أول تثبيت
        page.goto(base + "/manifest.webmanifest")
        page.evaluate("""async()=>{await (await caches.open('maktab-pdf-v1')).put('/old',new Response('x'));
                         await (await caches.open('other-app-cache')).put('/keep',new Response('y'))}""")
        t0 = time.time()
        page.goto(base + "/")
        st, seen = wait_ready(page, 180)
        record("A: offline readiness reached 'ok'", st[0] == "ok", f"{time.time()-t0:.1f}s — {st[1]}")
        record("A: progress shown before ready", any("جارٍ تجهيز" in s[1] for s in seen), " | ".join(s[1][:40] for s in seen[:4]))
        page.screenshot(path=str(out / "A_ready_online.png"))
        keys = page.evaluate("caches.keys()")
        record("A: old app cache deleted, foreign cache kept",
               "maktab-pdf-v1" not in keys and "other-app-cache" in keys and any(k.startswith("maktab-pdf-v2") for k in keys), str(keys))
        record("A: 8 tool cards rendered", page.locator("#cards .card").count() == 8)
        libs = page.evaluate("[typeof pdfjsLib,typeof PDFLib,typeof JSZip,typeof Tesseract].join(',')")
        record("A: all libraries loaded locally", "undefined" not in libs, libs)
        record("A: page is controlled by service worker", page.evaluate("!!navigator.serviceWorker.controller"))
        ctx.close()

        # ===== B) انقطاع حقيقي + إعادة فتح =====
        httpd.shutdown(); httpd.server_close()
        try:
            urllib.request.urlopen(base + "/", timeout=3); down = False
        except Exception:
            down = True
        record("B: site server is really down (connection refused)", down)
        ctx = p.chromium.launch_persistent_context(str(profile), executable_path=args.chrome, headless=True,
                                                   args=chrome_args, accept_downloads=True, viewport={"width": 900, "height": 1000})
        ctx.set_offline(True)
        watch(ctx)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(base + "/")
        record("B: navigator.onLine is false", page.evaluate("navigator.onLine") is False)
        st, _ = wait_ready(page, 30)
        record("B: reopened offline, status 'ok'", st[0] == "ok", st[1])
        record("B: 8 tool cards rendered offline", page.locator("#cards .card").count() == 8)
        page.screenshot(path=str(out / "B_reopened_offline.png"))

        # ===== C) كل الأدوات دون اتصال =====
        text_pdf = (fx / "text.pdf").read_bytes()
        pages = lambda data: page.evaluate(JS_PAGES, b64(data))
        render = lambda data, n=1: page.evaluate(JS_RENDER, [b64(data), n])
        diff = lambda a, b_, thresh=15: sum(1 for x, y in zip(a["px"], b_["px"]) if abs(x - y) > thresh)
        src_r = render(text_pdf)

        def step(name, fn):
            try:
                fn()
            except Exception as e:  # noqa
                record(name, False, f"{type(e).__name__}: {str(e)[:200]}")

        def t_compress():
            open_tool(page, "compress"); page.set_input_files("#cDrop input[type=file]", str(fx / "text.pdf"))
            page.click("#cGo")
            page.wait_for_selector("#cOut button", timeout=120000)
            n, data = download(page, "#cOut button")
            record("C1 compress", data[:4] == b"%PDF" and pages(data) == 3, f"{n} {len(data)}B pages={pages(data)}")

        def t_extract_real():
            open_tool(page, "extract"); page.click('#eMode button[data-v="real"]')
            page.set_input_files("#eDrop input[type=file]", str(fx / "text.pdf")); page.click("#eGo")
            txt = page.locator(".txtout").inner_text(timeout=60000)
            has_ar = any(("\u0600" <= ch <= "\u06ff") or ("\ufb50" <= ch <= "\ufeff") for ch in txt)
            record("C2 extract real text", all(f"MARKER-PAGE-{i}" in txt for i in (1, 2, 3)) and has_ar, txt[:80].replace("\n", " "))

        def t_extract_ocr():
            open_tool(page, "extract"); page.click('#eMode button[data-v="ocr"]')
            page.set_input_files("#eDrop input[type=file]", str(fx / "scan.pdf")); t = time.time(); page.click("#eGo")
            txt = page.locator(".txtout").inner_text(timeout=300000)
            hits = [l for l in OCR_LINES if l in txt]
            record("C3 Arabic OCR offline", len(hits) >= 2, f"{time.time()-t:.1f}s matched {len(hits)}/3: {txt.replace(chr(10),' ')[:120]}")
            (out / "ocr_output.txt").write_text(txt, encoding="utf-8")

        def t_edit():
            open_tool(page, "edit"); page.set_input_files("#edDrop input[type=file]", str(fx / "text.pdf"))
            page.wait_for_function("document.querySelector('#editCanvas').width>0", timeout=30000)
            page.locator("#edOpts .sw").nth(1).click()  # أسود
            page.locator("#editCanvas").scroll_into_view_if_needed()
            bb = page.locator("#editCanvas").bounding_box()
            page.mouse.move(bb["x"] + bb["width"] * .2, bb["y"] + bb["height"] * .15); page.mouse.down()
            page.mouse.move(bb["x"] + bb["width"] * .5, bb["y"] + bb["height"] * .25, steps=5); page.mouse.up()
            n, data = download(page, "#edSave")
            r = render(data); x, y = int(r["w"] * .35), int(r["h"] * .20)
            record("C4 edit/cover saved", pages(data) == 3 and r["px"][y * r["w"] + x] < 30, f"{n} centerR={r['px'][y*r['w']+x]}")

        def t_merge():
            open_tool(page, "merge"); page.set_input_files("#mDrop input[type=file]", [str(fx / "text.pdf"), str(fx / "scan.pdf")])
            n, data = download(page, "#mGo"); record("C5 merge", pages(data) == 4, f"{n} pages={pages(data)}")

        def t_split():
            open_tool(page, "split"); page.set_input_files("#sDrop input[type=file]", str(fx / "text.pdf"))
            page.wait_for_function("!document.querySelector('#sGo').disabled"); page.fill("#sRange", "1,3")
            n, data = download(page, "#sGo"); record("C6 split range 1,3", pages(data) == 2, f"{n} pages={pages(data)}")
            open_tool(page, "split"); page.set_input_files("#sDrop input[type=file]", str(fx / "text.pdf"))
            page.wait_for_function("!document.querySelector('#sGo').disabled")
            n, data = download(page, "#sGo"); z = zipfile.ZipFile(io.BytesIO(data))
            record("C7 split all → zip", len(z.namelist()) == 3, f"{n} {z.namelist()}")

        def t_img():
            open_tool(page, "img"); page.set_input_files("#iArea input[type=file]", [str(fx / "scan.png"), str(fx / "photo.jpg")])
            n, data = download(page, "#iArea button.btn.primary"); record("C8 images → PDF", pages(data) == 2, f"{n} pages={pages(data)}")
            open_tool(page, "img"); page.click('#iMode button[data-v="p2i"]')
            page.set_input_files("#iArea input[type=file]", str(fx / "text.pdf"))
            page.wait_for_function("!document.querySelector('#iArea button.btn.primary').disabled")
            n, data = download(page, "#iArea button.btn.primary"); z = zipfile.ZipFile(io.BytesIO(data))
            record("C9 PDF → images zip", len(z.namelist()) == 3 and all(z.read(f)[:2] == b"\xff\xd8" for f in z.namelist()), f"{n} {z.namelist()}")

        def t_water():
            open_tool(page, "water"); page.set_input_files("#wDrop input[type=file]", str(fx / "text.pdf"))
            n, data = download(page, "#wGo"); d_ = diff(src_r, render(data), thresh=15)
            record("C10 watermark", pages(data) == 3 and d_ > 500, f"{n} changedPx={d_}")

        def t_number():
            open_tool(page, "number"); page.set_input_files("#nDrop input[type=file]", str(fx / "text.pdf"))
            n, data = download(page, "#nGo"); d_ = diff(src_r, render(data), thresh=15)
            record("C11 page numbers", pages(data) == 3 and d_ > 10, f"{n} changedPx={d_}")

        for name, fn in [("C1", t_compress), ("C2", t_extract_real), ("C3", t_extract_ocr), ("C4", t_edit), ("C5", t_merge),
                         ("C6/7", t_split), ("C8/9", t_img), ("C10", t_water), ("C11", t_number)]:
            step(name, fn)
        page.screenshot(path=str(out / "C_after_tools_offline.png"))
        ctx.close()

    record("no request to any external host (all phases)", not external, ", ".join(sorted(set(external))[:5]))
    record("no failed same-origin request while offline", not failed_local, ", ".join(sorted(set(failed_local))[:5]))
    (out / "results.json").write_text(json.dumps(RESULTS, ensure_ascii=False, indent=1), encoding="utf-8")
    bad = [r for r in RESULTS if not r["ok"]]
    print(f"\nRESULT: {len(RESULTS)-len(bad)}/{len(RESULTS)} passed — artifacts in {out}")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
