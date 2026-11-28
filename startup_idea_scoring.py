import re


_STOP_WORDS = {
    "a", "an", "and", "are", "as", "at", "be", "but", "by", "for", "from",
    "i", "in", "into", "is", "it", "of", "on", "or", "our", "the", "this",
    "to", "we", "with", "you", "will", "they", "their", "that", "which",
}
_PROBLEM_MARKERS = {
    "access", "barrier", "cost", "delay", "difficult", "error", "expensive",
    "inefficient", "lack", "need", "needs", "risk", "shortage", "struggle",
    "waste",
}
_SOLUTION_MARKERS = {
    "app", "application", "automate", "connect", "dashboard", "deliver",
    "automated", "automates", "automating", "connected", "connects",
    "delivered", "delivers", "device", "enabled", "enables", "integrated",
    "integrates", "marketplace", "mobile", "monitored", "monitors",
    "platform", "predicted", "predicting", "predicts", "provided",
    "provides", "sensor", "service", "software", "system", "tool", "web",
    "workflow",
}
_CUSTOMER_MARKERS = {
    "business", "businesses", "clinic", "clinics", "consumer", "consumers",
    "customer", "customers", "developer", "developers", "enterprise",
    "enterprises", "farmer", "farmers", "family", "families", "hospital",
    "hospitals", "manufacturer", "manufacturers", "patient", "patients",
    "retailer", "retailers", "restaurant", "restaurants", "student",
    "students", "teacher", "teachers", "user", "users", "worker", "workers",
}
_VALIDATION_MARKERS = {
    "active users", "growth", "interviews", "launched", "pilot", "preorders",
    "prototype", "retention", "sales", "traction", "validated", "validation",
    "waitlist",
}
_BUSINESS_MODEL_MARKERS = {
    "commission", "contract", "fee", "freemium", "license", "marketplace",
    "paid", "pay per use", "price", "pricing", "revenue", "sales",
    "subscription", "transaction",
}


def _normalize(value):
    return " ".join(re.findall(r"[a-z0-9]+", str(value).casefold()))


def _matching_markers(text, markers):
    normalized = f" {_normalize(text)} "
    return {
        marker
        for marker in markers
        if f" {_normalize(marker)} " in normalized
    }


def _detail_points(text):
    words = {
        word for word in _normalize(text).split()
        if len(word) > 2 and word not in _STOP_WORDS
    }
    return round(min(len(words) / 12, 1) * 18)


def assess_startup_idea(problem_statement, solution):
    problem = str(problem_statement or "")
    solution = str(solution or "")
    combined = f"{problem} {solution}"

    problem_score = _detail_points(problem) + min(
        len(_matching_markers(problem, _PROBLEM_MARKERS)), 2
    ) * 6
    solution_score = _detail_points(solution) + min(
        len(_matching_markers(solution, _SOLUTION_MARKERS)), 2
    ) * 6
    customer_score = min(
        len(_matching_markers(combined, _CUSTOMER_MARKERS)), 2
    ) * 10
    validation_score = min(
        len(_matching_markers(combined, _VALIDATION_MARKERS)), 2
    ) * 5
    business_model_score = min(
        len(_matching_markers(combined, _BUSINESS_MODEL_MARKERS)), 2
    ) * 5
    market_score = validation_score + business_model_score
    score = problem_score + solution_score + customer_score + market_score

    if score < 35:
        rating = "Needs more detail"
    elif score < 60:
        rating = "Early-stage idea"
    elif score < 80:
        rating = "Promisingly defined idea"
    else:
        rating = "Well-specified idea"

    factors = [
        {
            "factor": "Problem definition",
            "score": problem_score,
            "out_of": 30,
            "feedback": (
                "The problem has useful detail."
                if problem_score >= 20
                else "Describe the specific pain, cause, and impact."
            ),
        },
        {
            "factor": "Solution detail",
            "score": solution_score,
            "out_of": 30,
            "feedback": (
                "The solution describes a concrete approach."
                if solution_score >= 20
                else "Explain how the product or service addresses the problem."
            ),
        },
        {
            "factor": "Target customers",
            "score": customer_score,
            "out_of": 20,
            "feedback": (
                "A target customer group is identified."
                if customer_score
                else "Identify who will use or pay for this."
            ),
        },
        {
            "factor": "Validation and business model",
            "score": market_score,
            "out_of": 20,
            "feedback": (
                "The idea mentions validation or a revenue approach."
                if market_score
                else "Add evidence such as pilots, customers, pricing, or revenue."
            ),
        },
    ]
    return {
        "readiness_score": score,
        "rating": rating,
        "factors": factors,
        "notice": (
            "This demo score assesses how well the idea is described. "
            "It is not a statistically validated probability of business success."
        ),
    }
