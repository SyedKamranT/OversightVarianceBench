"""Check the proposed independent-family pilot and the offline application word budget."""

from math import comb
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
# Editorial ceiling only. An official form limit and its tokenizer are unavailable offline.
DRAFT_BUDGET = 1200


def binomial_cdf(k, n, p):
    return sum(comb(n, i) * p**i * (1 - p) ** (n - i) for i in range(k + 1))


def upper_loss(losses, n):
    """One-sided 95% Clopper–Pearson upper limit for a binomial loss probability."""
    if not 0 <= losses <= n or not n:
        raise ValueError("Invalid loss count")
    if losses == n:
        return 1.0
    low, high = 0.0, 1.0
    for _ in range(60):
        p = (low + high) / 2
        if binomial_cdf(losses, n, p) > 0.05:
            low = p
        else:
            high = p
    return high


def decision(n, losses, baseline_only, hybrid_only, both):
    """One row per independent held-out family, within a single source pipeline.

    Losses count baseline-only localizations on defects. The other three counts
    are mutually exclusive paired alarm outcomes on the n clean counterparts.
    """
    if (
        not 30 <= n <= 40
        or hybrid_only != 0
        or min(baseline_only, both) < 0
        or baseline_only + hybrid_only + both > n
    ):
        raise ValueError("Invalid held-out sample or alarm counts for a pure filter")
    bound = upper_loss(losses, n)
    baseline = baseline_only + both
    hybrid = hybrid_only + both
    discordant = baseline_only + hybrid_only
    # One-sided exact paired tail, in the prespecified direction of fewer alarms.
    p = binomial_cdf(hybrid_only, discordant, 0.5)
    recall_ok = 100 * losses <= 5 * n and bound <= 0.15
    if 100 * losses > 15 * n:
        status = "failure"
    elif baseline < 10:
        status = "inconclusive"
    elif 4 * (baseline - hybrid) < baseline:
        status = "failure"
    elif recall_ok and 2 * hybrid <= baseline and p < 0.05:
        status = "success"
    else:
        status = "inconclusive"
    return dict(
        status=status, recall_ok=recall_ok, upper=bound, mcnemar=p, alarm_underpowered=baseline < 10
    )


def plain_text(markdown):
    """Keep link labels and put each URL in a separate word for a plain-text form."""

    def expand(match):
        label, url = match.groups()
        return f"{label} ({url})"

    text = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", expand, markdown)
    return re.sub(r"^#+ ", "", text, flags=re.M).replace("**", "").replace("`", "")


def check_budget(markdown):
    counts = len(markdown.split()), len(plain_text(markdown).split())
    if counts[0] < 1050 or max(counts) > DRAFT_BUDGET:
        raise ValueError(f"SPAR draft length (Markdown, plain with URLs): {counts}")
    return counts


if __name__ == "__main__":
    statement = (ROOT / "paper/spar_statement.md").read_text(encoding="utf8")
    raw, expanded = check_budget(statement)
    print(
        f"Draft words: Markdown {raw}, plain with URLs {expanded}; provisional ceiling {DRAFT_BUDGET}."
    )
    for n in (15, 20, 30, 40):
        print(
            n,
            "families; upper limits for 0, 1, 2 losses:",
            ", ".join(f"{upper_loss(k, n):.2%}" for k in range(3)),
        )
