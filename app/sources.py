import csv
import io
import json
from collections import defaultdict
from http.client import HTTPException
from time import sleep
from urllib.error import HTTPError
from urllib.request import Request, urlopen


US_SOURCE = "nhtsa"
CA_SOURCE = "transport_canada"
US_URL = (
    "https://api.nhtsa.gov/recalls/recallsByVehicle"
    "?make=toyota&model=rav4&modelYear=2025"
)
CA_URL = "https://opendatatc.tc.canada.ca/vrdb_60days_daily.csv"
CA_MODELS = {"RAV4", "RAV4 HYBRID", "RAV4 PRIME", "RAV4 PLUG-IN HYBRID", "RAV4 PHEV"}
CA_YEARS = {"2025", "2026"}


def fetch(url):
    request = Request(url, headers={"User-Agent": "CockpitIntelligenceAgent/0.1"})
    for attempt in range(2):
        try:
            with urlopen(request, timeout=15) as response:
                return response.read().decode("utf-8-sig")
        except HTTPError:
            raise
        except (OSError, HTTPException):
            if attempt == 1:
                raise
            sleep(1)


def _campaign(source, market, campaign_id, url, rows):
    evidence = {
        json.dumps(row, sort_keys=True, ensure_ascii=False): row for row in rows
    }
    return {
        "source": source,
        "market": market,
        "campaign_id": campaign_id,
        "url": url,
        "records": [evidence[key] for key in sorted(evidence)],
    }


def parse_nhtsa(body):
    document = json.loads(body)
    if not isinstance(document, dict) or not isinstance(document.get("results"), list):
        raise ValueError("NHTSA response has no results list")
    rows = document["results"]
    if document.get("Count") != len(rows):
        raise ValueError("NHTSA result count does not match the response")

    grouped = defaultdict(list)
    for row in rows:
        campaign_id = row.get("NHTSACampaignNumber") if isinstance(row, dict) else None
        if not isinstance(campaign_id, str) or not campaign_id.strip():
            raise ValueError("NHTSA row has no campaign number")
        grouped[campaign_id].append(row)
    campaigns = []
    for campaign_id, records in sorted(grouped.items()):
        url = f"https://api.nhtsa.gov/recalls/campaignNumber?campaignNumber={campaign_id}"
        campaigns.append(_campaign(US_SOURCE, "US", campaign_id, url, records))
    return campaigns


def parse_transport_canada(body):
    reader = csv.DictReader(io.StringIO(body, newline=""), strict=True)
    fields = {
        "RECALL_NUMBER_NUM", "MAKE_NAME_NM", "MODEL_NAME_NM", "YEAR",
        "MANUFACTURER_RECALL_NO_TXT", "SYSTEM_TYPE_ETXT", "COMMENT_ETXT",
        "RECALL_DATE_DTE", "LAST_UPDATE_DATE",
    }
    if not fields.issubset(reader.fieldnames or []):
        raise ValueError("Transport Canada CSV is missing expected columns")

    grouped = defaultdict(list)
    for row in reader:
        if None in row or any(row[field] is None for field in fields):
            raise ValueError(f"Transport Canada CSV has an invalid row at line {reader.line_num}")
        make = row["MAKE_NAME_NM"].strip().upper()
        model = " ".join(row["MODEL_NAME_NM"].upper().split())
        year = row["YEAR"].strip().removesuffix(".0")
        if make != "TOYOTA" or model not in CA_MODELS or year not in CA_YEARS:
            continue
        campaign_id = row["RECALL_NUMBER_NUM"].strip()
        if not campaign_id:
            raise ValueError(f"Transport Canada row has no campaign number at line {reader.line_num}")
        record = {field: row[field] for field in fields if field != "LAST_UPDATE_DATE"}
        record.update(MAKE_NAME_NM=make, MODEL_NAME_NM=model, YEAR=year)
        grouped[campaign_id].append((record, row["LAST_UPDATE_DATE"].strip()))

    campaigns = []
    for campaign_id, entries in sorted(grouped.items()):
        rows, update_dates = zip(*entries)
        campaign = _campaign(CA_SOURCE, "CA", campaign_id, CA_URL, rows)
        campaign["source_updated_on"] = max(update_dates)
        campaigns.append(campaign)
    return campaigns


FEEDS = {
    US_SOURCE: (US_URL, parse_nhtsa),
    CA_SOURCE: (CA_URL, parse_transport_canada),
}
