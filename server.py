"""Веб-чат, webhook WhatsApp Cloud API и панель оператора. Только стандартная библиотека."""
import json, os, html, hmac, hashlib, uuid, base64, urllib.request
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
from threading import Lock
import bot

LOCK, SEEN = Lock(), set()
E = os.environ.get

def send_whatsapp(to, text):
    req = urllib.request.Request(f"https://graph.facebook.com/{E('WA_API_VERSION','v23.0')}/{E('WA_PHONE_ID')}/messages",
        data=json.dumps({"messaging_product":"whatsapp","to":to,"type":"text","text":{"body":text}}).encode(),
        headers={"Authorization":f"Bearer {E('WA_TOKEN')}","Content-Type":"application/json"})
    try:
        urllib.request.urlopen(req, timeout=15)
        print("WhatsApp: ответ отправлен на ..." + to[-4:], flush=True)
    except Exception as e:
        detail = e.read().decode(errors="replace") if hasattr(e, "read") else ""
        print("WhatsApp error:", e, detail, flush=True)
        # тестовые номера Meta: для +7 список получателей бывает в формате 78XXXXXXXXXX
        if "131030" in detail and len(to) == 11 and to.startswith("77"):
            send_whatsapp("78" + to[1:], text)

def send_vonage(to, text):
    auth = base64.b64encode(f"{E('VONAGE_API_KEY')}:{E('VONAGE_API_SECRET')}".encode()).decode()
    req = urllib.request.Request("https://messages-sandbox.nexmo.com/v1/messages",
        data=json.dumps({"from":E("VONAGE_FROM","14157386102"),"to":to,"channel":"whatsapp",
                         "message_type":"text","text":text}).encode(),
        headers={"Authorization":"Basic "+auth,"Content-Type":"application/json","Accept":"application/json"})
    try:
        urllib.request.urlopen(req, timeout=15)
        print("Vonage: ответ отправлен", flush=True)
    except Exception as e:
        print("Vonage error:", e, e.read().decode(errors="replace") if hasattr(e, "read") else "", flush=True)

def answer(user, text):
    with LOCK:
        before = len(bot.ORDERS)
        out = bot.reply(user, text[:500])
        new = bot.ORDERS[before:]
    if new and E("OPERATOR_PHONE"):
        send_whatsapp(E("OPERATOR_PHONE"), f"Новый заказ №{new[0]['num']}\n{new[0]['text']}\n{new[0]['diet']}")
    return out

class H(BaseHTTPRequestHandler):
    def out(self, body, code=200, ctype="text/html"):
        b = body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Content-Length", str(len(b)))
        self.end_headers(); self.wfile.write(b)

    def do_HEAD(self):
        self.send_response(200)
        self.end_headers()

    def do_GET(self):
        u = urlparse(self.path); q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/": return self.out(open(os.path.join(os.path.dirname(__file__), "chat.html"), encoding="utf-8").read())
        if u.path == "/webhook":
            ok = E("WA_VERIFY_TOKEN") and q.get("hub.verify_token") == E("WA_VERIFY_TOKEN")
            return self.out(q.get("hub.challenge", "") if ok else "forbidden", 200 if ok else 403, "text/plain")
        if u.path == "/operator":
            if q.get("key") != E("OPERATOR_KEY", "demo"): return self.out("forbidden", 403)
            orders = "".join(f"<pre>№{o['num']}\n{html.escape(o['text'])}\n{html.escape(o['diet'])}</pre>" for o in bot.ORDERS)
            missed = "".join(f"<li>{html.escape(m)}</li>" for m in bot.MISSED)
            return self.out(f"<meta charset=utf-8><h2>Заказы</h2>{orders or 'Пока нет'}<h2>Искали, но не нашли</h2><ul>{missed}</ul>")
        self.out("not found", 404)

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > 100_000: return self.out("too large", 413)
        raw = self.rfile.read(n)
        try: data = json.loads(raw)
        except ValueError: return self.out("bad json", 400)
        if self.path == "/chat":
            user = "web-" + str(data.get("user") or uuid.uuid4())[:40]
            return self.out(json.dumps({"reply": answer(user, str(data.get("text", "")))}, ensure_ascii=False), ctype="application/json")
        u = urlparse(self.path)
        if u.path == "/vonage":
            if not E("VONAGE_WEBHOOK_KEY") or parse_qs(u.query).get("key", [""])[0] != E("VONAGE_WEBHOOK_KEY"):
                return self.out("forbidden", 403)
            self.out("ok")
            mid = data.get("message_uuid")
            if "status" in data or not data.get("from") or mid in SEEN: return
            SEEN.add(mid)
            sender = str(data["from"])
            send_vonage(sender, answer(sender, data["text"]) if data.get("text") else "Пока понимаю только текст.")
            return
        if self.path == "/webhook":
            if E("WA_APP_SECRET"):
                sig = "sha256=" + hmac.new(E("WA_APP_SECRET").encode(), raw, hashlib.sha256).hexdigest()
                if not hmac.compare_digest(sig, self.headers.get("X-Hub-Signature-256", "")): return self.out("forbidden", 403)
            self.out("ok")
            for entry in data.get("entry", []):
                for ch in entry.get("changes", []):
                    for st in ch.get("value", {}).get("statuses", []):
                        print("WhatsApp статус:", st.get("status"), st.get("errors", ""), flush=True)
                    for m in ch.get("value", {}).get("messages", []):
                        print("WhatsApp: входящее, тип", m.get("type"), flush=True)
                        if m.get("id") in SEEN: continue
                        SEEN.add(m.get("id"))
                        text = m.get("text", {}).get("body")
                        send_whatsapp(m["from"], answer(m["from"], text) if text else "Пока понимаю только текст.")
            return
        self.out("not found", 404)

if __name__ == "__main__":
    port = int(E("PORT", "8000"))
    print(f"http://localhost:{port}")
    ThreadingHTTPServer(("0.0.0.0", port), H).serve_forever()
