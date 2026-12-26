# ============================================================
# 資產配置 App：資料自動更新（Windows，不用安裝任何東西）
#
# 第一次：在這個檔案上按兩下（或用命令提示字元 python 這個檔案），照畫面設定一次：
#   1. 貼上 GitHub 金鑰（讓程式可以把整理好的資料放到你的 app-install 網站）
#   2. 程式會在桌面放一個「資產配置資料更新」，並設定每天下午 4 點自動在背景跑
# 之後：每天自動跑，只抓「到期」的資料，整理好直接放上網站，App 會自己讀最新的。
#   有需要你按一下的（台灣 CPI、存款利率網站不能自動下載），App 會提醒你，到時候按桌面的圖示就好。
#   出問題（網站改版、被擋）App 也會提醒你：按桌面圖示選「打包給 Claude」，把 zip 傳給 Claude。
# 要更新哪些資料，是看網站上的 data/registry.json（以後新功能需要新資料，Claude 改那個檔案就好，這個程式不用重裝）
# ============================================================
import json, os, sys, time, csv, glob, io, re, shutil, zipfile, gzip, base64, datetime, webbrowser, subprocess, urllib.request, urllib.parse, urllib.error
try: sys.stdout.reconfigure(errors="replace")
except Exception: pass

VERSION = "2026-12-26c"
REPO = "casper1122-cyber/app-install"
PAGES = "https://casper1122-cyber.github.io/app-install/"
HOME = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "資產配置資料更新")
CACHE = os.path.join(HOME, "cache")
os.makedirs(CACHE, exist_ok=True)
CFG_F, STATE_F, LOG_F = os.path.join(HOME, "config.json"), os.path.join(HOME, "state.json"), os.path.join(HOME, "log.txt")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"}
AUTO = "--auto" in sys.argv

def jload(f, d):
    try: return json.load(open(f, encoding="utf-8"))
    except Exception: return d
def jsave(f, o): json.dump(o, open(f, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
def log(s):
    line = datetime.datetime.now().strftime("%m-%d %H:%M ") + s
    try: print(s)
    except Exception: pass
    try:
        open(LOG_F, "a", encoding="utf-8").write(line + "\n")
        if os.path.getsize(LOG_F) > 400000:   # 只留最後一段
            t = open(LOG_F, encoding="utf-8").read()[-200000:]; open(LOG_F, "w", encoding="utf-8").write(t)
    except Exception: pass
def fetch(url, timeout=40, headers=None):
    h = dict(UA); h.update(headers or {})
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=timeout) as r: return r.read()
    except urllib.error.URLError as e:
        # 有些政府網站沒附完整的憑證鏈，Python 驗不過；改用系統內建的 curl（Windows 用系統憑證、會自己補中間憑證），一樣有驗證
        if "CERTIFICATE_VERIFY_FAILED" not in str(e) or headers: raise
        return curl_get(url, timeout)
NOWIN = {"creationflags": 0x08000000} if os.name == "nt" else {}   # Windows：背景執行 curl、系統指令時不要跳出黑色視窗
def curl_get(url, timeout):
    exe = shutil.which("curl.exe") or shutil.which("curl")
    if not exe: raise RuntimeError("憑證驗證失敗，這台電腦也沒有 curl")
    # 直接從 curl 的輸出拿資料（不寫暫存檔：有些電腦的資料夾路徑有中文或權限，curl 會寫不進去）
    r = subprocess.run([exe, "-sSL", "--fail", "--max-time", str(int(timeout)), "-A", UA["User-Agent"], url], capture_output=True, **NOWIN)
    if r.returncode != 0: raise RuntimeError("curl 下載失敗：" + r.stderr.decode("utf-8", "replace")[:80])
    return r.stdout
def desktop():
    # 桌面位置：OneDrive 備份會把桌面搬到 OneDrive\Desktop（或「桌面」），照 Windows 設定找；找不到就放使用者資料夾
    if os.name == "nt":
        try:
            import winreg
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders")
            p = os.path.expandvars(winreg.QueryValueEx(k, "Desktop")[0])
            if os.path.isdir(p): return p
        except Exception: pass
    home = os.path.expanduser("~")
    for p in [os.path.join(home, "Desktop"), os.path.join(home, "OneDrive", "Desktop"), os.path.join(home, "OneDrive", "桌面"), os.path.join(home, "桌面")]:
        if os.path.isdir(p): return p
    return home
def run_out(cmd):   # 執行系統指令；Windows 中文輸出是 cp950，用 replace 避免解碼錯誤
    r = subprocess.run(cmd, capture_output=True, **NOWIN)
    enc = "cp950" if os.name == "nt" else "utf-8"
    return r.returncode, (r.stdout or b"").decode(enc, "replace") + (r.stderr or b"").decode(enc, "replace")

CFG = jload(CFG_F, {})
# ---------- GitHub 金鑰：放在 Windows 認證管理員（Mac 放鑰匙圈），不寫進設定檔 ----------
CRED_NAME = "資產配置資料更新-GitHub"
def cred_where(): return "Windows 認證管理員" if os.name == "nt" else "Mac 鑰匙圈"
def _cred_wait(): return 10 if AUTO else 60   # Mac 鑰匙圈鎖住時會跳視窗等密碼：自動模式沒人在，不能一直等
def _cred_api():
    import ctypes
    from ctypes import wintypes as w
    class CRED(ctypes.Structure):
        _fields_ = [("Flags", w.DWORD), ("Type", w.DWORD), ("TargetName", w.LPWSTR), ("Comment", w.LPWSTR), ("LastWritten", w.FILETIME), ("CredentialBlobSize", w.DWORD),
            ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", w.DWORD), ("AttributeCount", w.DWORD), ("Attributes", ctypes.c_void_p), ("TargetAlias", w.LPWSTR), ("UserName", w.LPWSTR)]
    a = ctypes.WinDLL("advapi32", use_last_error=True); PC = ctypes.POINTER(CRED)
    a.CredWriteW.argtypes = [PC, w.DWORD]; a.CredReadW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, ctypes.POINTER(PC)]
    a.CredDeleteW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD]; a.CredFree.argtypes = [ctypes.c_void_p]; a.CredFree.restype = None
    return ctypes, a, CRED, PC
def cred_get():   # 讀不到回 None
    try:
        if os.name == "nt":
            ctypes, a, CRED, PC = _cred_api(); p = PC()
            if not a.CredReadW(CRED_NAME, 1, 0, ctypes.byref(p)): return None
            try: return ctypes.string_at(p.contents.CredentialBlob, p.contents.CredentialBlobSize).decode("utf-8") or None
            finally: a.CredFree(p)
        r = subprocess.run(["security", "find-generic-password", "-s", CRED_NAME, "-w"], capture_output=True, timeout=_cred_wait())
        return (r.stdout.decode("utf-8").strip() or None) if r.returncode == 0 else None
    except Exception: return None
def cred_put(tok):   # 存完讀回來一樣才算成功
    try:
        if os.name == "nt":
            ctypes, a, CRED, PC = _cred_api(); b = tok.encode("utf-8"); buf = (ctypes.c_ubyte * len(b)).from_buffer_copy(b)
            c = CRED(Type=1, TargetName=CRED_NAME, CredentialBlobSize=len(b), CredentialBlob=ctypes.cast(buf, ctypes.POINTER(ctypes.c_ubyte)), Persist=2, UserName="github")
            if not a.CredWriteW(ctypes.byref(c), 0): return False
        else:   # 從標準輸入給，金鑰不會出現在程式清單
            subprocess.run(["security", "-i"], input=('add-generic-password -U -a github -s "%s" -w "%s"\n' % (CRED_NAME, tok)).encode("utf-8"), capture_output=True, timeout=_cred_wait())
        return cred_get() == tok
    except Exception: return False
def cred_del():
    try:
        if os.name == "nt": _cred_api()[1].CredDeleteW(CRED_NAME, 1, 0)
        else: subprocess.run(["security", "delete-generic-password", "-s", CRED_NAME], capture_output=True, timeout=_cred_wait())
    except Exception: pass
def tok_get(): return cred_get() or CFG.get("token") or ""   # 舊檔裡的先照用，等使用者同意再搬
def tok_move():   # 舊版把金鑰直接寫在設定檔：問過才搬、才清；自動模式只提醒
    old = CFG.get("token")
    if not old: return
    if AUTO: log("提醒：GitHub 金鑰還存在舊的設定檔，請按桌面圖示打開，照畫面搬到 " + cred_where()); return
    if not ask_yn("\n舊版把 GitHub 金鑰直接寫在設定檔裡。要搬到比較安全的 " + cred_where() + "，並從設定檔清掉嗎？打 y＝要、n＝先不要，再按 Enter："): return
    if cred_get() or cred_put(old): CFG.pop("token", None); jsave(CFG_F, CFG); print("   ✔ 已經搬好，設定檔裡沒有金鑰了")
    else: print("   ✘ 沒搬成功，設定檔先不動，照常能用")
STATE = jload(STATE_F, {})

# ---------- 資料清單：先讀網站上最新的，讀不到用內建的 ----------
BUILTIN = {"items": [
  {"id": "prices", "name": "股票、ETF、債券、黃金價格和配息", "every": 1, "how": "yahoo"},
  {"id": "fx", "name": "美元兌台幣匯率", "every": 1, "how": "fred", "series": ["DEXTAUS"]},
  {"id": "uscpi", "name": "美國 CPI、利率", "every": 7, "how": "fred", "series": ["CPIAUCSL"]},
  {"id": "twdep", "name": "台灣五大銀行存款利率", "every": 30, "how": "twdep"},
  {"id": "twcpi", "name": "台灣消費者物價指數（CPI）", "every": 30, "how": "twcpi"},
  {"id": "rate", "name": "評級用的回測資料（整理後放上網站）", "every": 1, "how": "rate", "after": ["prices", "fx", "uscpi", "twdep", "twcpi"]},
  {"id": "long", "name": "長期歷史（Shiller、Fama-French、金價）", "every": 180, "how": "files", "files": [
     ["FF_factors.zip", "https://mba.tuck.dartmouth.edu/pages/faculty/ken.french/ftp/F-F_Research_Data_Factors_CSV.zip"],
     ["gold_monthly.csv", "https://raw.githubusercontent.com/datasets/gold-prices/main/data/monthly.csv"],
     ["shiller_ie_data.xls", "http://www.econ.yale.edu/~shiller/data/ie_data.xls"]]},
  {"id": "war", "name": "棒球 WAR（球員卡評級用）", "every": 7, "every_off": 30, "how": "later", "note": "做球員卡評級時再設定（baseball-reference 不讓程式直接下載，要換方法）", "files": [
     ["war_bat.txt", "https://www.baseball-reference.com/data/war_daily_bat.txt"], ["war_pitch.txt", "https://www.baseball-reference.com/data/war_daily_pitch.txt"]]},
  {"id": "lahman", "name": "棒球資料庫（生涯數據、名人堂、獎項）", "every": 30, "how": "later", "note": "做球員卡評級時再設定（原本的下載網址搬家了）", "files": [
     ["lahman.zip", "https://github.com/chadwickbureau/baseballdatabank/archive/refs/heads/master.zip"]]},
  {"id": "plvr", "name": "內政部實價登錄（2012 年起每一季，房價細到行政區用）", "every": 1, "how": "plvr"},
  {"id": "twstk", "name": "台股個股歷史（股價、產業、本益比，個股評級用）", "every": 1, "how": "twstk"},
  {"id": "brokers", "name": "券商手續費資料", "every": 365, "how": "manual", "done": "2026-01-01", "note": "每年一月跟 Claude 說一聲，查各家券商新方案"},
  {"id": "tax", "name": "遺產稅、贈與稅免稅額", "every": 365, "how": "manual", "done": "2026-01-01", "note": "每年一月跟 Claude 說一聲（財政部年底公告新的免稅額）"},
  {"id": "fo", "name": "家族辦公室參考配置", "every": 365, "how": "manual", "done": "2026-07-01", "note": "每年七月跟 Claude 說一聲（UBS 報告出來）"}
]}
def registry():
    try:
        r = json.loads(fetch(PAGES + "data/registry.json?t=%d" % time.time(), 20).decode("utf-8"))
        if r.get("items"): jsave(os.path.join(HOME, "registry.json"), r); return r
    except Exception as e: log("讀不到網站上的資料清單，用內建的（%s）" % str(e)[:60])
    return jload(os.path.join(HOME, "registry.json"), BUILTIN)

def due(it, force=False):
    if force: return True
    st = STATE.get(it["id"], {})
    last = st.get("ok_at")
    every = it.get("every", 1)
    if it.get("every_off") and datetime.date.today().month in (11, 12, 1, 2, 3): every = it["every_off"]
    if not last: return True
    return (datetime.datetime.now() - datetime.datetime.fromisoformat(last)).total_seconds() > every * 86400 - 3600
def mark(it, ok, msg="", need_user=False, est=False):
    st = STATE.setdefault(it["id"], {})
    st["name"] = it.get("name", it["id"]); st["try_at"] = datetime.datetime.now().isoformat(timespec="seconds")
    if ok: st["ok_at"] = st["try_at"]; st["msg"] = msg; st["state"] = "ok"
    else: st["msg"] = msg; st["state"] = "est" if est else "need-user" if need_user else "fail"
    jsave(STATE_F, STATE); log(("OK   " if ok else "估計 " if est else "要處理 " if need_user else "失敗 ") + it.get("name", it["id"]) + ("：" + msg if msg else ""))

# ---------- 各種下載 ----------
def h_files(it):
    bad = []
    for name, url in it.get("files", []):
        try:
            b = fetch(url, 120)
            if len(b) < 1000: raise ValueError("內容太短")
            open(os.path.join(CACHE, name), "wb").write(b)
        except Exception as e: bad.append(name + "（" + str(e)[:40] + "）")
    if bad: raise RuntimeError("、".join(bad))
    return "%d 個檔案" % len(it.get("files", []))

# ---------- 匯率、美國物價：直接用原機關的官方資料（2026-12-25 起，不再經過 FRED 網站和 Yahoo）----------
# 匯率＝聯準會 H.10 台幣每日匯率；物價＝美國勞工統計局 BLS 的 CUUR0000SA0（沒有季節調整）
# 網站底稿 2001 年起就是 CUUR0000SA0，不能接有季節調整的 CPIAUCSL，兩種混著接每個月的變動會錯
# 抓不到就沿用上次存的檔、照實寫到哪一天；不補 0、不改用別的來源
FX_F, UCPI_F = "H10_TWD.csv", "BLS_CUUR0000SA0.csv"
def h10_twd():
    t = fetch("https://www.federalreserve.gov/releases/h10/hist/dat00_ta.htm", 40).decode("utf-8", "replace")
    if "Taiwan" not in t or "</html>" not in t.lower(): raise RuntimeError("網頁不完整或改版")
    mon = {x: i for i, x in enumerate("JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(), 1)}
    rows = {}
    for d, mo, y, v in re.findall(r"<th[^>]*>\s*(\d{1,2})-([A-Z]{3})-(\d{4}|\d{2})\s*</th>\s*<td[^>]*>\s*([\d.]+|ND)\s*</td>", t):
        if v != "ND": rows[datetime.date(int(y) if len(y) == 4 else 2000 + int(y), mon[mo], int(d)).isoformat()] = float(v)   # ND＝休市沒有報價，留空
    if len(rows) < 5000 or not all(15 < v < 60 for v in rows.values()): raise RuntimeError("網頁格式變了，讀到 %d 天" % len(rows))
    return rows
def bls_cpi():
    y0 = datetime.date.today().year; j, last = None, None
    req = json.dumps({"seriesid": ["CUUR0000SA0"], "startyear": str(y0 - 6), "endyear": str(y0)}).encode("utf-8")
    for ep in ("v2", "v1", "v2"):   # 勞工統計局偶爾忙線（503）：換一個入口再試
        try:
            r = urllib.request.Request("https://api.bls.gov/publicAPI/%s/timeseries/data/" % ep, data=req, headers=dict(UA, **{"Content-Type": "application/json"}))
            j = json.loads(urllib.request.urlopen(r, timeout=40).read().decode("utf-8"))
            if (j.get("Results") or {}).get("series"): break
        except Exception as e: last = e
        j = None; time.sleep(3)
    if not j: raise RuntimeError(str(last)[:40] if last else "沒有資料")
    s = j["Results"]["series"][0]; rows = {}
    if s.get("seriesID") != "CUUR0000SA0": raise RuntimeError("回傳的不是 CUUR0000SA0")
    for d in s["data"]:
        if not re.match(r"M(0[1-9]|1[0-2])$", d["period"]): continue
        try: rows["%s-%s-01" % (d["year"], d["period"][1:])] = float(d["value"])
        except ValueError: pass   # 「-」＝官方沒有公布（例如 2025-10），留空
    if len(rows) < 48: raise RuntimeError("資料太少，只有 %d 個月" % len(rows))
    return rows
def off_rows(f):   # 上次存的官方資料：{日期: 數值}
    p, out = os.path.join(CACHE, f), {}
    if not os.path.exists(p): return out
    for row in csv.reader(open(p, encoding="utf-8")):
        if len(row) > 1 and re.match(r"\d{4}-\d{2}-\d{2}$", row[0]): out[row[0]] = float(row[1])
    return out
OFFICIAL = {"DEXTAUS": ("聯準會 H.10 匯率", FX_F, h10_twd), "CPIAUCSL": ("美國勞工統計局 BLS 物價", UCPI_F, bls_cpi)}   # 左邊是網站資料清單裡的舊代號，先沿用
def h_fred(it):
    msg = []
    for sid in it.get("series", []):
        if sid not in OFFICIAL: continue   # 清單裡的 TB3MS、GS10 抓了也沒有任何地方用到，不再抓
        name, f, fn = OFFICIAL[sid]
        if not AUTO: print("  " + name + "…", flush=True)
        old = off_rows(f)
        try:
            rows = fn()
            if old and max(rows) < max(old): raise RuntimeError("抓到的比上次還舊")
        except Exception as e:
            t = "%s今天抓不到（%s），%s，明天再試" % (name, str(e)[:40], "沿用上次存的（到 %s）" % max(old) if old else "還沒有存過的資料")
            if sid != "DEXTAUS" and stale_days(it) < 95: raise Estimate(t)   # 物價每個月才變一次，超過 3 個月才算失敗
            raise RuntimeError(t)
        p = os.path.join(CACHE, f)
        with open(p + ".tmp", "w", encoding="utf-8") as o: o.write("observation_date,value\n" + "".join("%s,%s\n" % (d, rows[d]) for d in sorted(rows)))
        try: os.replace(p + ".tmp", p)
        except OSError: shutil.copyfile(p + ".tmp", p); os.remove(p + ".tmp")   # 微軟商店版 Python 的資料夾被系統轉到別顆硬碟時，不能直接改名（WinError 17）
        msg.append("%s到 %s" % (name, max(rows)))
    return "、".join(msg)

# ---------- 台股每日收盤：證交所、櫃買中心的政府開放資料（data.gov.tw 登記的下載連結）----------
# 官方檔只給最新一天，所以每天存一份慢慢累積；兩個市場各記自己的資料日期。以前的歷史和配息還是 Yahoo（上市沒有免費的除權息結果）
TW_F, TW_SKIP = "tw_close.json", {}
TW_SRC = {"twse": ("證交所", "https://www.twse.com.tw/exchangeReport/STOCK_DAY_ALL?response=open_data", "日期", "證券代號", "收盤價"),
          "tpex": ("櫃買中心", "https://www.tpex.org.tw/web/stock/aftertrading/otc_quotes_no1430/stk_wn1430_result.php?l=zh-tw&se=EW&o=data", "資料日期", "代號", "收盤"),
          "twii": ("證交所加權指數", "https://www.twse.com.tw/exchangeReport/FMTQIK?response=open_data", "日期", None, "發行量加權股價指數")}
def tw_key(sym):
    if sym == "^TWII": return "twii", "^TWII"
    c, _, x = sym.rpartition("."); return ("twse", c) if x == "TW" else ("tpex", c) if x == "TWO" else (None, None)
def tw_official(syms):   # 回傳抓不到的市場
    db = jload(os.path.join(CACHE, TW_F), {}); want, bad = {}, []
    for s in syms:
        m, c = tw_key(s)
        if m: want.setdefault(m, set()).add(c)
    for m, codes in want.items():
        name, url, cd, cc, cp = TW_SRC[m]
        try:
            new, n = {}, 0
            for r in csv.DictReader(io.StringIO(fetch(url, 60).decode("utf-8-sig"))):
                ds = re.match(r"(\d{3})(\d{2})(\d{2})$", (r.get(cd) or "").strip())
                if not ds or r.get(cp) is None: raise RuntimeError("檔案格式變了")
                d = datetime.date(int(ds.group(1)) + 1911, int(ds.group(2)), int(ds.group(3))).isoformat()
                c = r[cc].strip() if cc else "^TWII"; n += 1
                day = new.setdefault(d, {})
                if c not in codes: continue
                if c in day: raise RuntimeError("同一天有兩筆 " + c)
                try: v = float(r[cp].replace(",", ""))
                except ValueError: v = None   # 當天沒有成交，留空
                day[c] = v if v and v > 0 else None
            if not n or max(new) > datetime.date.today().isoformat() or (cc and (n < 300 or len(new) != 1)): raise RuntimeError("檔案內容不對，%d 列" % n)
            for d in new: db.setdefault(m, {}).setdefault(d, {}).update(new[d])
        except Exception as e: bad.append("%s（%s）" % (name, str(e)[:40]))
    jsave(os.path.join(CACHE, TW_F), db)
    return bad
def tw_merge(sym, y):   # 官方收盤疊到 Yahoo 歷史上：同一天用官方的，Yahoo 缺的日子補上
    m, c = tw_key(sym)
    off = {d: v[c] for d, v in (jload(os.path.join(CACHE, TW_F), {}).get(m) or {}).items() if v.get(c)} if m else {}
    if not off or not y.get("days"): return y
    days = {d: v for d, v in y["days"]}; first = min(days); skip = []
    for d in sorted(off):
        if d < first: continue
        v = off[d]
        for s, k in (y.get("splits") or {}).items():
            if s > d: v /= k   # Yahoo 的歷史會照股票分割往回調整，官方是當天的原始價
        if d in days: ok = abs(v / days[d] - 1) <= 0.005
        else:
            p = max(x for x in days if x < d); dv = sum(a for x, a in y["divs"].items() if p < x <= d)
            ok = abs((v + dv) / days[p] - 1) <= 0.11   # 台股一天最多漲跌 10%；超過多半是分割還沒登錄，先不用
        if ok: days[d] = v
        else: skip.append(d)
    if skip: TW_SKIP[sym] = skip
    else: TW_SKIP.pop(sym, None)
    return dict(y, days=[[d, days[d]] for d in sorted(days)])
def tw_asof():   # 兩個市場各自的資料日期
    db = jload(os.path.join(CACHE, TW_F), {})
    return {m: TW_SRC[m][0] + "，到 " + max(v) for m, v in db.items() if v}

YHOSTS = ["query2", "query1"]
def yahoo(sym, years=4):
    p1 = int(time.time() - years * 366 * 86400)
    url = "https://query1.finance.yahoo.com/v8/finance/chart/%s?period1=%d&period2=%d&interval=1d&events=div%%2Csplit" % (urllib.parse.quote(sym), p1, int(time.time()) + 86400)
    last = None
    for host in YHOSTS[:]:
        try:
            j = json.loads(fetch(url.replace("query1", host), 20).decode("utf-8"))["chart"]["result"][0]
            if YHOSTS[0] != host: YHOSTS.remove(host); YHOSTS.insert(0, host)
            ts = j.get("timestamp") or []; cl = j["indicators"]["quote"][0].get("close") or []
            days = [[datetime.datetime.fromtimestamp(t + 8 * 3600, datetime.timezone.utc).date().isoformat(), c] for t, c in zip(ts, cl) if c]
            divs = {}
            for v in ((j.get("events") or {}).get("dividends") or {}).values():
                d = datetime.datetime.fromtimestamp(v["date"] + 8 * 3600, datetime.timezone.utc).date().isoformat(); divs[d] = divs.get(d, 0) + v["amount"]
            if not days: raise ValueError("沒有資料")
            splits = {}
            for v in ((j.get("events") or {}).get("splits") or {}).values():
                if v.get("numerator") and v.get("denominator"): splits[datetime.datetime.fromtimestamp(v["date"] + 8 * 3600, datetime.timezone.utc).date().isoformat()] = v["numerator"] / v["denominator"]
            return {"days": days, "divs": divs, "splits": splits}
        except Exception as e: last = e
    raise last
def h_yahoo(it):
    base = rate_base()
    syms = sorted({a["src"]["y"] for a in base["a"].values() if a.get("src", {}).get("y")} | {"^TWII", "SPY", "IEF", "BIL", "GC=F"})
    bad = []
    for i, s in enumerate(syms, 1):
        try:
            jsave(os.path.join(CACHE, "y_" + re.sub(r"[^A-Za-z0-9.=^-]", "_", s) + ".json"), yahoo(s))
            if not AUTO: print("  [%d/%d] %s" % (i, len(syms), s))
        except Exception as e: bad.append(s)
        time.sleep(0.25)
    twbad = tw_official(syms); tw = "；台股官方收盤：" + "、".join(tw_asof().values()) + ("；今天沒抓到 " + "、".join(twbad) if twbad else "")
    if len(bad) > 3: raise RuntimeError("失敗 %d 檔：%s" % (len(bad), ",".join(bad[:8])) + tw)
    return "%d 檔" % (len(syms) - len(bad)) + ("（%s 沒抓到，下次再試）" % ",".join(bad) if bad else "") + tw

DL = [os.path.join(os.path.expanduser("~"), "Downloads"), os.path.join(os.path.expanduser("~"), "下載")]
def newest(patterns, days=7):
    c = []
    for d in DL:
        for p in patterns: c += glob.glob(os.path.join(d, p))
    c = [x for x in c if time.time() - os.path.getmtime(x) < days * 86400]
    return max(c, key=os.path.getmtime) if c else None
def stale_days(it):
    # 第一次跑：網站上的底稿已經有到 2026 年 9 月的台灣 CPI 和存款利率（你之前給的檔案），從那時候開始算
    last = STATE.get(it["id"], {}).get("ok_at") or "2026-10-20T00:00:00"
    return (datetime.datetime.now() - datetime.datetime.fromisoformat(last)).days
def browser_get(it, title, url, steps, patterns, save_as):
    f = newest(patterns, 40)
    if f: shutil.copy(f, os.path.join(CACHE, save_as)); return "在下載資料夾找到 " + os.path.basename(f)
    old = os.path.exists(os.path.join(CACHE, save_as)) or os.path.exists(os.path.join(HOME, "seed_" + save_as))
    # 平常不打擾你：沒有新檔就先用估計值（評級本來就會用最近 12 個月平均補）
    if stale_days(it) < 95 or (AUTO and old):
        raise Estimate("先用估計值（官方網站不能自動下載；超過 3 個月沒更新才會請你按一下）")
    if AUTO: raise NeedUser("已經 3 個月沒有新資料，有空按桌面的「資產配置資料更新」下載一次")
    print("\n  ▶ " + title + "：已經超過 3 個月沒更新了，要現在下載嗎？")
    if input("    要的話打 y 按 Enter，不要就直接按 Enter：").strip().lower() != "y":
        raise Estimate("這次先用估計值")
    print("\n  ▶ " + title + "：我幫你打開網頁，照這樣做：")
    for i, s in enumerate(steps, 1): print("      %d. %s" % (i, s))
    try: webbrowser.open(url)
    except Exception: print("    網址：" + url)
    for _ in range(3):
        input("    下載好了按 Enter（想跳過也按 Enter）…")
        f = newest(patterns)
        if f: shutil.copy(f, os.path.join(CACHE, save_as)); return "找到 " + os.path.basename(f)
        print("    在「下載」資料夾找不到")
    raise NeedUser("這次跳過了")
class NeedUser(Exception): pass
class Estimate(Exception): pass

def h_twdep(it):
    return browser_get(it, "五大銀行存款利率", "https://data.gov.tw/dataset/10359", ["頁面往下找「資料資源」", "按 CSV 的「下載」"], ["*A13Rate*.csv", "*五大銀行*.csv"], "twdep.csv")
def h_twcpi(it):
    return browser_get(it, "台灣消費者物價指數", "https://nstatdb.dgbas.gov.tw/dgbasall/webMain.aspx?k=dgmain",
        ["左邊點「物價統計」→「消費者物價指數」→「消費者物價基本分類指數」", "統計期：最早（70 年 1 月）到最新；週期「月」；輸出模式選 CSV", "下面只勾「總指數」", "按「查詢」，會自動下載"],
        ["A030101015*.csv", "*消費者物價*.csv"], "twcpi.csv")

# ---------- 評級用的回測資料：拿網站上目前的版本，把最近 24 個月重算、接上新的月份 ----------
def rate_base():
    f = os.path.join(CACHE, "rate_base.json")
    try:
        b = json.loads(fetch(PAGES + "rate/latest.json?t=%d" % time.time(), 40).decode("utf-8"))
        if b.get("a") and b.get("last"): jsave(f, b); return b
    except Exception as e: log("讀不到網站上的回測資料（%s），用上次存的" % str(e)[:50])
    b = jload(f, None)
    if not b: raise RuntimeError("網站上還沒有 rate/latest.json：先把「v53_網站上傳.zip」裡的檔案傳到 GitHub 的 app-install，再跑一次")
    return b
def ym_add(ym, k): y, m = int(ym[:4]), int(ym[5:7]) - 1 + k; return "%04d-%02d" % (y + m // 12, m % 12 + 1)
def ym_idx(base, ym): return (int(ym[:4]) - int(base[:4])) * 12 + int(ym[5:7]) - int(base[5:7])
def ycache(sym):
    y = jload(os.path.join(CACHE, "y_" + re.sub(r"[^A-Za-z0-9.=^-]", "_", sym) + ".json"), None)
    return tw_merge(sym, split_fix(y)) if y else y
def split_fix(y):   # 分割剛發生時，Yahoo 會登錄分割、舊價格卻還沒跟著調整：在分割日前後找到那一跳，把之前的價格除以比例。已經調整好的不會有那一跳，不動
    days = [list(x) for x in y.get("days") or []]; day = datetime.date.fromisoformat
    for s, k in sorted((y.get("splits") or {}).items()):
        if k <= 0 or abs(math.log(k)) < 0.3: continue   # 比例太小，跟平常的漲跌分不出來
        near = [(abs(math.log(days[i][1] / days[i - 1][1] * k)), i) for i in range(1, len(days)) if abs((day(days[i][0]) - day(s)).days) <= 15]
        if near and min(near)[0] < min(0.2, abs(math.log(k)) / 2):
            for x in days[:min(near)[1]]: x[1] /= k
    return dict(y, days=days)
def odd_months(sym):   # 一天跳太多、又對不上分割的月份：價格不能信，先不接。ETF 4 年內真的最大是 TQQQ 一天漲 35%
    d = (ycache(sym) or {}).get("days") or []; lim = 0.6 if sym.startswith("BTC") else 0.4
    return {b[0][:7]: b[1] / a[1] - 1 for a, b in zip(d, d[1:]) if not -lim < b[1] / a[1] - 1 < lim}
def month_tr(sym, wht=0, fix=False, twii=None):
    y = ycache(sym)
    if not y: return None, None
    days, divs = y["days"], y["divs"]
    tw = {}
    if fix and twii: tw = {d: c for d, c in twii["days"]}
    tr, out, prev, lastday = 1.0, {}, None, None
    dq = sorted(divs.items())
    rets = []
    for i, (d, c) in enumerate(days):
        dv = 0
        while dq and dq[0][0] <= d: dv += dq.pop(0)[1]   # 除息日剛好沒有價格：算到下一個有價格的日子，不要漏掉
        if prev is None: prev = c; out[d[:7]] = tr; lastday = d; continue
        r = (c + dv * (1 - wht)) / prev - 1
        rets.append([d, r]); prev = c
    if fix and tw:   # 台股 ETF 配息日資料錯誤：跟加權指數差超過 3.5%、前後沒有抵銷 → 用指數的漲跌
        tdays = sorted(tw); tret = {}
        for a, b in zip(tdays, tdays[1:]): tret[b] = tw[b] / tw[a] - 1
        dif = [r - tret.get(d, r) for d, r in rets]
        for i in range(len(rets)):
            if abs(dif[i]) > 0.035 and abs(sum(dif[i:i + 6])) > 0.03 and abs(sum(dif[max(0, i - 5):i + 6])) > 0.03 and rets[i][0] in tret: rets[i][1] = tret[rets[i][0]]
    for d, r in rets: tr *= 1 + r; out[d[:7]] = tr; lastday = d
    return out, lastday
def month_last(rows): return {d[:7]: rows[d] for d in sorted(rows)}   # 每個月最後一筆
def fx_monthly():   # 月底匯率；最後一個月要等到最後一個上班日（或下個月）的報價出來才算
    rows = off_rows(FX_F); m = month_last(rows)
    if rows:
        e = datetime.date.fromisoformat(max(rows)); x = e + datetime.timedelta(days=1)
        while x.weekday() > 4: x += datetime.timedelta(days=1)
        if x.month == e.month: m.pop(max(m))
    return m
def level_fix(r, s, lv, k0, k1):   # 每月變動（十萬分之一）照官方指數更正 k0～k1；回傳（還沒公布的月份, 官方沒有公布的月份）
    base, acc, wait, gap = lv.get(ym_add(k0, -1)), 1.0, [], []
    k = k0
    while k <= k1:
        i = ym_idx(s, k)
        if k in lv:
            if base: v = int(round((lv[k] / base / acc - 1) * 1e5)); r[i:i + 1] = [v]   # 前面有缺月時，合計一定等於官方數字
            elif i >= len(r): raise RuntimeError("美國物價缺 %s 以前的資料，這次不更新" % k)
            base, acc = lv[k], 1.0; gap += wait; wait = []
        else:
            if i >= len(r): r.append(int(round(sum(r[-12:]) / 12)))
            acc *= 1 + r[i] / 1e5; wait.append(k)
        k = ym_add(k, 1)
    return wait, gap
def tw_cpi():
    f = os.path.join(CACHE, "twcpi.csv"); out = {}
    if not os.path.exists(f): return out
    t = open(f, "rb").read()
    for enc in ("utf-8-sig", "big5", "cp950"):
        try: t = t.decode(enc); break
        except Exception: continue
    for m in re.finditer(r'"?(\d{2,3})\D{1,3}?(\d{1,2})\D{1,3}?"?,\s*"?([\d.]+)', t if isinstance(t, str) else ""):
        out["%04d-%02d" % (int(m.group(1)) + 1911, int(m.group(2)))] = float(m.group(3))
    return out
def tw_dep():
    f = os.path.join(CACHE, "twdep.csv"); out = {}
    if not os.path.exists(f): return out
    rows = list(csv.DictReader(io.StringIO(open(f, encoding="utf-8-sig", errors="replace").read())))
    acc = {}
    for r in rows:
        ym = str(r.get("年月") or "").strip()
        if not re.match(r"^\d{4,5}$", ym): continue
        k = "%04d-%s" % (int(ym[:-2]) + 1911, ym[-2:])
        v = r.get("定存利率-一年期-機動") or r.get("定存利率-一年期-固定")
        try: acc.setdefault(k, []).append(float(v))
        except (TypeError, ValueError): pass
    return {k: sum(v) / len(v) for k, v in acc.items()}

# 房貸利率（回測扣利息用）：五大行庫「指數型房貸指標利率（機動）」平均＋0.551
# 加碼用央行「五大銀行新承做購屋貸款利率」2009～2022 年平均校正（每年誤差平均 0.036 個百分點）
MORT_SPREAD = 0.551
def tw_mort():
    f = os.path.join(CACHE, "twdep.csv"); acc = {}
    if not os.path.exists(f): return {}
    for r in csv.DictReader(io.StringIO(open(f, encoding="utf-8-sig", errors="replace").read())):
        ym = str(r.get("年月") or "").strip()
        if not re.match(r"^\d{4,5}$", ym): continue
        try: v = float(r.get("指數房貸-機動") or r.get("房貸月指-機動"))
        except (TypeError, ValueError): continue
        acc.setdefault("%04d-%s" % (int(ym[:-2]) + 1911, ym[-2:]), []).append(v)
    return {k: sum(v) / len(v) + MORT_SPREAD for k, v in acc.items()}
def mort_series(last, old=None):
    m = tw_mort()
    if not m: return old
    first = min(m); out = []; k = "2001-01"; prev = m[first]
    while k <= last:
        if k in m: prev = m[k]
        out.append(int(round(prev * 1000))); k = ym_add(k, 1)
    return {"s": "2001-01", "r": out, "first": first, "spread": MORT_SPREAD,
            "src": "五大行庫指數型房貸指標利率（機動）平均＋0.551（用央行五大銀行新承做購屋貸款利率 2009～2022 年校正，每年誤差平均 0.04 個百分點）；" + first[:4] + " 年 " + str(int(first[5:7])) + " 月以前沒有資料，先用那個月的利率（當時實際利率可能更高）"}

def h_rate(it):
    B = rate_base()
    old_last = B["last"]
    today = datetime.date.today()
    target = ym_add(today.strftime("%Y-%m"), -1)   # 上個月（已經結束的最後一個月）
    fxm = fx_monthly()
    twii = ycache("^TWII")
    # 新的「最後一個月」：匯率和大部分的產品都有那個月月底的資料
    if target not in fxm: target = ym_add(target, -1)
    # 每次重算最近 24 個月。2024-10、11 以前用 Yahoo 匯率算完就滑出 24 個月、停在錯的值，所以起點先保留到 2024-10（最多往回 36 個月）
    win0 = min(ym_add(old_last, -23), max("2024-10", ym_add(old_last, -35)))
    est = []
    months = []
    k = win0
    while k <= target: months.append(k); k = ym_add(k, 1)
    fx_ret = {}
    for k in months:
        a, b = fxm.get(ym_add(k, -1)), fxm.get(k)
        if a and b: fx_ret[k] = b / a - 1
    bad = []; miss = {}
    def odd_note(name, odd):
        for k in sorted(odd):
            if k in months: est.append("%s %s（價格一天跳 %+.0f%%，對不上分割，這個月先不算）" % (name, k, odd[k] * 100))
    for code, a in B["a"].items():
        src = a.get("src") or {}
        if code == "TWDCASH" or not src.get("y"): continue
        trm, lastday = month_tr(src["y"], src.get("wht", 0), src.get("fix"), twii)
        if not trm: bad.append(code); continue
        odd = odd_months(src["y"]); odd_note(code, odd)
        for k in months:
            if k in odd: continue
            if k not in trm or ym_add(k, -1) not in trm: continue
            if k == target and lastday[:7] == target and int(lastday[8:10]) < 25: continue   # 那個月還沒收完
            r = trm[k] / trm[ym_add(k, -1)] - 1
            if src.get("usd"):
                if k not in fx_ret: continue
                r = (1 + r) * (1 + fx_ret[k]) - 1
            r += (src.get("adj") or 0) / 12
            i = ym_idx(a["s"], k)
            if i < 0: continue
            v = int(round(r * 10000))
            if i < len(a["r"]): a["r"][i] = v
            elif i == len(a["r"]): a["r"].append(v)
    # 美國長期歷史：股票用 SPY、債券用 IEF、現金用 BIL、黃金用期貨、通膨用 BLS 的 CUUR0000SA0
    L = B["L"]; lret = {}
    for key, sym, sc in (("stock", "SPY", 1e4), ("bond", "IEF", 1e4), ("cash", "BIL", 1e5), ("gold", "GC=F", 1e4)):
        trm, lastday = month_tr(sym); trm = trm or {}; odd = odd_months(sym); odd_note("長期歷史 " + sym, odd)
        lret[key] = {k: int(round((trm[k] / trm[ym_add(k, -1)] - 1) * sc)) for k in months if k in trm and ym_add(k, -1) in trm and k not in odd
                     and not (k == target and lastday[:7] == target and int(lastday[8:10]) < 25)}
        e = ym_add(L["s"], len(L[key]) - 1)
        while ym_add(e, 1) in lret[key]: e = ym_add(e, 1)
        miss["長期歷史 " + sym] = e
    # 每一檔都要接到同一個月。有任何一檔沒抓到，那個月就整批先不接，寫明缺哪一檔；不補 0
    for c, a in B["a"].items():
        if c != "TWDCASH": miss[c] = ym_add(a["s"], len(a["r"]) - 1)
    new_last = max(old_last, min(miss.values())) if miss else old_last
    short = [c for c, e in miss.items() if e < new_last]
    if short: raise RuntimeError("底稿缺月份又沒抓到，這次不更新：" + "、".join(short[:8]))
    if new_last < target: est.append("%s 整批先不接，缺：%s" % (ym_add(new_last, 1), "、".join(c for c, e in miss.items() if e == new_last)))
    for c, a in B["a"].items():   # 超過的切掉，大家一樣長
        if c != "TWDCASH": del a["r"][ym_idx(a["s"], new_last) + 1:]
    # 台幣定存
    dep = tw_dep(); tc = B["a"]["TWDCASH"]; lastdep = None
    for k in sorted(dep):
        if k <= new_last: lastdep = dep[k]
    n = ym_idx(tc["s"], new_last) + 1
    while len(tc["r"]) < n:
        k = ym_add(tc["s"], len(tc["r"])); rate = dep.get(k, lastdep)
        if rate is None: rate = 1.7; est.append("台幣定存利率")
        elif k not in dep: est.append("台幣定存利率（沿用上個月）")
        tc["r"].append(int(round(((1 + rate / 100) ** (1 / 12) - 1) * 10000)))
    # 台灣 CPI
    cpi = tw_cpi(); n = ym_idx(B["base"], new_last) + 1
    while len(B["cpi"]) < n:
        k = ym_add(B["base"], len(B["cpi"]))
        if k in cpi and ym_add(k, -1) in cpi: B["cpi"].append(int(round((cpi[k] / cpi[ym_add(k, -1)] - 1) * 100000)))
        else: B["cpi"].append(int(round(sum(B["cpi"][-12:]) / 12))); est.append("台灣 CPI（還沒公布，用最近 12 個月平均）")
    # 匯率
    nofx = []
    for k in months:   # 重算的月份都照官方匯率重寫，跟上面美元資產用的一致
        if k > new_last: break
        i = ym_idx(B["fxs"], k)
        if k in fx_ret: B["fxr"][i:i + 1] = [int(round(fx_ret[k] * 100000))]
        elif i >= len(B["fxr"]): raise RuntimeError("還沒有 %s 的官方匯率，這次不更新" % k)
        else: nofx.append(k)
    if nofx: est.append("匯率 %s（沒有官方數字可核對，沿用舊的）" % (nofx[0] if len(nofx) == 1 else nofx[0] + "～" + nofx[-1]))
    # 美國長期歷史：2026-10 起是這支程式接的，每次重算；以前的底稿不動
    for key in lret:
        for k in months:
            i = ym_idx(L["s"], k)
            if "2026-10" <= k <= new_last and k in lret[key]: L[key][i:i + 1] = [lret[key][k]]
    ucpi = month_last(off_rows(UCPI_F)); wait, gap = level_fix(L["cpi"], L["s"], ucpi, win0, new_last)
    if not ucpi: est.append("美國 CPI（還沒有官方檔可核對，先用網站上的數字和最近 12 個月平均）")
    elif wait: est.append("美國 CPI %s（還沒拿到官方數字，用最近 12 個月平均）" % "、".join(wait))
    if gap: est.append("美國 CPI %s（官方沒有公布，用估計；跟下個月合計等於官方數字）" % "、".join(gap))
    B["mort"] = mort_series(new_last, B.get("mort"))
    if not B["mort"]: B.pop("mort"); est.append("房貸利率（沒有五大銀行利率檔）")
    B["last"] = new_last; B["v"] = today.isoformat()
    B["upd"] = {"at": datetime.datetime.now().isoformat(timespec="minutes"), "from": old_last, "est": sorted(set(est)), "bad": sorted(set(bad)),
        "src": dict({n: OFFICIAL[s][0] + "，到 " + max(off_rows(OFFICIAL[s][1])) for n, s in (("fx", "DEXTAUS"), ("uscpi", "CPIAUCSL")) if off_rows(OFFICIAL[s][1])}, **tw_asof())}
    if TW_SKIP: B["upd"]["twskip"] = dict(TW_SKIP)   # 官方價跟 Yahoo 對不上、先不用的日子
    js = json.dumps(B, ensure_ascii=False, separators=(",", ":"))
    open(os.path.join(CACHE, "rate_latest.json"), "w", encoding="utf-8").write(js)
    gh_put("rate/latest.json", js.encode("utf-8"), "資料自動更新：回測資料到 " + new_last)
    if len(set(bad)) > 3: raise RuntimeError("有 %d 檔沒接上：%s" % (len(set(bad)), ",".join(sorted(set(bad))[:8])))
    return "資料到 " + new_last + ("（估計：" + "、".join(sorted(set(est))) + "）" if est else "")

# ---------- 放上 GitHub（你的 app-install 網站）----------
def gh_put(path, data, msg):
    tok = tok_get()
    if not tok: raise RuntimeError("還沒設定 GitHub 金鑰")
    api = "https://api.github.com/repos/%s/contents/%s" % (REPO, urllib.parse.quote(path))
    hd = {"Authorization": "Bearer " + tok, "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    sha = None
    try: sha = json.loads(fetch(api, 30, hd).decode("utf-8")).get("sha")
    except urllib.error.HTTPError as e:
        if e.code != 404: raise RuntimeError("GitHub 讀取失敗 %d（金鑰可能過期）" % e.code)
    body = {"message": msg, "content": base64.b64encode(data).decode("ascii")}
    if sha: body["sha"] = sha
    req = urllib.request.Request(api, data=json.dumps(body).encode("utf-8"), method="PUT", headers=dict(UA, **hd, **{"Content-Type": "application/json"}))
    try: urllib.request.urlopen(req, timeout=60).read()
    except urllib.error.HTTPError as e: raise RuntimeError("GitHub 上傳失敗 %d（金鑰權限不夠或過期）" % e.code)

def upload_status(reg):
    items = []
    for it in reg["items"]:
        st = STATE.get(it["id"], {})
        every = it.get("every", 1)
        nxt = ""
        if st.get("ok_at"): nxt = (datetime.datetime.fromisoformat(st["ok_at"]) + datetime.timedelta(days=every)).date().isoformat()
        state = st.get("state") or ("manual" if it.get("how") == "manual" else "new")
        if it.get("how") == "later": state = "later"
        if it.get("how") == "manual":   # Claude 手動更新的：registry 的 done 是上次更新日，過期才顯示「有空跟 Claude 說」
            dn = it.get("done") or st.get("ok_at") or ""
            state = "manual-due" if not dn or (datetime.datetime.now() - datetime.datetime.fromisoformat(dn[:10])).days > every else "ok"
            st = dict(st, ok_at=dn)
            if dn: nxt = (datetime.datetime.fromisoformat(dn[:10]) + datetime.timedelta(days=every)).date().isoformat()
        items.append({"id": it["id"], "name": it.get("name", it["id"]), "how": it.get("how"), "every": every, "last": st.get("ok_at", ""), "next": nxt, "state": state, "msg": it.get("note", "") if state == "later" else (st.get("msg", "") or it.get("note", ""))})
    s = {"at": datetime.datetime.now().isoformat(timespec="minutes"), "ver": VERSION, "items": items, "pack": STATE.get("_pack", "")}
    jsave(os.path.join(HOME, "status.json"), s)
    try: gh_put("data/status.json", json.dumps(s, ensure_ascii=False, indent=1).encode("utf-8"), "資料自動更新：狀態")
    except Exception as e: log("狀態沒放上網站：" + str(e)[:80])

# ---------- 內政部實價登錄：每一季的全國買賣資料（開放資料），只留房地和土地的成交，壓縮後放上網站 rawdata/plvr/ ----------
PLVR_URL = "https://plvr.land.moi.gov.tw/DownloadSeason?season=%s&type=zip&fileName=lvr_landcsv.zip"
PLVR_DROP = {"非都市土地使用分區", "非都市土地使用編定", "主要建材", "單價元平方公尺", "建物現況格局-隔間", "移轉編號"}
def plvr_seasons():
    d = datetime.date.today(); y, q = d.year - 1911, (d.month - 1) // 3 + 1
    out = []
    for yy in range(101, y + 1):
        for qq in range(1, 5):
            if (yy, qq) < (101, 3) or (yy, qq) >= (y, q): continue
            out.append("%dS%d" % (yy, qq))
    return out   # 這一季還沒結束的不抓；上一季要等內政部公布（季後第二個月）
def plvr_pack(season, b, letter="A"):   # A＝買賣、C＝租賃
    z = zipfile.ZipFile(io.BytesIO(b)); master = None; rows = []
    for name in sorted(z.namelist()):
        m = re.match(r"^(?:.*/)?([A-Z])_LVR_LAND_" + letter + r"\.CSV$", name.upper())
        if not m: continue
        raw = z.read(name)
        try: txt = raw.decode("utf-8-sig")
        except UnicodeDecodeError: txt = raw.decode("cp950", errors="replace")
        rd = list(csv.reader(io.StringIO(txt)))
        if len(rd) < 2: continue
        head = [h.strip() for h in rd[0]]
        body = rd[2:] if rd[1] and re.match(r"^[A-Za-z ]", rd[1][0] or "") else rd[1:]   # 第二行是英文欄名
        if master is None: master = ["縣市代碼"] + [h for h in head if h not in PLVR_DROP]
        for h in head:
            if h not in PLVR_DROP and h not in master: master.append(h)
        ti = head.index("交易標的") if "交易標的" in head else -1
        for r in body:
            if letter == "A" and ti >= 0 and not (r[ti].startswith("房地") or r[ti].startswith("土地")): continue
            dct = dict(zip(head, r)); dct["縣市代碼"] = m.group(1); rows.append(dct)
    if master is None: raise RuntimeError(season + " 的壓縮檔裡沒有" + ("買賣" if letter == "A" else "租賃") + "資料")
    out = io.StringIO(); w = csv.writer(out); w.writerow(master)
    for dct in rows: w.writerow([dct.get(h, "") for h in master])
    return gzip.compress(out.getvalue().encode("utf-8"), 9), len(rows)
def h_plvr(it):
    letter = it.get("letter", "A"); fd = it.get("dir", "plvr"); sk = "_" + fd   # 同一支程式抓買賣（plvr）和租賃（plvrr）
    done = set(STATE.get(sk, [])); allS = plvr_seasons(); at = STATE.setdefault(sk + "At", {})
    for se in allS[-2:]:   # 最近兩季：內政部會陸續補登（申報期 30 天），每 30 天重抓一次
        if se in done and (datetime.date.today() - datetime.date.fromisoformat(at.get(se, "2000-01-01"))).days > 30: done.discard(se)
    try:   # 別台電腦已經放上網站的，這台就不用再抓
        tok = tok_get(); hd = {"Authorization": "Bearer " + tok, "Accept": "application/vnd.github+json"} if tok else {}
        have = [x["name"][:-7] for x in json.loads(fetch("https://api.github.com/repos/%s/contents/rawdata/%s" % (REPO, fd), 30, hd).decode("utf-8")) if x["name"].endswith(".csv.gz")]
        for se in have:
            if se not in done and se not in allS[-2:]: done.add(se); at.setdefault(se, datetime.date.today().isoformat())
        STATE[sk] = sorted(done); jsave(STATE_F, STATE)
    except Exception: pass
    todo = [x for x in allS if x not in done]
    if not todo: return "全部 %d 季都已經放上網站" % len(allS)
    limit = 12 if AUTO else 999; got = 0
    for k, se in enumerate(todo[:limit]):
        if not AUTO: print("   %s（%d/%d）…" % (se, k + 1, min(limit, len(todo))), flush=True)
        try: b = fetch(PLVR_URL % se, 300)
        except Exception as e:
            if se == allS[-1]: break   # 最新一季可能還沒公布
            raise RuntimeError("%s 下載失敗：%s（已完成 %d 季，下次會接著抓）" % (se, str(e)[:60], len(done)))
        if b[:2] != b"PK":
            if se == allS[-1]: break
            raise NeedUser("%s 下載到的不是資料檔（內政部網站可能改版或要驗證），請把這個程式的紀錄傳給 Claude" % se)
        try: gz, n = plvr_pack(se, b, letter)
        except RuntimeError as e:
            if letter != "A" and "沒有" in str(e):   # 早期幾季沒有租賃資料（租賃實價登錄 2012 年 8 月才開始），記成做完、跳過
                done.add(se); at[se] = datetime.date.today().isoformat(); STATE[sk] = sorted(done); jsave(STATE_F, STATE); continue
            raise
        gh_put("rawdata/%s/%s.csv.gz" % (fd, se), gz, ("實價登錄 " if letter == "A" else "實價登錄租賃 ") + se)
        done.add(se); got += 1; at[se] = datetime.date.today().isoformat(); STATE[sk] = sorted(done); jsave(STATE_F, STATE)
        log("   %s：%d 筆，%.1f MB" % (se, n, len(gz) / 1e6))
        time.sleep(3)   # 一季一季慢慢抓，不要太快
    left = len([x for x in allS if x not in done])
    if left > 1: raise Estimate("已經放上 %d 季，還有 %d 季，下次自動接著抓" % (len(done), left))
    return "已經放上 %d 季（這次 %d 季）" % (len(done), got)

# ---------- 台股個股歷史：個股評級用（研究「什麼樣的股票風險大」要全部的股票，包含已經下市的）----------
# 1. 證交所 ISIN 清單：上市、上櫃普通股的代號、名稱、上市日、產業別
# 2. Yahoo 每月股價（含還原權息）：每檔一次，100 檔一包放上網站
# 3. 證交所每個月最後一個交易日的「全部股票收盤價」和「本益比、殖利率、淨值比」：2005 年起（含後來下市的股票，避免只看活下來的公司）
# 4. 櫃買中心同樣的資料（網站常改版，抓不到不影響前面的）
TW_ISIN = {"上市": "https://isin.twse.com.tw/isin/C_public.jsp?strMode=2", "上櫃": "https://isin.twse.com.tw/isin/C_public.jsp?strMode=4"}
def tw_list():
    out = []
    for mk, url in TW_ISIN.items():
        raw = fetch(url, 60)
        try: html = raw.decode("cp950")
        except UnicodeDecodeError: html = raw.decode("big5", errors="replace")
        for tr in re.findall(r"<tr>(.*?)</tr>", html, re.S):
            td = [re.sub(r"<[^>]+>", "", x).replace("　", " ").strip() for x in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
            if len(td) < 6: continue
            m = re.match(r"^(\d{4})\s+(.+)$", td[0])
            if not m or not td[5].startswith("ES"): continue   # 只要普通股（CFI 是 ES 開頭）
            out.append({"c": m.group(1), "n": m.group(2).strip(), "since": td[2], "mk": mk, "ind": td[4]})
    if len(out) < 1000: raise RuntimeError("股票清單只抓到 %d 檔（證交所網站可能改版）" % len(out))
    return out
YSHORT = set()   # Yahoo 用「全部期間」問不到月線的股票（上市時間短）
def ymonth(sym):
    # 上市時間短的台股，Yahoo 用 range=max 問月線會改給週線、日線、每小時（12-26 查到 346 檔），月底價差幾天、每小時的還沒有還原價；
    # 要看它寫的 dataGranularity，不是 1mo 就改用起訖日期再問一次；還不是月線就當作沒抓到。（不能全部改用起訖日期：其他股票會多 1 個月）
    base = "https://query1.finance.yahoo.com/v8/finance/chart/%s?" % urllib.parse.quote(sym)
    tail = "&interval=1mo&events=div%2Csplit"; url = base + "range=max" + tail
    last = None
    for host in YHOSTS[:]:
        try:
            j = json.loads(fetch(url.replace("query1", host), 30).decode("utf-8"))["chart"]["result"][0]
            again = (j.get("meta") or {}).get("dataGranularity") != "1mo"
            if again:
                time.sleep(0.4)
                j = json.loads(fetch((base + "period1=0&period2=%d" % time.time() + tail).replace("query1", host), 30).decode("utf-8"))["chart"]["result"][0]
                g = (j.get("meta") or {}).get("dataGranularity")
                if g != "1mo": raise RuntimeError("Yahoo 不給 %s 的月線（給的是 %s）" % (sym, g))
            ts = j.get("timestamp") or []; q = j["indicators"]["quote"][0]
            adj = ((j["indicators"].get("adjclose") or [{}])[0]).get("adjclose") or []
            rows = []
            for i, t in enumerate(ts):
                c = (q.get("close") or [None] * len(ts))[i]; a = adj[i] if i < len(adj) else None; v = (q.get("volume") or [None] * len(ts))[i]
                if c: rows.append([datetime.datetime.fromtimestamp(t + 8 * 3600, datetime.timezone.utc).strftime("%Y-%m"), round(c, 4), round(a, 4) if a else None, int(v or 0)])
            if again and rows: YSHORT.add(sym)
            return rows
        except Exception as e: last = e
    if last and "404" in str(last): return []
    raise last
def twse_json(url):
    for k in range(3):
        try:
            j = json.loads(fetch(url, 40).decode("utf-8"))
            return j
        except Exception as e:
            if k == 2: raise
            time.sleep(10)
def twse_month(ym):   # 這個月最後一個交易日：從月底往前找，先看收盤價有沒有，再抓同一天的本益比
    y, m = int(ym[:4]), int(ym[5:])
    d = datetime.date(y + (m == 12), m % 12 + 1, 1) - datetime.timedelta(days=1)
    for k in range(15):   # 春節封關可以連休超過 8 天（2025-01 最後交易日是 1/22）
        dd = d - datetime.timedelta(days=k)
        if dd.weekday() >= 5: continue
        day = dd.strftime("%Y%m%d")
        px = twse_json("https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?date=%s&type=ALLBUT0999&response=json" % day); time.sleep(3.5)
        tbl = None
        for t in (px.get("tables") or []):
            f = t.get("fields") or []
            if "證券代號" in f and "收盤價" in f and len(t.get("data") or []) > 300: tbl = t; break
        if tbl is None and px.get("fields9"): tbl = {"fields": px["fields9"], "data": px.get("data9") or []}   # 舊格式
        if tbl is None: continue
        pe = twse_json("https://www.twse.com.tw/rwd/zh/afterTrading/BWIBBU_d?date=%s&selectType=ALL&response=json" % day); time.sleep(3.5)
        return {"d": day, "px": {"f": tbl["fields"], "r": tbl["data"]}, "pe": {"f": pe.get("fields"), "r": pe.get("data")} if pe.get("stat") == "OK" else None}
    return None
# ---- 個股評級給 App 的資料（stk/hist.json）：每檔每月還原報酬＋「公司自己出事」的機率 ----
import math, statistics
TWD = lambda: os.path.join(CACHE, "twstk")
TW_DIR = "rawdata/twstk/"
def blob_sha(b):   # GitHub 對檔案內容算的指紋，跟網站上的比就知道是不是同一份
    import hashlib
    return hashlib.sha1(b"blob %d\0" % len(b) + b).hexdigest()
def tw_site():   # 網站上 rawdata/twstk 現在有哪些檔、各是哪一份：{檔名: 指紋}。讀不到就丟錯誤，不拿本機的舊檔猜
    tok = tok_get(); hd = {"Accept": "application/vnd.github+json"}
    if tok: hd["Authorization"] = "Bearer " + tok
    j = json.loads(fetch("https://api.github.com/repos/%s/contents/%s" % (REPO, TW_DIR.rstrip("/")), 30, hd).decode("utf-8"))
    return {x["name"]: x["sha"] for x in j if x.get("type", "file") == "file"}
def tw_local(name, sha):   # 本機那份跟網站一樣才用，不一樣就重新下載（另一台電腦更新過，這台的就是舊的）
    os.makedirs(TWD(), exist_ok=True); f = os.path.join(TWD(), name)
    if os.path.exists(f):
        b = open(f, "rb").read()
        if blob_sha(b) == sha: return b
    b = fetch(PAGES + TW_DIR + name + "?t=%d" % time.time(), 120)
    if blob_sha(b) != sha:   # 剛上傳完，網頁要幾分鐘才換新：直接跟 GitHub 拿那一份
        tok = tok_get(); hd = {"Accept": "application/vnd.github+json"}
        if tok: hd["Authorization"] = "Bearer " + tok
        b = base64.b64decode(json.loads(fetch("https://api.github.com/repos/%s/git/blobs/%s" % (REPO, sha), 120, hd).decode("utf-8"))["content"])
        if blob_sha(b) != sha: raise RuntimeError("台股資料 %s 下載到的不是網站最新那份，晚點再試" % name)
    open(f, "wb").write(b); return b
def tw_put(site, name, data, msg):   # 放上網站，本機也留同一份
    gh_put(TW_DIR + name, data, msg); os.makedirs(TWD(), exist_ok=True)
    open(os.path.join(TWD(), name), "wb").write(data); site[name] = blob_sha(data)
def jgz(o): return gzip.compress(json.dumps(o, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), 9, mtime=0)
def ungz(b): return json.loads(gzip.decompress(b).decode("utf-8"))
def ym_add(ym, k): y, m = int(ym[:4]), int(ym[5:7]) - 1 + k; return "%04d-%02d" % (y + m // 12, m % 12 + 1)
def twse_px(v):   # 證交所快照 → {代號: 收盤價}（沒成交的是 "--"，不放）
    try: f = v["px"]["f"]; ic = f.index("收盤價")
    except Exception: return {}
    o = {}
    for r in v["px"]["r"]:
        try: o[r[0]] = float(str(r[ic]).replace(",", ""))
        except ValueError: pass
    return o
def tpex_px(day):   # 櫃買那一天全部上櫃股票的收盤價（day＝YYYYMMDD，用證交所快照的同一天）
    j = twse_json("https://www.tpex.org.tw/www/zh-tw/afterTrading/dailyQuotes?date=%s&type=EW&response=json" % urllib.parse.quote("%s/%s/%s" % (day[:4], day[4:6], day[6:]), safe=""))
    t = (j.get("tables") or [{}])[0]; f = t.get("fields") or []; o = {}
    if str(j.get("date")) != day or "代號" not in f or "收盤" not in f: raise RuntimeError("櫃買 %s 的收盤價格式不對" % day)
    a, b = f.index("代號"), f.index("收盤")
    for r in t.get("data") or []:
        if re.match(r"^\d{4}$", str(r[a]).strip()):
            try: o[str(r[a]).strip()] = float(str(r[b]).replace(",", ""))
            except ValueError: pass
    if len(o) < 300: raise RuntimeError("櫃買 %s 的收盤價只有 %d 檔" % (day, len(o)))
    return o
# 這一包股價能不能用：上個月的月底價要跟證交所、櫃買的正式收盤價一樣
#   月初幾天 Yahoo 的上月收盤還沒定案（12-01 抓的 80 檔有 65 檔跟正式收盤價不同），那種包不能拿來算
def not_month(rs):   # 一個月有好幾列＝舊版程式存下來的週線、日線、每小時（最後一個月本來就可能多一列）
    return bool(rs) and len({x[0] for x in rs}) < len(rs) - 1
def pack_bad(rows, off, ym):   # → (不合的檔數, 有比的檔數)
    bad = n = 0
    for c, rs in rows.items():
        if c not in off or not rs: continue
        if not_month(rs): continue   # 舊的週線列：不能比，也不能用，h_twstk 會重抓成月線再比
        p = [x[1] for x in rs if x[0] == ym]; n += 1
        if not p or abs(p[-1] / off[c] - 1) > 0.005: bad += 1
    return bad, n
def pack_ok(rows, codes, off, ym):
    if sum(1 for c in codes if c not in rows) > len(codes) * 0.05: return False
    bad, n = pack_bad(rows, off, ym)
    return n > 0 and bad <= n * 0.05
# ---- 分割、減資：官方的停止買賣前收盤價、恢復買賣參考價 ----
# Yahoo 有些股票的分割／減資沒還原、還原錯月份、或漏掉退還的現金，那個月會多出一個假的大漲或大跌
TW_EV = [("twse", "cut", "https://www.twse.com.tw/rwd/zh/reducation/TWTAUU?startDate=%s&endDate=%s&response=json", 400),
         ("twse", "face", "https://www.twse.com.tw/rwd/zh/change/TWTB8U?startDate=%s&endDate=%s&response=json", 10),
         ("tpex", "cut", "https://www.tpex.org.tw/www/zh-tw/bulletin/revivt?startDate=%s&endDate=%s&response=json", 300),
         ("tpex", "face", "https://www.tpex.org.tw/www/zh-tw/bulletin/pvChgRslt?startDate=%s&endDate=%s&response=json", 14)]
def tw_events(today):   # → [[代號, 停止買賣日, 恢復買賣日, 停止前收盤, 恢復參考價], ...]；筆數比已知的少就丟錯誤（清單只會變多）
    out = []
    for w, k, url, least in TW_EV:
        n = 0
        for y in range(2011, today.year + 1, 4):
            a, b = datetime.date(y, 1, 1), min(datetime.date(y + 3, 12, 31), today)
            fm = "%Y%m%d" if w == "twse" else "%Y/%m/%d"
            j = twse_json(url % (urllib.parse.quote(a.strftime(fm), safe=""), urllib.parse.quote(b.strftime(fm), safe=""))); time.sleep(3)
            if str(j.get("stat")).lower() != "ok": raise RuntimeError("%s %s %d 年起讀不到（%s）" % (w, k, y, str(j.get("stat"))[:30]))
            t = (j.get("tables") or [j])[0]; f = t.get("fields") or []
            if not t.get("data"): continue
            ix = [next((i for i, x in enumerate(f) if any(q in x for q in qs)), None) for qs in (("恢復買賣日期",), ("代號",), ("收盤價",), ("參考價",))]
            if None in ix: raise RuntimeError("%s %s 欄位改了" % (w, k))
            for r in t["data"]:
                n += 1; g = [str(r[i]).strip().replace(",", "") for i in ix]
                if not re.match(r"^\d{4}$", g[1]): continue
                m = re.match(r"^(\d{2,3})/?(\d\d)/?(\d\d)$", g[0]); dt = str(r[-1])
                if not m: raise RuntimeError("%s %s 日期格式改了：%s" % (w, k, g[0]))
                d = "%d-%s-%s" % (int(m.group(1)) + 1911, m.group(2), m.group(3))
                q = re.search(r",\s*(\d{4})(\d\d)(\d\d)", dt); q2 = re.search(r"停止買賣日期.*?(\d{2,3})/(\d\d)/(\d\d)", dt)
                sd = "-".join(q.groups()) if q else "%d-%s-%s" % (int(q2.group(1)) + 1911, q2.group(2), q2.group(3)) if q2 else d
                try: p0, ref = float(g[2]), float(g[3])
                except ValueError: continue
                if p0 > 0 and ref > 0: out.append([g[1], sd, d, p0, ref])
        if n < least: raise RuntimeError("%s %s 只有 %d 筆，至少要有 %d 筆" % (w, k, n, least))
    return sorted(out, key=lambda e: (e[2], e[0]))
def tw_exdiv(today, evs, full=()):   # 官方除權息：有分割、減資的股票在前後幾個月剛好也除權息的；full 裡的股票每個月都要 → {代號: {月: 除權息前收盤 ÷ 參考價}}
    full = set(full)
    want, out = {}, {}
    for c, sd, rd, *_ in evs:
        for k in range(-4, 2): want.setdefault(c, set()).add(ym_add(rd[:7], k))
        want[c].add(sd[:7])
    for w, url, least in (("證交所", "https://www.twse.com.tw/rwd/zh/exRight/TWT49U?startDate=%s&endDate=%s&response=json", 14000),
                          ("櫃買", "https://www.tpex.org.tw/www/zh-tw/bulletin/exDailyQ?startDate=%s&endDate=%s&response=json", 12000)):
        n = 0; fm = "%Y%m%d" if w == "證交所" else "%Y/%m/%d"
        for y in range(2011, today.year + 1):
            a, b = datetime.date(y, 1, 1), min(datetime.date(y, 12, 31), today)
            j = twse_json(url % (urllib.parse.quote(a.strftime(fm), safe=""), urllib.parse.quote(b.strftime(fm), safe=""))); time.sleep(3)
            t = (j.get("tables") or [j])[0]; f = t.get("fields") or []; D = t.get("data") or []; n += len(D)
            if not D:
                if y < today.year: raise RuntimeError("%s除權息 %d 年讀不到" % (w, y))
                continue
            ix = [next((i for i, x in enumerate(f) if q in x), None) for q in ("代號", "除權息前收盤價", "除權息參考價")]
            if None in ix: raise RuntimeError("%s除權息欄位改了" % w)
            for r in D:
                c, p, q = [str(r[i]).strip().replace(",", "") for i in ix]
                if c not in want and c not in full: continue
                g = re.match(r"^(\d{2,3})\D(\d\d)\D(\d\d)", str(r[0]).strip())
                if not g: raise RuntimeError("%s除權息日期格式改了：%s" % (w, r[0]))
                ym = "%d-%s" % (int(g.group(1)) + 1911, g.group(2))
                try: p, q = float(p), float(q)
                except ValueError: continue
                if (c in full or ym in want[c]) and p > 0 and q > 0: o = out.setdefault(c, {}); o[ym] = round(o.get(ym, 1) * p / q, 6)
        if n < least: raise RuntimeError("%s除權息只有 %d 筆，至少要有 %d 筆" % (w, n, least))
    return out
def ev_fix(rows, evs, P, last, X=None):
    # 有分割、減資的月份，用官方價格核對 Yahoo 的還原；→ ({月: 該月報酬}, 核對次數, 改正次數, 沒有官方收盤價的次數)
    #  恢復買賣那個月的正確報酬 =（月底收盤 ÷ 恢復買賣參考價）×（停止買賣前收盤 ÷ 上月底收盤）×（那個月有除權息的話，除權息前收盤 ÷ 參考價）
    #  Yahoo 的錯有三種：完全沒還原、漏算退還的現金（或把它當成配息）、還原到前一個月（前一個月多一個假的大跌，這個月再多一個假的大漲）
    #  跟官方差不到 1% 就是對的，不動；前後月只改「跟這次分割減資一起錯」的
    X = X or {}; ad = {r[0]: r[2] for r in rows if r[2]}
    out, chk, chg, skip = {}, 0, 0, 0
    yh = lambda u: math.log(ad[u] / ad[ym_add(u, -1)]) if u in ad and ym_add(u, -1) in ad else None   # Yahoo 這個月含息的對數報酬
    for sd, rd, pre, ref in evs:
        m, sm = rd[:7], sd[:7]; hit = False; de = None
        px = lambda u: P(u) or (pre if min(sm, ym_add(m, -1)) <= u < m else None)   # 停止買賣期間的月底價＝停止前收盤（有些官方沒寫停止日，恢復前一個月沒成交就是停著）
        if m <= last:
            q, y = P(m), yh(m); p0 = px(ym_add(m, -1)) or pre
            if not q: skip += 1
            elif y is not None:
                chk += 1; t = math.log(q / ref * pre / p0 * X.get(m, 1)); de = y - t
                hit = abs(de) >= 0.01; out[m] = math.exp(t if hit else y) - 1
        near = [ym_add(m, 1)]; u = min(sm, ym_add(m, -1))
        while u < m: near.append(u); u = ym_add(u, 1)
        for u in near:
            y = yh(u); a, b = (px(ym_add(u, -1)), px(u)) if u < m else (P(m), P(u))
            if u > last or u in out or y is None or not a or not b or (de is not None and not hit): continue
            t = math.log(b / a * X.get(u, 1)); dc = y - t; pair = de is not None and abs(dc + de) < 0.02
            if abs(dc) >= 0.02 and (pair or (u < m and dc < 0)): out[u] = math.exp(t) - 1; hit = True
        chg += hit
    return out, chk, chg, skip
def off_fix(d, evs, P, last, X, out):
    # 上市時間短的股票（Yahoo 不直接給月線的那批）：上市櫃以後每個月都用官方收盤價＋官方除權息核對，差 0.5% 以上改用官方的
    #  （0.5% 跟「股價包能不能用」同一把尺；Yahoo 對這批有整個月不動、月底價不是最後交易日的錯）
    #  d: {月: Yahoo 還原價}；out: ev_fix 已經核對過的月份，不再動，分割減資才不會算兩次；→ ({月: 報酬}, 第一個能核對的月, 核對次數, 改正次數)
    #  從 Yahoo 有資料的那個月開始：代號重新使用的股票（例如 2432），不會接到舊公司的官方價
    r, first, chk, chg = {}, "", 0, 0; skip = {e[1][:7] for e in evs}; u = min(d)
    while u < last:
        p, u = u, ym_add(u, 1); a, b = P(p), P(u)
        if not a or not b: continue   # 興櫃時期沒有官方收盤價，留 Yahoo 的
        first = first or u
        if u in out or u in skip or p not in d or u not in d: continue
        t = math.log(b / a * X.get(u, 1)); y = math.log(d[u] / d[p]); hit = abs(y - t) >= 0.005
        r[u] = math.exp(t if hit else y) - 1; chk += 1; chg += hit
    return r, first, chk, chg
def stk_clean(d, rawc, ymadd, sure=None):
    # 每月還原報酬，去掉明顯的資料錯誤：
    #  台股每天漲跌最多 10%（2015 年以前 7%），一個月漲超過 160% 或跌超過 62% 很少見；遇到這種月份：
    #  1) 有證交所原始收盤價：兩邊差超過 35 個百分點，就改用證交所的（Yahoo 偶爾會錯）
    #  2) 沒有：3 個月內又整個回來（暴漲又暴跌）＝資料錯，這幾個月當沒資料；單月漲超過 5 倍也當沒資料
    ks = sorted(d); r = {}
    for a, b in zip(ks, ks[1:]):
        if ymadd(a, 1) == b: r[b] = d[b] / d[a] - 1
    sure = {k: v for k, v in (sure or {}).items() if k in r}; r.update(sure)   # 分割、減資的月份已經用官方價格核對過
    fix = 0; ms = sorted(r)
    for i, k in enumerate(ms):
        v = r[k]
        if v is None or (-0.62 <= v <= 1.6) or k in sure: continue
        a0, b0 = rawc.get(ymadd(k, -1)), rawc.get(k)
        if a0 and b0 and a0 > 0:
            rr = b0 / a0 - 1
            if abs(rr - v) > 0.35: r[k] = rr; fix += 1
            continue
        g = 1 + v; rev = None
        for j in range(i + 1, min(i + 4, len(ms))):
            if r[ms[j]] is None: continue
            g *= 1 + r[ms[j]]
            if 0.5 < g < 1.5: rev = j; break
        if rev is not None:
            for j in range(i, rev + 1):
                if ms[j] not in sure: r[ms[j]] = None   # 跟官方核對過的月份不清
            fix += 1
        elif v > 5: r[k] = None; fix += 1
    return r, fix
def stk_build(packs, snap, lst, model, last, raw=None, ev=None, P=None, cnt=None, X=None, short=()):
    # packs: {code: [[ym, close, adjclose, volume], ...]}；snap: 證交所某月 {'px':{f,r},'pe':{f,r}}；lst: 清單；last: 要對齊到的最後一個月（App 回測資料的最後一個月）
    def ymadd(ym, k): y, m = int(ym[:4]), int(ym[5:7]) - 1 + k; return "%04d-%02d" % (y + m // 12, m % 12 + 1)
    L = {x["c"]: x for x in lst}
    # ev: {代號: [[停止買賣日, 恢復買賣日, 停止前收盤, 恢復參考價], ...]}；P(代號, 月): 官方月底收盤；cnt: 回報核對次數；short: Yahoo 不直接給月線、要逐月跟官方核對的代號
    S = {}; R = {}; FIX = {}; VOL0 = {}; CUT = {}; OFM = {}
    raw = raw or {}
    for c, rows in packs.items():
        d = {}; vm = {}
        for ym, cl, ac, vol in rows:
            if ac and ac > 0 and ym <= last: d[ym] = ac
            if ymadd(last, -11) <= ym <= last: vm[ym] = vm.get(ym, 0) + (vol or 0)
        if len(d) >= 2:
            sure = None
            if ev and c in ev:
                sure, n1, CUT[c], n3 = ev_fix(rows, ev[c], lambda u: P(c, u), last, (X or {}).get(c))
                if cnt is not None: cnt["chk"] = cnt.get("chk", 0) + n1; cnt["chg"] = cnt.get("chg", 0) + CUT[c]; cnt["skip"] = cnt.get("skip", 0) + n3
            if c in short and P:
                r2, OFM[c], n1, n2 = off_fix(d, (ev or {}).get(c, []), lambda u: P(c, u), last, (X or {}).get(c, {}), sure or {})
                sure = dict(r2, **(sure or {}))
                if cnt is not None: cnt["sn"] = cnt.get("sn", 0) + 1; cnt["sc"] = cnt.get("sc", 0) + n1; cnt["sg"] = cnt.get("sg", 0) + n2
            S[c] = d; R[c], FIX[c] = stk_clean(d, raw.get(c, {}), ymadd, sure); VOL0[c] = sum(1 for v in vm.values() if not v)   # 整個月沒成交才算一個月
    # 每月報酬（對數，算風險用）、等權重市場（上市股票的中位數）
    lr = {}
    for c in S:
        lr[c] = {k: max(-1.5, min(1.5, math.log(1 + v))) for k, v in R[c].items() if v is not None and v > -1}
    mons = [ymadd(last, -k) for k in range(35, -1, -1)]
    mk = {}
    for ym in mons:
        v = [lr[c][ym] for c in lr if ym in lr[c] and L.get(c, {}).get("mk") == "上市"]
        mk[ym] = statistics.median(v) if v else 0.0
    pe = {}
    if snap and snap.get("pe"):
        f = snap["pe"]["f"]; ip, ib, iy = f.index("本益比"), f.index("股價淨值比"), f.index("殖利率(%)")
        num = lambda s: float(str(s).replace(",", "")) if str(s).replace(",", "").replace(".", "", 1).replace("-", "", 1).isdigit() else None
        for r in snap["pe"]["r"]: pe[r[0]] = (num(r[ip]), num(r[ib]), num(r[iy]))
    out = {}
    for c, d in S.items():
        x = L.get(c, {}); rr = [(lr[c].get(ym), mk[ym]) for ym in mons]; ok = [(a, b) for a, b in rr if a is not None]
        info = {"n": x.get("n", c), "mk": x.get("mk", ""), "ind": x.get("ind", "")}
        ks = sorted(d); s0 = ks[0]
        # App 用的每月簡單報酬（萬分之一），從第一個月接到 last；資料錯的月份是 null（App 會用大盤補）
        r = []; k = s0
        while k < last:
            k2 = ymadd(k, 1); v0 = R[c].get(k2); r.append(int(round(v0 * 1e4)) if v0 is not None else None); k = k2
        if FIX[c]: info["fix"] = FIX[c]
        if CUT.get(c): info["cut"] = CUT[c]   # 幾次分割、減資用官方參考價改正過
        if VOL0[c] >= 6: info["stale"] = VOL0[c]   # 最近 12 個月有幾個月沒成交
        if c in OFM: info["off"] = OFM[c]   # 從這個月起跟官方收盤價核對過；更早（興櫃時期）只有 Yahoo；空白＝還沒有能核對的月份
        info["s"] = ymadd(s0, 1); info["r"] = r
        if len(ok) >= 24:
            ma = sum(b for a, b in ok) / len(ok); sa = sum(a for a, b in ok) / len(ok)
            vb = sum((b - ma) ** 2 for a, b in ok) / (len(ok) - 1); cov = sum((a - sa) * (b - ma) for a, b in ok) / (len(ok) - 1)
            beta = cov / vb if vb > 0 else 1.0
            res = [a - beta * b for a, b in ok]; mr = sum(res) / len(res)
            ivol = min(1.2, math.sqrt(sum((v - mr) ** 2 for v in res) / (len(res) - 1)) * math.sqrt(12))
            mom = sum(lr[c].get(ymadd(last, -k), 0.0) for k in range(12)) if last in d else 0.0   # 過去 12 個月（用清過的報酬）
            F = {"ivol": ivol, "mom_dn": max(0.0, -mom - 0.15), "mom_up": max(0.0, mom - 0.3)}
            q = pe.get(c)
            if x.get("mk") == "上市" and q:
                pev, pbv, dyv = q; F["pb_hi"] = math.log(max(pbv if pbv and pbv > 0 else 1.5, 2) / 2); F["loss"] = 0 if pev and pev > 0 else 1
                dy = dyv if dyv and dyv > 0 else 0.0; F["nodiv"] = 1 if dy <= 0.01 else 0; F["dy"] = min(10.0, dy); M = model["full"]
            else: M = model["px"]
            z = M["b0"] + sum(M["w"][k2] * F[k2] for k2 in M["w"]); p = 1 / (1 + math.exp(-z))
            # 比一般股票多（或少）的預期損失：只算驗證過的 3 年（不往後推 10 年，風險條件會變）
            info["p"] = round(p, 4); info["x"] = round(model["sev"] * (p - model["pTyp"]), 4)
            info["f"] = {"ivol": round(ivol, 3), "mom": round(mom, 3), "beta": round(beta, 2)}
            if "loss" in F: info["f"].update({"pb": q[1], "loss": F["loss"], "dy": round(F["dy"], 2)})
            info["m"] = "full" if M is model["full"] else "px"
        out[c] = info
    return out

STK_V = 3   # 個股資料算法的版號：改了算法就加 1，下次會重算一次
def h_twstk(it):
    st = STATE.setdefault("_twstk", {}); today = datetime.date.today(); M = it.get("model")
    lm = (today.replace(day=1) - datetime.timedelta(days=1)).strftime("%Y-%m")   # 上個月＝這次要算到的月份
    try: site = tw_site()
    except Exception as e: raise Estimate("讀不到網站上的台股檔案清單，這次先不更新（%s）" % str(e)[:60])
    # 用網站上「哪一份檔案」來認：任何一份換過、換月、模型或算法改過，才要重算；不看這台電腦自己記的日期
    def sig():
        import hashlib
        u = {k: v for k, v in site.items() if re.match(r"^(y\d\d\.json\.gz|twse_\d{4}\.json\.gz|tpex_px\.json\.gz|ev\.json\.gz|short\.json|list\.json)$", k)}
        return hashlib.sha1(json.dumps([STK_V, lm, M, u], sort_keys=True).encode("utf-8")).hexdigest()
    # 1. 清單（每 30 天更新；大家都用網站上那一份，每一包的範圍才會一樣）
    if "list.json" not in site or not st.get("listAt") or (today - datetime.date.fromisoformat(st["listAt"])).days > 30:
        b = json.dumps(tw_list(), ensure_ascii=False).encode("utf-8")
        if blob_sha(b) != site.get("list.json"): tw_put(site, "list.json", b, "台股清單")
        st["listAt"] = today.isoformat(); jsave(STATE_F, STATE)
    if M and "done.json" in site:
        d0 = json.loads(tw_local("done.json", site["done.json"]).decode("utf-8"))
        if d0.get("sig") == sig(): return d0["msg"]
    L = json.loads(tw_local("list.json", site["list.json"]).decode("utf-8")); codes = [(x["c"], x["mk"]) for x in L]
    limit = 3 if AUTO else 99
    # 2. 證交所每月快照（2005 年起，一年一包）：缺哪個月補哪個月，去年 12 月也會補
    raw, days, snap, done_now, short = {}, {}, None, 0, []
    for y in range(2005, int(lm[:4]) + 1):
        nm = "twse_%d.json.gz" % y; T = ungz(tw_local(nm, site[nm])) if nm in site else {}
        need = [ym for ym in ("%d-%02d" % (y, m) for m in range(1, 13)) if ym <= lm and (ym not in T or (ym == lm and not T[ym].get("pe")))]
        if need and (done_now < limit or lm in need):
            if not AUTO: print("   證交所 %d 年每月資料…" % y, flush=True)
            got = {}
            for ym in need:
                r = twse_month(ym)
                if r: got[ym] = r
            if got: T.update(got); T = {k: T[k] for k in sorted(T)}; tw_put(site, nm, jgz(T), "證交所每月 %d" % y)
            done_now += 1
        short += [ym for ym in need if ym not in T]
        for ym, v in T.items(): raw[ym] = twse_px(v); days[ym] = v["d"]
        if lm in T: snap = T[lm]
    if not snap or not snap.get("pe") or len(raw[lm]) < 500: raise Estimate("證交所 %s 的月底資料還沒齊，個股資料先不換" % lm)
    if len(short) > 12: raise Estimate("證交所還有 %d 個月沒抓到，下次自動接著抓" % len(short))
    # 3. 櫃買每月最後交易日的收盤價（2010-12 起；核對股價包、分割減資用）
    TP = ungz(tw_local("tpex_px.json.gz", site["tpex_px.json.gz"])) if "tpex_px.json.gz" in site else {}
    need = [ym for ym in sorted(days) if ym >= "2010-12" and ym not in TP]; err = ""
    for i, ym in enumerate(need):
        if not AUTO: print("   櫃買 %s（%d/%d）…" % (ym, i + 1, len(need)), flush=True)
        try: TP[ym] = tpex_px(days[ym])
        except Exception as e: err = str(e)[:60]; break
        time.sleep(1.5)
    if any(ym in TP for ym in need): tw_put(site, "tpex_px.json.gz", jgz({k: TP[k] for k in sorted(TP)}), "櫃買每月收盤價")
    if err: raise Estimate("櫃買的月底收盤價還沒抓齊（%s），個股資料先不換" % err)
    off = dict(TP[lm]); off.update(raw[lm])
    # 4. Yahoo 每月股價（100 檔一包）：上個月的月底價跟正式收盤價對不上的那幾包才重抓
    packs = [codes[i:i + 100] for i in range(0, len(codes), 100)]
    pk, wait, late, done_now = {}, [], 0, 0
    sfx = lambda c, mk: c + (".TW" if mk == "上市" else ".TWO")
    # Yahoo 不直接給月線的代號：記在網站上、只增加不減少（以後 Yahoo 改給月線了，還是照官方核對，數字才不會跳回去）
    SH = set(json.loads(tw_local("short.json", site["short.json"]).decode("utf-8"))) if "short.json" in site else set()
    def put_pack(nm, rows, what):   # 先記代號、再放股價包：中間斷掉，下次也不會漏掉核對
        new = {c for c, mk in codes if sfx(c, mk) in YSHORT} - SH
        if new: SH.update(new); tw_put(site, "short.json", json.dumps(sorted(SH)).encode("utf-8"), "上市時間短的股票")
        tw_put(site, nm, jgz(rows), what)
    held, tried, miss, inrow = [], 0, 0, 0
    for k, pc in enumerate(packs):
        key = "y%02d" % k; nm = key + ".json.gz"; want = [c for c, _ in pc]
        rows = ungz(tw_local(nm, site[nm])) if nm in site else {}
        # 舊版程式存的週線列：其他股票都好的話，只重抓這幾檔（不算在一次 3 包裡，第一次執行就全部換好）
        old = [c for c in rows if not_month(rows[c])]; good = {c: v for c, v in rows.items() if c not in old}
        if old and pack_ok(rows, want, off, lm):   # 清單換過、範圍往後移時，也要含移到隔壁包的
            if not AUTO: print("   個股股價 第 %d/%d 包，重抓 %d 檔…" % (k + 1, len(packs), len(old)), flush=True)
            mkt = dict(codes); lose = []
            for c in old:
                if c not in mkt: continue   # 已經不在清單上
                tried += 1
                try: good[c] = ymonth(sfx(c, mkt[c])); inrow = 0
                except Exception:
                    miss += 1; inrow += 1; lose.append(c)
                    if inrow >= 5: raise Estimate("Yahoo 現在連不上（連續 %d 檔抓不到），個股股價下次自動接著抓，網站先留原本的" % inrow)
                time.sleep(0.8)
            rows = {c: good[c] for c in rows if c in good}
            if lose: held.append((k, nm, key, rows, lose))   # 有抓不到的先不放，看完全部再決定
            elif pack_ok(rows, want, off, lm): put_pack(nm, rows, "台股股價 " + key)
            else: late += 1; wait.append(key); continue
        elif not pack_ok(rows, want, off, lm):
            if done_now >= limit or late >= 2: wait.append(key); continue
            if not AUTO: print("   個股股價 第 %d/%d 包…" % (k + 1, len(packs)), flush=True)
            rows, bad = {}, 0; done_now += 1
            for c, mk in pc:
                try: rows[c] = ymonth(sfx(c, mk))
                except Exception: bad += 1
                time.sleep(0.8)
            if bad > len(pc) * 0.5: raise RuntimeError("Yahoo 這一包有 %d 檔抓不到，晚點再試" % bad)
            if not pack_ok(rows, want, off, lm): late += 1; wait.append(key); continue   # 還沒定案的不放上網站
            put_pack(nm, rows, "台股股價 " + key)
        pk.update(rows)
    if miss > max(2, tried * 0.2): raise Estimate("Yahoo 這次有 %d／%d 檔抓不到，個股股價下次自動接著抓，網站先留原本的" % (miss, tried))
    for k, nm, key, rows, lose in held:   # 只有零星幾檔抓不到：那幾檔不留週線充數，其他照常更新
        if pack_ok(dict(rows, **{c: [] for c in lose}), [c for c, _ in packs[k]], off, lm): put_pack(nm, rows, "台股股價 " + key)
        else: late += 1; wait.append(key)
    if wait: raise Estimate("個股股價還有 %d 包沒有 %s 的定案收盤價%s，網站先留原本的" % (len(wait), lm, "（Yahoo 還沒更新好）" if late else "，下次自動接著抓"))
    lost = [(c, mk) for c, mk in codes if c not in pk]; nolist = 0   # 清單換過，剛好落在兩包中間的
    if len(lost) > 100: raise Estimate("有 %d 檔股票沒有股價，個股資料先不換" % len(lost))
    for c, mk in lost:
        try: pk[c] = ymonth(sfx(c, mk))
        except Exception: nolist += 1
        time.sleep(0.8)
    new = {c for c, mk in codes if sfx(c, mk) in YSHORT} - SH
    if new: SH.update(new); tw_put(site, "short.json", json.dumps(sorted(SH)).encode("utf-8"), "上市時間短的股票")
    # 5. 官方的分割、減資清單（每個月更新）
    EV = json.loads(gzip.decompress(tw_local("ev.json.gz", site["ev.json.gz"])).decode("utf-8")) if "ev.json.gz" in site else {}
    if EV.get("to") != lm or "x" not in EV or SH - set(EV.get("full", [])):
        try: e2 = tw_events(today); x2 = tw_exdiv(today, e2, SH)
        except Exception as e: raise Estimate("官方的分割、減資清單（或除權息表）這次抓不到（%s），個股資料先不換" % str(e)[:60])
        if len(e2) < len(EV.get("e", [])): raise Estimate("官方的分割、減資清單變少了（%d → %d），個股資料先不換" % (len(EV["e"]), len(e2)))
        EV = {"to": lm, "e": e2, "x": x2, "full": sorted(SH)}; tw_put(site, "ev.json.gz", jgz(EV), "分割減資清單")
    msg = "台股 %d 檔股價、證交所 %d 年每月資料都放上網站了" % (len(codes), int(lm[:4]) - 2004)
    if not M: return msg
    # 6. 給 App 的個股資料
    if not AUTO: print("   計算個股風險…", flush=True)
    byc = {}
    for ym, o in raw.items():
        for c, v in o.items(): byc.setdefault(c, {})[ym] = v
    ev, cnt = {}, {}
    for c, sd, rd, pre, ref in EV["e"]: ev.setdefault(c, []).append((sd, rd, pre, ref))
    A = stk_build(pk, snap, L, M, lm, byc, ev, lambda c, u: raw.get(u, {}).get(c) or TP.get(u, {}).get(c), cnt, EV["x"], SH)
    ok = [c for c in off if c in A]; blank = sum(1 for c in ok if not A[c]["r"] or A[c]["r"][-1] is None)
    if blank > len(ok) * 0.05: raise Estimate("算完有 %d／%d 檔沒有 %s 的報酬，網站先留原本的" % (blank, len(ok), lm))
    res = {"v": today.isoformat(), "last": lm, "model": {k: M[k] for k in M if k in ("src", "auc", "ver", "elt", "eltSrc")}, "a": A}
    gh_put("stk/hist.json", json.dumps(res, ensure_ascii=False, separators=(",", ":")).encode("utf-8"), "個股評級資料 " + lm)
    msg += "；個股評級資料到 %s（%d 檔，%d 檔缺這個月）；分割減資核對 %d 次、改正 %d 次" % (lm, len(A), blank, cnt.get("chk", 0), cnt.get("chg", 0))
    if cnt.get("skip"): msg += "、恢復買賣那個月沒有月底成交價而無法核對 %d 次" % cnt["skip"]
    if cnt.get("sn"): msg += "；上市時間短的 %d 檔逐月跟官方收盤價核對 %d 個月、改用官方 %d 個月" % (cnt["sn"], cnt["sc"], cnt["sg"])
    if nolist: msg += "；%d 檔沒抓到股價" % nolist
    if short: msg += "；證交所缺 " + "、".join(short)
    tw_put(site, "done.json", json.dumps({"sig": sig(), "last": lm, "msg": msg}, ensure_ascii=False).encode("utf-8"), "個股評級資料 " + lm)
    return msg

# ---------- 政府開放資料平臺（data.gov.tw）：先查資料集的說明（govmeta），再照網站資料清單指定的下載（govdata）----------
# 資料清單放在網站 data/registry.json，之後要加新資料只要改清單，不用改程式
GOV_API = "https://data.gov.tw/api/v2/rest/dataset/%s"
def gov_meta(did):
    j = json.loads(fetch(GOV_API % did, 40).decode("utf-8"))
    r = j.get("result") or j
    return {"id": did, "title": r.get("title"), "org": r.get("publisher") or r.get("organization"), "updated": r.get("modified") or r.get("updateFrequency"),
            "dist": [{"desc": d.get("resourceDescription"), "fmt": d.get("resourceFormat"), "url": d.get("resourceDownloadUrl"), "mod": d.get("resourceModified")} for d in (r.get("distribution") or [])]}
def h_govmeta(it):
    out = {}
    for did in it.get("ids", []):
        try: out[str(did)] = gov_meta(did)
        except Exception as e: out[str(did)] = {"id": did, "err": str(e)[:120]}
        time.sleep(1)
    gh_put("rawdata/gov/meta.json", json.dumps(out, ensure_ascii=False, indent=1).encode("utf-8"), "政府資料集說明")
    ok = len([1 for v in out.values() if not v.get("err")])
    return "查了 %d 個資料集（%d 個成功）" % (len(out), ok)
def gh_put_big(path, data, msg):   # GitHub 一個檔案最好不要超過 50MB：大的切成幾份
    lim = 45 * 1024 * 1024
    if len(data) <= lim: gh_put(path, data, msg); return 1
    n = 0
    for i in range(0, len(data), lim): gh_put("%s.part%02d" % (path, n), data[i:i + lim], msg + " part%d" % n); n += 1
    return n
def h_govdata(it):
    st = STATE.setdefault("_gov", {}); got = []
    for S in it.get("sets", []):
        key = S["key"]; every = S.get("every", 30)
        last = st.get(key)
        if last and (datetime.date.today() - datetime.date.fromisoformat(last)).days < every: continue
        if not AUTO: print("   " + S.get("name", key) + "…", flush=True)
        if S.get("url"): M = {"title": S.get("name", key), "dist": [{"url": S["url"], "fmt": S.get("fmt", "CSV"), "desc": S.get("name", key)}]}   # 不在政府資料平臺上的（例如桃園市自己的開放資料平臺）：直接給下載網址
        else: M = gov_meta(S["id"])
        pat = re.compile(S.get("pick", "."), re.I); n = 0
        files = {}
        dl = M["dist"]
        if S.get("last"):   # 同一個資料集有很多個月份的版本：只抓清單上最後一個符合的（最新的）
            mm = [d for d in dl if d.get("url") and pat.search("%s %s" % (d.get("desc") or "", d.get("fmt") or ""))]; dl = mm[-1:]
        for d in dl:
            lab = "%s %s" % (d.get("desc") or "", d.get("fmt") or "")
            if not d.get("url") or not pat.search(lab): continue
            b = fetch(d["url"], 300)
            if S.get("gdrive"):   # 下載到的是「各月份檔案清單」：照清單最後一列的雲端硬碟連結再抓一次真正的資料
                ids = re.findall(rb"drive\.google\.com/file/d/([A-Za-z0-9_-]{20,})", b)
                if not ids: raise RuntimeError("%s：清單裡找不到雲端硬碟連結" % S.get("name", key))
                b = fetch("https://drive.usercontent.google.com/download?id=%s&export=download&confirm=t" % ids[-1].decode("ascii"), 600)
                if b[:15].lower().startswith(b"<!doctype html") or b[:5].lower() == b"<html": raise RuntimeError("%s：雲端硬碟要確認才能下載（檔案太大），請把這個程式的紀錄傳給 Claude" % S.get("name", key))
            ext = (d.get("fmt") or "bin").lower().split("/")[-1][:5]
            fn = "%s_%02d.%s" % (key, n, re.sub(r"[^a-z0-9]", "", ext) or "bin")
            if not fn.endswith(".gz") and ext in ("csv", "json", "xml", "txt"): b = gzip.compress(b, 9); fn += ".gz"
            parts = gh_put_big("rawdata/gov/%s/%s" % (key, fn), b, S.get("name", key))
            files[fn] = {"desc": d.get("desc"), "fmt": d.get("fmt"), "url": d.get("url"), "bytes": len(b), "parts": parts}
            n += 1; time.sleep(1)
            if n >= S.get("max", 60): break
        if not n: raise RuntimeError("%s：資料集 %s 裡沒有符合的檔案（網站可能改版）" % (S.get("name", key), S["id"]))
        gh_put("rawdata/gov/%s/index.json" % key, json.dumps({"id": S.get("id") or S.get("url"), "title": M.get("title"), "at": datetime.date.today().isoformat(), "files": files}, ensure_ascii=False, indent=1).encode("utf-8"), S.get("name", key))
        st[key] = datetime.date.today().isoformat(); jsave(STATE_F, STATE); got.append(S.get("name", key))
    return ("更新：" + "、".join(got)) if got else "都還沒到更新時間"

# 先看看新資料長什麼樣子（探路）：照網站清單抓幾個網址原樣放上網站，Claude 看過格式再寫正式的下載
def h_probe(it):
    st = STATE.setdefault("_probe", {}); idx = {}; got = []
    for P in it.get("urls", []):
        key = re.sub(r"[^A-Za-z0-9_-]", "", P["key"])[:40]
        if st.get(key) == P["url"] and not P.get("again"): continue
        try:
            b = fetch(P["url"], P.get("timeout", 60), P.get("headers"))
            info = {"url": P["url"], "bytes": len(b), "at": datetime.datetime.now().isoformat(timespec="seconds")}
            b = b[:20 * 1024 * 1024]
            gh_put("rawdata/probe/%s.gz" % key, gzip.compress(b, 9), "探路 " + key)
            st[key] = P["url"]; got.append(key)
        except Exception as e:
            info = {"url": P["url"], "err": str(e)[:200]}
        idx[key] = info; time.sleep(1)
    if idx:
        old = {}
        try: old = json.loads(fetch(PAGES + "rawdata/probe/index.json?t=%d" % time.time(), 20).decode("utf-8"))
        except Exception: pass
        old.update(idx); gh_put("rawdata/probe/index.json", json.dumps(old, ensure_ascii=False, indent=1).encode("utf-8"), "探路清單")
    jsave(STATE_F, STATE)
    bad = [k for k, v in idx.items() if v.get("err")]
    # 抓不到不算失敗（只是探路，原因寫在 index.json 給 Claude 看）
    return ("抓了 " + "、".join(got) if got else "沒有新的") + ("（失敗：" + "、".join(bad) + "）" if bad else "")

HANDLERS = {"files": h_files, "fred": h_fred, "yahoo": h_yahoo, "twdep": h_twdep, "twcpi": h_twcpi, "rate": h_rate, "plvr": h_plvr, "plvrr": h_plvr, "twstk": h_twstk, "govmeta": h_govmeta, "govdata": h_govdata, "probe": h_probe}
def run(force=False):
    reg = registry()
    log("===== 開始（%s）=====" % ("自動" if AUTO else "手動"))
    done = {}
    for it in reg["items"]:
        if it.get("how") in ("manual", "later"): continue
        dep_new = any(done.get(d) for d in it.get("after", []))
        if not (due(it, force) or dep_new): continue
        fn = HANDLERS.get(it.get("how"))
        if not AUTO: print("▶ " + it.get("name", it["id"]) + "…", flush=True)
        if not fn: mark(it, False, "這個程式太舊，不認得「%s」，請重新下載" % it.get("how")); continue
        try: mark(it, True, fn(it) or ""); done[it["id"]] = True
        except Estimate as e: mark(it, False, str(e), est=True)
        except NeedUser as e: mark(it, False, str(e), need_user=True)
        except Exception as e: mark(it, False, str(e)[:160])
    bad = [STATE[x["id"]]["name"] for x in reg["items"] if STATE.get(x["id"], {}).get("state") == "fail"]
    if bad:   # 有失敗：自動打包放桌面，你只要把 zip 傳給 Claude
        try: zp = pack(quiet=True); STATE["_pack"] = os.path.basename(zp); jsave(STATE_F, STATE)
        except Exception as e: log("打包失敗：" + str(e)[:80])
    else: STATE.pop("_pack", None); jsave(STATE_F, STATE)
    upload_status(reg)
    log("===== 結束 =====")

# ---------- 打包給 Claude（出問題時用）----------
def pack(quiet=False):
    zp = os.path.join(desktop(), "資產配置資料_給Claude_%s.zip" % datetime.date.today().strftime("%Y%m%d"))
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
        for f in [LOG_F, STATE_F, os.path.join(HOME, "status.json")]:
            if os.path.exists(f): z.write(f, os.path.basename(f))
        for f in os.listdir(CACHE):
            p = os.path.join(CACHE, f)
            if os.path.getsize(p) < 60e6: z.write(p, "cache/" + f)
    if quiet: return zp
    print("\n已經放在桌面：" + zp + "\n把它傳給 Claude 就好。")
    try:
        if sys.platform == "darwin": subprocess.run(["open", os.path.dirname(zp)])
        else: os.startfile(os.path.dirname(zp))
    except Exception: pass
    return zp

# ---------- 第一次設定 ----------
def clip():   # 讀剪貼簿（不用貼上）：Windows 用 PowerShell、Mac 用 pbpaste
    try:
        if os.name == "nt": rc, out = run_out(["powershell", "-NoProfile", "-Command", "Get-Clipboard"])
        else: rc, out = run_out(["pbpaste"])
        return out.strip() if rc == 0 else ""
    except Exception: return ""
TOK_RE = re.compile(r"(github_pat_[A-Za-z0-9_]{50,}|ghp_[A-Za-z0-9]{30,})")
def ask_token():
    # 金鑰不在畫面上出現：在 GitHub 按複製後，回來按 Enter，程式直接從剪貼簿讀
    for _ in range(3):
        input("\n   在 GitHub 按金鑰右邊的「複製」，回到這裡直接按 Enter（不用貼上）：")
        m = TOK_RE.search(clip())
        if m:
            t = m.group(1); print("   讀到金鑰了"); return t
        print("   剪貼簿裡沒有金鑰（要是 github_pat_ 開頭的那串），請再按一次「複製」")
    return ""
def ask_yn(q):
    while True:
        a = input(q).strip().lower()
        if a in ("y", "yes", "要", "n", "no", "不要", "不"): return a in ("y", "yes", "要")
        print("   只要打 y 或 n 就好")
def setup():
    print("\n第一次設定（只要一次）")
    print("─" * 40)
    print("① 建立 GitHub 金鑰（讓程式可以把資料放到你的 app-install 網站）")
    print("   我幫你打開 GitHub 的頁面，照這樣做：")
    print("   1. Token name 填：資產配置資料更新")
    print("   2. Expiration 選：No expiration（或最長）")
    print("   3. Repository access 選「Only select repositories」→ 選 app-install")
    print("   4. Permissions → Repository permissions → Contents 選「Read and write」")
    print("   5. 最下面按「Generate token」，把出現的一長串（github_pat_ 開頭）複製")
    try: webbrowser.open("https://github.com/settings/personal-access-tokens/new")
    except Exception: pass
    tok = ask_token()
    if tok:
        if cred_put(tok):
            if CFG.pop("token", None): jsave(CFG_F, CFG)   # 剛換新的，舊檔那把用不到了
            print("   ✔ 金鑰存在這台電腦的 " + cred_where() + "（不寫進檔案）")
        else: print("   ✘ 金鑰存不進 " + cred_where() + "，這次沒有存。請重開程式再試一次"); tok = ""
    if tok:
        try: gh_put("data/hello.txt", ("資料自動更新已連線 " + datetime.datetime.now().isoformat()).encode("utf-8"), "資料自動更新：連線測試"); print("   ✔ 連線成功")
        except Exception as e: print("   ✘ " + str(e) + "（可以之後再設定：再按一次桌面的圖示）")
    print("\n② 放桌面圖示、設定每天自動跑")
    me = os.path.abspath(__file__); py = sys.executable; mac = sys.platform == "darwin"
    auto = ask_yn("   這台電腦要每天下午 4 點自動更新嗎？（只要一台開著就夠）打 y＝要、n＝不要，再按 Enter：")
    if mac:
        try:
            cmd = os.path.join(desktop(), "資產配置資料更新.command")
            open(cmd, "w", encoding="utf-8").write('#!/bin/bash\n"%s" "%s"\n' % (py, me)); os.chmod(cmd, 0o755)
            print("   ✔ 桌面已經放「資產配置資料更新」（點兩下就會打開）")
        except Exception as e: print("   ✘ 桌面圖示：" + str(e))
        if auto:
            try:
                pl = os.path.join(os.path.expanduser("~"), "Library", "LaunchAgents", "tw.casper.assetdata.plist"); os.makedirs(os.path.dirname(pl), exist_ok=True)
                open(pl, "w", encoding="utf-8").write('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n<plist version="1.0"><dict><key>Label</key><string>tw.casper.assetdata</string><key>ProgramArguments</key><array><string>%s</string><string>%s</string><string>--auto</string></array><key>StartCalendarInterval</key><dict><key>Hour</key><integer>16</integer><key>Minute</key><integer>0</integer></dict></dict></plist>\n' % (py, me))
                run_out(["launchctl", "unload", pl]); rc, out = run_out(["launchctl", "load", pl])
                print("   ✔ 每天下午 4 點自動在背景更新（電腦要開著、沒睡著）" if rc == 0 else "   ✘ 自動排程沒設定成功：" + out[:120])
            except Exception as e: print("   ✘ 自動排程：" + str(e))
    else:
        pyw = py.replace("python.exe", "pythonw.exe")
        if not os.path.exists(pyw): pyw = py
        try:
            bat = os.path.join(desktop(), "資產配置資料更新.bat")
            open(bat, "w", encoding="cp950", errors="replace").write('@echo off\r\nchcp 65001 >nul\r\n"%s" "%s"\r\n' % (py, me))
            print("   ✔ 桌面已經放「資產配置資料更新」")
        except Exception as e: print("   ✘ 桌面圖示：" + str(e))
        if not auto:
            rc, out = run_out(["schtasks", "/Delete", "/F", "/TN", "資產配置資料更新"])
            if rc == 0: print("   ✔ 這台不自動更新（之前設定的排程已經拿掉）")
        if auto:
            try:
                rc, out = run_out(["schtasks", "/Create", "/F", "/SC", "DAILY", "/ST", "16:00", "/TN", "資產配置資料更新", "/TR", '"%s" "%s" --auto' % (pyw, me)])
                print("   ✔ 每天下午 4 點自動在背景更新" if rc == 0 else "   ✘ 自動排程沒設定成功：" + out[:120])
            except Exception as e: print("   ✘ 自動排程：" + str(e))
    CFG["setup"] = VERSION; jsave(CFG_F, CFG)

def menu():
    print("\n資產配置資料更新（%s）" % VERSION)
    print("  1. 現在更新（只抓到期的，要你按的會打開網頁）")
    print("  2. 全部重新下載")
    print("  3. 打包給 Claude（出問題時用）")
    print("  4. 重新設定（GitHub 金鑰、桌面圖示、自動排程）")
    c = input("選一個（直接按 Enter＝1）：").strip() or "1"
    if c == "1": run()
    elif c == "2": run(force=True)
    elif c == "3": pack()
    elif c == "4": setup()
    input("\n按 Enter 關閉")

# ---------- 好幾台電腦都用：自動換成最新版 ----------
# 網站上的 data/prog.json 記著最新版的版本；這台比較舊 → 自動下載換掉自己再重開；這台比較新 → 把自己放上網站，其他電腦下次打開就會換
def self_update():
    me = os.path.abspath(__file__)
    try: site = json.loads(fetch(PAGES + "data/prog.json?t=%d" % time.time(), 20).decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code != 404: log("檢查新版失敗（先用這一版）：%d" % e.code); return
        site = {}   # 網站上還沒有：這一台就是第一個
    except Exception as e: log("檢查新版失敗（先用這一版）：" + str(e)[:60]); return
    sv = site.get("ver", "")
    if sv > VERSION:
        try:
            code = fetch(PAGES + site.get("path", "tools/prog.py") + "?t=%d" % time.time(), 60)
            compile(code, me, "exec")   # 確定下載到的是完整的程式
            if ('VERSION = "%s"' % sv).encode("utf-8") not in code: raise ValueError("版本對不上")
            shutil.copy(me, me + ".舊版"); open(me, "wb").write(code)
            log("已經自動換成最新版 %s（原本 %s），重新開啟…" % (sv, VERSION))
            rc = subprocess.call([sys.executable, me] + sys.argv[1:]); sys.exit(rc)
        except Exception as e: log("自動換新版失敗（先用這一版 %s，網站上是 %s）：%s" % (VERSION, sv, str(e)[:60]))
    elif VERSION > sv and tok_get():
        try:
            gh_put("tools/prog.py", open(me, "rb").read(), "資料更新程式 " + VERSION)
            gh_put("data/prog.json", json.dumps({"ver": VERSION, "path": "tools/prog.py"}).encode("utf-8"), "資料更新程式版本 " + VERSION)
            log("這台是最新版 %s，已經放上網站，其他電腦下次打開會自動換" % VERSION)
        except Exception as e: log("新版沒放上網站：" + str(e)[:60])

if __name__ == "__main__":
    if tok_get() or AUTO: self_update()
    tok_move()
    if AUTO: run()
    elif not CFG.get("setup"): setup(); run(); input("\n設定完成，按 Enter 關閉")
    else: menu()
