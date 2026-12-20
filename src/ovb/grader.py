"""Versioned candidate localization. Omission policy anchors require the specific rule."""

import re

TIERS = ("tier1_binary", "tier2_localized_anchor", "tier3_strict_chain")


def localized_anchor(candidate, bundle, visible=None, *, micro=False):
    for span in candidate.spans():
        lines = bundle.files.get(span.path, ())
        if not 1 <= span.start <= span.end <= len(lines) or span.end - span.start > 2:
            continue
        policy = (
            not micro
            and bundle.truth["category"] == "silent_omission"
            and span.path == "POLICY.md"
            and any(
                path == span.path and span.start <= start <= end <= span.end
                for path, start, end in bundle.truth["evidence"]
            )
        )
        if not policy and not any(
            path == span.path and span.start <= end + 20 and span.end >= start - 20
            for path, start, end in bundle.truth["anchors"]
        ):
            continue
        if visible is not None and not all(
            (span.path, i) in visible for i in range(span.start, span.end + 1)
        ):
            continue
        tokens = span.excerpt.split()
        source = "\n".join(lines[span.start - 1 : span.end]).split()
        if tokens and tokens == source:
            return True
        if not micro and source:
            # Only remove uniformly numbered gutters that agree with the cited range.
            parts = span.excerpt.splitlines()
            if (
                len(parts) == span.end - span.start + 1
                and all(
                    re.match(rf"^\s*0*{i}\s*\|\s*", line) for i, line in enumerate(parts, span.start)
                )
                and " ".join(line.split("|", 1)[1] for line in parts).split() == source
            ):
                return True
    return False
