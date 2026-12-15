import sys, importlib.util
from datetime import datetime, date
from zoneinfo import ZoneInfo
spec = importlib.util.spec_from_file_location("tou", str(__import__("pathlib").Path(__file__).resolve().parents[1] / "custom_components/dominion_energy/tou.py"))
tou = importlib.util.module_from_spec(spec); spec.loader.exec_module(tou)
NY = ZoneInfo("America/New_York")
def t(y,m,d,h,mi=0): return datetime(y,m,d,h,mi,tzinfo=NY)
cases = [
 # winter weekday Mon Dec 14 2026
 (t(2026,12,14,4,59), tou.SUPER_OFF_PEAK),
 (t(2026,12,14,5,0), tou.OFF_PEAK),
 (t(2026,12,14,6,0), tou.ON_PEAK),
 (t(2026,12,14,8,59), tou.ON_PEAK),
 (t(2026,12,14,9,0), tou.OFF_PEAK),
 (t(2026,12,14,17,0), tou.ON_PEAK),
 (t(2026,12,14,19,59), tou.ON_PEAK),
 (t(2026,12,14,20,0), tou.OFF_PEAK),
 # winter weekend Sat Dec 12
 (t(2026,12,12,7,0), tou.OFF_PEAK),
 (t(2026,12,12,2,0), tou.SUPER_OFF_PEAK),
 # Christmas Fri Dec 25 2026
 (t(2026,12,25,18,0), tou.OFF_PEAK),
 # summer weekday Wed Jul 15 2026
 (t(2026,7,15,7,0), tou.OFF_PEAK),
 (t(2026,7,15,15,0), tou.ON_PEAK),
 (t(2026,7,15,18,0), tou.OFF_PEAK),
 # July 4 2026 is Saturday; Memorial Day 2026 May 25
 (t(2026,5,25,16,0), tou.OFF_PEAK),
 (t(2026,5,26,16,0), tou.ON_PEAK),
 # Labor Day 2026 = Sep 7; Thanksgiving 2026 = Nov 26
 (t(2026,9,7,16,0), tou.OFF_PEAK),
 (t(2026,11,26,7,0), tou.OFF_PEAK),
 (t(2026,11,25,7,0), tou.ON_PEAK),
 # season boundary: Apr 30 (winter) / May 1 (summer) 2026 Thu/Fri
 (t(2026,4,30,7,0), tou.ON_PEAK),
 (t(2026,5,1,7,0), tou.OFF_PEAK),
]
bad=0
for when, exp in cases:
    got = tou.period_at(when)
    if got != exp: bad+=1; print("FAIL", when, got, exp)
assert tou.holidays(2026) == {date(2026,1,1),date(2026,5,25),date(2026,7,4),date(2026,9,7),date(2026,11,26),date(2026,12,25)}, tou.holidays(2026)
assert tou.holidays(2027) >= {date(2027,5,31),date(2027,9,6),date(2027,11,25)}
# prices
assert tou.price_at(t(2026,12,14,7)) == 0.270811
assert tou.price_at(t(2026,7,15,16)) == 0.310288
assert tou.price_at(t(2026,7,15,16), {"summer_on_peak":0.4}) == 0.4
# next change
nc, p = tou.next_change(t(2026,12,14,20,9)); assert (nc, p) == (t(2026,12,15,0), tou.SUPER_OFF_PEAK), (nc,p)
nc, p = tou.next_change(t(2026,12,14,6,30)); assert (nc, p) == (t(2026,12,14,9), tou.OFF_PEAK), (nc,p)
nc, p = tou.next_change(t(2026,12,11,21,0)); assert (nc, p) == (t(2026,12,12,0), tou.SUPER_OFF_PEAK)
# Friday night super-off -> Sat 5am off-peak, then Sunday midnight
nc, p = tou.next_change(t(2026,12,12,3,0)); assert (nc, p) == (t(2026,12,12,5), tou.OFF_PEAK), (nc,p)
# DST spring forward 2027-03-14 (Sunday): 1am -> next change 5am
nc, p = tou.next_change(t(2027,3,14,1,0)); assert nc.hour == 5 and nc.day == 14, nc
# DST fall back 2026-11-01 Sunday
nc, p = tou.next_change(t(2026,11,1,0,30)); assert nc.hour == 5 and nc.day == 1, nc
# season change Apr 30 21:00 (winter off) -> May 1 00:00 super (summer) 
nc, p = tou.next_change(t(2026,4,30,21,0)); assert nc == t(2026,5,1,0), nc
print("failures:", bad)
