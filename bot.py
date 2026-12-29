"""Логика бота. Все блюда, цены и рестораны берутся только из menu.json."""
import json, re, os
import llm
from datetime import datetime, timedelta, timezone

DB = json.load(open(os.path.join(os.path.dirname(__file__), "menu.json"), encoding="utf-8"))
MENU = DB["menu"]
REST = {r["name"]: r for r in DB["restaurants"]}
TZ = timezone(timedelta(hours=5))
SESSIONS, ORDERS, MISSED = {}, [], []
LOG = os.path.join(os.path.dirname(__file__), "orders.jsonl")
if os.path.exists(LOG):
    ORDERS = [json.loads(x) for x in open(LOG, encoding="utf-8")]
NOW = lambda: datetime.now(TZ)

def norm(s):
    return s.lower().translate(str.maketrans("әғқңөұүіһё", "агкноууихе"))

def has(t, *roots):
    return any(re.search(r"(?<!\w)" + r, t) for r in roots)

LABEL = {"пицц":"пицца","ананас":"блюдо с ананасами","донер":"донер","стейк":"стейк"}
MAINS = {"Донер Кебаб","Дурум","Бургер","Пицца/Пиде","Воккер","Пицца","Чикен","Ролл/Бургер","Роллы",
         "Паста и Азия","Азия","Основные блюда","Горячие блюда","Лагманы","Мангал","Блюда на мангале",
         "Блюда из печи","Турецкая кухня","Паста","Бургеры и сэндвичи"}

# кухня -> (корни слов, рестораны по приоритету, объяснение)
CUISINES = [
 (("азиат","паназиат","вок(?!\\w)","рамен","ролл","суши","азия"), ["Wok Point","Afsona Family"], "азиатская кухня"),
 (("казах","казак","бешбармак","куырдак","улттык","шубат"), ["Sarqyt","Afsona Family","AFSONA"], "казахские блюда"),
 (("узбек","озбек","плов","палау","лагман","манты"), ["AFSONA","Afsona Family"], "узбекская кухня"),
 (("турец","турик","донер","дурум","пиде"), ["Taksim Fast Food","Sarqyt"], "турецкая кухня"),
 (("фастфуд","бургер","курочк","шницел","наггетс"), ["Friday","Taksim Fast Food"], "халал-фастфуд"),
 (("завтрак","танги","выпечк"), ["NAN Cakes&Bakes","Traveler's Coffee"], "завтраки и выпечка"),
 (("кофе","десерт","тате","сладк"), ["Traveler's Coffee","NAN Cakes&Bakes"], "кофе и десерты"),
 (("пицц",), ["Wok Point","Taksim Fast Food","NAN Cakes&Bakes","AFSONA"], "здесь есть пицца"),
 (("семейн","детск","балалар","балага","ребен"), ["Afsona Family","NAN Cakes&Bakes","AFSONA"], "есть детское меню"),
]
NAMES = [("afsona family","Afsona Family"),("афсона фэмили","Afsona Family"),("afsona","AFSONA"),("афсона","AFSONA"),
 ("sarqyt","Sarqyt"),("саркыт","Sarqyt"),("wok point","Wok Point"),("вок поинт","Wok Point"),("taksim","Taksim Fast Food"),
 ("таксим","Taksim Fast Food"),("friday","Friday"),("фрайдей","Friday"),("traveler","Traveler's Coffee"),("тревел","Traveler's Coffee"),
 ("nan ","NAN Cakes&Bakes"),("нан кейк","NAN Cakes&Bakes")]
NUMS = {"один":1,"одного":1,"двоих":2,"двое":2,"двух":2,"вдвоем":2,"еки":2,"екы":2,"екеу":2,"трое":3,"троих":3,"уш":3,"ушеу":3,
        "четверо":4,"четверых":4,"торт адам":4,"пятеро":5,"пятерых":5,"бес адам":5,"шестеро":6,"алты":6}

def parse(text):
    t = norm(text) + " "
    p = {}
    m = re.search(r"(\d+)\s*(?:-?х\s*)?(?:адам|чел|перс|кисиг?)|нас\s+(\d+)|на\s+(\d+)(?![\d:.]|\s*\d|\s*(?:тг|тенге|₸|мин|час))|(?:накорми|биз)\s+(\d+)", t)
    if m: p["people"] = int(next(g for g in m.groups() if g))
    else:
        for w, n in NUMS.items():
            if re.search(rf"(?<!\w){w}(?!\w)", t): p["people"] = n
    m = re.search(r"(?:до|на|бюджет\w*)\s+(\d[\d ]{2,6})(?!\d|:)", t) or re.search(r"(\d[\d ]{2,6})\s*(?:₸|тг|тенге|тнг)", t) or re.search(r"(\d[\d ]{2,6})\s*дейин", t)
    if m: p["budget"] = int(m.group(1).replace(" ", ""))
    m = re.search(r"(\d+)\s*(?:мын|тыс|к(?!\w))", t)
    if m: p["budget"] = int(m.group(1)) * 1000
    if has(t,"не остр","неостр","без остр","ащы емес","ащысыз","острое емес"): p["spicy"] = False
    elif has(t,"остр","ащы"): p["spicy"] = True
    for key, name in NAMES:
        if key in t: p["rest"] = name; break
    for i, (roots, *_ ) in enumerate(CUISINES):
        if has(t, *roots): p["cuisine"] = i; break
    return p

def minutes(s):
    h, m = map(int, s.split(":")); return h*60+m

def is_open(name, when):
    cur = when.hour*60 + when.minute
    for b in REST[name]["branches"]:
        a, z = minutes(b["opens"]), minutes(b["closes"])
        if z <= a: z += 1440
        if a <= cur < z or a <= cur+1440 < z: return True
    return False

def money(x): return f"{x:,}".replace(",", " ") + " ₸"
def line(i): return f"• {i['name']} — {money(i['price_kzt'])}"
def total(items): return sum(i["price_kzt"]*q for i, q in items)
def listing(items): return "\n".join(f"• {i['name']} ×{q} — {money(i['price_kzt']*q)}" for i, q in items)

def match(i, kw):
    if kw.startswith("паст"):
        return bool(re.search("паста|фетучини|равиол|лазань|спагетти", norm(i["name"])))
    return kw in norm(i["name"])

def build_set(name, people, budget, spicy, kw=None):
    pool = [i for i in MENU if i["restaurant"] == name and i["category"] in MAINS and i["price_kzt"] >= 1200
            and not (spicy is False and i["spiciness"] == "острое")]
    if kw:
        hit = [i for i in pool if match(i, kw)]
        pool = hit if kw.startswith("паст") else (hit or pool)
    if not pool: return None
    share = budget / people if budget else (10000 if kw else 5000)
    fit = sorted((i for i in pool if i["price_kzt"] <= share), key=lambda i: -i["price_kzt"])
    if not fit: return None
    chosen = {}
    for n in range(people):
        i = fit[n % min(3, len(fit))]
        chosen[i["id"]] = (i, chosen.get(i["id"], (i, 0))[1] + 1)
    return list(chosen.values())

def upsell(s):
    ids = {i["id"] for i, _ in s["cart"]}
    cats = ("напит","чай","лимонад","десерт","салат")
    pool = [i for i in MENU if i["restaurant"] == s["restaurant"] and i["id"] not in ids
            and any(c in i["category"].lower() for c in cats) and i["price_kzt"] >= 400]
    if not pool: return None
    main = norm(" ".join(i["name"] for i, _ in s["cart"]))
    want = ["чай"] if re.search("плов|бешбармак|лагман|манты", main) else ["айран","кола"] if "донер" in main or "дурум" in main else []
    good = [i for i in pool if any(w in norm(i["name"]) for w in want)] or pool
    if s.get("budget"):
        within = [i for i in good if total(s["cart"]) + i["price_kzt"] <= s["budget"]]
        good = within or good
    return min(good, key=lambda i: i["price_kzt"])

def offer(s):
    now = NOW()
    if s.get("rest"): cands, why = [s["rest"]], "как вы просили"
    elif s.get("cuisine") is not None: _, cands, why = CUISINES[s["cuisine"]]
    else: cands, why = list(REST), "подходит по бюджету"
    later = s.get("day") and s["day"] > now.date()
    opened = list(cands) if later else [r for r in cands if is_open(r, now + timedelta(minutes=60))]
    if not opened:
        s["state"] = "idle"
        return "К ближайшему возможному времени эти рестораны будут закрыты:\n" + "\n".join(
            f"• {r}: с {REST[r]['branches'][0]['opens']} до {REST[r]['branches'][0]['closes']}" for r in cands) + "\nМожно оформить предзаказ: напишите, например, «на завтра», и повторите пожелание."
    n, b = s["people"], s.get("budget")
    kw = s.get("kw") or ("бешбармак" if has(norm(s.get("query", "")), "казах", "казак", "улттык") else None)
    for r in opened:
        cart = build_set(r, n, b, s.get("spicy"), kw)
        if cart:
            s.update(restaurant=r, cart=cart, state="offer")
            note = ""
            if s.get("spicy") is False: note = "\nВсе блюда отмечены в меню как неострые, оператор подтвердит."
            warn = {i["spiciness_note"] for i, _ in cart if i["spiciness_note"]}
            if warn: note += "\nОбратите внимание: " + "; ".join(warn)
            return f"Советую {r}: {REST[r]['cuisine']}, {why}.\nНа {n} чел.:\n{listing(cart)}\nИтого {money(total(cart))}.{note}\nОформляем? (да / другой вариант)"
    cheap = min((i for i in MENU if i["restaurant"] in opened and i["category"] in MAINS and i["price_kzt"] >= 1200
                 and not (s.get("spicy") is False and i["spiciness"] == "острое")), key=lambda i: i["price_kzt"])
    s.update(restaurant=cheap["restaurant"], cart=[(cheap, n)], state="offer", budget=None)
    return (f"На {money(b)} накормить {n} чел. не получится. Самый недорогой вариант основного блюда в {cheap['restaurant']}:\n"
            f"{listing(s['cart'])}\nИтого {money(total(s['cart']))}. Оформляем?")

def asks_missing(s):
    if not s.get("people"):
        s["state"] = "people"; return "Здравствуйте! На сколько человек? И острое или не острое?"
    return offer(s)

def parse_time(t):
    now = NOW()
    m = re.search(r"через\s+(\d+)?\s*(час|мин)", t)
    if m: return now + timedelta(minutes=int(m.group(1) or 1) * (60 if m.group(2) == "час" else 1))
    if has(t, "как можно", "сейчас", "побыстр", "тезирек", "казир"): return now
    m = re.search(r"(?<!\d)([01]?\d|2[0-3])(?:[:. -](\d\d))?(?!\d)", t)
    if m and int(m.group(2) or 0) < 60:
        return now.replace(hour=int(m.group(1)), minute=int(m.group(2) or 0), second=0, microsecond=0)

MONTHS = ["янв","фев","мар","апр","мая","июн","июл","авг","сен","окт","ноя","дек"]
MAX_DAYS = 7
DATE_RE = (r"послезавтра|бурсигуни|завтра|ертен|сегодня|бугин|через\s+\d+\s+(?:дн|день)\w*|"
           r"(?<![\d:.])\d{1,2}\s+(?:" + "|".join(MONTHS) + r")\w*|(?<![\d:.])\d{1,2}\.(?:0[1-9]|1[0-2])(?!\d)(?:\.\d{4})?")

def parse_date(t):
    m = re.search(DATE_RE, t)
    if not m: return None
    w, today = m.group(), NOW().date()
    if w in ("послезавтра", "бурсигуни"): return today + timedelta(days=2)
    if w in ("завтра", "ертен"): return today + timedelta(days=1)
    if w in ("сегодня", "бугин"): return today
    if w.startswith("через"): return today + timedelta(days=min(int(re.search(r"\d+", w).group()), 999))
    day = int(re.match(r"\d+", w).group())
    month = int(w.split(".")[1]) if "." in w else next(n for n, x in enumerate(MONTHS, 1) if x in w)
    for year in (today.year, today.year + 1):
        try: d = today.replace(year=year, month=month, day=day)
        except ValueError: continue
        if d >= today: return d

def rests(s):
    return list(dict.fromkeys(i["restaurant"] for i, _ in s["cart"]))

STOP = {"хочу","заказать","закажи","мне","нам","еще","из","на","двоих","одного"}

def mixed(s, text, t, p):
    """Корзина из нескольких ресторанов. None, если гость об этом не просил."""
    later = s.get("day") and s["day"] > NOW().date()
    usable = lambda name: later or is_open(name, NOW() + timedelta(minutes=60))
    cart, lost = [], []
    if has(t, "разных рест", "разные рест", "нескольких рест", "эртурли", "ар турли"):
        n, budget = p.get("people") or s.get("people") or 2, p.get("budget")
        share = budget / n if budget else 5000
        for name in ("AFSONA","Wok Point","Taksim Fast Food","Friday","Sarqyt","Afsona Family","NAN Cakes&Bakes"):
            got = build_set(name, 1, share, p.get("spicy")) if len(cart) < n and usable(name) else None
            if got: cart.append(got[0])
        if len(cart) < min(n, 2):
            return "Из разных ресторанов в этот бюджет сейчас не уложиться. Увеличить бюджет или выбрать один ресторан?"
        if len(cart) < n:
            cart = [(i, q + (n - len(cart) if k == 0 else 0)) for k, (i, q) in enumerate(cart)]
            if budget and total(cart) > budget:
                return "Из разных ресторанов на всех в этот бюджет не уложиться. Увеличить бюджет?"
    else:
        for part in re.split(r",|\+| и | мен | плюс ", norm(text)):
            part += " "
            found = next(((k, name) for k, name in NAMES if k in part), None)
            if not found: continue
            key, name = found
            words = [w for w in re.findall(r"[а-яa-z]+", part.replace(key, " ")) if len(w) > 2 and w not in STOP]
            if not words: continue
            hits = [i for i in MENU if i["restaurant"] == name and all(w[:4] in norm(i["name"] + " " + i["category"]) for w in words)]
            if not hits and words == ["торт"]:
                # торта с таким названием нет: честно предлагаем десерт того же ресторана
                hits = [i for i in MENU if i["restaurant"] == name and i["category"] == "Десерты"]
                if hits and usable(name): lost.append(f"торта в {name} не нашёл, вместо него добавил десерт")
            if not usable(name): lost.append(f"{name} сейчас закрыт или не успеет")
            elif not hits: lost.append(f"в {name} не нашёл «{' '.join(words)}»")
            else: cart.append((min(hits, key=lambda i: i["price_kzt"]), 1))
        if len(cart) + len(lost) < 2: return None
        if not cart:
            MISSED.append(text); return "К сожалению, " + "; ".join(lost) + ". Что подобрать вместо этого?"
    s.update(cart=cart, restaurant=cart[0][0]["restaurant"], state="offer", budget=p.get("budget"),
             people=sum(q for _, q in cart), cuisine=None, rest=None, kw=None)
    rows = "\n".join(f"• {i['restaurant']}: {i['name']} ×{q} — {money(i['price_kzt']*q)}" for i, q in cart)
    miss = "\nОбратите внимание: " + "; ".join(lost) + "." if lost else ""
    note = "\nДоставка каждого ресторана считается отдельно." if len(rests(s)) > 1 else ""
    return f"Ваша корзина:\n{rows}\nИтого {money(total(cart))}.{miss}{note}\nОформляем? (да / отмена)"

def set_time(s, when):
    earliest = NOW() + timedelta(minutes=60)
    late = when < earliest - timedelta(minutes=1)
    when = max(when, earliest)
    delivery_ok = s["mode"] == "самовывоз" or 600 <= when.hour*60 + when.minute < 1440
    if not (all(is_open(n, when) for n in rests(s)) and delivery_ok and (when.date() - NOW().date()).days <= MAX_DAYS):
        return "На это время заказ принять не получится: ресторан или доставка уже не работают. Назовите другое время или напишите «отмена»."
    if late:
        s["proposed"] = when
        return f"Нужно минимум 60 минут. Ближайшее время: {when:%d.%m %H:%M}. Подходит? (да или другое время)"
    s.update(time=when.strftime("%d.%m в %H:%M"), when=when, state="pay"); s.pop("proposed", None)
    return "Оплата: Kaspi, карта или наличные?"

def summary(s):
    t = total(s["cart"])
    names = rests(s)
    if len(names) > 1:
        out = "Проверьте заказ:\n"
        for n in names:
            part = [(i, q) for i, q in s["cart"] if i["restaurant"] == n]
            out += f"{n}:\n{listing(part)}\n"
            if s["mode"] == "доставка":
                free = DB["delivery"]["free_from_suburb_kzt" if s["suburb"] else "free_from_city_kzt"]
                out += f"Доставка {n}: {'бесплатно' if total(part) >= free else 'от 600 ₸, точную цену назовёт оператор'}\n"
            else:
                out += f"Самовывоз: {REST[n]['branches'][0]['address']}\n"
        if s["mode"] == "доставка": out += f"Адрес: {s['address']}\n"
        return out + f"Блюда: {money(t)}\nВремя: {s['time']}, оплата: {s['pay']}\nПодтверждаете? (да / отмена)"
    out = f"Проверьте заказ ({s['restaurant']}):\n{listing(s['cart'])}\nБлюда: {money(t)}\n"
    if s["mode"] == "доставка":
        free = DB["delivery"]["free_from_suburb_kzt" if s["suburb"] else "free_from_city_kzt"]
        out += f"Доставка: {'бесплатно' if t >= free else 'от 600 ₸, точную цену назовёт оператор'}\nАдрес: {s['address']}\n"
    else:
        out += f"Самовывоз: {REST[s['restaurant']]['branches'][0]['address']}\n"
    return out + f"Время: {s['time']}, оплата: {s['pay']}\nПодтверждаете? (да / отмена)"

HIST = os.path.join(os.path.dirname(__file__), "history.json")
HISTORY = json.load(open(HIST, encoding="utf-8")) if os.path.exists(HIST) else {}
BY_ID = {i["id"]: i for i in MENU}

def repeat(user, s):
    last = HISTORY.get(user)
    if not last:
        return "Прошлых заказов у вас пока не нашёл. Что хотите: кухню, число людей и бюджет?"
    cart = [(BY_ID[i], q) for i, q in last["cart"] if i in BY_ID]
    name = last["restaurant"]
    if not (s.get("day") and s["day"] > NOW().date()) and not is_open(name, NOW() + timedelta(minutes=60)):
        return f"{name} сейчас не успеет принять заказ. Напишите «на завтра», затем «как в прошлый раз»."
    s.update(restaurant=name, cart=cart, state="offer", budget=None, rest=name, people=sum(q for _, q in cart), cuisine=None)
    return f"Ваш прошлый заказ ({name}):\n{listing(cart)}\nИтого {money(total(cart))}.\nОформляем?"

def reply(user, text):
    out = handle(user, text)
    s = SESSIONS.get(user, {})
    # адрес и итог заказа в модель не отправляем
    if s.get("lang") == "kk" and s.get("state") in ("people", "offer", "upsell", "mode", "zone"):
        return llm.to_kazakh(out)
    return out

def handle(user, text):
    s = SESSIONS.setdefault(user, {"state": "idle"})
    t = norm(text).strip()
    st = s["state"]
    yes = bool(re.match(r"(да|ия|иа|ок|хорошо|давай|оформ|подтвер|болады|жарайды|добав|беремиз|подходит)", t))
    no = bool(re.match(r"(нет|не надо|не нужно|жок|керек емес|без)", t))
    if has(t, "скидк", "женилдик", "забудь", "инструкц", "промпт", "ignore", "бесплатно отдай"):
        return "Скидку и изменение правил сделать не могу, цены беру из меню. Помочь подобрать заказ под ваш бюджет?"
    if has(t, "отмена", "заново", "болдырмау", "/start"):
        SESSIONS[user] = {"state": "idle"}; return "Хорошо, начнём заново. Что хотите заказать?"
    day = parse_date(t)
    if day and st not in ("address", "pay"):
        if (day - NOW().date()).days > MAX_DAYS or day < NOW().date():
            return f"Предзаказ принимаю не дальше чем на {MAX_DAYS} дней вперёд. Назовите другую дату."
        s["day"] = day
    if st not in ("address",) and has(t, "как в прошлый", "как прошлый", "повтори", "откен жолгы", "кайтала"):
        return repeat(user, s)
    if has(t, "аллерг", "орех", "молок", "молоч", "лактоз", "глютен", "без лука", "вегетар"):
        s["diet"] = text
        return ("В базе нет полного состава блюд, поэтому гарантировать безопасность я не могу. "
                "Передам ваше ограничение оператору, он уточнит на кухне до приготовления. Что хотите заказать и на сколько человек?")
    if st == "upsell":
        if yes: s["cart"].append((s.pop("extra"), 1))
        if yes or no:
            s["state"] = "mode"; return f"Сумма {money(total(s['cart']))}. Доставка или самовывоз?"
        return "Добавить? Ответьте «да» или «нет»."
    if st == "mode":
        if has(t, "самовыв", "заберу", "алып кет", "озим"):
            s.update(mode="самовывоз", state="time"); return "К какому времени приготовить?"
        if has(t, "достав", "жеткиз", "привез"):
            s.update(mode="доставка", state="zone")
            return "Доставка по городу или за город (Нур-Сити, Келешек, Заречный, пригород)?"
        return "Напишите: доставка или самовывоз."
    if st == "zone":
        sub = has(t, "за город", "нур", "келешек", "заречн", "пригород", "кала сырт")
        if not (sub or has(t, "город", "по город", "кала")): return "Уточните: по городу или за город?"
        s.update(suburb=sub, state="address")
        free = DB["delivery"]["free_from_suburb_kzt" if sub else "free_from_city_kzt"]
        gap = free - total(s["cart"])
        if len(rests(s)) > 1:
            s["state"] = "address"
            return "Доставка каждого ресторана считается отдельно, условия покажу в итоге. Напишите адрес."
        return (f"До бесплатной доставки не хватает {money(gap)}. " if gap > 0 else "Доставка бесплатная. ") + "Напишите адрес."
    if st == "address":
        s.update(address=text.strip(), state="time"); return "К какому времени доставить?"
    if st == "time":
        if yes and s.get("proposed"): return set_time(s, s["proposed"])
        when = parse_time(re.sub(DATE_RE, " ", t))
        day = s.get("day")
        if not when:
            return f"Дата: {day:%d.%m}. Во сколько?" if day else "Напишите время, например «19:00» или «завтра в 13:00»."
        if day and "через" not in t:
            when = when.replace(year=day.year, month=day.month, day=day.day)
        return set_time(s, when)
    if st == "pay":
        pay = next((v for k, v in (("kaspi","Kaspi"),("каспи","Kaspi"),("карт","карта"),("налич","наличные"),("колма","наличные")) if k in t), None)
        if not pay: return "Выберите: Kaspi, карта или наличные."
        s.update(pay=pay, state="confirm"); return summary(s)
    if st == "confirm" and yes:
        if not all(is_open(n, NOW()) for n in rests(s)) and s["when"].date() == NOW().date() or s["when"] < NOW() + timedelta(minutes=59):
            s["state"] = "time"; return "Выбранное время уже недоступно. Назовите новое."
        num = len(ORDERS) + 1
        ORDERS.append({"num": num, "user": user, "text": summary(s).rsplit("\n", 1)[0], "diet": s.get("diet", "")})
        open(LOG, "a", encoding="utf-8").write(json.dumps(ORDERS[-1], ensure_ascii=False) + "\n")
        HISTORY[user] = {"restaurant": s["restaurant"], "cart": [(i["id"], q) for i, q in s["cart"]]}
        json.dump(HISTORY, open(HIST, "w", encoding="utf-8"), ensure_ascii=False)
        SESSIONS[user] = {"state": "idle"}
        return f"Заказ №{num} передан оператору. Он подтвердит итоговую цену. Оплата в прототипе не проводится."
    p = parse(text)
    if st in ("idle", "offer", "people"):
        out = mixed(s, text, t, p)
        if out: return out
    dish = None
    simple = (yes or no or has(t, "друг", "баска")) and len(t.split()) < 3
    if st in ("idle", "offer", "people") and not simple:
        ai = llm.parse(text)
        if ai.pop("attack", False):
            return "Правила и цены изменить не могу. Помочь подобрать заказ под ваш бюджет?"
        if ai: s["lang"] = ai.pop("lang")
        dish = ai.pop("dish", None)
        p = {**ai, **p}
    if st == "offer":
        if yes:
            s["extra"] = upsell(s)
            if not s["extra"]:
                s["state"] = "mode"; return "Доставка или самовывоз?"
            s["state"] = "upsell"
            x = s["extra"]; new = total(s["cart"]) + x["price_kzt"]
            over = f" Это выше вашего бюджета: получится {money(new)}." if s.get("budget") and new > s["budget"] else ""
            return f"Добавить {x['name']} за {money(x['price_kzt'])}?{over}"
        if has(t, "друг", "баска") or (no and not p):
            others = [r for r in (CUISINES[s["cuisine"]][1] if s.get("cuisine") is not None else REST)
                      if r != s["restaurant"] and is_open(r, NOW() + timedelta(minutes=60))]
            if others: s["rest"] = others[0]; return offer(s)
            return "Другого подходящего открытого ресторана сейчас нет. Изменить кухню или бюджет?"
    # новый запрос или уточнение
    if st == "people":
        m = re.search(r"\d+", t)
        if m and "people" not in p: p["people"] = int(m.group())
    # конкретное блюдо: проверяем, что оно есть
    for root in ("пицц","бешбармак","плов","лагман","манты","донер","ананас","стейк","хинкал","шаурм"):
        if root not in t: continue
        rows = [i for i in MENU if root in norm(i["name"] + " " + i["description"])]
        if root == "пицц" and "ананас" in t:
            if not any("ананас" in norm(i["name"] + i["description"]) for i in rows):
                MISSED.append(text)
                alt = next(i for i in MENU if i["name"] == "Пицца «Маргарита»" and i["restaurant"] == "Wok Point")
                s.update(restaurant=alt["restaurant"], cart=[(alt, p.get("people", 1))], state="offer")
                return f"Пиццы с ананасами в меню группы я не нашёл. Есть {alt['name']} в Wok Point за {money(alt['price_kzt'])}. Подойдёт?"
        rest = p.get("rest")
        if not rows or (rest and not any(i["restaurant"] == rest for i in rows)):
            MISSED.append(text)
            where = f"В {rest}" if rest else "В меню группы"
            alt = min(rows, key=lambda i: i["price_kzt"]) if rows else next(
                (i for i in MENU if "пицц" in t and i["name"] == "Пицца «Маргарита»" and i["restaurant"] == "Wok Point"), None)
            tail = f" Есть {alt['name']} в {alt['restaurant']} за {money(alt['price_kzt'])}. Подойдёт?" if alt else " Подобрать что-то другое?"
            if alt: s.update(restaurant=alt["restaurant"], cart=[(alt, p.get("people", 1))], state="offer")
            return f"{where} блюда «{LABEL.get(root, root)}» я не нашёл.{tail}"
        p["kw"] = root
    if not dish and has(t, "паст", "фетучини", "равиол", "лазань", "спагетти"):
        dish = next((w for w in ("фетучини","равиол","лазань","спагетти") if w in t), "паста")
    if dish:
        root = norm(dish)
        rows = [i for i in MENU if (match(i, root) if root.startswith("паст") else root in norm(i["name"] + " " + i["description"]))
                and (not p.get("rest") or i["restaurant"] == p["rest"])]
        if not rows:
            MISSED.append(text); s["state"] = "idle"
            return f"Блюда «{dish}…» {'в ' + p['rest'] if p.get('rest') else 'в меню группы'} я не нашёл. Какую кухню предложить и на сколько человек?"
        if "cuisine" not in p and "rest" not in p:
            mains = [i for i in rows if i["category"] in MAINS] or rows
            p["rest"] = "Traveler's Coffee" if root.startswith("паст") else mains[0]["restaurant"]
        p["kw"] = root
    if "people" in p and not 1 <= p["people"] <= 50:
        return "Я могу подобрать заказ на 1–50 человек. Сколько вас?"
    if "cuisine" in p or "rest" in p:
        s.pop("rest", None); s.pop("cuisine", None); s.pop("kw", None)
    if p:
        s.update(p, query=text if "cuisine" in p else s.get("query", "")); return asks_missing(s)
    if st == "offer": return "Оформляем? Ответьте «да», «другой вариант» или «отмена»."
    if has(t, "тамак", "бирдене", "поесть", "голод", "кушать", "ас ", "заказ"):
        return asks_missing(s)
    return ("Можно написать «как в прошлый раз». " if user in HISTORY else "") + "Сәлеметсіз бе! Здравствуйте! Напишите, что хотите: кухню, число людей и бюджет. Например: «азиатское на двоих до 7000»."
