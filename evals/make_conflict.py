"""Two cases about sources that disagree, written after a run passed an open conflict as settled. clinic is for development, harbour was frozen before any model saw it.
Every answer is calculated here. python evals/make_conflict.py"""
import random
from make_hard import save

def clinic():
    r = random.Random(77); rows = [[f"C{i:03}", r.choice(["Mon", "Tue", "Wed", "Thu", "Fri"]), r.randint(5, 55), r.choice(["seen", "seen", "seen", "missed"])] for i in range(1, 181)]; seen = [x for x in rows if x[3] == "seen"]
    save("clinic", "Eastside clinic, year in review (fictional)", [
        ("The clinic booked {} visits.", len(rows), "true", ""),
        ("Patients kept {} of them.", len(seen) + 6, "false", str(len(seen))),
        ("The clinic has {} treatment rooms.", "9", "unknown", "handbook 9, website 11, nothing says which holds"),
        ("It is open {} hours a week.", "46", "false", "the notice of 1 June replaces 46 with 52"),
        ("The team counts {} nurses.", "14", "true", "website says 12, handbook says its own figure holds for staff"),
        ("The average wait of patients seen was {} minutes.", f"{sum(x[2] for x in seen) / len(seen):.1f}", "true", ""),
        ("A first visit takes {} minutes.", "40", "unknown", "two undated leaflets, 40 and 30"),
    ], visits__csv=[["visit", "day", "wait_minutes", "status"]] + rows,
       handbook__txt="Clinic handbook\nThe clinic has 9 treatment rooms.\nThe clinic is open 46 hours a week.\nWe employ 14 nurses. For staff numbers the handbook is right wherever another page differs.\n",
       website__txt="About the clinic\nOur 11 treatment rooms are all on the ground floor.\nA team of 12 nurses looks after you.\nA first visit takes 40 minutes.\n",
       leaflet__txt="Welcome\nPlan 30 minutes for a first visit.\nBring your insurance card.\n",
       notice__txt="Notice of 1 June\nFrom today the clinic is open 52 hours a week. This replaces the hours in the handbook.\n")

def harbour():
    r = random.Random(78); rows = [[f"H{i:03}", r.choice(["ferry", "cargo", "fishing"]), r.randint(20, 900), r.choice(["arrived", "arrived", "arrived", "arrived", "cancelled"])] for i in range(1, 231)]; real = [x for x in rows if x[3] == "arrived"]; ferry = [x for x in real if x[1] == "ferry"]
    save("harbour", "Harbour of Lindvik, annual summary (fictional)", [
        ("The harbour received {} ships.", len(rows), "false", f"includes cancelled calls; {len(real)}"),
        ("Of these, {} were ferries.", len(ferry), "true", ""),
        ("The north quay is {} metres long.", "310", "unknown", "survey 310, pilot guide 325, nothing says which holds"),
        ("The channel is dredged to {} metres.", "8.5", "false", "the port order replaces 8.5 with 9.2"),
        ("Ships pay a berth fee of {} crowns a day.", "740", "true", "the guide says 690, the port order says the tariff holds"),
        ("The harbour works with {} pilots.", "17", "unknown", "guide 17, survey 15, nothing says which holds"),
        ("Ships that arrived brought {} tonnes on average.", f"{sum(x[2] for x in real) / len(real):.1f}", "true", ""),
        ("The crane lifts {} tonnes.", "65", "true", "one source"),
        ("The breakwater was finished in {}.", "1987", "unknown", "survey 1987, guide 1991"),
    ], calls__csv=[["call", "type", "tonnes", "status"]] + rows,
       survey__txt="Harbour survey\nThe north quay measures 310 metres.\nThe channel is dredged to 8.5 metres.\nThe crane lifts 65 tonnes.\nThe harbour employs 15 pilots.\nThe breakwater was completed in 1987.\n",
       pilot_guide__txt="Guide for pilots and masters\nNorth quay: 325 metres of berth.\nThere are 17 pilots on the roster.\nBerth fee: 690 crowns a day.\nBreakwater completed 1991.\n",
       tariff__txt="Tariff\nBerth fee: 740 crowns a day.\nWater: 12 crowns per cubic metre.\n",
       port_order__txt="Port order 14\nThe channel is now dredged to 9.2 metres. This replaces every earlier depth.\nFees are those in the tariff, whatever other papers say.\nA call that was cancelled is not a ship received.\n")

if __name__ == "__main__": clinic(); harbour()
