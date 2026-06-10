# -*- coding: utf-8 -*-
"""
Shashlik Finder — проверка доступности беседок и BBQ-зон на bilet.mos.ru.

Использование:
  python shashlik.py                             # ближайшие 4 выходных, слоты 14:00+18:00
  python shashlik.py --weekends 6 --slots 14:00 18:00
  python shashlik.py --date 2026-07-12
  python shashlik.py --date 2026-07-12 --any-slot
  python shashlik.py --from 2026-07-01 --to 2026-08-31 --weekends-only --slots 14:00 18:00
  python shashlik.py --park Сокольники --slots 14:00
  python shashlik.py --refresh                   # обновить кэш событий
  python shashlik.py --list-parks                # показать все известные парки
"""

import argparse
import io
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta
from pathlib import Path

import requests

# ── Кодировка ────────────────────────────────────────────────────────────────
if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

# ── Константы ─────────────────────────────────────────────────────────────────
BILET_BASE = "https://bilet.mos.ru"
EBS_BASE = "https://tickets-external.mos.ru"
BBQ_SPHERE_ID = "472299"          # сфера "Бронирование беседок"
CACHE_FILE = Path(__file__).parent / "cache" / "events.json"
CACHE_MAX_AGE_DAYS = 7

WEEKDAY_RU = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]

# ── Fallback: известные события Кусково (все 27 беседок) ───────────────────────
# Используется если динамическое обнаружение не нашло событие.
_KUSKOVO = "Музей-заповедник «Останкино и Кусково»"
FALLBACK_EVENTS: dict[int, dict] = {
    310916257: {"title": "Беседка №1",  "ebs_id": 43589, "agent_id": "museum10", "park": _KUSKOVO, "price": 1000},
    310919257: {"title": "Беседка №2",  "ebs_id": 43593, "agent_id": "museum10", "park": _KUSKOVO, "price": 1000},
    310920257: {"title": "Беседка №3",  "ebs_id": 43594, "agent_id": "museum10", "park": _KUSKOVO, "price": 1000},
    310921257: {"title": "Беседка №4",  "ebs_id": 43595, "agent_id": "museum10", "park": _KUSKOVO, "price": 1000},
    310922257: {"title": "Беседка №5",  "ebs_id": 43596, "agent_id": "museum10", "park": _KUSKOVO, "price": 1000},
    310923257: {"title": "Беседка №6",  "ebs_id": 43598, "agent_id": "museum10", "park": _KUSKOVO, "price": 1000},
    310924257: {"title": "Беседка №7",  "ebs_id": 43600, "agent_id": "museum10", "park": _KUSKOVO, "price": 1000},
    310925257: {"title": "Беседка №8",  "ebs_id": 43601, "agent_id": "museum10", "park": _KUSKOVO, "price": 1000},
    310926257: {"title": "Беседка №9",  "ebs_id": 43602, "agent_id": "museum10", "park": _KUSKOVO, "price": 1000},
    310906257: {"title": "Беседка №10", "ebs_id": 43603, "agent_id": "museum10", "park": _KUSKOVO, "price": 1000},
    310907257: {"title": "Беседка №11", "ebs_id": 43604, "agent_id": "museum10", "park": _KUSKOVO, "price": 1000},
    310908257: {"title": "Беседка №12", "ebs_id": 43605, "agent_id": "museum10", "park": _KUSKOVO, "price": 1000},
    310909257: {"title": "Беседка №13", "ebs_id": 43606, "agent_id": "museum10", "park": _KUSKOVO, "price": 1000},
    310910257: {"title": "Беседка №14", "ebs_id": 43607, "agent_id": "museum10", "park": _KUSKOVO, "price": 1000},
    310911257: {"title": "Беседка №15", "ebs_id": 43608, "agent_id": "museum10", "park": _KUSKOVO, "price": 1000},
    310912257: {"title": "Беседка №16", "ebs_id": 43611, "agent_id": "museum10", "park": _KUSKOVO, "price": 1000},
    310913257: {"title": "Беседка №17", "ebs_id": 43612, "agent_id": "museum10", "park": _KUSKOVO, "price": 1000},
    310914257: {"title": "Беседка №18", "ebs_id": 43613, "agent_id": "museum10", "park": _KUSKOVO, "price": 1000},
    310915257: {"title": "Беседка №19", "ebs_id": 43614, "agent_id": "museum10", "park": _KUSKOVO, "price": 1000},
    310917257: {"title": "Беседка №20", "ebs_id": 43615, "agent_id": "museum10", "park": _KUSKOVO, "price": 1000},
    310918257: {"title": "Беседка №21", "ebs_id": 43616, "agent_id": "museum10", "park": _KUSKOVO, "price": 1000},
    310946257: {"title": "Беседка №22 (Поляна невест)", "ebs_id": 43637, "agent_id": "museum10", "park": _KUSKOVO, "price": 20000},
    310947257: {"title": "Беседка №23 (Поляна невест)", "ebs_id": 43638, "agent_id": "museum10", "park": _KUSKOVO, "price": 20000},
    310948257: {"title": "Беседка №24 (Поляна невест)", "ebs_id": 43639, "agent_id": "museum10", "park": _KUSKOVO, "price": 20000},
    310949257: {"title": "Беседка №25 (Поляна невест)", "ebs_id": 43640, "agent_id": "museum10", "park": _KUSKOVO, "price": 20000},
    310951257: {"title": "Зона №27 (Поляна невест)",    "ebs_id": 43643, "agent_id": "museum10", "park": _KUSKOVO, "price": 10000},
}

# ── HTTP-сессия ───────────────────────────────────────────────────────────────
_session = requests.Session()
_session.headers.update({
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Accept-Language": "ru-RU,ru;q=0.9",
})

# ── Известные парки (venue_id → название) ─────────────────────────────────────
# Пополняйте этот список при обнаружении новых парков.
# venue_id берётся из поля event.venue.id на странице любого события парка.
KNOWN_VENUES: dict[int, str] = {
    71211:    "Природный парк «Серебряный бор»",
    101211:   "Парк «Радуга»",
    124211:   "Парк «Ходынское поле»",
    130211:   "Музей-заповедник «Останкино и Кусково»",
    197211:   "Музей-заповедник «Кузьминки-Люблино»",
    201211:   "Парк культуры и отдыха «Сокольники»",
    265211:   "Парк культуры и отдыха «Бабушкинский»",
    12185211: "Парк имени Шкулева",
    12226211: "Парк по Борисовским прудам",
    12227211: "Зона отдыха «Борисовские пруды»",
    12228211: "Зона отдыха «Покровский берег»",
    14635211: "Бирюлевский дендропарк",
}


def _get(url: str, **kwargs) -> requests.Response:
    resp = _session.get(url, timeout=12, **kwargs)
    resp.raise_for_status()
    return resp


# ── Получение buildId ─────────────────────────────────────────────────────────

def get_build_id() -> str:
    """Получает актуальный buildId из HTML главной страницы."""
    html = _get(BILET_BASE).text
    import re
    m = re.search(r'"buildId"\s*:\s*"([^"]+)"', html)
    if not m:
        raise RuntimeError("Не удалось получить buildId — структура сайта изменилась")
    return m.group(1)


# ── Обнаружение событий ───────────────────────────────────────────────────────

def _extract_events_from_page_data(page_data: dict, build_id: str) -> list[dict]:
    """Извлекает список событий из данных одной страницы листинга или venue."""
    return page_data.get("data") or []


def _norm(s: str) -> str:
    """Нормализует строку: заменяет неразрывные пробелы на обычные."""
    return s.replace("\xa0", " ").strip() if s else s


def _next_data(build_id: str, path: str, params: dict | None = None) -> dict:
    """Запрашивает _next/data endpoint для серверного рендеринга."""
    url = f"{BILET_BASE}/_next/data/{build_id}/{path}.json"
    try:
        return _get(url, params=params).json()
    except Exception:
        return {}


def fetch_listing_events(build_id: str) -> list[dict]:
    """Получает первую страницу списка BBQ-событий (до 12 событий)."""
    data = _next_data(build_id, "index", {"spheres": f'["{BBQ_SPHERE_ID}"]'})
    queries = data.get("pageProps", {}).get("dehydratedState", {}).get("queries", [])
    for q in queries:
        if q.get("queryKey", [None])[0] == "category_events_with_more":
            return q["state"]["data"]["pages"][0].get("data", [])
    return []


def fetch_venue_events(build_id: str, foundation_id: int) -> list[dict]:
    """Получает BBQ-события конкретного парка (до 24 за запрос)."""
    data = _next_data(build_id, f"venues/{foundation_id}")
    queries = data.get("pageProps", {}).get("dehydratedState", {}).get("queries", [])
    for q in queries:
        if q.get("queryKey", [None])[0] == "venue_events":
            events = q["state"]["data"]["pages"][0].get("data", [])
            return [e for e in events if e.get("isGazebo") or e.get("hasGrill")]
    return []


def fetch_event_ebs_info(build_id: str, event_id: int) -> tuple[int | None, str | None]:
    """Возвращает (ebs_id, agent_uid) для события."""
    data = _next_data(build_id, f"event/{event_id}")
    event = data.get("pageProps", {}).get("event", {})
    ebs = event.get("ebs") or {}
    return ebs.get("id") or None, ebs.get("agentUid") or None


def discover_events(build_id: str, verbose: bool = True) -> dict[int, dict]:
    """
    Обнаруживает все BBQ-события сайта.

    Алгоритм:
    1. Получает первую страницу сферы 472299 -> foundationId парков
    2. Для каждого парка запрашивает страницу venue -> список BBQ-событий
    3. Для каждого нового события запрашивает его страницу -> EBS ID
    4. Дополняет результат fallback-данными для Кусково

    Ограничение: одна venue-страница возвращает до 24 событий.
    Для больших парков (>24 событий) часть может быть упущена —
    в этом случае fallback покрывает известные беседки.
    """
    events: dict[int, dict] = {}

    # Шаг 1: первая страница листинга → динамические foundationIds
    if verbose:
        print("  Получаем список парков (листинг + известные)...", flush=True)
    listing = fetch_listing_events(build_id)
    foundation_ids: dict[int, str] = {}
    for e in listing:
        fid = e.get("foundationId")
        ftitle = _norm(e.get("foundationTitle") or "Неизвестный парк")
        if fid:
            foundation_ids[fid] = ftitle
        eid = e.get("id")
        if eid:
            events[eid] = {
                "title": _norm(e.get("title", "")),
                "park": ftitle,
                "price": e.get("priceFrom") or 0,
                "ebs_id": None,
            }

    # Добавляем все известные парки из KNOWN_VENUES
    for fid, fname in KNOWN_VENUES.items():
        if fid not in foundation_ids:
            foundation_ids[fid] = fname

    if verbose:
        print(f"  Парков к обработке: {len(foundation_ids)}")

    # Шаг 2: для каждого парка → BBQ-события (параллельно)
    if verbose:
        print("  Загружаем события парков...", flush=True)

    def _fetch_venue(args):
        fid, fname = args
        return fname, fetch_venue_events(build_id, fid)

    with ThreadPoolExecutor(max_workers=6) as pool:
        for fname, venue_evts in pool.map(_fetch_venue, foundation_ids.items()):
            for e in venue_evts:
                eid = e.get("id")
                if eid and eid not in events:
                    events[eid] = {
                        "title": _norm(e.get("title", "")),
                        "park": fname,
                        "price": e.get("priceFrom") or 0,
                        "ebs_id": None,
                    }

    if verbose:
        print(f"  Всего BBQ событий: {len(events)}")

    # Шаг 3: добавляем fallback (Кусково), НЕ перезаписывая основные поля
    for eid, data in FALLBACK_EVENTS.items():
        if eid not in events:
            events[eid] = {
                "title": data["title"],
                "park": data["park"],
                "price": data["price"],
                "ebs_id": data["ebs_id"],
                "agent_id": data.get("agent_id"),
            }
        else:
            existing = events[eid]
            if not existing.get("ebs_id") and data.get("ebs_id"):
                existing["ebs_id"] = data["ebs_id"]
            if not existing.get("agent_id") and data.get("agent_id"):
                existing["agent_id"] = data["agent_id"]

    # Шаг 4: получаем EBS ID + agent_id для событий без них
    need_ebs = [eid for eid, d in events.items() if not d.get("ebs_id")]
    if need_ebs and verbose:
        print(f"  Получаем EBS/agent для {len(need_ebs)} событий...", flush=True)

    def _fetch_ebs(eid):
        return eid, fetch_event_ebs_info(build_id, eid)

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(_fetch_ebs, eid): eid for eid in need_ebs}
        for future in as_completed(futures):
            eid, (ebs_id, agent_id) = future.result()
            if ebs_id:
                events[eid]["ebs_id"] = ebs_id
            if agent_id:
                events[eid]["agent_id"] = agent_id

    # Убираем события без EBS ID (не поддерживают онлайн-бронирование)
    before = len(events)
    events = {eid: d for eid, d in events.items() if d["ebs_id"]}
    if verbose and before != len(events):
        print(f"  Удалено {before - len(events)} событий без EBS (не бронируются онлайн)")

    return events


# ── Кэш ──────────────────────────────────────────────────────────────────────

def load_cache() -> dict[int, dict] | None:
    """Возвращает кэшированные события или None если кэш устарел/отсутствует."""
    if not CACHE_FILE.exists():
        return None
    try:
        payload = json.loads(CACHE_FILE.read_text(encoding="utf-8"))
        saved_at = datetime.fromisoformat(payload["saved_at"])
        if (datetime.now() - saved_at).days >= CACHE_MAX_AGE_DAYS:
            return None
        return {int(k): v for k, v in payload["events"].items()}
    except Exception:
        return None


def save_cache(events: dict[int, dict]) -> None:
    CACHE_FILE.parent.mkdir(exist_ok=True)
    payload = {
        "saved_at": datetime.now().isoformat(),
        "events": {str(k): v for k, v in events.items()},
    }
    CACHE_FILE.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def get_events(force_refresh: bool = False, verbose: bool = True) -> dict[int, dict]:
    """
    Возвращает словарь всех BBQ-событий.
    Использует кэш, при необходимости запускает обнаружение.
    """
    if not force_refresh:
        cached = load_cache()
        if cached:
            return cached

    if verbose:
        print("Обнаружение BBQ-событий...")
    try:
        build_id = get_build_id()
        events = discover_events(build_id, verbose=verbose)
        save_cache(events)
        if verbose:
            print(f"  Кэш обновлён: {len(events)} событий")
        return events
    except Exception as exc:
        print(f"  Ошибка обнаружения: {exc}", file=sys.stderr)
        print("  Используем встроенный fallback (только Кусково)", file=sys.stderr)
        fallback = {
            eid: {"title": d["title"], "park": d["park"],
                  "price": d["price"], "ebs_id": d["ebs_id"]}
            for eid, d in FALLBACK_EVENTS.items()
        }
        return fallback


# ── Performances API ──────────────────────────────────────────────────────────

def fetch_performances(ebs_id: int, agent_id: str, date_from: date, days_limit: int = 90) -> list[dict]:
    """Запрашивает расписание для конкретного места."""
    url = f"{EBS_BASE}/api/widget/v2/event/{ebs_id}/performances"
    params = {
        "date_from": date_from.isoformat(),
        "performances_limit_by_days": days_limit,
        "agent_id": agent_id,
    }
    headers = {"Referer": f"{EBS_BASE}/widget/wv2?agentId={agent_id}&eventId={ebs_id}"}
    try:
        data = _get(url, params=params, headers=headers).json()
        return data if isinstance(data, list) else []
    except Exception as exc:
        print(f"  [ebs:{ebs_id}] Ошибка: {exc}", file=sys.stderr)
        return []


def fetch_all_performances(
    events: dict[int, dict],
    date_from: date,
    days_limit: int,
) -> dict[int, list[dict]]:
    """Параллельно запрашивает расписание для всех событий."""
    results: dict[int, list[dict]] = {}

    def _fetch(event_id: int, ebs_id: int, agent_id: str):
        return event_id, fetch_performances(ebs_id, agent_id, date_from, days_limit)

    with ThreadPoolExecutor(max_workers=12) as pool:
        futures = {
            pool.submit(_fetch, eid, d["ebs_id"], d.get("agent_id", "museum10")): eid
            for eid, d in events.items()
            if d.get("ebs_id")
        }
        for future in as_completed(futures):
            event_id, perf = future.result()
            results[event_id] = perf

    return results


# ── Фильтрация ────────────────────────────────────────────────────────────────

def available_slots(day_data: dict) -> dict[str, int]:
    """Возвращает {time: free_count} для одного дня."""
    return {
        p["start_datetime"][11:16]: p.get("free_seats_count", 0)
        for p in day_data.get("performances", [])
        if p.get("free_seats_count", 0) > 0
    }


def find_matches(
    all_perfs: dict[int, list[dict]],
    events: dict[int, dict],
    target_dates: set[date],
    required_slots: list[str],
    park_filter: str | None = None,
    max_price: int | None = None,
) -> list[dict]:
    """
    Возвращает отсортированный список совпадений:
    {date, event_id, ebs_id, title, park, price, free_slots, url}
    """
    matches = []
    for event_id, day_list in all_perfs.items():
        meta = events.get(event_id, {})
        if park_filter and park_filter.lower() not in meta.get("park", "").lower():
            continue
        if max_price and meta.get("price", 0) > max_price:
            continue

        for day_data in day_list:
            d = date.fromisoformat(day_data["date"])
            if d not in target_dates:
                continue
            slots = available_slots(day_data)
            if not slots:
                continue
            if required_slots and not all(t in slots for t in required_slots):
                continue

            matches.append({
                "date": d,
                "event_id": event_id,
                "ebs_id": meta.get("ebs_id"),
                "title": meta.get("title", f"Event {event_id}"),
                "park": meta.get("park", ""),
                "price": meta.get("price", 0),
                "free_slots": sorted(slots.keys()),
                "url": f"{BILET_BASE}/event/{event_id}/",
            })

    matches.sort(key=lambda m: (m["date"], m["park"], m["title"]))
    return matches


# ── Дата-хелперы ──────────────────────────────────────────────────────────────

def upcoming_weekends(n: int = 4) -> set[date]:
    """Ближайшие n суббот + воскресений."""
    dates: set[date] = set()
    d, count = date.today(), 0
    while count < n:
        d += timedelta(days=1)
        if d.weekday() == 5:
            dates |= {d, d + timedelta(1)}
            count += 1
    return dates


def date_range(start: date, end: date, weekends_only: bool = False) -> set[date]:
    dates: set[date] = set()
    d = start
    while d <= end:
        if not weekends_only or d.weekday() in (5, 6):
            dates.add(d)
        d += timedelta(days=1)
    return dates


# ── Вывод ─────────────────────────────────────────────────────────────────────

def print_matches(matches: list[dict], required_slots: list[str]) -> None:
    slot_str = " + ".join(required_slots) if required_slots else "любые"

    if not matches:
        print(f"\nСвободных мест нет (фильтр слотов: {slot_str})")
        return

    by_date: dict[date, list[dict]] = {}
    for m in matches:
        by_date.setdefault(m["date"], []).append(m)

    print(f"\n{'='*65}")
    print(f"Результат  |  слоты: {slot_str}")
    print(f"{'='*65}")

    for d, items in sorted(by_date.items()):
        dow = WEEKDAY_RU[d.weekday()]
        print(f"\n>> {d.strftime('%d.%m.%Y')} ({dow})")
        prev_park = None
        for m in items:
            if m["park"] != prev_park:
                print(f"   [{m['park']}]")
                prev_park = m["park"]
            price_str = fmt_price(m["price"]) if m.get("price") else ""
            slots_str = "  ".join(m["free_slots"])
            print(f"   {m['title']:<28} {price_str:<9} {slots_str:<24} {m['url']}")

    total_dates = len(by_date)
    nearest = min(by_date.keys())
    nearest_str = f"{nearest.strftime('%d.%m.%Y')} ({WEEKDAY_RU[nearest.weekday()]})"
    print(f"\nИтого: {len(matches)} вариант(ов) | {total_dates} дат(у/ы) | ближайшая: {nearest_str}")


def fmt_price(p: int) -> str:
    return f"{p:,}".replace(",", " ") + " ₽"


def print_parks(events: dict[int, dict]) -> None:
    parks: dict[str, list[dict]] = {}
    for eid, d in events.items():
        parks.setdefault(d["park"], []).append({**d, "event_id": eid})

    print(f"\nИзвестные парки ({len(parks)}):")
    for park, spots in sorted(parks.items()):
        prices = sorted({s["price"] for s in spots if s.get("price")})
        price_str = ", ".join(fmt_price(p) for p in prices) if prices else "—"
        print(f"  {park}: {len(spots)} беседок/зон  |  от {price_str}")


# ── CLI ────────────────────────────────────────────────────────────────────────

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Shashlik Finder — поиск свободных BBQ-беседок на bilet.mos.ru",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    # Режим дат
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--date", metavar="YYYY-MM-DD",
                      help="Конкретная дата")
    mode.add_argument("--weekends", type=int, metavar="N", default=4,
                      help="Ближайшие N выходных (по умолчанию: 4)")
    mode.add_argument("--from", dest="date_from", metavar="YYYY-MM-DD",
                      help="Начало диапазона дат")

    p.add_argument("--to", dest="date_to", metavar="YYYY-MM-DD",
                   help="Конец диапазона (с --from)")
    p.add_argument("--weekends-only", action="store_true",
                   help="Только выходные дни (с --from/--to)")

    # Фильтры слотов
    p.add_argument("--slots", nargs="+", metavar="HH:MM", default=["14:00", "18:00"],
                   help="Требуемые слоты (по умолчанию: 14:00 18:00)")
    p.add_argument("--any-slot", action="store_true",
                   help="Любой свободный слот (игнорирует --slots)")

    # Фильтры по месту
    p.add_argument("--park", metavar="НАЗВАНИЕ",
                   help="Фильтр по парку (часть названия, без учёта регистра)")
    p.add_argument("--max-price", type=int, metavar="RUB",
                   help="Максимальная цена в рублях (напр. 2000)")

    # Служебные
    p.add_argument("--refresh", action="store_true",
                   help="Принудительно обновить кэш событий")
    p.add_argument("--list-parks", action="store_true",
                   help="Показать все известные парки и выйти")
    p.add_argument("--quiet", action="store_true",
                   help="Минимальный вывод (только результаты)")

    return p.parse_args()


def main() -> None:
    args = parse_args()
    verbose = not args.quiet

    # Загрузка/обновление событий
    events = get_events(force_refresh=args.refresh, verbose=verbose)

    if args.list_parks:
        print_parks(events)
        return

    # Определяем целевые даты
    if args.date:
        target_dates = {date.fromisoformat(args.date)}
    elif args.date_from:
        start = date.fromisoformat(args.date_from)
        end = date.fromisoformat(args.date_to) if args.date_to else start + timedelta(days=30)
        target_dates = date_range(start, end, weekends_only=args.weekends_only)
    else:
        target_dates = upcoming_weekends(args.weekends)

    required_slots: list[str] = [] if args.any_slot else args.slots

    # Фильтруем события
    filtered_events = events
    if args.park:
        filtered_events = {
            eid: d for eid, d in events.items()
            if args.park.lower() in d.get("park", "").lower()
        }
    if args.max_price:
        filtered_events = {
            eid: d for eid, d in filtered_events.items()
            if not d.get("price") or d.get("price", 0) <= args.max_price
        }

    if not filtered_events:
        print("Нет событий по заданным фильтрам (попробуйте --refresh или --list-parks)")
        sys.exit(1)

    # Формируем параметры запроса расписания
    date_from = min(target_dates)
    date_to = max(target_dates)
    days_limit = max((date_to - date_from).days + 10, 15)

    # Красивый вывод параметров
    if verbose:
        dates_preview = sorted(target_dates)
        dates_str = ", ".join(d.strftime("%d.%m") for d in dates_preview[:6])
        if len(dates_preview) > 6:
            dates_str += f" (+{len(dates_preview)-6})"
        slot_str = " + ".join(required_slots) if required_slots else "любые"
        park_str = f" | парк: {args.park}" if args.park else ""
        price_str = f" | до {args.max_price}₽" if args.max_price else ""
        print(f"Проверяем {len(filtered_events)} мест | даты: {dates_str} | слоты: {slot_str}{park_str}{price_str}")
        print("Загружаем расписания...", end=" ", flush=True)

    all_perfs = fetch_all_performances(filtered_events, date_from, days_limit)

    if verbose:
        print("готово")

    matches = find_matches(
        all_perfs,
        filtered_events,
        target_dates,
        required_slots,
        park_filter=None,   # уже отфильтровано выше
        max_price=None,
    )

    print_matches(matches, required_slots)


if __name__ == "__main__":
    main()
