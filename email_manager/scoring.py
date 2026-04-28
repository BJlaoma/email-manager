import re
import logging
from datetime import datetime

from .models import EmailMessage, ScoredEmail, ScoringRule

logger = logging.getLogger(__name__)


class RuleEvaluator:
    def evaluate(self, email: EmailMessage, rule: ScoringRule) -> tuple[float, str]:
        raise NotImplementedError


class KeywordEvaluator(RuleEvaluator):
    def evaluate(self, email: EmailMessage, rule: ScoringRule) -> tuple[float, str]:
        field = email.body_text if rule.match_field == "body" else email.subject
        keywords = rule.config.get("keywords", [])
        match_mode = rule.config.get("match_mode", "any")
        case_sensitive = rule.config.get("case_sensitive", False)

        if not keywords:
            return 0.0, "no keywords configured"

        text = field if case_sensitive else field.lower()
        matched = []
        for kw in keywords:
            target = kw if case_sensitive else kw.lower()
            if target in text:
                matched.append(kw)

        if match_mode == "all":
            passed = len(matched) == len(keywords)
        else:
            passed = len(matched) > 0

        detail = f"matched: {matched}" if matched else "no match"
        return (rule.score if passed else 0.0, detail)


class RegexEvaluator(RuleEvaluator):
    def evaluate(self, email: EmailMessage, rule: ScoringRule) -> tuple[float, str]:
        if rule.match_field == "body":
            field = email.body_text
        elif rule.match_field == "sender":
            field = email.sender
        else:
            field = email.subject

        patterns = rule.config.get("patterns", [])
        match_mode = rule.config.get("match_mode", "any")

        if not patterns:
            return 0.0, "no patterns configured"

        matched = []
        for pat in patterns:
            try:
                if re.search(pat, field, re.IGNORECASE):
                    matched.append(pat)
            except re.error as e:
                logger.warning("Invalid regex pattern '%s': %s", pat, e)

        if match_mode == "all":
            passed = len(matched) == len(patterns)
        else:
            passed = len(matched) > 0

        detail = f"matched: {matched}" if matched else "no match"
        return (rule.score if passed else 0.0, detail)


class TimeComplianceEvaluator(RuleEvaluator):
    def evaluate(self, email: EmailMessage, rule: ScoringRule) -> tuple[float, str]:
        if email.date is None:
            return 0.0, "no date"

        cfg = rule.config
        score = 0.0
        reasons = []

        expected_hour_start = cfg.get("expected_hour_start")
        expected_hour_end = cfg.get("expected_hour_end")
        if expected_hour_start is not None and expected_hour_end is not None:
            hour = email.date.hour
            if expected_hour_start <= hour <= expected_hour_end:
                score += rule.score * 0.5
                reasons.append(f"hour {hour} in range [{expected_hour_start}-{expected_hour_end}]")
            else:
                reasons.append(f"hour {hour} outside [{expected_hour_start}-{expected_hour_end}]")

        expected_weekdays = cfg.get("expected_weekdays")
        if expected_weekdays:
            wd = email.date.weekday()
            if wd in expected_weekdays:
                score += rule.score * 0.5
                reasons.append(f"weekday {wd} ok")
            else:
                reasons.append(f"weekday {wd} not in {expected_weekdays}")

        before_deadline = cfg.get("before_deadline")
        if before_deadline:
            try:
                deadline = datetime.fromisoformat(before_deadline)
                if email.date <= deadline:
                    score += rule.score
                    reasons.append("on time")
                else:
                    reasons.append("late")
            except ValueError:
                reasons.append("bad deadline format")

        if not reasons:
            return 0.0, "no compliance rules configured"

        return (round(score, 1), "; ".join(reasons))


class AttachmentCountEvaluator(RuleEvaluator):
    def evaluate(self, email: EmailMessage, rule: ScoringRule) -> tuple[float, str]:
        cfg = rule.config
        count = len(email.attachments)
        reasons = []

        min_count = cfg.get("min")
        max_count = cfg.get("max")
        if min_count is not None and count < min_count:
            return 0.0, f"count {count} < min {min_count}"
        if max_count is not None and count > max_count:
            return 0.0, f"count {count} > max {max_count}"

        expected_exts = cfg.get("expected_extensions", [])
        if expected_exts:
            att_exts = {att.filename.lower().rsplit(".", 1)[-1] if "." in att.filename else ""
                        for att in email.attachments}
            matched = set(expected_exts) & att_exts
            if not matched:
                return 0.0, f"no expected extensions found in {att_exts}"
            reasons.append(f"extensions matched: {matched}")

        reasons.append(f"{count} attachments")
        return (rule.score, "; ".join(reasons))


REGISTRY: dict[str, RuleEvaluator] = {
    "keyword": KeywordEvaluator(),
    "regex": RegexEvaluator(),
    "time_compliance": TimeComplianceEvaluator(),
    "attachment_count": AttachmentCountEvaluator(),
}


class ScoringEngine:
    def __init__(self, rules: list[dict]):
        self.rules = [_make_rule(r) for r in rules]

    def score(self, email: EmailMessage) -> ScoredEmail | None:
        scores = {}
        details = {}
        for rule in self.rules:
            evaluator = REGISTRY.get(rule.type)
            if evaluator is None:
                logger.warning("Unknown rule type '%s' for rule '%s'", rule.type, rule.name)
                continue
            s, d = evaluator.evaluate(email, rule)
            if rule.required and s == 0:
                logger.debug("Email %s failed required rule '%s'", email.uid, rule.name)
                return None
            scores[rule.name] = s
            details[rule.name] = d

        return ScoredEmail(
            email=email,
            scores=scores,
            total_score=sum(scores.values()),
            details=details,
        )

    def score_all(self, emails: list[EmailMessage], threshold: float = 0) -> list[ScoredEmail]:
        results = []
        for email in emails:
            result = self.score(email)
            if result is not None and result.total_score >= threshold:
                results.append(result)
        results.sort(key=lambda x: x.total_score, reverse=True)
        logger.info("Scored %d emails, %d passed threshold %.1f", len(emails), len(results), threshold)
        return results

    def register(self, name: str, evaluator: RuleEvaluator):
        REGISTRY[name] = evaluator


def _make_rule(data: dict) -> ScoringRule:
    return ScoringRule(
        name=data.get("name", "unnamed"),
        type=data.get("type", "keyword"),
        match_field=data.get("field", "body"),
        score=float(data.get("score", 0)),
        required=data.get("required", False),
        config={k: v for k, v in data.items()
                if k not in ("name", "type", "field", "score", "required")},
    )


def load_rules_from_config(scoring_config: dict) -> list[dict]:
    return scoring_config.get("rules", [])
