#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""单文件版：抓取已部署站点，生成一个可离线打开的 brief.html。

用法：python app.py [输出文件，默认 brief.html]
只用 Python 标准库。抓取失败时不覆盖已有输出，并返回退出码 1。
"""
import datetime
import html
import json
import os
import re
import sys
import time
import urllib.request
import xml.etree.ElementTree as ET
from html.parser import HTMLParser

SITE_URL = os.environ.get("TJU_SITE_URL", "https://20-24-71-9.sslip.io/").rstrip("/")
UA = "Mozilla/5.0 (compatible; TJU-Daily-Brief-App/1.0)"
CST = datetime.timezone(datetime.timedelta(hours=8))

CATEGORY_RULES = [
    ("学术与科研", ["讲座", "讲堂", "论坛", "报告会", "学术", "研讨", "沙龙", "公开课", "讲坛",
                "科学家", "教授", "实验室开放", "冬令营", "研学", "科研", "学术训练"]),
    ("竞赛与创新创业", ["竞赛", "大赛", "挑战杯", "双创", "创新创业", "科创", "训练营", "项目实践",
                   "黑客松", "hackathon", "大创", "项目申报", "征稿", "征集", "评选"]),
    ("文艺与文化", ["音乐会", "演出", "相声", "话剧", "合唱", "音乐节", "放映", "电影", "晚会",
                "阿卡贝拉", "口琴", "吉他", "舞蹈", "歌会", "音赏", "读书会", "书展",
                "展览", "展演", "诗文"]),
    ("社会实践与志愿公益", ["社会实践", "实践队", "志愿", "公益", "献血", "支教", "助学", "爱心",
                     "服务队", "回校看老师", "三下乡", "寒假实践", "暑期实践", "做实践"]),
    ("实习就业与招聘", ["实习", "招聘", "双选会", "宣讲会", "校招", "选调", "就业", "求职", "扬帆计划"]),
    ("体育与社团", ["体育", "运动会", "球赛", "篮球", "足球", "羽毛球", "社团", "招新", "纳新", "团校"]),
    ("其他校园活动", []),
]


def fetch_text(url, timeout=30, retries=2):
    last = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except Exception as exc:
            last = exc
            if attempt < retries:
                time.sleep(2 * (attempt + 1))
    raise last


def split_desc(desc):
    info = {}
    for part in re.split(r"[｜|]", desc or ""):
        part = part.strip()
        for sep in ("：", ":"):
            if sep in part:
                key, value = part.split(sep, 1)
                info[key.strip()] = value.strip()
                break
    return info


def parse_feed(xml_text):
    root = ET.fromstring(xml_text)
    out = []
    for item in root.findall("./channel/item"):
        title = (item.findtext("title") or "").strip()
        url = (item.findtext("link") or "").strip()
        desc = (item.findtext("description") or "").strip()
        if not title or not url:
            continue
        info = split_desc(desc)
        out.append({
            "title": title,
            "url": url,
            "time": info.get("时间", ""),
            "deadline": info.get("截止", ""),
            "mode": info.get("形式", ""),
            "source": info.get("来源", ""),
            "description": desc,
        })
    return out


class _AllPageParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.items = []
        self.cur = None
        self.capture = None

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        if tag == "li" and "row" in classes:
            self.cur = {"title": a.get("data-title") or "", "mp": a.get("data-mp") or "",
                        "url": "", "date": "", "cover": ""}
            self.capture = None
            return
        if self.cur is None:
            return
        if tag == "img" and not self.cur["cover"]:
            self.cur["cover"] = a.get("src") or ""
        elif tag == "a" and "row_title" in classes:
            self.cur["url"] = a.get("href") or ""
            self.cur["title"] = ""
            self.capture = "title"
        elif tag == "span":
            if "mp" in classes:
                self.cur["mp"] = ""
                self.capture = "mp"
            elif "date" in classes:
                self.capture = "date"

    def handle_data(self, data):
        if self.cur is not None and self.capture:
            key = self.capture
            self.cur[key] = (self.cur.get(key) or "") + data.strip()

    def handle_endtag(self, tag):
        if self.cur is None:
            return
        if tag in ("span", "a"):
            self.capture = None
        elif tag == "li":
            if self.cur.get("url"):
                self.items.append(self.cur)
            self.cur = None
            self.capture = None


def parse_all(html_text):
    parser = _AllPageParser()
    parser.feed(html_text)
    parser.close()
    for item in parser.items:
        if not item.get("title"):
            item["title"] = item.get("url") or ""
    return parser.items


def classify(title):
    best, best_score = "其他校园活动", 0
    for name, words in CATEGORY_RULES:
        score = sum(1 for w in words if w in (title or ""))
        if score > best_score:
            best, best_score = name, score
    return best


def first_date(text):
    text = text or ""
    m = re.search(r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", text)
    if not m:
        m = re.search(r"(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})", text)
    if m:
        try:
            return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = re.search(r"(\d{1,2})\s*月\s*(\d{1,2})\s*日", text)
    if m:
        try:
            return datetime.date(datetime.date.today().year, int(m.group(1)), int(m.group(2)))
        except ValueError:
            return None
    return None


def first_clock(text):
    m = re.search(r"(\d{1,2})[:：](\d{2})", text or "")
    if not m:
        return ""
    return "%02d:%s" % (int(m.group(1)), m.group(2))


def _clean(s):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s or ""))).strip()


def parse_calendar_events(page):
    """解析 calendar.html 里的 var EVENTS = [...]。"""
    m = re.search(r"var EVENTS = (\[.*?\]);", page or "", re.S)
    if not m:
        return []
    try:
        data = json.loads(m.group(1))
    except Exception:
        return []
    return [e for e in data if isinstance(e, dict)] if isinstance(data, list) else []


def parse_sources(page):
    """解析 sources.html 的 45 个公众号名称。"""
    names = []
    for m in re.finditer(r'<li class="src-row">(.*?)</li>', page or "", re.S):
        b = re.search(r"<b>(.*?)</b>", m.group(1), re.S)
        if not b:
            continue
        name = _clean(b.group(1))
        if name and name not in names:
            names.append(name)
    return names


def parse_notices(page):
    """解析首页「校园通知」分组。"""
    out = []
    for gm in re.finditer(r'<div class="notice-group">(.*?)</div>', page or "", re.S):
        block = gm.group(1)
        cm = re.search(r'<button class="notice-cat"[^>]*>(.*?)<span class="cat-num">', block, re.S)
        cat = _clean(cm.group(1)) if cm else "通知"
        for im in re.finditer(
            r'<li class="notice-row"[^>]*><a href="([^"]+)"[^>]*>(.*?)</a>'
            r'<span class="date">(.*?)</span></li>',
            block, re.S,
        ):
            url, title, meta = im.group(1), _clean(im.group(2)), _clean(im.group(3))
            date, _, src = meta.partition(" · ")
            out.append({
                "category": cat,
                "title": title,
                "url": url,
                "date": date.strip(),
                "source": src.strip(),
            })
    return out


def build_activities(feed_items, events=None, covers=None):
    covers = covers or {}
    feed_by_url = {it["url"]: it for it in feed_items}
    out = []
    source_items = []
    if events:
        # 日历页的 EVENTS 已给出每条活动所在日期、类型（ev/dl）和时间。
        for ev in events:
            url = (ev.get("url") or "").strip()
            base = feed_by_url.get(url, {})
            title = (ev.get("title") or base.get("title") or "").strip()
            if not url or not title:
                continue
            kind = ev.get("kind") or "ev"
            source_items.append({
                "title": title, "url": url,
                "time": "" if kind == "dl" else (ev.get("time") or base.get("time") or ""),
                "deadline": (ev.get("deadline") or base.get("deadline") or "").strip(),
                "mode": base.get("mode", ""),
                "source": (ev.get("source") or base.get("source") or "").strip(),
                "description": base.get("description", ""),
                "kind": kind,
                "t": (ev.get("t") or "").strip(),
                "date_hint": ev.get("date") or "",
            })
    else:
        for it in feed_items:
            a = dict(it)
            a["kind"] = "dl" if (not a.get("time") and first_date(a.get("deadline"))) else "ev"
            a["t"] = ""
            a["date_hint"] = ""
            source_items.append(a)
    for a in source_items:
        a["category"] = classify(a["title"])
        d = first_date(a.get("date_hint")) or first_date(a["time"]) or first_date(a["deadline"])
        dl = first_date(a["deadline"])
        a["date_iso"] = d.isoformat() if d else ""
        a["deadline_iso"] = dl.isoformat() if dl else ""
        sort_date = d.isoformat() if d else "9999-12-31"
        clock = first_clock(a.get("t")) or first_clock(a["time"]) or first_clock(a["deadline"]) or "23:59"
        a["sort_key"] = sort_date + " " + clock
        a["cover"] = covers.get(a["url"], "")
        a.pop("date_hint", None)
        out.append(a)
    out.sort(key=lambda x: x["sort_key"])
    return out


def fetch_data():
    feed_xml = fetch_text(SITE_URL + "/feed.xml")
    all_html = fetch_text(SITE_URL + "/all.html")
    warnings = []

    def optional(path, label):
        try:
            return fetch_text(SITE_URL + path)
        except Exception as exc:
            print("[WARN] 抓取失败 %s: %s" % (path, exc))
            warnings.append(label + "抓取失败")
            return ""

    cal_html = optional("/calendar.html", "日历")
    home_html = optional("/", "通知")
    sources_html = optional("/sources.html", "公众号")
    feed_items = parse_feed(feed_xml)
    articles = parse_all(all_html)
    events = parse_calendar_events(cal_html)
    if cal_html and not events:
        warnings.append("日历解析失败")
    notices = parse_notices(home_html)
    if home_html and not notices:
        warnings.append("通知解析失败")
    sources = parse_sources(sources_html)
    if sources_html and not sources:
        warnings.append("公众号解析失败")
    return feed_items, articles, events, notices, sources, warnings


PAGE_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>天大日程</title>
<style>
:root{--bg:#f3f6f1;--card:#ffffff;--ink:#1f2a24;--sub:#6c7a71;--line:#e3e9e3;
--accent:#1f7a5c;--purple:#7c3aed;--red:#cf4a5a;--orange:#d98e2b;--slate:#93a29a;--teal:#2f8f85}
*{box-sizing:border-box}
html,body{margin:0;padding:0}
body{background:var(--bg);color:var(--ink);line-height:1.5;
font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif;
-webkit-tap-highlight-color:transparent}
body.locked{overflow:hidden}
body.locked .app,body.locked .mask,body.locked .toast{display:none !important}
.lock{position:fixed;inset:0;z-index:100;display:flex;align-items:center;justify-content:center;background:var(--bg);padding:20px}
body:not(.locked) .lock{display:none}
.lockcard{width:min(340px,100%);background:var(--card);border:1px solid var(--line);border-radius:16px;
padding:22px 20px;box-shadow:0 6px 24px rgba(30,60,110,.08);text-align:center}
.lockcard h2{margin:0 0 14px;font-size:17px;font-weight:750}
.lockcard input{width:100%;border:1px solid var(--line);border-radius:10px;padding:10px 12px;font-size:16px;
text-align:center;letter-spacing:3px;font-family:inherit;color:var(--ink);background:#fff;outline:none}
.lockcard button{margin-top:12px;width:100%;border:none;border-radius:10px;padding:10px;background:var(--accent);
color:#fff;font-size:14px;font-weight:650;font-family:inherit}
.lockerr{min-height:16px;margin-top:8px;font-size:12px;color:var(--red)}
.app{max-width:560px;margin:0 auto;padding:0 12px 92px}
.topbar{position:sticky;top:0;z-index:20;display:flex;justify-content:space-between;align-items:center;
padding:12px 0 10px;background:linear-gradient(var(--bg) 80%,rgba(243,246,241,0))}
.topbar h1{margin:0;font-size:18px;font-weight:800;letter-spacing:.3px}
.topacts{display:flex;gap:6px}
.ghost{border:1px solid var(--line);background:var(--card);color:var(--ink);border-radius:999px;
padding:6px 14px;font-size:12px;font-weight:650}
.warnbar{background:#fff3e0;color:#b45309;border:1px solid #f3d9b5;border-radius:10px;
padding:6px 10px;font-size:11px;margin-bottom:8px}
.focus{background:var(--card);border:1px solid var(--line);border-radius:14px;margin-bottom:10px;
overflow:hidden;box-shadow:0 1px 6px rgba(30,60,110,.05)}
.frow{display:flex;align-items:center;gap:8px;width:100%;border:none;background:transparent;
padding:8px 12px;text-align:left;cursor:pointer}
.frow + .frow{border-top:1px solid var(--line)}
.ficon{width:14px;text-align:center;font-size:11px;font-weight:800;flex:none}
.ficon.sp{color:var(--purple)} .ficon.dl,.ficon.hi{color:var(--red)} .ficon.ms{color:var(--accent)}
.ftitle{flex:1;min-width:0;font-size:13px;font-weight:650;color:var(--ink);
white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.fwhen{font-size:11px;color:var(--sub);flex:none}
.fmore{font-size:11px;color:var(--accent);font-weight:750;flex:none;padding:2px 4px}
.fcollapse{border:none;background:transparent;color:var(--accent);font-size:11px;font-weight:650;
padding:2px 0 8px;width:100%}
.longbox{background:var(--card);border:1px solid var(--line);border-radius:14px;margin-bottom:10px;
overflow:hidden;box-shadow:0 1px 6px rgba(30,60,110,.05)}
.longhead{display:flex;align-items:center;padding:2px 6px 2px 12px}
.longtoggle{flex:1;display:flex;align-items:center;gap:6px;border:none;background:transparent;
padding:8px 0;font-size:13px;font-weight:650;color:var(--ink);font-family:inherit;text-align:left}
.longcount{font-size:11px;font-weight:600;color:var(--accent)}
.longadd{border:none;background:transparent;color:var(--accent);font-size:21px;width:34px;height:34px;line-height:1}
.longlist{max-height:40vh;overflow:auto;padding:0 10px 4px}

.prow{display:flex;align-items:center;gap:6px;margin-top:5px}
.pgbar{flex:1;height:4px;border-radius:2px;background:#e5ece7;overflow:hidden}
.pgbar i{display:block;height:100%;background:var(--accent);border-radius:2px}
.item.done .pgbar i{background:#b9c4bc}
.pct{font-size:10px;color:var(--sub);flex:none}
#gProgress{width:100%;accent-color:var(--accent);display:block;margin-top:6px}
.milestones{margin-top:4px}
.msrow{display:flex;align-items:center;gap:6px;font-size:11px;color:var(--sub);padding:2px 0}
.msdate{font-weight:650;color:var(--ink);flex:none}
.msnote{flex:1;min-width:0;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.msbox{accent-color:var(--accent);margin:0;flex:none}
.msrow.done .msdate,.msrow.done .msnote{color:var(--sub);text-decoration:line-through;opacity:.6}
.bell{font-size:10px;color:var(--accent);flex:none}
.msmore{font-size:10px;color:var(--sub);padding:1px 0 2px 17px}
.mrow{display:flex;flex-wrap:wrap;gap:5px;align-items:center;margin-bottom:6px}
.sheet .mrow input[type=date],.sheet .mrow input[type=text]{margin-top:0;padding:6px 8px;font-size:12px;
border:1px solid var(--line);border-radius:8px;background:#fff;color:var(--ink);font-family:inherit}
.sheet .mrow input[type=date]{width:118px}
.sheet .mrow input[type=text]{flex:1;min-width:90px}
.mchk{display:inline-flex;align-items:center;gap:3px;font-size:10px;color:var(--sub);margin:0;white-space:nowrap}
.mchk input{accent-color:var(--accent);margin:0}
.mini-x{border:none;background:transparent;color:var(--sub);font-size:16px;padding:0 2px;line-height:1}
#gDeadline,#fDeadline{width:100%;margin-top:3px;border:1px solid var(--line);background:#fff;border-radius:10px;
padding:8px 10px;font-size:14px;color:var(--ink);font-family:inherit}
.monthcard{background:var(--card);border:1px solid var(--line);border-radius:16px;
padding:8px 8px 6px;box-shadow:0 2px 10px rgba(30,60,110,.05)}
.monthhead{display:flex;align-items:center;gap:4px;padding:0 2px 4px}
.monthhead b{flex:1;text-align:center;font-size:15px;font-weight:750}
.monthhead .icon{border:none;background:transparent;font-size:20px;color:var(--sub);width:30px;height:30px;border-radius:8px}
.monthhead .icon:active{background:#edf2ec}
.weekdays{display:grid;grid-template-columns:repeat(7,1fr);gap:2px;margin-bottom:2px}
.weekdays span{text-align:center;font-size:10px;color:var(--sub);padding:2px 0}
.mgrid{display:grid;grid-template-columns:repeat(7,1fr);column-gap:2px;row-gap:2px}
.mcell{border:none;background:transparent;border-radius:8px;padding:3px 2px 2px;min-height:44px;
display:flex;flex-direction:column;align-items:stretch;color:var(--ink);cursor:pointer;position:relative;overflow:hidden}
.mcell.lv1{background:rgba(31,122,92,.05)}
.mcell.lv2{background:rgba(31,122,92,.09)}
.mcell.lv3{background:rgba(31,122,92,.14)}
.mcell.sel{box-shadow:inset 0 0 0 1.5px var(--accent)}
.mcell.other .md{color:#b6c1ce}
.mcell.alldone{opacity:.55}
.mcell.alldone .md{color:#aab4c2}
.mcell.past{opacity:.5;filter:grayscale(.85)}
.mcell.past.sel{opacity:.78}
.mcell.past .blk{background:#bfcabf !important}
.pastday{opacity:.55;filter:grayscale(.65)}
.mcell.today .md{background:var(--accent);color:#fff}
.mtop{display:flex;align-items:center;justify-content:space-between;padding:0 2px}
.md{width:19px;height:19px;line-height:19px;border-radius:50%;font-size:11.5px;font-weight:700;text-align:center}
.marks{display:flex;align-items:center;gap:2px}
.mark{font-size:8px;line-height:1;font-weight:800}
.mark.sp{color:var(--purple)} .mark.dl{color:var(--red)}
.cmore{font-size:8px;color:var(--sub);font-weight:700;flex:none}
.mbot{display:flex;align-items:center;gap:2px;margin-top:auto;padding:3px 2px 0;min-height:7px}
.blk{width:9px;height:4px;border-radius:1.5px;display:block;flex:none}
.detail{margin-top:12px}
.detailhead{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:0 2px 6px}
.detailhead b{font-size:14px;font-weight:750}
.dseg{display:flex;gap:6px}
.dtab{border:1px solid var(--line);background:#fff;color:var(--sub);border-radius:999px;
padding:3px 11px;font-size:11px;font-weight:650}
.dtab.on{background:var(--accent);border-color:var(--accent);color:#fff}
.daylabel{font-size:11px;font-weight:700;color:var(--sub);padding:8px 2px 4px}
.item{background:var(--card);border:1px solid var(--line);border-left:4px solid var(--accent);
border-radius:12px;padding:8px 10px;margin-bottom:7px;display:flex;gap:8px;align-items:flex-start;
position:relative;box-shadow:0 1px 4px rgba(30,60,110,.04);transition:transform .15s,opacity .15s}
.item.swiping{transform:translateX(-22px);opacity:.55}
.item.is-deadline{border-left-color:var(--red)}
.item.imp-special{border-left-color:var(--purple)}
.item.imp-high{border-left-color:var(--red)}
.item.imp-mid{border-left-color:var(--orange)}
.item.imp-low{border-left-color:var(--slate)}
.item.todo{border-left-color:var(--orange)}
.item.todo.imp-special{border-left-color:var(--purple)}
.item.todo.imp-high{border-left-color:var(--red)}
.item.todo.imp-mid{border-left-color:var(--orange)}
.item.todo.imp-low{border-left-color:var(--slate)}
.item.done{opacity:.45}
.item.done .title{text-decoration:line-through;color:var(--sub)}
.item.hidden{opacity:.42;border-left-color:#c3cec6;background:#f7f9f6}
.item.hidden .title{color:var(--sub);text-decoration:line-through}
.item .body{flex:1;min-width:0}
.item.activity .body{padding-right:66px}
.item.todo .body,.item.long .body{padding-right:30px}
.title{display:block;font-size:13.5px;font-weight:620;color:var(--ink);text-decoration:none;word-break:break-word}
.title:hover{color:var(--accent)}
.ttlrow{display:flex;gap:6px;align-items:flex-start}
.ttlrow .title{flex:1;min-width:0}
.idot{width:7px;height:7px;border-radius:50%;margin-top:6px;flex:none}
.minilabel{font-size:11px;color:var(--sub);margin:6px 0 5px}
.foldhead{display:flex;align-items:center;gap:6px;width:100%;border:none;background:transparent;
padding:5px 0;margin-top:2px;font-size:11px;font-weight:650;color:var(--sub);font-family:inherit}
.foldsum{font-weight:500;color:var(--accent)}
.foldarrow{margin-left:auto;font-size:10px;color:var(--sub)}
.catlist{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:4px}
.catchip{display:inline-flex;align-items:center;gap:5px;border:1px solid var(--line);background:#fff;
border-radius:999px;padding:4px 10px;font-size:12px;font-weight:600;color:var(--ink)}
.catchip i{width:8px;height:8px;border-radius:50%;flex:none}
.catchip.off{opacity:.42;text-decoration:line-through;background:#f3f5f2}
.catchip.on{border-color:var(--accent);color:var(--accent)}
.catchip.part{opacity:.45;background:#f3f5f2;border-style:dashed;text-decoration:line-through}
.meta{font-size:11px;color:var(--sub);margin-top:1px;word-break:break-word}
.acts{position:absolute;right:5px;top:6px;display:flex;gap:1px}
.iconbtn{border:none;background:transparent;color:var(--sub);width:21px;height:22px;border-radius:6px;
font-size:13px;line-height:1;padding:0}
.iconbtn.star.on{color:var(--purple)}
.iconbtn.colorbtn{width:11px;height:11px;border-radius:3px;margin:5px 5px 0 4px;padding:0;flex:none}
.swatches{display:flex;flex-wrap:wrap;gap:10px;padding:6px 2px 12px}
.swatch{width:34px;height:34px;border-radius:50%;border:2px solid #fff;box-shadow:0 0 0 1px var(--line)}
.swatch.on{box-shadow:0 0 0 2px var(--ink)}
.check{flex:none;width:19px;height:19px;border-radius:50%;border:2px solid var(--slate);background:#fff;
margin-top:1px;font-size:11px;font-weight:800;color:#fff;line-height:15px;padding:0}
.check.on{background:var(--accent);border-color:var(--accent)}
.tiny{border:1px solid var(--line);background:#fff;color:var(--accent);border-radius:7px;
padding:2px 8px;font-size:11px;font-weight:650}
.empty{font-size:12px;color:var(--sub);padding:4px 2px 10px}
.bottom-nav{position:fixed;left:50%;transform:translateX(-50%);bottom:0;width:min(560px,100%);
display:flex;background:rgba(255,255,255,.97);border-top:1px solid var(--line);z-index:30;
padding-bottom:env(safe-area-inset-bottom)}
.bottom-nav button{flex:1;border:none;background:transparent;padding:11px 0 10px;font-size:13px;
font-weight:650;color:var(--sub)}
.bottom-nav button.on{color:var(--accent)}
.fab{position:fixed;bottom:74px;right:max(16px,calc(50% - 264px));z-index:35;width:50px;height:50px;
border-radius:50%;border:none;background:var(--accent);color:#fff;font-size:25px;line-height:1;
box-shadow:0 6px 18px rgba(31,122,92,.35)}
.card{background:var(--card);border:1px solid var(--line);border-radius:16px;padding:13px 14px;margin-bottom:11px}
.card h2{margin:0 0 8px;font-size:14px;font-weight:750}
.mask{position:fixed;inset:0;background:rgba(20,30,45,.4);z-index:50;display:none;align-items:flex-end;justify-content:center}
.sheet{width:min(560px,100%);max-height:92vh;overflow:auto;background:var(--card);
border-radius:18px 18px 0 0;padding:12px 15px calc(16px + env(safe-area-inset-bottom));
box-shadow:0 -8px 30px rgba(0,0,0,.16)}
.sheet-head{display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;font-size:15px}
.sheet-head .icon{border:none;background:transparent;font-size:21px;color:var(--sub);width:30px;height:30px}
.sheet label{display:block;font-size:11px;color:var(--sub);margin-bottom:8px}
.sheet input[type=text],.sheet input[type=time],.sheet textarea{display:block;width:100%;margin-top:3px;
border:1px solid var(--line);background:#fff;border-radius:10px;padding:8px 10px;font-size:14px;
color:var(--ink);font-family:inherit}
.sheet textarea{resize:vertical;min-height:72px;line-height:1.5}
.seg{display:flex;gap:6px;margin:2px 0 10px}
.seg button{flex:1;border:1px solid var(--line);background:#fff;border-radius:9px;padding:7px 0;
font-size:12px;font-weight:650;color:var(--sub)}
.seg button.on{border-color:var(--accent);color:var(--accent);background:#eaf3ee}
.seg button.on.special{border-color:var(--purple);color:var(--purple);background:#f3edff}
.seg button.on.high{border-color:var(--red);color:var(--red);background:#fdeaea}
.seg button.on.mid{border-color:var(--orange);color:var(--orange);background:#fdf2e3}
.seg button.on.low{border-color:var(--slate);color:#475569;background:#f1f5f9}
.pickhead{display:flex;align-items:center;gap:6px;margin:2px 0 4px}
.pickhead b{flex:1;text-align:center;font-size:13px}
.pickhead .icon{border:none;background:transparent;font-size:19px;color:var(--sub);width:28px;height:28px}
.pweek,.pgrid{display:grid;grid-template-columns:repeat(7,1fr);gap:1px}
.pweek span{text-align:center;font-size:10px;color:var(--sub);padding:2px 0}
.pcell{border:none;background:transparent;padding:2px 0;min-height:32px;display:flex;align-items:center;justify-content:center}
.pcell span{display:inline-flex;align-items:center;justify-content:center;width:26px;height:26px;border-radius:50%;
font-size:12px;font-weight:600;color:var(--ink)}
.pcell.other span{color:#b6c1ce}
.pcell.today span{box-shadow:inset 0 0 0 1.5px var(--accent)}
.pcell.sel span{background:var(--accent);color:#fff;box-shadow:none}
.chips{display:flex;flex-wrap:wrap;gap:5px;margin:6px 0 10px;min-height:20px}
.chip{display:inline-flex;align-items:center;gap:3px;background:#e7f3ee;color:var(--accent);
border-radius:999px;padding:2px 9px;font-size:11px;font-weight:650}
.chipx{border:none;background:transparent;color:var(--accent);font-size:12px;line-height:1;padding:0 1px}
.sheet-actions{display:flex;gap:8px;justify-content:flex-end}
.sheet-actions button{border:1px solid var(--line);background:#fff;border-radius:10px;padding:8px 16px;
font-size:13px;font-weight:650;color:var(--ink)}
.sheet-actions .primary{background:var(--accent);border-color:var(--accent);color:#fff}
.sheet-actions .danger{color:var(--red);margin-right:auto}
.toast{position:fixed;left:50%;transform:translateX(-50%);bottom:82px;z-index:70;background:#1f2a24;color:#fff;
border-radius:999px;padding:8px 15px;display:none;align-items:center;gap:12px;font-size:12px;max-width:92vw}
.toast button{border:none;background:transparent;color:#a9e0c9;font-weight:750;font-size:12px;padding:0}
.hrow{display:flex;gap:8px;align-items:center;padding:7px 0;border-bottom:1px solid var(--line)}
.hrow:last-child{border-bottom:none}
.hinfo{flex:1;min-width:0}
.htitle{font-size:13px;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.hmeta{font-size:11px;color:var(--sub)}
.btnrow{display:flex;gap:8px}
.btnrow button{border:1px solid var(--line);background:#fff;border-radius:10px;padding:7px 14px;
font-size:12px;font-weight:650;color:var(--ink)}
.btnrow .primary{background:var(--accent);border-color:var(--accent);color:#fff}
#artQ{width:100%;border:1px solid var(--line);background:#fff;border-radius:10px;padding:7px 10px;
font-size:12px;margin:0 0 6px}
.artrow{display:flex;gap:9px;align-items:flex-start;padding:7px 2px;border-bottom:1px solid var(--line);text-decoration:none;color:var(--ink)}
.artrow:last-child{border-bottom:none}
.artrow img{width:44px;height:44px;border-radius:8px;object-fit:cover;flex:none;background:#edf1ec}
.artrow .ainfo{flex:1;min-width:0}
.artrow .at{font-size:12.5px;font-weight:550;word-break:break-word}
.artrow .am{font-size:11px;color:var(--sub);margin-top:1px}
.note{font-size:12px;color:var(--sub);margin-top:3px;white-space:pre-wrap;word-break:break-word}
.thumb{width:42px;height:42px;border-radius:8px;object-fit:cover;flex:none;background:#edf1ec}
#noticeQ{width:100%;border:1px solid var(--line);background:#fff;border-radius:10px;padding:7px 10px;font-size:12px}
.nrow{display:block;padding:8px 2px;border-bottom:1px solid var(--line);text-decoration:none;color:var(--ink)}
.nrow:last-child{border-bottom:none}
.nrow .nt{font-size:13px;font-weight:550;word-break:break-word}
.nrow .nm{font-size:11px;color:var(--sub);margin-top:1px}
.link{border:none;background:transparent;color:var(--accent);font-size:12px;font-weight:650;padding:3px 2px}
.gen{font-size:11px;color:var(--sub);margin:0 0 8px}
</style></head><body class="locked">
<div id="lock" class="lock">
<div class="lockcard">
<h2>天大日程</h2>
<input id="lockInput" type="password" inputmode="numeric" placeholder="密码" autocomplete="off">
<button id="lockBtn" type="button">进入</button>
<div id="lockError" class="lockerr"></div>
</div>
</div>
<div class="app">
<header class="topbar"><h1>天大日程</h1><div class="topacts"><button id="refreshBtn" class="ghost">刷新</button><button id="todayBtn" class="ghost">今天</button></div></header>
<div id="warnBar" class="warnbar" style="display:none"></div>
<div id="focus" class="focus" style="display:none"></div>

<div id="longBox" class="longbox">
<div class="longhead">
<button id="longToggle" class="longtoggle" type="button"><span>长期</span><span id="longCount" class="longcount"></span><span id="longArrow" class="foldarrow" style="margin-left:4px">▸</span></button>
<button id="longAdd" class="longadd" type="button">＋</button>
</div>
<div id="longList" class="longlist" style="display:none"></div>
</div>

<div id="view-schedule">
<section class="monthcard">
<div class="monthhead">
<button id="prevMonth" class="icon">‹</button>
<b id="monthLabel"></b>
<button id="nextMonth" class="icon">›</button>
</div>
<div class="weekdays"><span>一</span><span>二</span><span>三</span><span>四</span><span>五</span><span>六</span><span>日</span></div>
<div id="monthGrid" class="mgrid"></div>
</section>
<section class="detail">
<div class="detailhead">
<b id="detailTitle"></b>
<div class="dseg"><button class="dtab on" data-tab="day">当天</button><button class="dtab" data-tab="week">本周</button></div>
</div>
<div id="detailBody"></div>
</section>
</div>

<div id="view-notices" style="display:none">
<input id="noticeQ" type="search" placeholder="搜索通知">
<div id="noticeCats" class="catlist" style="margin-top:6px"></div>
<div id="noticeList"></div>
</div>

<div id="view-mine" style="display:none">
<p class="gen">更新于 __GENERATED__</p>
<div class="card">
<h2>屏蔽</h2>
<button id="catFold" class="foldhead" type="button"><span>领域</span><span id="catSummary" class="foldsum"></span><span id="catArrow" class="foldarrow">▸</span></button>
<div id="catList" class="catlist" style="display:none"></div>
<button id="srcFold" class="foldhead" type="button"><span>公众号</span><span id="srcSummary" class="foldsum"></span><span id="srcArrow" class="foldarrow">▸</span></button>
<div id="srcList" class="catlist" style="display:none"></div>
<div class="minilabel">单条</div>
<div id="hiddenList"></div>
<button id="restoreAll" class="link" style="display:none">全部恢复</button>
</div>
<div class="card">
<h2>备份</h2>
<div class="btnrow"><button id="exportBtn" class="primary">导出</button><button id="importBtn">导入</button></div>
<p class="gen" id="storageWarn" style="display:none;color:#c0392b;margin-top:8px">本地存储不可用，改动不会保存</p>
</div>
<div class="card">
<h2>全部推文</h2>
<input id="artQ" type="search" placeholder="搜索标题">
<div id="artList"></div>
</div>
</div>

<nav class="bottom-nav">
<button data-view="schedule" class="on">日程</button>
<button data-view="notices">通知</button>
<button data-view="mine">我的</button>
</nav>
<button id="fab" class="fab">＋</button>
</div>

<div id="sheetMask" class="mask">
<div class="sheet">
<div class="sheet-head"><b id="sheetTitle">添加待办</b><button id="sheetClose" class="icon">×</button></div>
<label>标题<input id="fTitle" type="text" placeholder=""></label>
<label>正文<textarea id="fNote" rows="4" placeholder=""></textarea></label>
<label>时间<input id="fTime" type="time"></label>
<label>截止日期（可选）<input id="fDeadline" type="date"></label>
<div class="seg" id="fImp">
<button data-v="special" class="special">特殊</button>
<button data-v="high" class="high">高</button>
<button data-v="mid" class="mid">中</button>
<button data-v="low" class="low">低</button>
</div>
<div class="pickhead">
<button id="pickPrev" class="icon">‹</button><b id="pickLabel"></b><button id="pickNext" class="icon">›</button>
</div>
<div class="pweek"><span>一</span><span>二</span><span>三</span><span>四</span><span>五</span><span>六</span><span>日</span></div>
<div id="pickGrid" class="pgrid"></div>
<div id="pickChips" class="chips"></div>
<div class="sheet-actions">
<button id="fDelete" class="danger" style="display:none">删除</button>
<button id="fCancel">取消</button>
<button id="fSave" class="primary">保存</button>
</div>
</div>
</div>

<div id="longMask" class="mask">
<div class="sheet">
<div class="sheet-head"><b id="longSheetTitle">添加长期事项</b><button id="longClose" class="icon">×</button></div>
<label>标题<input id="gTitle" type="text" placeholder=""></label>
<label>正文<textarea id="gNote" rows="4" placeholder=""></textarea></label>
<div class="seg" id="gImp">
<button data-v="special" class="special">特殊</button>
<button data-v="high" class="high">高</button>
<button data-v="mid" class="mid">中</button>
<button data-v="low" class="low">低</button>
</div>
<label>进度 <span id="gProgressVal">0%</span><input id="gProgress" type="range" min="0" max="100" step="5" value="0"></label>
<label>截止日期（可选）<input id="gDeadline" type="date"></label>
<div class="minilabel">节点</div>
<div id="gMilestoneRows"></div>
<div class="btnrow" style="margin-bottom:10px">
<button id="gAddMilestone" type="button">＋ 节点</button>
<button id="gCalcProgress" type="button">按节点更新进度</button>
</div>
<div class="sheet-actions">
<button id="gDelete" class="danger" style="display:none">删除</button>
<button id="gCancel">取消</button>
<button id="gSave" class="primary">保存</button>
</div>
</div>
</div>

<div id="colorMask" class="mask">
<div class="sheet">
<div class="sheet-head"><b>颜色</b><button id="colorClose" class="icon">×</button></div>
<div id="colorSwatches" class="swatches"></div>
<button id="colorReset" class="link">恢复默认蓝色</button>
</div>
</div>

<div id="impMask" class="mask">
<div class="sheet">
<div class="sheet-head"><b>重要程度</b><button id="impClose" class="icon">×</button></div>
<div class="seg" id="impOptions"></div>
</div>
</div>

<div id="toast" class="toast"><span id="toastText"></span><button id="toastUndo">撤销</button></div>
<input type="file" id="importFile" accept=".json,application/json" style="display:none">

<script>
const DATA = __DATA__;
const STORE_KEY = "tju-calendar-v1";
const $ = (id) => document.getElementById(id);
function el(tag, cls, text) { const e = document.createElement(tag); if (cls) e.className = cls; if (text !== undefined && text !== null) e.textContent = text; return e; }

/* ---------- 日期工具 ---------- */
function pad(n) { return String(n).padStart(2, "0"); }
function ymd(d) { return d.getFullYear() + "-" + pad(d.getMonth() + 1) + "-" + pad(d.getDate()); }
function parseISO(s) { const p = String(s).split("-").map(Number); return new Date(p[0], (p[1] || 1) - 1, p[2] || 1); }
function todayStr() { return ymd(new Date()); }
function addDays(iso, n) { const d = parseISO(iso); d.setDate(d.getDate() + n); return ymd(d); }
function mondayOf(iso) { const d = parseISO(iso); const wd = (d.getDay() + 6) % 7; d.setDate(d.getDate() - wd); return ymd(d); }
function weekdayCN(iso) { return "日一二三四五六"[parseISO(iso).getDay()]; }
function monthDay(iso) { const d = parseISO(iso); return (d.getMonth() + 1) + "月" + d.getDate() + "日"; }
function monthDayShort(iso) { const d = parseISO(iso); return (d.getMonth() + 1) + "/" + d.getDate(); }
function dayDiff(iso) { return Math.round((parseISO(iso) - parseISO(todayStr())) / 86400000); }
function firstOfMonth(iso) { return iso.slice(0, 8) + "01"; }
function gridStart(firstISO) { const d = parseISO(firstISO); const off = (d.getDay() + 6) % 7; return addDays(firstISO, -off); }
function clockOf(text) { const m = /(\\d{1,2})[:：](\\d{2})/.exec(text || ""); return m ? pad(Number(m[1])) + ":" + m[2] : ""; }

/* ---------- 本地数据 ---------- */
function emptyState() { return { todos: [], longs: [], marks: {}, colors: {}, hidden: [], restoredItems: [], hiddenCats: [], hiddenSources: [], restoredSources: [] }; }
let storageOK = true;
function normLong(g) {
  const ms = Array.isArray(g.milestones) ? g.milestones.filter(m => m && m.date).map(m => ({
    id: m.id || ("m" + Math.random().toString(36).slice(2, 8)),
    date: m.date,
    note: m.note || "",
    remind: m.remind !== false,
    done: !!m.done
  })) : [];
  return Object.assign({}, g, { milestones: ms });
}
function loadState() {
  try {
    const raw = localStorage.getItem(STORE_KEY);
    if (!raw) return emptyState();
    const s = JSON.parse(raw);
    return {
      todos: Array.isArray(s.todos) ? s.todos.filter(t => t && t.id && t.title && t.date)
        .map(t => Object.assign({ deadline: "" }, t)) : [],
      longs: Array.isArray(s.longs) ? s.longs.filter(g => g && g.id && g.title).map(normLong) : [],
      marks: (s.marks && typeof s.marks === "object") ? s.marks : {},
      colors: (s.colors && typeof s.colors === "object") ? s.colors : {},
      hidden: Array.isArray(s.hidden) ? s.hidden : [],
      restoredItems: Array.isArray(s.restoredItems) ? s.restoredItems : [],
      hiddenCats: Array.isArray(s.hiddenCats) ? s.hiddenCats : [],
      hiddenSources: Array.isArray(s.hiddenSources) ? s.hiddenSources : [],
      restoredSources: Array.isArray(s.restoredSources)
        ? s.restoredSources.filter(k => typeof k === "string" && k.indexOf("|") !== -1) : []
    };
  } catch (e) { storageOK = false; return emptyState(); }
}
function saveState() { try { localStorage.setItem(STORE_KEY, JSON.stringify(state)); } catch (e) { storageOK = false; } }
let state = loadState();

/* ---------- 页面状态 ---------- */
let viewTab = "schedule";
let selectedDate = todayStr();
let monthAnchor = firstOfMonth(selectedDate);
let detailTab = "day";
let noticeCat = "";
let catOpen = false;
let srcOpen = false;
let focusOpen = false;
let longOpen = false;
let editingTodoId = null;
let editingLongId = null;
let editingLongMilestones = [];
let editingColorKey = null;
let pickMonth = "";
let pickedDates = [];
let renderedDay = todayStr();

/* ---------- 事项 ---------- */
function actKey(a) { return "a:" + (a.url || a.title); }
const CAT_COLORS = {
  "学术与科研": "#2f6fb3",
  "竞赛与创新创业": "#0e8a8a",
  "文艺与文化": "#b0457f",
  "社会实践与志愿公益": "#2f8f6b",
  "实习就业与招聘": "#6b5bd2",
  "体育与社团": "#d97706",
  "其他校园活动": "#7a8a80"
};
const SOURCE_BLUE = "#2f6fb3";
function sourceColor(s) { return SOURCE_BLUE; }
function catColor(cat) { return CAT_COLORS[cat] || "#1f7a5c"; }
function impColor(m) { return m === "special" ? "#7c3aed" : m === "high" ? "#cf4a5a" : m === "mid" ? "#d98e2b" : "#93a29a"; }
function isSingleHidden(a) { return state.hidden.indexOf(actKey(a)) !== -1; }
function srcRestoreKey(src, cat) { return (src || "未知") + "|" + (cat || ""); }
function isHidden(a) {
  const src = a.source || "未知";
  if (state.hiddenSources.indexOf(src) !== -1) return true;
  const key = actKey(a);
  if (state.restoredItems.indexOf(key) !== -1) return false;
  if (isSingleHidden(a)) return true;
  return state.hiddenCats.indexOf(a.category) !== -1;
}
function markOf(key) { return state.marks[key] || ""; }
function setMark(key, val) { if (val) state.marks[key] = val; else delete state.marks[key]; saveState(); }
function importanceCycle(cur) { const seq = ["", "low", "mid", "high", "special"]; return seq[(seq.indexOf(cur || "") + 1) % seq.length]; }
function importanceCycle4(cur) { const seq = ["low", "mid", "high", "special"]; const i = seq.indexOf(cur || "mid"); return seq[(i + 1) % seq.length]; }
function activityTs(a) {
  const day = a.date_iso || a.deadline_iso; if (!day) return 0;
  const time = clockOf(a.time) || clockOf(a.deadline) || "23:59";
  return new Date(day + "T" + time + ":00").getTime();
}
function daysLeftText(iso) {
  const n = dayDiff(iso);
  if (n < 0) return "";
  if (n === 0) return "今天截止";
  if (n === 1) return "明天截止";
  return "剩 " + n + " 天";
}
function dayItems(day) {
  const items = [];
  for (const a of DATA.activities) {
    const hidden = isHidden(a);
    const key = actKey(a);
    if (a.date_iso === day) {
      const isDl = a.kind ? a.kind === "dl" : (!a.time && a.deadline_iso === day);
      items.push({ kind: isDl ? "deadline" : "activity", key: key, a: a,
                   time: isDl ? "" : clockOf(a.time),
                   timeText: isDl ? "" : (a.t || clockOf(a.time)), hidden: hidden });
    }
    if (a.deadline_iso === day && (!a.date_iso || a.date_iso !== day)) {
      items.push({ kind: "deadline", key: key, a: a, time: "", hidden: hidden });
    }
  }
  for (const t of state.todos) {
    if (t.date === day) items.push({ kind: "todo", key: "t:" + t.id, t: t, time: t.time || "", hidden: false });
    if (!t.done && t.deadline && t.deadline === day && t.deadline !== t.date) {
      items.push({ kind: "tododl", key: "t:" + t.id, t: t, time: "", hidden: false });
    }
  }
  for (const g of state.longs || []) {
    if (!g.done && g.deadline === day) {
      items.push({ kind: "longdl", key: "l:" + g.id, g: g, time: "", hidden: false });
    }
    if (!g.done) {
      for (const m of g.milestones || []) {
        if (!m.done && m.date === day) {
          items.push({ kind: "milestone", key: "m:" + m.id, g: g, m: m, time: "", hidden: false });
        }
      }
    }
  }
  const rank = (it) => it.hidden ? 2 : ((it.kind === "todo" && it.t.done) || (it.kind === "long" && it.g.done)) ? 1 : 0;
  const st = (it) => (it.kind === "deadline" || it.kind === "longdl" || it.kind === "milestone" || it.kind === "tododl") ? "00:00" : (it.time || "99:99");
  const sp = (it) => {
    const m = (it.kind === "todo" || it.kind === "tododl") ? it.t.importance : (it.kind === "longdl" || it.kind === "milestone") ? it.g.importance : markOf(it.key);
    return m === "special" ? 0 : 1;
  };
  items.sort((x, y) => {
    const rx = rank(x), ry = rank(y); if (rx !== ry) return rx - ry;
    const sx = st(x), sy = st(y); if (sx !== sy) return sx < sy ? -1 : 1;
    return sp(x) - sp(y);
  });
  return items;
}
function articleColor(key, a) {
  return (state.colors && state.colors[key]) || SOURCE_BLUE;
}
function itemColor(it) {
  if (it.kind === "todo") {
    if (it.t.done) return "#b9c4bc";
    return impColor(it.t.importance || "mid");
  }
  if (it.kind === "longdl" || it.kind === "tododl") return "#cf4a5a";
  if (it.kind === "milestone") return impColor(it.g.importance || "mid");
  const key = it.key || actKey(it.a);
  return articleColor(key, it.a);
}
function addSeg(map, c) { map[c] = (map[c] || 0) + 1; }
function cellInfo(day) {
  const info = { active: 0, done: 0, segs: {}, special: false, deadline: false, allDone: false, more: 0, level: 0 };
  for (const it of dayItems(day)) {
    if (it.hidden) continue;
    if (it.kind === "todo" && it.t.done) { info.done++; addSeg(info.segs, "#b9c4bc"); continue; }
    info.active++;
    addSeg(info.segs, itemColor(it));
    const m = (it.kind === "todo" || it.kind === "tododl") ? (it.t.importance || "mid")
      : (it.kind === "longdl" || it.kind === "milestone") ? (it.g.importance || "mid") : markOf(it.key);
    if (m === "special") info.special = true;
    if (it.kind === "deadline" || it.kind === "longdl" || it.kind === "tododl"
        || (it.kind === "todo" && it.t.deadline === day)) info.deadline = true;
  }
  info.allDone = info.active === 0 && info.done > 0;
  const total = info.active + info.done;
  info.more = total > 3 ? total - 3 : 0;
  info.level = info.active === 0 ? 0 : info.active <= 2 ? 1 : info.active <= 5 ? 2 : 3;
  return info;
}

/* ---------- 顶部：重要紧急 ---------- */
function whenShort(day, time) {
  const dd = dayDiff(day);
  const base = dd === 0 ? "今天" : monthDayShort(day);
  return base + (time ? " " + time : "");
}
function focusItems() {
  const today = todayStr();
  const list = [];
  for (const a of DATA.activities) {
    if (isHidden(a)) continue;
    const day = a.date_iso || a.deadline_iso;
    if (!day) continue;
    const key = actKey(a);
    const m = markOf(key);
    const dlDays = a.deadline_iso ? dayDiff(a.deadline_iso) : 99;
    const urgentDl = dlDays >= 0 && dlDays <= 3;
    if (day < today && !urgentDl) continue;
    if (!(m === "special" || m === "high" || urgentDl)) continue;
    const icon = m === "special" ? "★" : urgentDl ? "▲" : "";
    const cls = m === "special" ? "sp" : urgentDl ? "dl" : "hi";
    let when, date = day, ts = activityTs(a);
    if (urgentDl) {
      when = monthDayShort(a.deadline_iso) + " 截止" + (dlDays === 0 ? " · 今天" : " · 剩" + dlDays + "天");
      date = a.deadline_iso;
      ts = new Date(a.deadline_iso + "T" + (clockOf(a.deadline) || "23:59") + ":00").getTime();
    } else when = whenShort(day, clockOf(a.time));
    list.push({ ts: ts, icon: icon, cls: cls, title: a.title, when: when, date: date });
  }
  for (const t of state.todos) {
    if (t.done) continue;
    const dd = dayDiff(t.date);
    const dl = t.deadline ? dayDiff(t.deadline) : 999;
    const nearDate = dd >= 0 && dd <= 3;
    const nearDl = !!t.deadline && dl <= 3;
    if (!(t.importance === "special" || t.importance === "high" || nearDate || nearDl)) continue;
    let icon, cls, when, date, ts;
    if (nearDl) {
      icon = "▲"; cls = "dl";
      when = dl < 0 ? monthDayShort(t.deadline) + " 截止 · 已逾期 " + (-dl) + "天"
        : dl === 0 ? monthDayShort(t.deadline) + " 截止 · 今天"
        : monthDayShort(t.deadline) + " 截止 · 剩" + dl + "天";
      date = t.deadline;
      ts = new Date(t.deadline + "T" + (t.time || "23:59") + ":00").getTime();
    } else {
      if (t.date < today) {
        if (!(t.importance === "special" || t.importance === "high")) continue;
        icon = t.importance === "special" ? "★" : "";
        cls = t.importance === "special" ? "sp" : "hi";
        when = t.deadline ? dlMeta(t.deadline).text : monthDayShort(t.date) + " · 已过计划日";
        date = (t.deadline && t.deadline >= today) ? t.deadline : t.date;
        ts = new Date(date + "T23:59:00").getTime();
      } else {
        icon = t.importance === "special" ? "★" : nearDate ? "▲" : "";
        cls = t.importance === "special" ? "sp" : nearDate ? "dl" : "hi";
        when = whenShort(t.date, t.time || "");
        if (nearDate && dd > 0) when += " · 剩" + dd + "天";
        date = t.date;
        ts = new Date(t.date + "T" + (t.time || "23:59") + ":00").getTime();
      }
    }
    list.push({ ts: ts, icon: icon, cls: cls, title: t.title, when: when, date: date });
  }
  for (const g of state.longs || []) {
    if (g.done) continue;
    const imp = g.importance || "mid";
    const dl = g.deadline ? dayDiff(g.deadline) : 999;
    const near = !!g.deadline && dl <= 3;
    const cands = [];
    for (const m of g.milestones || []) {
      if (m.done || m.remind === false || !m.date) continue;
      const md = dayDiff(m.date);
      if (md > 3) continue;
      let mwhen;
      if (md < 0) mwhen = monthDayShort(m.date) + " 节点 · 已逾期 " + (-md) + "天";
      else if (md === 0) mwhen = monthDayShort(m.date) + " 节点 · 今天";
      else mwhen = monthDayShort(m.date) + " 节点 · 剩" + md + "天";
      cands.push({
        ts: new Date(m.date + "T00:00:00").getTime(),
        icon: imp === "special" ? "★" : "▲",
        cls: imp === "special" ? "sp" : "ms",
        title: m.note ? g.title + " · " + m.note : g.title,
        when: mwhen, date: m.date
      });
    }
    if (near) {
      let when;
      if (dl < 0) when = monthDayShort(g.deadline) + " 截止 · 已逾期 " + (-dl) + "天";
      else when = monthDayShort(g.deadline) + " 截止" + (dl === 0 ? " · 今天" : " · 剩" + dl + "天");
      cands.push({
        ts: new Date(g.deadline + "T00:00:00").getTime(),
        icon: imp === "special" ? "★" : "▲",
        cls: imp === "special" ? "sp" : "dl",
        title: g.title, when: when, date: g.deadline
      });
    }
    if (!(imp === "special" || imp === "high" || cands.length)) continue;
    if (cands.length) {
      cands.sort((x, y) => x.ts - y.ts);
      list.push(cands[0]);
    } else {
      list.push({
        ts: Date.now() + 86400000,
        icon: imp === "special" ? "★" : "",
        cls: imp === "special" ? "sp" : "hi",
        title: g.title, when: "长期", date: today
      });
    }
  }
  list.sort((x, y) => x.ts - y.ts);
  return list;
}
function renderFocus() {
  const box = $("focus");
  const list = focusItems();
  if (!list.length) { box.style.display = "none"; box.textContent = ""; return; }
  box.style.display = ""; box.textContent = "";
  const shown = focusOpen ? list : list.slice(0, 2);
  for (let i = 0; i < shown.length; i++) {
    const it = shown[i];
    const row = el("button", "frow");
    row.appendChild(el("span", "ficon " + it.cls, it.icon));
    row.appendChild(el("span", "ftitle", it.title));
    row.appendChild(el("span", "fwhen", it.when));
    if (!focusOpen && i === 1 && list.length > 2) {
      const more = el("span", "fmore", "+" + (list.length - 2));
      more.onclick = (e) => { e.stopPropagation(); focusOpen = true; renderFocus(); };
      row.appendChild(more);
    }
    row.onclick = () => { focusOpen = false; selectDate(it.date); window.scrollTo(0, 0); renderSchedule(); };
    box.appendChild(row);
  }
  if (focusOpen) {
    const c = el("button", "fcollapse", "收起");
    c.onclick = () => { focusOpen = false; renderFocus(); };
    box.appendChild(c);
  }
}

/* ---------- 月历 ---------- */
function selectDate(iso) {
  selectedDate = iso;
  const target = firstOfMonth(iso);
  if (target !== monthAnchor) monthAnchor = target;
}
function shiftMonth(delta) {
  const cur = parseISO(selectedDate);
  const target = new Date(cur.getFullYear(), cur.getMonth() + delta, 1);
  const dim = new Date(target.getFullYear(), target.getMonth() + 1, 0).getDate();
  const day = Math.min(cur.getDate(), dim);
  selectedDate = ymd(new Date(target.getFullYear(), target.getMonth(), day));
  monthAnchor = ymd(target);
  renderSchedule();
}
function renderMonth() {
  const first = parseISO(monthAnchor);
  $("monthLabel").textContent = first.getFullYear() + "年" + (first.getMonth() + 1) + "月";
  const grid = $("monthGrid"); grid.textContent = "";
  const start = parseISO(gridStart(monthAnchor));
  const today = todayStr();
  for (let i = 0; i < 42; i++) {
    const date = new Date(start.getFullYear(), start.getMonth(), start.getDate() + i);
    const iso = ymd(date), info = cellInfo(iso);
    const cls = ["mcell"];
    if (date.getMonth() !== first.getMonth()) cls.push("other");
    if (iso === today) cls.push("today");
    if (iso < today) cls.push("past");
    if (iso === selectedDate) cls.push("sel");
    if (info.level) cls.push("lv" + info.level);
    if (info.allDone) cls.push("alldone");
    const cell = el("button", cls.join(" "));
    const top = el("div", "mtop");
    top.appendChild(el("span", "md", String(date.getDate())));
    const marks = el("span", "marks");
    if (info.special) marks.appendChild(el("span", "mark sp", "★"));
    if (info.deadline) marks.appendChild(el("span", "mark dl", "▲"));
    if (info.more) marks.appendChild(el("span", "cmore", "+" + info.more));
    top.appendChild(marks);
    cell.appendChild(top);
    const bot = el("div", "mbot");
    const visible = dayItems(iso).filter(it => !it.hidden);
    for (const it of visible.slice(0, 3)) {
      const blk = el("i", "blk");
      blk.style.background = itemColor(it);
      bot.appendChild(blk);
    }
    cell.appendChild(bot);
    cell.onclick = () => { selectDate(iso); detailTab = "day"; renderSchedule(); };
    grid.appendChild(cell);
  }
}

/* ---------- 详情 ---------- */
function attachSwipe(node, onSwipe) {
  let sx = 0, sy = 0, active = false;
  node.addEventListener("touchstart", (e) => {
    if (e.touches.length !== 1) return;
    sx = e.touches[0].clientX; sy = e.touches[0].clientY; active = true;
  }, { passive: true });
  node.addEventListener("touchmove", (e) => {
    if (!active) return;
    const dx = e.touches[0].clientX - sx, dy = e.touches[0].clientY - sy;
    if (dx < -36 && Math.abs(dx) > Math.abs(dy)) node.classList.add("swiping");
  }, { passive: true });
  node.addEventListener("touchend", (e) => {
    if (!active) return; active = false; node.classList.remove("swiping");
    const t = e.changedTouches[0];
    const dx = t.clientX - sx, dy = t.clientY - sy;
    if (dx < -60 && Math.abs(dx) > Math.abs(dy)) onSwipe();
  }, { passive: true });
  node.addEventListener("touchcancel", () => { active = false; node.classList.remove("swiping"); }, { passive: true });
}
function hideActivity(key) {
  if (state.hidden.indexOf(key) === -1) state.hidden.push(key);
  state.restoredItems = state.restoredItems.filter(k => k !== key);
  saveState(); renderSchedule(); renderFocus();
  showToast("已屏蔽", () => {
    state.hidden = state.hidden.filter(k => k !== key);
    const item = DATA.activities.find(a => actKey(a) === key);
    if (item && state.hiddenCats.indexOf(item.category) !== -1) {
      if (state.restoredItems.indexOf(key) === -1) state.restoredItems.push(key);
    }
    saveState(); renderSchedule(); renderFocus();
  });
}
function restoreActivity(key) {
  state.hidden = state.hidden.filter(k => k !== key);
  const item = DATA.activities.find(a => actKey(a) === key);
  if (item && state.hiddenCats.indexOf(item.category) !== -1) {
    if (state.restoredItems.indexOf(key) === -1) state.restoredItems.push(key);
  } else {
    state.restoredItems = state.restoredItems.filter(k => k !== key);
  }
  saveState(); renderSchedule(); renderFocus();
}
function dlMeta(deadline) {
  const dd = dayDiff(deadline);
  if (dd < 0) return { text: "▲ " + monthDayShort(deadline) + " · 已逾期 " + (-dd) + " 天", overdue: true };
  if (dd === 0) return { text: "▲ " + monthDayShort(deadline) + " · 今天截止", overdue: false };
  return { text: "▲ " + monthDayShort(deadline) + " · 剩 " + dd + " 天", overdue: false };
}
function todoCard(t) {
  const done = !!t.done;
  const imp = t.importance || "mid";
  const card = el("div", "item todo imp-" + imp + (done ? " done" : ""));
  const check = el("button", "check" + (done ? " on" : ""), done ? "✓" : "");
  check.onclick = (e) => { e.stopPropagation(); t.done = !t.done; saveState(); renderSchedule(); renderFocus(); };
  const body = el("div", "body");
  body.appendChild(el("div", "title", t.title));
  const parts = [];
  if (t.time) parts.push(t.time);
  if (t.deadline) parts.push(dlMeta(t.deadline).text);
  if (parts.length) {
    const meta = el("div", "meta", parts.join(" · "));
    if (t.deadline && dayDiff(t.deadline) < 0) meta.style.color = "var(--red)";
    body.appendChild(meta);
  }
  if (t.note) body.appendChild(el("div", "note", t.note));
  const acts = el("div", "acts");
  const star = el("button", "iconbtn star" + (imp === "special" ? " on" : ""), imp === "special" ? "★" : "☆");
  star.title = "重要程度";
  star.onclick = (e) => {
    e.stopPropagation();
    openImpSheet("todo", t.id);
  };
  acts.appendChild(star);
  card.appendChild(acts);
  card.appendChild(check); card.appendChild(body);
  card.onclick = () => openSheet(t.id);
  return card;
}
function todoDeadlineCard(t) {
  const card = el("div", "item tododl is-deadline");
  const body = el("div", "body");
  body.appendChild(el("div", "title", t.title));
  const dm = dlMeta(t.deadline);
  const meta = el("div", "meta", dm.text);
  if (dm.overdue) meta.style.color = "var(--red)";
  body.appendChild(meta);
  card.appendChild(body);
  card.onclick = () => openSheet(t.id);
  return card;
}
function activityCard(it) {
  const a = it.a, key = it.key, hidden = it.hidden, mark = markOf(key);
  const card = el("div", "item activity" + (hidden ? " hidden" : "") + (it.kind === "deadline" ? " is-deadline" : "") + (mark ? " imp-" + mark : ""));
  if (!hidden) card.style.borderLeftColor = itemColor(it);
  const body = el("div", "body");
  if (hidden) {
    body.appendChild(el("div", "title", a.title));
    const btn = el("button", "tiny", "恢复");
    btn.style.marginTop = "4px";
    btn.onclick = (e) => { e.stopPropagation(); restoreActivity(key); };
    body.appendChild(btn);
  } else {
    const link = el("a", "title", a.title);
    link.href = a.url; link.target = "_blank"; link.rel = "noopener";
    const head = el("div", "ttlrow");
    if (mark) {
      const dot = el("span", "idot");
      dot.style.background = impColor(mark);
      head.appendChild(dot);
    }
    head.appendChild(link);
    body.appendChild(head);
    const parts = [];
    if (it.kind === "deadline") {
      parts.push("▲ " + monthDayShort(a.deadline_iso) + (daysLeftText(a.deadline_iso) ? " · " + daysLeftText(a.deadline_iso) : ""));
    } else if (it.timeText || it.time) {
      parts.push(it.timeText || it.time);
    }
    if (a.deadline_iso && it.kind !== "deadline") parts.push("▲ " + monthDayShort(a.deadline_iso));
    if (a.source) parts.push(a.source);
    if (parts.length) body.appendChild(el("div", "meta", parts.join(" · ")));
    const acts = el("div", "acts");
    const star = el("button", "iconbtn star" + (mark === "special" ? " on" : ""), mark === "special" ? "★" : "☆");
    star.title = "重要程度";
    star.onclick = (e) => { e.stopPropagation(); openImpSheet("activity", key); };
    const cbtn = el("button", "iconbtn colorbtn");
    cbtn.title = "换色";
    cbtn.style.background = itemColor(it);
    cbtn.onclick = (e) => { e.stopPropagation(); openColorSheet(key); };
    const hide = el("button", "iconbtn", "✕");
    hide.title = "屏蔽";
    hide.onclick = (e) => { e.stopPropagation(); hideActivity(key); };
    acts.appendChild(star); acts.appendChild(cbtn); acts.appendChild(hide);
    card.appendChild(acts);
    attachSwipe(card, () => hideActivity(key));
  }
  if (!hidden && a.cover) {
    const img = el("img", "thumb");
    img.src = a.cover; img.loading = "lazy"; img.alt = "";
    img.onerror = () => img.remove();
    card.appendChild(img);
  }
  card.appendChild(body);
  return card;
}
function longDeadlineCard(g) {
  const card = el("div", "item longdl is-deadline");
  const body = el("div", "body");
  body.appendChild(el("div", "title", g.title));
  const dd = dayDiff(g.deadline);
  let when;
  if (dd < 0) when = "▲ " + monthDayShort(g.deadline) + " · 已逾期 " + (-dd) + " 天";
  else if (dd === 0) when = "▲ " + monthDayShort(g.deadline) + " · 今天截止";
  else when = "▲ " + monthDayShort(g.deadline) + " · 剩 " + dd + " 天";
  const meta = el("div", "meta", when);
  if (dd < 0) meta.style.color = "var(--red)";
  body.appendChild(meta);
  card.appendChild(body);
  card.onclick = () => openLongSheet(g.id);
  return card;
}
function longCard(g) {
  const done = !!g.done;
  const imp = g.importance || "mid";
  const card = el("div", "item long imp-" + imp + (done ? " done" : ""));
  if (done) card.style.borderLeftColor = "#b9c4bc";
  const check = el("button", "check" + (done ? " on" : ""), done ? "✓" : "");
  check.onclick = (e) => { e.stopPropagation(); g.done = !g.done; saveState(); renderSchedule(); renderFocus(); };
  const body = el("div", "body");
  body.appendChild(el("div", "title", g.title));
  if (g.note) body.appendChild(el("div", "note", g.note));
  const prog = Math.max(0, Math.min(100, Number(g.progress) || 0));
  const prow = el("div", "prow");
  const pb = el("div", "pgbar");
  const fill = el("i"); fill.style.width = prog + "%";
  pb.appendChild(fill);
  prow.appendChild(pb);
  prow.appendChild(el("span", "pct", prog + "%"));
  body.appendChild(prow);
  if (g.deadline) {
    const dd = dayDiff(g.deadline);
    let txt;
    if (dd < 0) txt = "▲ " + monthDayShort(g.deadline) + " · 已逾期 " + (-dd) + " 天";
    else if (dd === 0) txt = "▲ " + monthDayShort(g.deadline) + " · 今天截止";
    else txt = "▲ " + monthDayShort(g.deadline) + " · 剩 " + dd + " 天";
    const m = el("div", "meta", txt);
    if (dd < 0) m.style.color = "var(--red)";
    body.appendChild(m);
  }
  const ms = (g.milestones || []).slice().sort((a, b) =>
    (a.done ? 1 : 0) - (b.done ? 1 : 0) || (a.date < b.date ? -1 : a.date > b.date ? 1 : 0));
  if (ms.length) {
    const mbox = el("div", "milestones");
    for (const m of ms.slice(0, 3)) {
      const row = el("div", "msrow" + (m.done ? " done" : ""));
      const cb = el("input", "msbox");
      cb.type = "checkbox"; cb.checked = !!m.done;
      cb.onclick = (e) => e.stopPropagation();
      cb.onchange = () => { m.done = cb.checked; saveState(); renderSchedule(); renderFocus(); };
      row.appendChild(cb);
      row.appendChild(el("span", "msdate", monthDayShort(m.date)));
      row.appendChild(el("span", "msnote", m.note || "节点"));
      mbox.appendChild(row);
    }
    if (ms.length > 3) mbox.appendChild(el("div", "msmore", "还有 " + (ms.length - 3) + " 个"));
    body.appendChild(mbox);
  }
  const acts = el("div", "acts");
  const star = el("button", "iconbtn star" + (imp === "special" ? " on" : ""), imp === "special" ? "★" : "☆");
  star.title = "重要程度";
  star.onclick = (e) => {
    e.stopPropagation();
    openImpSheet("long", g.id);
  };
  acts.appendChild(star);
  card.appendChild(acts);
  card.appendChild(check); card.appendChild(body);
  card.onclick = () => openLongSheet(g.id);
  return card;
}
function milestoneCard(g, m) {
  const imp = g.importance || "mid";
  const card = el("div", "item milestone imp-" + imp);
  const body = el("div", "body");
  body.appendChild(el("div", "title", m.note || g.title));
  body.appendChild(el("div", "meta", "节点 · " + g.title));
  card.appendChild(body);
  card.onclick = () => openLongSheet(g.id);
  return card;
}
function renderLong() {
  const all = (state.longs || []).slice();
  const active = all.filter(g => !g.done);
  const done = all.filter(g => g.done);
  const impRank = (g) => ({ special: 0, high: 1, mid: 2, low: 3 })[g.importance || "mid"] ?? 2;
  active.sort((a, b) => {
    const r = impRank(a) - impRank(b); if (r !== 0) return r;
    const ad = a.deadline || "9999-12-31", bd = b.deadline || "9999-12-31";
    return ad < bd ? -1 : ad > bd ? 1 : 0;
  });
  done.sort((a, b) => (a.created_at || "") < (b.created_at || "") ? -1 : 1);
  $("longCount").textContent = active.length ? String(active.length) : "";
  $("longArrow").textContent = longOpen ? "▾" : "▸";
  const isClosed = !longOpen;
  const listBox = $("longList");
  listBox.style.display = isClosed ? "none" : "";
  listBox.textContent = "";
  if (!isClosed) {
    const items = active.concat(done);
    if (!items.length) listBox.appendChild(el("div", "empty", "无"));
    for (const g of items) listBox.appendChild(longCard(g));
  }
}
function renderItem(it) {
  if (it.kind === "todo") return todoCard(it.t);
  if (it.kind === "longdl") return longDeadlineCard(it.g);
  if (it.kind === "tododl") return todoDeadlineCard(it.t);
  if (it.kind === "milestone") return milestoneCard(it.g, it.m);
  return activityCard(it);
}
function renderDetail() {
  $("detailTitle").textContent = (selectedDate === todayStr() ? "今天 · " : "") + monthDay(selectedDate) + " 周" + weekdayCN(selectedDate);
  document.querySelectorAll(".dtab").forEach(b => b.classList.toggle("on", b.dataset.tab === detailTab));
  const body = $("detailBody"); body.textContent = "";
  const today = todayStr();
  body.classList.toggle("pastday", detailTab === "day" && selectedDate < today);
  if (detailTab === "week") {
    const ws = mondayOf(selectedDate);
    let any = false;
    for (let i = 0; i < 7; i++) {
      const day = addDays(ws, i);
      const items = dayItems(day);
      if (!items.length) continue;
      any = true;
      const grp = el("div", day < today ? "pastday" : "");
      grp.appendChild(el("div", "daylabel", (day === today ? "今天 · " : "") + monthDay(day) + " 周" + weekdayCN(day)));
      for (const it of items) grp.appendChild(renderItem(it));
      body.appendChild(grp);
    }
    if (!any) body.appendChild(el("div", "empty", "无安排"));
  } else {
    const items = dayItems(selectedDate);
    if (!items.length) body.appendChild(el("div", "empty", "无安排"));
    for (const it of items) body.appendChild(renderItem(it));
  }
}

/* ---------- 我的 ---------- */
function toggleCat(cat) {
  const idx = state.hiddenCats.indexOf(cat);
  if (idx === -1) {
    state.hiddenCats.push(cat);
  } else {
    state.hiddenCats.splice(idx, 1);
    state.restoredSources = state.restoredSources.filter(k => !k.endsWith("|" + cat));
    state.restoredItems = state.restoredItems.filter(k => {
      const a = DATA.activities.find(x => actKey(x) === k);
      return !a || a.category !== cat;
    });
  }
  saveState(); renderSchedule(); renderFocus(); renderMine();
}
function toggleSource(src) {
  const idx = state.hiddenSources.indexOf(src);
  if (idx === -1) {
    state.hiddenSources.push(src);
    state.restoredSources = state.restoredSources.filter(k => !k.startsWith(src + "|"));
  } else state.hiddenSources.splice(idx, 1);
  saveState(); renderSchedule(); renderFocus(); renderMine();
}
function sourceHiddenCats(src) {
  return Array.from(new Set(DATA.activities
    .filter(a => (a.source || "未知") === src && state.hiddenCats.indexOf(a.category) !== -1)
    .map(a => a.category)));
}
function renderMine() {
  const cats = Array.from(new Set(DATA.activities.map(a => a.category || "其他校园活动"))).sort();
  const catBox = $("catList"); catBox.textContent = "";
  for (const cat of cats) {
    const off = state.hiddenCats.indexOf(cat) !== -1;
    const chip = el("button", "catchip" + (off ? " off" : ""));
    const dot = el("i"); dot.style.background = catColor(cat);
    chip.appendChild(dot); chip.appendChild(el("span", "", cat));
    chip.onclick = () => toggleCat(cat);
    catBox.appendChild(chip);
  }
  const sourceList = (DATA.sources && DATA.sources.length)
    ? DATA.sources
    : DATA.activities.map(a => a.source || "未知");
  const sources = Array.from(new Set(sourceList));
  const srcBox = $("srcList"); srcBox.textContent = "";
  for (const s of sources) {
    const explicit = state.hiddenSources.indexOf(s) !== -1;
    const acts = DATA.activities.filter(a => (a.source || "未知") === s);
    let hiddenCount = 0;
    for (const a of acts) { if (isHidden(a)) hiddenCount++; }
    const covered = acts.length > 0 && hiddenCount === acts.length;
    const off = explicit || covered;
    const part = !off && hiddenCount > 0;
    const chip = el("button", "catchip" + (off ? " off" : part ? " part" : ""));
    const dot = el("i"); dot.style.background = sourceColor(s);
    chip.appendChild(dot); chip.appendChild(el("span", "", s));
    const hiddenSrcCats = sourceHiddenCats(s);
    const allRestored = hiddenSrcCats.length > 0 &&
      hiddenSrcCats.every(c => state.restoredSources.indexOf(srcRestoreKey(s, c)) !== -1);
    const singles = DATA.activities.filter(a => (a.source || "未知") === s && isSingleHidden(a));
    if (state.restoredSources.some(k => k.startsWith(s + "|"))) chip.title = "已单独恢复，点击重新屏蔽";
    chip.onclick = () => {
      if (explicit) { toggleSource(s); return; }
      if (hiddenSrcCats.length) {
        if (allRestored && !singles.length) {
          state.restoredSources = state.restoredSources.filter(k => !k.startsWith(s + "|"));
        } else {
          for (const c of hiddenSrcCats) {
            const k = srcRestoreKey(s, c);
            if (state.restoredSources.indexOf(k) === -1) state.restoredSources.push(k);
          }
          for (const a of singles) {
            const k = actKey(a);
            state.hidden = state.hidden.filter(x => x !== k);
            state.restoredItems = state.restoredItems.filter(x => x !== k);
          }
        }
        saveState(); renderSchedule(); renderFocus(); renderMine();
        return;
      }
      if (singles.length) {
        for (const a of singles) {
          const k = actKey(a);
          state.hidden = state.hidden.filter(x => x !== k);
          state.restoredItems = state.restoredItems.filter(x => x !== k);
        }
        saveState(); renderSchedule(); renderFocus(); renderMine();
        return;
      }
      toggleSource(s);
    };
    srcBox.appendChild(chip);
  }
  const hl = $("hiddenList"); hl.textContent = "";
  const hiddenActs = DATA.activities.filter(a => isSingleHidden(a));
  if (!hiddenActs.length) hl.appendChild(el("div", "empty", "无"));
  for (const a of hiddenActs) {
    const row = el("div", "hrow");
    const info = el("div", "hinfo");
    info.appendChild(el("div", "htitle", a.title));
    info.appendChild(el("div", "hmeta", (a.source || "") + (a.deadline ? " · " + a.deadline : "")));
    row.appendChild(info);
    const btn = el("button", "tiny", "恢复");
    btn.onclick = () => { restoreActivity(actKey(a)); renderMine(); };
    row.appendChild(btn);
    hl.appendChild(row);
  }
  $("restoreAll").style.display = (hiddenActs.length || state.hiddenCats.length || state.hiddenSources.length || state.restoredSources.length || state.restoredItems.length) ? "" : "none";
  $("storageWarn").style.display = storageOK ? "none" : "";
  $("catList").style.display = catOpen ? "" : "none";
  $("srcList").style.display = srcOpen ? "" : "none";
  $("catSummary").textContent = state.hiddenCats.length ? state.hiddenCats.length + " 项已屏蔽" : "";
  $("srcSummary").textContent = state.hiddenSources.length ? state.hiddenSources.length + " 个已屏蔽" : "";
  $("catArrow").textContent = catOpen ? "▾" : "▸";
  $("srcArrow").textContent = srcOpen ? "▾" : "▸";
}
function renderArticles() {
  const q = ($("artQ").value || "").trim().toLowerCase();
  const list = DATA.articles.filter(a => !q || (a.title || "").toLowerCase().indexOf(q) !== -1);
  const box = $("artList"); box.textContent = "";
  for (const a of list) {
    const row = el("a", "artrow");
    row.href = a.url; row.target = "_blank"; row.rel = "noopener";
    if (a.cover) {
      const img = el("img"); img.src = a.cover; img.loading = "lazy"; img.alt = "";
      img.onerror = () => img.remove();
      row.appendChild(img);
    }
    const info = el("div", "ainfo");
    info.appendChild(el("div", "at", a.title));
    info.appendChild(el("div", "am", (a.mp || "") + (a.date ? " · " + a.date : "")));
    row.appendChild(info);
    box.appendChild(row);
  }
  if (!list.length) box.appendChild(el("div", "empty", "无"));
}
function renderNotices() {
  const cats = Array.from(new Set(DATA.notices.map(n => n.category || "通知")));
  const catBox = $("noticeCats"); catBox.textContent = "";
  const allChip = el("button", "catchip" + (noticeCat === "" ? " on" : ""));
  allChip.appendChild(el("span", "", "全部 " + DATA.notices.length));
  allChip.onclick = () => { noticeCat = ""; renderNotices(); };
  catBox.appendChild(allChip);
  for (const c of cats) {
    const count = DATA.notices.filter(n => (n.category || "通知") === c).length;
    const chip = el("button", "catchip" + (noticeCat === c ? " on" : ""));
    chip.appendChild(el("span", "", c + " " + count));
    chip.onclick = () => { noticeCat = c; renderNotices(); };
    catBox.appendChild(chip);
  }
  const q = ($("noticeQ").value || "").trim().toLowerCase();
  const list = DATA.notices.filter(n =>
    (!noticeCat || (n.category || "通知") === noticeCat) &&
    (!q || (n.title || "").toLowerCase().indexOf(q) !== -1));
  const box = $("noticeList"); box.textContent = "";
  if (!list.length) { box.appendChild(el("div", "empty", "无")); return; }
  for (const n of list) {
    const row = el("a", "nrow");
    row.href = n.url; row.target = "_blank"; row.rel = "noopener";
    row.appendChild(el("div", "nt", n.title));
    row.appendChild(el("div", "nm", [n.date, n.source].filter(Boolean).join(" · ")));
    box.appendChild(row);
  }
}
function renderSchedule() { renderFocus(); renderLong(); renderMonth(); renderDetail(); }
function rerender() {
  if (viewTab === "schedule") renderSchedule();
  else if (viewTab === "notices") renderNotices();
  else { renderMine(); renderArticles(); }
}

/* ---------- 添加/编辑 ---------- */
function setImpSeg(v) { document.querySelectorAll("#fImp button").forEach(b => b.classList.toggle("on", b.dataset.v === v)); }
function getImpSeg() { const b = document.querySelector("#fImp button.on"); return b ? b.dataset.v : "mid"; }
function renderPicker() {
  const first = parseISO(pickMonth);
  $("pickLabel").textContent = first.getFullYear() + "年" + (first.getMonth() + 1) + "月";
  const grid = $("pickGrid"); grid.textContent = "";
  const start = parseISO(gridStart(pickMonth));
  const today = todayStr();
  for (let i = 0; i < 42; i++) {
    const d = new Date(start.getFullYear(), start.getMonth(), start.getDate() + i);
    const iso = ymd(d);
    const cls = "pcell" + (d.getMonth() !== first.getMonth() ? " other" : "") + (iso === today ? " today" : "") + (pickedDates.indexOf(iso) !== -1 ? " sel" : "");
    const cell = el("button", cls);
    cell.appendChild(el("span", "", String(d.getDate())));
    cell.onclick = () => {
      if (editingTodoId) {
        pickedDates = [iso];
      } else {
        const idx = pickedDates.indexOf(iso);
        if (idx === -1) pickedDates.push(iso); else if (pickedDates.length > 1) pickedDates.splice(idx, 1);
        pickedDates.sort();
      }
      renderPicker();
    };
    grid.appendChild(cell);
  }
  const chips = $("pickChips"); chips.textContent = "";
  if (!editingTodoId) {
    for (const iso of pickedDates) {
      const chip = el("span", "chip", monthDayShort(iso));
      const x = el("button", "chipx", "×");
      x.onclick = (e) => {
        e.stopPropagation();
        if (pickedDates.length <= 1) return;
        pickedDates = pickedDates.filter(v => v !== iso);
        renderPicker();
      };
      chip.appendChild(x); chips.appendChild(chip);
    }
  }
}
function openSheet(todoId) {
  editingTodoId = todoId || null;
  const t = todoId ? state.todos.find(x => x.id === todoId) : null;
  $("sheetTitle").textContent = t ? "编辑待办" : "添加待办";
  $("fTitle").value = t ? t.title : "";
  $("fNote").value = t ? (t.note || "") : "";
  $("fTime").value = t ? (t.time || "") : "";
  $("fDeadline").value = t ? (t.deadline || "") : "";
  setImpSeg(t ? (t.importance || "mid") : "mid");
  $("fDelete").style.display = t ? "" : "none";
  pickedDates = t ? [t.date] : [selectedDate || todayStr()];
  pickMonth = firstOfMonth(pickedDates[0]);
  renderPicker();
  $("sheetMask").style.display = "flex";
  setTimeout(() => { try { $("fTitle").focus(); } catch (e) {} }, 60);
}
function closeSheet() { $("sheetMask").style.display = "none"; editingTodoId = null; }
function setGImp(v) { document.querySelectorAll("#gImp button").forEach(b => b.classList.toggle("on", b.dataset.v === v)); }
function getGImp() { const b = document.querySelector("#gImp button.on"); return b ? b.dataset.v : "mid"; }
function openLongSheet(id) {
  editingLongId = id || null;
  const g = id ? (state.longs || []).find(x => x.id === id) : null;
  $("longSheetTitle").textContent = g ? "编辑长期事项" : "添加长期事项";
  $("gTitle").value = g ? g.title : "";
  $("gNote").value = g ? (g.note || "") : "";
  setGImp(g ? (g.importance || "mid") : "mid");
  const prog = g ? (Number(g.progress) || 0) : 0;
  $("gProgress").value = prog;
  $("gProgressVal").textContent = prog + "%";
  $("gDeadline").value = g ? (g.deadline || "") : "";
  editingLongMilestones = g && Array.isArray(g.milestones) ? JSON.parse(JSON.stringify(g.milestones)) : [];
  renderMilestoneRows();
  $("gDelete").style.display = g ? "" : "none";
  $("longMask").style.display = "flex";
  setTimeout(() => { try { $("gTitle").focus(); } catch (e) {} }, 60);
}
function closeLongSheet() { $("longMask").style.display = "none"; editingLongId = null; editingLongMilestones = []; }
const COLOR_SWATCHES = ["#2f6fb3", "#cf4a5a", "#d98e2b", "#2f8f6b", "#0e8a8a", "#7c3aed",
  "#b0457f", "#6b5bd2", "#8a6f3f", "#7a8a80", "#3b82c4", "#25857a"];
function renderColorSwatches() {
  const box = $("colorSwatches"); box.textContent = "";
  const cur = ((state.colors || {})[editingColorKey] || SOURCE_BLUE).toLowerCase();
  for (const c of COLOR_SWATCHES) {
    const b = el("button", "swatch" + (c.toLowerCase() === cur ? " on" : ""));
    b.type = "button"; b.style.background = c;
    b.onclick = () => {
      state.colors[editingColorKey] = c;
      saveState(); closeColorSheet(); renderSchedule(); renderFocus();
    };
    box.appendChild(b);
  }
}
function openColorSheet(key) {
  editingColorKey = key;
  renderColorSwatches();
  $("colorMask").style.display = "flex";
}
function closeColorSheet() { $("colorMask").style.display = "none"; editingColorKey = null; }
let impTarget = null;
function renderImpOptions() {
  const box = $("impOptions"); box.textContent = "";
  let cur = "";
  if (impTarget.kind === "activity") cur = markOf(impTarget.id) || "";
  else if (impTarget.kind === "todo") {
    const t = state.todos.find(x => x.id === impTarget.id);
    cur = t ? (t.importance || "mid") : "";
  } else {
    const g = (state.longs || []).find(x => x.id === impTarget.id);
    cur = g ? (g.importance || "mid") : "";
  }
  const options = impTarget.kind === "activity" ? ["", "low", "mid", "high", "special"] : ["low", "mid", "high", "special"];
  const labels = { "": "无", low: "低", mid: "中", high: "高", special: "特殊" };
  for (const v of options) {
    const b = el("button", (cur || "") === v ? ("on " + v) : v, labels[v]);
    b.type = "button";
    b.onclick = () => applyImp(v);
    box.appendChild(b);
  }
}
function applyImp(v) {
  if (!impTarget) return;
  if (impTarget.kind === "activity") {
    setMark(impTarget.id, v);
  } else if (impTarget.kind === "todo") {
    const t = state.todos.find(x => x.id === impTarget.id);
    if (t) t.importance = v || "mid";
    saveState();
  } else {
    const g = (state.longs || []).find(x => x.id === impTarget.id);
    if (g) g.importance = v || "mid";
    saveState();
  }
  closeImpSheet(); renderSchedule(); renderFocus();
}
function openImpSheet(kind, id) {
  impTarget = { kind: kind, id: id };
  renderImpOptions();
  $("impMask").style.display = "flex";
}
function closeImpSheet() { $("impMask").style.display = "none"; impTarget = null; }
function renderMilestoneRows() {
  const box = $("gMilestoneRows"); box.textContent = "";
  if (!editingLongMilestones.length) { box.appendChild(el("div", "empty", "无")); return; }
  editingLongMilestones.forEach((m, idx) => {
    const row = el("div", "mrow");
    const d = el("input"); d.type = "date"; d.value = m.date || "";
    d.oninput = () => { m.date = d.value; };
    const n = el("input"); n.type = "text"; n.placeholder = "备注"; n.value = m.note || "";
    n.oninput = () => { m.note = n.value; };
    const cl = el("label", "mchk");
    const cb = el("input"); cb.type = "checkbox"; cb.checked = m.remind !== false;
    cb.onchange = () => { m.remind = cb.checked; };
    cl.appendChild(cb); cl.appendChild(el("span", "", "提醒"));
    const dl = el("label", "mchk");
    const dc = el("input"); dc.type = "checkbox"; dc.checked = !!m.done;
    dc.onchange = () => { m.done = dc.checked; };
    dl.appendChild(dc); dl.appendChild(el("span", "", "完成"));
    const x = el("button", "mini-x", "×"); x.type = "button";
    x.onclick = () => { editingLongMilestones.splice(idx, 1); renderMilestoneRows(); };
    row.appendChild(d); row.appendChild(n); row.appendChild(cl); row.appendChild(dl); row.appendChild(x);
    box.appendChild(row);
  });
}

/* ---------- 提示条 ---------- */
let toastTimer = null, undoFn = null;
function showToast(text, undo) {
  $("toastText").textContent = text;
  undoFn = undo || null;
  $("toastUndo").style.display = undo ? "" : "none";
  $("toast").style.display = "flex";
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { $("toast").style.display = "none"; undoFn = null; }, 5000);
}

/* ---------- 事件 ---------- */
$("todayBtn").onclick = () => { selectedDate = todayStr(); monthAnchor = firstOfMonth(selectedDate); detailTab = "day"; focusOpen = false; renderSchedule(); };
$("refreshBtn").onclick = () => {
  const u = new URL(location.href);
  u.searchParams.set("v", String(Date.now()));
  location.href = u.href;
};
function checkDayRollover() {
  const now = todayStr();
  if (now === renderedDay) return;
  renderedDay = now;
  selectedDate = now;
  monthAnchor = firstOfMonth(now);
  detailTab = "day";
  focusOpen = false;
  if (viewTab === "schedule") renderSchedule();
}
setInterval(checkDayRollover, 30000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) checkDayRollover(); });
window.addEventListener("focus", checkDayRollover);
$("prevMonth").onclick = () => shiftMonth(-1);
$("nextMonth").onclick = () => shiftMonth(1);
document.querySelectorAll(".dtab").forEach(b => { b.onclick = () => { detailTab = b.dataset.tab; renderDetail(); }; });
$("fab").onclick = () => openSheet(null);
$("fCancel").onclick = closeSheet;
$("sheetClose").onclick = closeSheet;
$("sheetMask").onclick = (e) => { if (e.target === $("sheetMask")) closeSheet(); };
document.querySelectorAll("#fImp button").forEach(b => { b.onclick = () => setImpSeg(b.dataset.v); });
$("pickPrev").onclick = () => { const d = parseISO(pickMonth); d.setDate(1); d.setMonth(d.getMonth() - 1); pickMonth = ymd(d); renderPicker(); };
$("pickNext").onclick = () => { const d = parseISO(pickMonth); d.setDate(1); d.setMonth(d.getMonth() + 1); pickMonth = ymd(d); renderPicker(); };
document.querySelectorAll(".bottom-nav button").forEach(btn => {
  btn.onclick = () => {
    viewTab = btn.dataset.view;
    if (viewTab === "mine") { catOpen = false; srcOpen = false; }
    document.querySelectorAll(".bottom-nav button").forEach(b => b.classList.toggle("on", b === btn));
    $("view-schedule").style.display = viewTab === "schedule" ? "" : "none";
    $("view-notices").style.display = viewTab === "notices" ? "" : "none";
    $("view-mine").style.display = viewTab === "mine" ? "" : "none";
    $("focus").style.display = "none";
    $("longBox").style.display = viewTab === "schedule" ? "" : "none";
    $("todayBtn").style.display = viewTab === "schedule" ? "" : "none";
    $("fab").style.display = viewTab === "schedule" ? "" : "none";
    window.scrollTo(0, 0);
    rerender();
  };
});
$("fSave").onclick = () => {
  const title = $("fTitle").value.trim();
  if (!title) { $("fTitle").focus(); return; }
  const time = $("fTime").value || "";
  const note = $("fNote").value.trim();
  const deadline = $("fDeadline").value || "";
  const importance = getImpSeg();
  const dates = pickedDates.length ? pickedDates.slice() : [selectedDate];
  dates.sort();
  if (editingTodoId) {
    const t = state.todos.find(x => x.id === editingTodoId);
    if (t) { t.title = title; t.note = note; t.time = time; t.deadline = deadline; t.importance = importance; t.date = dates[0]; }
  } else {
    for (const date of dates) {
      state.todos.push({
        id: "t" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6),
        title: title, note: note, date: date, time: time, deadline: deadline, importance: importance,
        done: false, created_at: new Date().toISOString()
      });
    }
  }
  saveState(); closeSheet();
  selectedDate = dates[0]; monthAnchor = firstOfMonth(dates[0]); detailTab = "day";
  renderSchedule();
};
$("fDelete").onclick = () => {
  if (!editingTodoId) return;
  state.todos = state.todos.filter(x => x.id !== editingTodoId);
  saveState(); closeSheet(); renderSchedule(); renderFocus();
};
$("toastUndo").onclick = () => {
  if (!undoFn) return;
  const fn = undoFn; undoFn = null;
  $("toast").style.display = "none"; clearTimeout(toastTimer); fn();
};
$("restoreAll").onclick = () => { state.hidden = []; state.restoredItems = []; state.hiddenCats = []; state.hiddenSources = []; state.restoredSources = []; saveState(); renderSchedule(); renderFocus(); renderMine(); };
$("exportBtn").onclick = () => {
  const payload = { version: 1, exported_at: new Date().toISOString(), todos: state.todos, longs: state.longs, marks: state.marks, colors: state.colors, hidden: state.hidden, restoredItems: state.restoredItems, hiddenCats: state.hiddenCats, hiddenSources: state.hiddenSources, restoredSources: state.restoredSources };
  const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob); a.download = "tju-calendar-backup.json";
  document.body.appendChild(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  showToast("已导出");
};
$("importBtn").onclick = () => $("importFile").click();
$("importFile").onchange = (e) => {
  const f = e.target.files[0]; if (!f) return;
  const reader = new FileReader();
  reader.onload = () => {
    try {
      const s = JSON.parse(reader.result);
      state = {
        todos: Array.isArray(s.todos) ? s.todos.filter(t => t && t.id && t.title && t.date)
          .map(t => Object.assign({ deadline: "" }, t)) : [],
        longs: Array.isArray(s.longs) ? s.longs.filter(g => g && g.id && g.title).map(normLong) : [],
        marks: (s.marks && typeof s.marks === "object") ? s.marks : {},
        colors: (s.colors && typeof s.colors === "object") ? s.colors : {},
        hidden: Array.isArray(s.hidden) ? s.hidden : [],
        hiddenCats: Array.isArray(s.hiddenCats) ? s.hiddenCats : [],
        hiddenSources: Array.isArray(s.hiddenSources) ? s.hiddenSources : [],
        restoredItems: Array.isArray(s.restoredItems) ? s.restoredItems : [],
        restoredSources: Array.isArray(s.restoredSources)
          ? s.restoredSources.filter(k => typeof k === "string" && k.indexOf("|") !== -1) : []
      };
      saveState(); renderSchedule(); renderFocus(); renderMine(); renderArticles();
      showToast("已导入");
    } catch (err) { showToast("导入失败"); }
    e.target.value = "";
  };
  reader.readAsText(f);
};
$("artQ").addEventListener("input", renderArticles);
$("noticeQ").addEventListener("input", renderNotices);
$("catFold").onclick = () => { catOpen = !catOpen; renderMine(); };
$("srcFold").onclick = () => { srcOpen = !srcOpen; renderMine(); };
$("longToggle").onclick = () => { longOpen = !longOpen; renderLong(); };
$("longAdd").onclick = (e) => { e.stopPropagation(); openLongSheet(null); };
$("longClose").onclick = closeLongSheet;
$("gCancel").onclick = closeLongSheet;
$("longMask").onclick = (e) => { if (e.target === $("longMask")) closeLongSheet(); };
$("colorMask").onclick = (e) => { if (e.target === $("colorMask")) closeColorSheet(); };
$("colorClose").onclick = closeColorSheet;
$("impMask").onclick = (e) => { if (e.target === $("impMask")) closeImpSheet(); };
$("impClose").onclick = closeImpSheet;
$("colorReset").onclick = () => {
  if (editingColorKey && state.colors) delete state.colors[editingColorKey];
  saveState(); closeColorSheet(); renderSchedule(); renderFocus();
};
document.querySelectorAll("#gImp button").forEach(b => { b.onclick = () => setGImp(b.dataset.v); });
$("gProgress").addEventListener("input", () => { $("gProgressVal").textContent = $("gProgress").value + "%"; });
$("gAddMilestone").onclick = () => {
  editingLongMilestones.push({
    id: "m" + Date.now().toString(36) + Math.random().toString(36).slice(2, 5),
    date: "", note: "", remind: true, done: false
  });
  renderMilestoneRows();
};
$("gCalcProgress").onclick = () => {
  const dated = editingLongMilestones.filter(m => m.date);
  const done = dated.filter(m => m.done).length;
  const pct = dated.length ? Math.round(done * 100 / dated.length) : 0;
  $("gProgress").value = pct;
  $("gProgressVal").textContent = pct + "%";
};
$("gSave").onclick = () => {
  const title = $("gTitle").value.trim();
  if (!title) { $("gTitle").focus(); return; }
  const badMs = editingLongMilestones.findIndex(m => !m.date && ((m.note || "").trim() || m.done));
  if (badMs !== -1) {
    const inputs = document.querySelectorAll("#gMilestoneRows input[type=date]");
    if (inputs[badMs]) inputs[badMs].focus();
    showToast("节点需要日期");
    return;
  }
  const note = $("gNote").value.trim();
  const importance = getGImp();
  const progress = Math.max(0, Math.min(100, parseInt($("gProgress").value, 10) || 0));
  const deadline = $("gDeadline").value || "";
  const milestones = editingLongMilestones.filter(m => m.date).map(m => ({
    id: m.id || ("m" + Date.now().toString(36) + Math.random().toString(36).slice(2, 5)),
    date: m.date, note: (m.note || "").trim(), remind: m.remind !== false, done: !!m.done
  }));
  if (editingLongId) {
    const g = (state.longs || []).find(x => x.id === editingLongId);
    if (g) {
      g.title = title; g.note = note; g.importance = importance;
      g.progress = progress; g.deadline = deadline; g.milestones = milestones;
    }
  } else {
    state.longs.push({
      id: "g" + Date.now().toString(36) + Math.random().toString(36).slice(2, 6),
      title: title, note: note, importance: importance, progress: progress,
      deadline: deadline, milestones: milestones, done: false, created_at: new Date().toISOString()
    });
  }
  saveState(); closeLongSheet(); longOpen = true;
  renderSchedule(); renderFocus();
};
$("gDelete").onclick = () => {
  if (!editingLongId) return;
  state.longs = (state.longs || []).filter(x => x.id !== editingLongId);
  saveState(); closeLongSheet(); renderSchedule(); renderFocus();
};

/* 月历左右滑动换月 */
(function monthSwipe() {
  const node = $("monthGrid"); let sx = 0, sy = 0;
  node.addEventListener("touchstart", (e) => { if (e.touches.length === 1) { sx = e.touches[0].clientX; sy = e.touches[0].clientY; } }, { passive: true });
  node.addEventListener("touchend", (e) => {
    const t = e.changedTouches[0];
    const dx = t.clientX - sx, dy = t.clientY - sy;
    if (Math.abs(dx) > 55 && Math.abs(dx) > Math.abs(dy)) {
      if (dx < 0) shiftMonth(1); else shiftMonth(-1);
    }
  }, { passive: true });
})();

/* ---------- 密码验证 ---------- */
const LOCK_PASSWORD = "1895";
const LOCK_KEY = "tju-unlocked";
function unlockPage() {
  try { sessionStorage.setItem(LOCK_KEY, "1"); } catch (e) {}
  document.body.classList.remove("locked");
}
function tryUnlock() {
  const v = $("lockInput").value.trim();
  if (v === LOCK_PASSWORD) { $("lockError").textContent = ""; unlockPage(); }
  else { $("lockError").textContent = "密码错误"; $("lockInput").value = ""; $("lockInput").focus(); }
}
$("lockBtn").onclick = tryUnlock;
$("lockInput").addEventListener("keydown", (e) => { if (e.key === "Enter") tryUnlock(); });
try { if (sessionStorage.getItem(LOCK_KEY) === "1") unlockPage(); } catch (e) {}

/* ---------- 启动 ---------- */
try { localStorage.setItem("__tju_t", "1"); localStorage.removeItem("__tju_t"); } catch (e) { storageOK = false; }
renderSchedule();
if (!storageOK) $("storageWarn").style.display = "";
if (DATA.warnings && DATA.warnings.length) {
  $("warnBar").textContent = "数据不完整：" + DATA.warnings.join("、");
  $("warnBar").style.display = "";
}
</script>
</body></html>
"""


def render_page(activities, articles, generated, notices=None, sources=None, warnings=None):
    def _cover(c):
        c = c or ""
        return (SITE_URL + c) if c.startswith("/") else c

    data = {
        "generated_at": generated,
        "activities": [dict(a, cover=_cover(a.get("cover"))) for a in activities],
        "articles": [{"title": a.get("title") or "", "url": a.get("url") or "",
                      "mp": a.get("mp") or "", "date": a.get("date") or "",
                      "cover": _cover(a.get("cover"))}
                     for a in articles],
        "notices": notices or [],
        "sources": sources or [],
        "warnings": warnings or [],
    }
    blob = json.dumps(data, ensure_ascii=False).replace("</", "<\\/")
    page = PAGE_TEMPLATE.replace("__GENERATED__", generated).replace("__SITE__", SITE_URL)
    return page.replace("__DATA__", blob)


def main():
    out_path = sys.argv[1] if len(sys.argv) > 1 else "brief.html"
    try:
        feed_items, articles, events, notices, sources, warnings = fetch_data()
    except Exception as exc:
        print("[ERROR] 抓取失败，保留原有输出: %s" % exc)
        return 1
    if warnings:
        print("[ERROR] 数据不完整，放弃本次生成并保留原有输出: %s" % "；".join(warnings))
        return 1
    covers = {a["url"]: a.get("cover", "") for a in articles if a.get("url")}
    activities = build_activities(feed_items, events, covers)
    generated = datetime.datetime.now(CST).strftime("%Y-%m-%d %H:%M")
    html_text = render_page(activities, articles, generated, notices, sources, warnings)
    tmp = out_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(html_text)
    os.replace(tmp, out_path)
    print("[OK] %s：活动 %d 条，推文 %d 条，通知 %d 条，公众号 %d 个"
          % (out_path, len(activities), len(articles), len(notices), len(sources)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
