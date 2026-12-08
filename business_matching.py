import math
import re

import pandas as pd


SECTOR_ALIASES = {
    "FinTech": ("fintech", "financial", "finance", "payments", "banking", "bank", "insurtech", "insurance"),
    "HealthTech": ("healthtech", "healthcare", "medical", "life sciences", "biotech", "pharma", "diagnostics"),
    "EdTech": ("edtech", "education", "learning"),
    "AgriTech": ("agritech", "agriculture", "farming", "food and agriculture"),
    "FoodTech": ("foodtech", "food technology", "food science", "food production", "food processing", "food and beverage"),
    "Transportation": ("transportation", "transport", "mobility", "logistics", "automotive", "shipping", "freight", "aviation", "rail"),
    "Real Estate": ("real estate", "realty", "property", "proptech", "commercial property", "residential property", "housing"),
    "SaaS": ("saas", "software", "enterprise applications", "enterprise infrastructure", "cloud", "vertical saas", "grc software", "scm software"),
    "E-commerce": ("e-commerce", "ecommerce", "retail", "marketplace"),
    "AI/ML": ("ai-native", "artificial intelligence", "machine learning", "robotics", "data science", "analytics", "automation", "chatbots", "data center infrastructure"),
}


def sector_matches(candidate_sector, selected_sector, additional_sector_text=""):
    if selected_sector not in SECTOR_ALIASES:
        return False
    candidate_text = " ".join(
        str(value)
        for value in (candidate_sector, additional_sector_text)
        if value is not None and not pd.isna(value)
    )
    candidate_text = _normalize_sector_text(candidate_text)
    padded_candidate = f" {candidate_text} "
    return any(
        f" {_normalize_sector_text(alias)} " in padded_candidate
        for alias in (selected_sector, *SECTOR_ALIASES[selected_sector])
    )


def _normalize_sector_text(value):
    return re.sub(r"[^a-z0-9]+", " ", str(value).casefold()).strip()


def rank_business_matches(businesses, sector, available_funding, limit=10):
    if sector not in SECTOR_ALIASES:
        raise ValueError("Choose a supported business sector")
    if not math.isfinite(available_funding) or available_funding <= 0:
        raise ValueError("Available funding must be a positive finite number")
    if businesses.empty:
        return businesses.assign(match_score=pd.Series(dtype=float))

    candidates = businesses.copy()
    candidates["funding_amount"] = pd.to_numeric(
        candidates["funding_amount"], errors="coerce"
    )
    candidates = candidates[
        candidates["funding_amount"].notna()
        & (candidates["funding_amount"] > 0)
    ].copy()
    if candidates.empty:
        return candidates.assign(match_score=pd.Series(dtype=float))

    candidates = candidates[
        candidates["sector"].map(lambda value: sector_matches(value, sector))
    ].copy()
    if candidates.empty:
        return candidates.assign(match_score=pd.Series(dtype=float))

    funding_fit = (
        candidates["funding_amount"].clip(upper=available_funding)
        / candidates["funding_amount"].clip(lower=available_funding)
    )
    candidates["match_score"] = 0.75 + 0.25 * funding_fit
    return candidates.sort_values(
        ["match_score", "name"], ascending=[False, True]
    ).head(limit)


def rank_investor_matches(investors, sector, funding_required, limit=5):
    if sector not in SECTOR_ALIASES:
        raise ValueError("Choose a supported business sector")
    if not math.isfinite(funding_required) or funding_required <= 0:
        raise ValueError("Funding required must be a positive finite number")
    if investors.empty:
        return investors.assign(match_score=pd.Series(dtype=float))

    candidates = investors.copy()
    candidates["min_funding"] = pd.to_numeric(
        candidates["min_funding"], errors="coerce"
    )
    candidates["max_funding"] = pd.to_numeric(
        candidates["max_funding"], errors="coerce"
    )
    sector_match = candidates.apply(
        lambda row: sector_matches(
            row.get("sector", ""),
            sector,
            f"{row.get('focus', '')} {row.get('all_sectors', '')}",
        ),
        axis=1,
    )
    candidates = candidates[
        sector_match
        & candidates["min_funding"].notna()
        & candidates["max_funding"].notna()
        & (candidates["min_funding"] <= candidates["max_funding"])
        & (candidates["max_funding"] > 0)
    ].copy()
    if candidates.empty:
        return candidates.assign(match_score=pd.Series(dtype=float))

    candidates["matched_sector"] = sector
    distance_to_range = (
        candidates["min_funding"] - funding_required
    ).clip(lower=0) + (
        funding_required - candidates["max_funding"]
    ).clip(lower=0)
    funding_scale = pd.concat(
        [
            candidates["min_funding"].abs(),
            candidates["max_funding"].abs(),
            pd.Series(funding_required, index=candidates.index),
        ],
        axis=1,
    ).max(axis=1)
    candidates["funding_fit"] = (
        1 - distance_to_range / funding_scale
    ).clip(0, 1)
    candidates["match_score"] = 0.75 + 0.25 * candidates["funding_fit"]
    return candidates.sort_values(
        ["match_score", "name"], ascending=[False, True]
    ).head(limit)


def registered_investor_candidates(accounts):
    return pd.DataFrame([
        {
            "account_id": int(account["id"]),
            "name": account["name"],
            "organization": account.get("organization") or "",
            "sector": account["sector"],
            "focus": account["sector"],
            "all_sectors": account["sector"],
            "min_funding": 0.0,
            "max_funding": float(account["funding_amount"]),
            "typical_stage": "Registered investor",
        }
        for account in accounts
        if account["role"] == "investor"
    ], columns=[
        "account_id", "name", "organization", "sector", "focus",
        "all_sectors", "min_funding", "max_funding", "typical_stage",
    ])
