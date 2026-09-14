"""Generate the synthetic insurance dataset across PostgreSQL and MongoDB,
then emit a ground-truth query suite to dataset/generated/queries.json.

Run with the backend virtualenv, e.g.:
    cd backend && uv run python ../dataset/generate.py --seed 7
"""

from __future__ import annotations

import argparse
import json
import os
import random
from datetime import date, datetime, timedelta
from pathlib import Path

import psycopg
from pymongo import MongoClient

FIRST_NAMES = [
    "Aarav", "Vivaan", "Aditya", "Ishaan", "Kabir", "Ananya", "Diya", "Saanvi",
    "Aadhya", "Myra", "Rohan", "Arjun", "Krishna", "Sai", "Pari", "Anika",
    "Meera", "Neha", "Rahul", "Vikram", "Priya", "Sneha", "Karan", "Nikhil",
]
LAST_NAMES = [
    "Sharma", "Verma", "Patel", "Reddy", "Nair", "Iyer", "Gupta", "Mehta",
    "Joshi", "Desai", "Kapoor", "Chopra", "Bose", "Rao", "Khan", "Singh",
]
POLICY_TYPES = ["auto", "home", "health", "life", "travel"]
CLAIM_STATUS = ["submitted", "under_review", "approved", "rejected", "settled"]
PAYMENT_METHODS = ["card", "netbanking", "upi", "cheque"]
PAYMENT_STATUS = ["completed", "pending", "failed"]
NOTE_TAGS = ["urgent", "fraud", "followup", "inspection", "legal", "routine"]
NOTE_TOPICS = [
    "Verified the incident details with the policyholder.",
    "Flagged possible fraud indicators in the claim documents.",
    "Scheduled a physical inspection of the damaged property.",
    "Requested additional photographs from the claimant.",
    "Confirmed hospital records match the reported treatment.",
    "Legal review required before settlement.",
    "Awaiting the police report to proceed further.",
    "Payment approved after document verification.",
    "Duplicate claim suspected; escalated for review.",
    "Customer followed up about settlement timeline.",
]
CHANNELS = ["email", "phone", "letter", "portal"]


def _iso(d: date | datetime) -> str:
    return d.isoformat()


def generate(seed: int) -> dict[str, list[dict]]:
    rng = random.Random(seed)
    today = date(2024, 1, 1)

    policyholders = []
    for i in range(1, 501):
        first = rng.choice(FIRST_NAMES)
        last = rng.choice(LAST_NAMES)
        policyholders.append(
            {
                "policyholder_id": f"PH{i:05d}",
                "full_name": f"{first} {last}",
                "email": f"{first.lower()}.{last.lower()}{i}@example.com",
                "phone": f"9{rng.randint(100000000, 999999999)}",
                "address": f"{rng.randint(1, 200)} {rng.choice(LAST_NAMES)} Street",
                "date_of_birth": _iso(date(rng.randint(1960, 2000), rng.randint(1, 12), rng.randint(1, 28))),
            }
        )

    policies = []
    for i in range(1, 701):
        holder = rng.choice(policyholders)
        start = today + timedelta(days=rng.randint(0, 900))
        policies.append(
            {
                "policy_id": f"POL{i:05d}",
                "policyholder_id": holder["policyholder_id"],
                "policy_type": rng.choice(POLICY_TYPES),
                "premium": round(rng.uniform(5000, 90000), 2),
                "start_date": _iso(start),
                "end_date": _iso(start + timedelta(days=365)),
                "status": rng.choice(["active", "active", "active", "lapsed", "expired"]),
            }
        )

    claims = []
    for i in range(1, 1001):
        policy = rng.choice(policies)
        cdate = today + timedelta(days=rng.randint(0, 900))
        claims.append(
            {
                "claim_id": f"CLM{i:06d}",
                "claim_no": f"CL-2024-{i:05d}",
                "policy_id": policy["policy_id"],
                "claim_date": _iso(cdate),
                "amount": round(rng.uniform(1000, 500000), 2),
                "status": rng.choice(CLAIM_STATUS),
                "description": rng.choice(NOTE_TOPICS),
            }
        )

    payments = []
    for i in range(1, 2001):
        policy = rng.choice(policies)
        payments.append(
            {
                "payment_id": f"PAY{i:06d}",
                "policy_id": policy["policy_id"],
                "amount": round(rng.uniform(500, 90000), 2),
                "payment_date": _iso(today + timedelta(days=rng.randint(0, 900))),
                "method": rng.choice(PAYMENT_METHODS),
                "status": rng.choice(PAYMENT_STATUS),
            }
        )

    claim_pool = claims[:400]
    notes = []
    for i in range(1, 1501):
        claim = rng.choice(claim_pool)
        notes.append(
            {
                "claim_no": claim["claim_no"],
                "adjuster_name": f"{rng.choice(FIRST_NAMES)} {rng.choice(LAST_NAMES)}",
                "note": rng.choice(NOTE_TOPICS),
                "created_at": _iso(datetime(2024, 1, 1) + timedelta(days=rng.randint(0, 900))),
                "tags": rng.sample(NOTE_TAGS, rng.randint(1, 2)),
            }
        )

    correspondence = []
    for i in range(1, 801):
        claim = rng.choice(claim_pool)
        holder = rng.choice(policyholders)
        correspondence.append(
            {
                "claim_no": claim["claim_no"],
                "channel": rng.choice(CHANNELS),
                "sender_email": holder["email"],
                "subject": f"Regarding claim {claim['claim_no']}",
                "body": rng.choice(NOTE_TOPICS),
                "sent_at": _iso(datetime(2024, 1, 1) + timedelta(days=rng.randint(0, 900))),
            }
        )

    return {
        "policyholders": policyholders,
        "policies": policies,
        "claims": claims,
        "payments": payments,
        "adjuster_notes": notes,
        "correspondence": correspondence,
    }


DDL = """
DROP TABLE IF EXISTS payments, claims, policies, policyholders CASCADE;
CREATE TABLE policyholders (
    policyholder_id TEXT PRIMARY KEY,
    full_name TEXT NOT NULL,
    email TEXT NOT NULL,
    phone TEXT,
    address TEXT,
    date_of_birth DATE
);
CREATE TABLE policies (
    policy_id TEXT PRIMARY KEY,
    policyholder_id TEXT REFERENCES policyholders(policyholder_id),
    policy_type TEXT,
    premium NUMERIC(12,2),
    start_date DATE,
    end_date DATE,
    status TEXT
);
CREATE TABLE claims (
    claim_id TEXT PRIMARY KEY,
    claim_no TEXT UNIQUE,
    policy_id TEXT REFERENCES policies(policy_id),
    claim_date DATE,
    amount NUMERIC(12,2),
    status TEXT,
    description TEXT
);
CREATE TABLE payments (
    payment_id TEXT PRIMARY KEY,
    policy_id TEXT REFERENCES policies(policy_id),
    amount NUMERIC(12,2),
    payment_date DATE,
    method TEXT,
    status TEXT
);
CREATE INDEX idx_claims_policy ON claims(policy_id);
CREATE INDEX idx_policies_holder ON policies(policyholder_id);
CREATE INDEX idx_payments_policy ON payments(policy_id);
"""


def seed_postgres(data: dict[str, list[dict]], dsn: str) -> None:
    with psycopg.connect(dsn, autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute(DDL)
            for table in ("policyholders", "policies", "claims", "payments"):
                rows = data[table]
                columns = list(rows[0].keys())
                placeholders = ", ".join(["%s"] * len(columns))
                sql = f"INSERT INTO {table} ({', '.join(columns)}) VALUES ({placeholders})"
                cur.executemany(sql, [[row[c] for c in columns] for row in rows])
                print(f"  postgres.{table}: {len(rows)} rows")


def seed_mongo(data: dict[str, list[dict]], uri: str, dbname: str) -> None:
    client = MongoClient(uri)
    db = client[dbname]
    for collection in ("adjuster_notes", "correspondence"):
        db[collection].drop()
        rows = data[collection]
        if rows:
            db[collection].insert_many([dict(row) for row in rows])
        db[collection].create_index("claim_no")
        print(f"  mongo.{collection}: {len(rows)} documents")
    client.close()


# ---------------------------------------------------------------------------
# Ground-truth query suite
# Each entry: id, question, category, mode, columns, expected
#   mode "set"      -> compare the set of values found under `columns`
#   mode "contains" -> every expected value must appear somewhere in the result
# ---------------------------------------------------------------------------


def build_suite(data: dict[str, list[dict]]) -> list[dict]:
    ph = data["policyholders"]
    policies = data["policies"]
    claims = data["claims"]
    payments = data["payments"]
    notes = data["adjuster_notes"]
    corr = data["correspondence"]

    policies_by_id = {p["policy_id"]: p for p in policies}
    ph_by_id = {p["policyholder_id"]: p for p in ph}
    claims_by_no = {c["claim_no"]: c for c in claims}

    def policies_of_holder(holder_id):
        return [p["policy_id"] for p in policies if p["policyholder_id"] == holder_id]

    def claim_nos_for_policy(policy_id):
        return {c["claim_no"] for c in claims if c["policy_id"] == policy_id}

    # Pick concrete examples for the slice queries.
    claim = claims[0]
    claim_no = claim["claim_no"]
    slice_policy = policies_by_id[claim["policy_id"]]
    slice_holder = ph_by_id[slice_policy["policyholder_id"]]

    fraud_claim_nos = {
        n["claim_no"] for n in notes if "fraud" in n["note"].lower()
    }
    urgent_claim_nos = {
        n["claim_no"] for n in notes if "urgent" in [t.lower() for t in n["tags"]]
    }
    active_policies = {p["policy_id"] for p in policies if p["status"] == "active"}
    auto_high_premium = {
        p["policy_id"] for p in policies if p["policy_type"] == "auto" and float(p["premium"]) > 50000
    }
    settled_claims = {c["claim_no"] for c in claims if c["status"] == "settled"}
    email_senders = {c["sender_email"] for c in corr}
    holder_emails = {p["email"] for p in ph}

    suite = [
        {
            "id": "q01",
            "question": "List the policy IDs of all active policies.",
            "category": "single-store-postgres",
            "mode": "set",
            "columns": ["policy_id"],
            "expected": sorted(active_policies),
        },
        {
            "id": "q02",
            "question": "List the policy IDs of auto policies with a premium above 50000.",
            "category": "single-store-postgres",
            "mode": "set",
            "columns": ["policy_id"],
            "expected": sorted(auto_high_premium),
        },
        {
            "id": "q03",
            "question": "List the claim numbers of all settled claims.",
            "category": "single-store-postgres",
            "mode": "set",
            "columns": ["claim_no"],
            "expected": sorted(settled_claims),
        },
        {
            "id": "q04",
            "question": f"Show the claim details for claim {claim_no}.",
            "category": "single-store-postgres",
            "mode": "contains",
            "columns": ["claim_no"],
            "expected": [claim_no],
        },
        {
            "id": "q05",
            "question": f"List all policies belonging to policyholder {slice_holder['policyholder_id']}.",
            "category": "single-store-postgres",
            "mode": "set",
            "columns": ["policy_id"],
            "expected": sorted(policies_of_holder(slice_holder["policyholder_id"])),
        },
        {
            "id": "q06",
            "question": f"List the adjuster notes for claim {claim_no}.",
            "category": "single-store-mongo",
            "mode": "contains",
            "columns": ["claim_no"],
            "expected": [claim_no],
        },
        {
            "id": "q07",
            "question": "List all correspondence sent via the email channel.",
            "category": "single-store-mongo",
            "mode": "contains",
            "columns": ["channel"],
            "expected": ["email"],
        },
        {
            "id": "q08",
            "question": f"Find all claims whose adjuster notes mention fraud.",
            "category": "cross-store-join",
            "mode": "set",
            "columns": ["claim_no"],
            "expected": sorted(fraud_claim_nos),
        },
        {
            "id": "q09",
            "question": "Find all claims that have adjuster notes tagged urgent.",
            "category": "cross-store-join",
            "mode": "set",
            "columns": ["claim_no"],
            "expected": sorted(urgent_claim_nos),
        },
        {
            "id": "q10",
            "question": f"Compile the case file for claim {claim_no}: the claim, its policyholder email, and adjuster notes.",
            "category": "cross-store-join",
            "mode": "contains",
            "columns": ["claim_no"],
            "expected": [claim_no],
        },
        {
            "id": "q11",
            "question": f"List the payment history for the policy of claim {claim_no}.",
            "category": "cross-store-join",
            "mode": "contains",
            "columns": ["payment_id"],
            "expected": sorted(
                p["payment_id"] for p in payments if p["policy_id"] == claim["policy_id"]
            ),
        },
        {
            "id": "q12",
            "question": "Find policyholders who filed more than 4 claims.",
            "category": "cross-store-aggregate",
            "mode": "contains",
            "columns": ["policyholder_id"],
            "expected": _holders_with_many_claims(ph, policies, claims, 4),
        },
        {
            "id": "q13",
            "question": "List the claim numbers of all rejected claims that have adjuster notes.",
            "category": "cross-store-join",
            "mode": "contains",
            "columns": ["claim_no"],
            "expected": sorted(
                {c["claim_no"] for c in claims if c["status"] == "rejected"}
                & {n["claim_no"] for n in notes}
            ),
        },
        {
            "id": "q14",
            "question": "List the distinct email addresses that appear as correspondence senders.",
            "category": "single-store-mongo",
            "mode": "set",
            "columns": ["sender_email"],
            "expected": sorted(email_senders),
        },
        {
            "id": "q15",
            "question": f"Which correspondence senders are also registered policyholders?",
            "category": "entity-resolution",
            "mode": "contains",
            "columns": ["sender_email", "email"],
            "expected": sorted(email_senders & holder_emails),
        },
        {
            "id": "q16",
            "question": "List the policy IDs that have at least one failed payment.",
            "category": "single-store-postgres",
            "mode": "set",
            "columns": ["policy_id"],
            "expected": sorted(
                {p["policy_id"] for p in payments if p["status"] == "failed"}
            ),
        },
        {
            "id": "q17",
            "question": "Show all health policies with premium below 10000.",
            "category": "single-store-postgres",
            "mode": "set",
            "columns": ["policy_id"],
            "expected": sorted(
                p["policy_id"]
                for p in policies
                if p["policy_type"] == "health" and float(p["premium"]) < 10000
            ),
        },
        {
            "id": "q18",
            "question": "List the adjuster notes that have the legal tag.",
            "category": "single-store-mongo",
            "mode": "contains",
            "columns": ["tags"],
            "expected": ["legal"],
        },
        {
            "id": "q19",
            "question": f"List the policies and payment totals for policyholder {slice_holder['policyholder_id']}.",
            "category": "cross-store-join",
            "mode": "contains",
            "columns": ["policy_id"],
            "expected": sorted(policies_of_holder(slice_holder["policyholder_id"])),
        },
        {
            "id": "q20",
            "question": "Find the email addresses of policyholders who have an approved claim.",
            "category": "cross-store-join",
            "mode": "contains",
            "columns": ["email"],
            "expected": _emails_with_approved_claim(ph, policies, claims),
        },
        {
            "id": "q21",
            "question": "How many claims are currently under review?",
            "category": "single-store-aggregate",
            "mode": "contains",
            "columns": ["count", "n", "total"],
            "expected": [sum(1 for c in claims if c["status"] == "under_review")],
        },
        {
            "id": "q22",
            "question": "How many correspondence items are there in total?",
            "category": "single-store-aggregate",
            "mode": "contains",
            "columns": ["count", "n", "total"],
            "expected": [len(corr)],
        },
    ]
    return suite


def _holders_with_many_claims(ph, policies, claims, threshold) -> list[str]:
    policy_to_holder = {p["policy_id"]: p["policyholder_id"] for p in policies}
    counts: dict[str, int] = {}
    for claim in claims:
        holder = policy_to_holder.get(claim["policy_id"])
        if holder:
            counts[holder] = counts.get(holder, 0) + 1
    return sorted(h for h, n in counts.items() if n > threshold)


def _emails_with_approved_claim(ph, policies, claims) -> list[str]:
    ph_by_id = {p["policyholder_id"]: p for p in ph}
    policy_to_holder = {p["policy_id"]: p["policyholder_id"] for p in policies}
    emails = set()
    for claim in claims:
        if claim["status"] == "approved":
            holder_id = policy_to_holder.get(claim["policy_id"])
            holder = ph_by_id.get(holder_id)
            if holder:
                emails.add(holder["email"])
    return sorted(emails)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--pg-dsn", default=os.getenv(
        "DATASET_PG_DSN", "postgresql://insurance:insurance@localhost:55432/insurance"))
    parser.add_argument("--mongo-uri", default=os.getenv(
        "DATASET_MONGO_URI", "mongodb://localhost:27018"))
    parser.add_argument("--mongo-db", default="insurance")
    parser.add_argument("--out", default=str(Path(__file__).parent / "generated"))
    args = parser.parse_args()

    print(f"Generating dataset (seed={args.seed})...")
    data = generate(args.seed)
    print("Seeding PostgreSQL...")
    seed_postgres(data, args.pg_dsn)
    print("Seeding MongoDB...")
    seed_mongo(data, args.mongo_uri, args.mongo_db)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    suite = build_suite(data)
    suite_path = out_dir / "queries.json"
    suite_path.write_text(json.dumps(suite, indent=2))
    print(f"Wrote {len(suite)} ground-truth queries to {suite_path}")


if __name__ == "__main__":
    main()
