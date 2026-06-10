# -*- coding: utf-8 -*-
"""
Kuskovo park gazebo availability checker.

Usage examples:
  # Upcoming weekends with both 14:00 and 18:00 free (default)
  python kuskovo.py

  # Specific date, any available slots
  python kuskovo.py --date 2026-07-12

  # Specific date, require both 14:00 and 18:00
  python kuskovo.py --date 2026-07-12 --slots 14:00 18:00

  # Next N weekends with custom slots
  python kuskovo.py --weekends 6 --slots 14:00 18:00

  # Custom date range, weekends only
  python kuskovo.py --from 2026-07-01 --to 2026-08-31 --weekends-only --slots 14:00 18:00

  # Check specific gazebos only
  python kuskovo.py --gazebos 10 16 19 --slots 14:00 18:00

  # Any day (not just weekends) with 14:00 free
  python kuskovo.py --from 2026-06-15 --to 2026-06-30 --slots 14:00
"""

import argparse
import io
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, timedelta

import requests

# Force UTF-8 output on Windows
if sys.stdout.encoding and sys.stdout.encoding.lower() not in ("utf-8", "utf8"):
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

# ---------------------------------------------------------------------------
# Data: all 21 Kuskovo gazebos
# ---------------------------------------------------------------------------

GAZEBOS: dict[int, dict] = {
    43589: {"name": "Беседка №1",  "event_id": 310916257},
    43593: {"name": "Беседка №2",  "event_id": 310919257},
    43594: {"name": "Беседка №3",  "event_id": 310920257},
    43595: {"name": "Беседка №4",  "event_id": 310921257},
    43596: {"name": "Беседка №5",  "event_id": 310922257},
    43598: {"name": "Беседка №6",  "event_id": 310923257},
    43600: {"name": "Беседка №7",  "event_id": 310924257},
    43601: {"name": "Беседка №8",  "event_id": 310925257},
    43602: {"name": "Беседка №9",  "event_id": 310926257},
    43603: {"name": "Беседка №10", "event_id": 310906257},
    43604: {"name": "Беседка №11", "event_id": 310907257},
    43605: {"name": "Беседка №12", "event_id": 310908257},
    43606: {"name": "Беседка №13", "event_id": 310909257},
    43607: {"name": "Беседка №14", "event_id": 310910257},
    43608: {"name": "Беседка №15", "event_id": 310911257},
    43611: {"name": "Беседка №16", "event_id": 310912257},
    43612: {"name": "Беседка №17", "event_id": 310913257},
    43613: {"name": "Беседка №18", "event_id": 310914257},
    43614: {"name": "Беседка №19", "event_id": 310915257},
    43615: {"name": "Беседка №20", "event_id": 310917257},
    43616: {"name": "Беседка №21", "event_id": 310918257},
}

API_BASE = "https://tickets-external.mos.ru"
AGENT_ID = "museum10"
BILET_BASE = "https://bilet.mos.ru/event"

WEEKDAY_RU = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]

# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------

session = requests.Session()
session.headers.update({
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": f"https://tickets-external.mos.ru/widget/wv2?agentId={AGENT_ID}",
})


def fetch_performances(ebs_id: int, date_from: date, days_limit: int = 90) -> list[dict]:
    url = f"{API_BASE}/api/widget/v2/event/{ebs_id}/performances"
    params = {
        "date_from": date_from.isoformat(),
        "performances_limit_by_days": days_limit,
        "agent_id": AGENT_ID,
    }
    try:
        resp = session.get(url, params=params, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        return data if isinstance(data, list) else []
    except Exception as exc:
        print(f"  Ошибка при запросе {ebs_id}: {exc}", file=sys.stderr)
        return []


def fetch_all(ebs_ids: list[int], date_from: date, days_limit: int = 90) -> dict[int, list[dict]]:
    """Fetch all gazebos in parallel."""
    results = {}
    with ThreadPoolExecutor(max_workers=10) as pool:
        futures = {pool.submit(fetch_performances, eid, date_from, days_limit): eid for eid in ebs_ids}
        for future in as_completed(futures):
            eid = futures[future]
            results[eid] = future.result()
    return results

# ---------------------------------------------------------------------------
# Filtering
# ---------------------------------------------------------------------------

def slots_for_day(day_data: dict) -> dict[str, int]:
    """Returns {time_str: free_seats} for a single day's data."""
    return {
        p["start_datetime"][11:16]: p.get("free_seats_count", 0)
        for p in day_data.get("performances", [])
        if p.get("free_seats_count", 0) > 0
    }


def find_matches(
    all_data: dict[int, list[dict]],
    target_dates: set[date],
    required_slots: list[str],
) -> list[dict]:
    """
    Returns sorted list of matches:
      {"date": date, "ebs_id": int, "name": str, "event_id": int,
       "free_slots": list[str], "url": str}
    """
    matches = []
    for ebs_id, days in all_data.items():
        gazebo = GAZEBOS[ebs_id]
        for day_data in days:
            d = date.fromisoformat(day_data["date"])
            if d not in target_dates:
                continue
            available = slots_for_day(day_data)
            if not available:
                continue
            if required_slots and not all(t in available for t in required_slots):
                continue
            matches.append({
                "date": d,
                "ebs_id": ebs_id,
                "name": gazebo["name"],
                "event_id": gazebo["event_id"],
                "free_slots": sorted(available.keys()),
                "url": f"{BILET_BASE}/{gazebo['event_id']}/",
            })
    matches.sort(key=lambda m: (m["date"], m["ebs_id"]))
    return matches

# ---------------------------------------------------------------------------
# Date helpers
# ---------------------------------------------------------------------------

def upcoming_weekends(n_weekends: int = 4) -> set[date]:
    """Returns the next n_weekends Saturdays and Sundays starting from today."""
    dates: set[date] = set()
    d = date.today()
    count = 0
    while count < n_weekends:
        d += timedelta(days=1)
        if d.weekday() == 5:  # Saturday
            dates.add(d)
            dates.add(d + timedelta(days=1))  # Sunday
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

# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

def print_matches(matches: list[dict], required_slots: list[str]) -> None:
    if not matches:
        slot_str = " + ".join(required_slots) if required_slots else "любые"
        print(f"\nСвободных беседок не найдено (слоты: {slot_str})")
        return

    # Group by date
    by_date: dict[date, list[dict]] = {}
    for m in matches:
        by_date.setdefault(m["date"], []).append(m)

    slot_str = " + ".join(required_slots) if required_slots else "любые слоты"
    print(f"\n{'='*60}")
    print(f"Результат (фильтр: {slot_str})")
    print(f"{'='*60}")

    for d, items in sorted(by_date.items()):
        dow = WEEKDAY_RU[d.weekday()]
        print(f"\n>> {d.strftime('%d.%m.%Y')} ({dow})")
        for m in items:
            slots_display = "  ".join(m["free_slots"])
            print(f"   {m['name']:<14} | {slots_display:<24} | {m['url']}")

    print(f"\nИтого: {len(matches)} вариант(ов) на {len(by_date)} дат(у/ы)")

# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

def parse_args() -> argparse.Namespace:
    p = argparse.ArgumentParser(
        description="Проверка доступности беседок в лесопарке Кусково",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )

    mode = p.add_mutually_exclusive_group()
    mode.add_argument(
        "--date", metavar="YYYY-MM-DD",
        help="Конкретная дата для проверки",
    )
    mode.add_argument(
        "--weekends", type=int, metavar="N", default=4,
        help="Ближайшие N выходных (по умолч. 4)",
    )
    mode.add_argument(
        "--from", dest="date_from", metavar="YYYY-MM-DD",
        help="Начало диапазона дат",
    )

    p.add_argument(
        "--to", dest="date_to", metavar="YYYY-MM-DD",
        help="Конец диапазона (используется с --from)",
    )
    p.add_argument(
        "--weekends-only", action="store_true",
        help="Только выходные дни (с --from/--to)",
    )
    p.add_argument(
        "--slots", nargs="+", metavar="HH:MM", default=["14:00", "18:00"],
        help="Требуемые слоты (по умолч. 14:00 18:00). Используйте '' для отмены фильтра.",
    )
    p.add_argument(
        "--any-slot", action="store_true",
        help="Показать беседки с любым свободным слотом (игнорирует --slots)",
    )
    p.add_argument(
        "--gazebos", nargs="+", type=int, metavar="N",
        help="Проверять только беседки с указанными номерами (напр. --gazebos 10 16 19)",
    )

    return p.parse_args()


def main() -> None:
    args = parse_args()

    # Determine which gazebos to check
    if args.gazebos:
        num_to_ebs = {
            int(info["name"].split("№")[1]): ebs_id
            for ebs_id, info in GAZEBOS.items()
        }
        ebs_ids = []
        for n in args.gazebos:
            if n not in num_to_ebs:
                print(f"Беседка №{n} не найдена (доступны №1–21)", file=sys.stderr)
            else:
                ebs_ids.append(num_to_ebs[n])
        if not ebs_ids:
            sys.exit(1)
    else:
        ebs_ids = list(GAZEBOS.keys())

    # Determine target dates
    if args.date:
        target_dates = {date.fromisoformat(args.date)}
    elif args.date_from:
        start = date.fromisoformat(args.date_from)
        end = date.fromisoformat(args.date_to) if args.date_to else start + timedelta(days=30)
        target_dates = date_range(start, end, weekends_only=args.weekends_only)
    else:
        target_dates = upcoming_weekends(args.weekends)

    # Determine required slots
    required_slots = [] if args.any_slot else args.slots

    # Fetch from earliest target date
    date_from = min(target_dates)
    days_limit = (max(target_dates) - date_from).days + 5

    slot_str = " + ".join(required_slots) if required_slots else "любые"
    dates_str = ", ".join(sorted(d.strftime("%d.%m") for d in target_dates))
    print(f"Проверяем {len(ebs_ids)} беседок | даты: {dates_str} | слоты: {slot_str}")
    print("Загружаем данные...", end=" ", flush=True)

    all_data = fetch_all(ebs_ids, date_from, days_limit=max(days_limit, 10))
    print("готово")

    matches = find_matches(all_data, target_dates, required_slots)
    print_matches(matches, required_slots)


if __name__ == "__main__":
    main()
