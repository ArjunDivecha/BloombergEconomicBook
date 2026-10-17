"""
=============================================================================
SCRIPT NAME: fetch_riy_pit_membership.py
=============================================================================

DESCRIPTION:
    Fetches point-in-time monthly Russell 1000 Index (RIY) membership from
    Bloomberg using the INDX_MWEIGHT_HIST field with END_DATE_OVERRIDE.
    Produces a CSV with each (date, security) pair for the entire date range
    and a summary CSV with member counts per month.

INPUT FILES:
    None (data is fetched live from Bloomberg Terminal API via blpapi).

OUTPUT FILES:
    /Users/arjundivecha/Dropbox/AAA Backup/A Working/BloomEconomicBook/outputs/r1000_pit_membership.csv
        Point-in-time membership: date, member_code, security for RIY constituents.
    /Users/arjundivecha/Dropbox/AAA Backup/A Working/BloomEconomicBook/outputs/r1000_pit_membership_summary.csv
        Summary with member count per month.

VERSION: 1.0
LAST UPDATED: 2026-06-05
AUTHOR: Arjun Divecha

DEPENDENCIES:
    - numpy, pandas, blpapi
    - Bloomberg Terminal running on Windows VM (Parallels)

USAGE:
    python fetch_riy_pit_membership.py [--start-year 2010] [--end-year 2025]
                                       [--out outputs/r1000_pit_membership.csv]

NOTES:
    - Uses INDX_MWEIGHT_HIST with END_DATE_OVERRIDE for point-in-time accuracy.
    - Output path configurable with --out flag.
    - Requires Bloomberg Terminal to be logged in on the Parallels Windows VM.
=============================================================================
"""

from __future__ import annotations

import argparse
import datetime as dt
from pathlib import Path
from typing import List, Dict

import blpapi
import pandas as pd

DEFAULT_HOST = "10.211.55.3"
DEFAULT_PORT = 8194


def start_session(host: str, port: int) -> blpapi.Session:
    opts = blpapi.SessionOptions()
    opts.setServerHost(host)
    opts.setServerPort(port)
    s = blpapi.Session(opts)
    if not s.start():
        raise RuntimeError(f"Failed to start Bloomberg session at {host}:{port}")
    return s


def open_refdata(session: blpapi.Session) -> blpapi.Service:
    if not session.openService("//blp/refdata"):
        raise RuntimeError("Failed to open //blp/refdata")
    return session.getService("//blp/refdata")


def pull_members_for_date(session: blpapi.Session, asof: pd.Timestamp) -> List[str]:
    svc = open_refdata(session)
    req = svc.createRequest("ReferenceDataRequest")
    req.getElement("securities").appendValue("RIY Index")
    req.getElement("fields").appendValue("INDX_MWEIGHT_HIST")
    ov = req.getElement("overrides").appendElement()
    ov.setElement("fieldId", "END_DATE_OVERRIDE")
    ov.setElement("value", asof.strftime("%Y%m%d"))

    cid = blpapi.CorrelationId(asof.strftime("%Y%m%d"))
    session.sendRequest(req, correlationId=cid)

    members: List[str] = []
    while True:
        ev = session.nextEvent(10000)
        for msg in ev:
            if not msg.correlationIds() or cid not in msg.correlationIds():
                continue
            if not msg.hasElement("securityData"):
                continue
            sd = msg.getElement("securityData")
            if sd.numValues() == 0:
                continue
            sec = sd.getValueAsElement(0)
            if sec.hasElement("fieldData") and sec.getElement("fieldData").hasElement("INDX_MWEIGHT_HIST"):
                bulk = sec.getElement("fieldData").getElement("INDX_MWEIGHT_HIST")
                for i in range(bulk.numValues()):
                    row = bulk.getValueAsElement(i)
                    if row.hasElement("Index Member"):
                        members.append(row.getElementAsString("Index Member"))
        if ev.eventType() == blpapi.Event.RESPONSE:
            break

    return sorted(set(members))


def to_security(member_code: str) -> str:
    return f"{member_code.strip()} Equity"


def main() -> None:
    p = argparse.ArgumentParser(description="Fetch PIT monthly Russell 1000 membership from Bloomberg RIY Index")
    p.add_argument("--start-year", type=int, default=2010)
    p.add_argument("--end-year", type=int, default=2025)
    p.add_argument("--host", type=str, default=DEFAULT_HOST)
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--out", type=str, default="outputs/r1000_pit_membership.csv")
    args = p.parse_args()

    dates = pd.date_range(dt.date(args.start_year, 1, 1), dt.date(args.end_year, 12, 31), freq="ME")
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    session = start_session(args.host, args.port)
    try:
        rows: List[Dict[str, str]] = []
        for i, d in enumerate(dates, start=1):
            members = pull_members_for_date(session, d)
            for m in members:
                rows.append({"date": d.date().isoformat(), "member_code": m, "security": to_security(m)})
            print(f"{d.date().isoformat()} members={len(members)} ({i}/{len(dates)})")

        df = pd.DataFrame(rows).sort_values(["date", "security"]).reset_index(drop=True)
        df.to_csv(out_path, index=False)

        summary = df.groupby("date")["security"].nunique().reset_index(name="member_count")
        summary_path = out_path.with_name(out_path.stem + "_summary.csv")
        summary.to_csv(summary_path, index=False)

        print(f"\nWrote: {out_path}")
        print(f"Wrote: {summary_path}")
    finally:
        session.stop()


if __name__ == "__main__":
    main()
