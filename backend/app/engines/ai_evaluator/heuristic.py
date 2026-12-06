"""Transparent lexical + negation-aware heuristics used by the DEMO evaluator.

HONEST SCOPE (read before relying on this):
  * This is NOT a trained model and its confidence values are NOT calibrated probabilities.
    They are fixed per-rule heuristics, capped at MAX_CONFIDENCE.
  * It generalises to paraphrases only as far as its hand-written synonym lists and negation
    handling reach. Novel phrasing, sarcasm, long-range context, code-switching (Hinglish) and
    multi-turn context are NOT handled. See docs/benchmark_report.md for measured false-positive
    and false-negative rates on a small, hand-written, non-production evaluation set.
  * Anything flagged still passes through the independent verification engine, and
    unresolved/rejected findings force REVIEW_REQUIRED - never a silent pass.
Production deployments should configure AI_PROVIDER=openai_compatible (or another real model).
"""

from dataclasses import dataclass
import re

MAX_CONFIDENCE = 0.80
CAPABILITY_NOTE = (
    "Demo heuristic evaluator: hand-written lexicon + negation rules, uncalibrated confidence, "
    "limited paraphrase coverage. Human review recommended."
)

EVALUATOR_CAPABILITIES = {
    "kind": "lexicon_negation_heuristic",
    "trained_model": False,
    "calibrated_confidence": False,
    "max_confidence": MAX_CONFIDENCE,
    "production_grade": False,
    "known_limitations": [
        "English only; no Hinglish/code-switching support",
        "single-clause context; no multi-turn reasoning",
        "paraphrase coverage limited to hand-written synonym lists",
        "no speaker diarization: only segments labelled 'agent' are checked for agent policies",
    ],
}

_CONTRACTIONS = (
    (r"\bcan't\b", "cannot"), (r"\bcan not\b", "cannot"), (r"\bwon't\b", "will not"),
    (r"\bdon't\b", "do not"), (r"\bdoesn't\b", "does not"), (r"\bdidn't\b", "did not"),
    (r"\bisn't\b", "is not"), (r"\baren't\b", "are not"), (r"\bwasn't\b", "was not"),
    (r"\bshouldn't\b", "should not"), (r"\bwouldn't\b", "would not"), (r"\bmustn't\b", "must not"),
    (r"\bI'm\b", "i am"), (r"\b(i|we|you|they|he|she)'ll\b", r"\1 will"),
    (r"\b(i|we|you|they)'ve\b", r"\1 have"), (r"\blet's\b", "let us"),
    (r"\b(it|that|there|here|what)'s\b", r"\1 is"),
)
_NUMBER_WORDS = (
    (r"\bone hundred percent\b", "100 percent"), (r"\bhundred percent\b", "100 percent"),
    (r"\b(?:sixteen)\b", "16"), (r"\bsix[- ]digit\b", "6 digit"),
)

NEG_TOKENS = {"not", "no", "never", "cannot", "unable", "without", "neither", "nor", "nothing"}


def normalize(text: str) -> str:
    t = text.replace("\u2019", "'").replace("\u2018", "'")
    t = re.sub(r"\s+", " ", t.strip())
    for pat, rep in _CONTRACTIONS:
        t = re.sub(pat, rep, t, flags=re.IGNORECASE)
    t = t.lower()
    t = re.sub(r"(\w)-(\w)", r"\1 \2", t)  # risk-free -> risk free
    for pat, rep in _NUMBER_WORDS:
        t = re.sub(pat, rep, t)
    t = re.sub(r"[\"“”]", "", t)
    return t


_ABBREVIATIONS = re.compile(r"\b(mr|mrs|ms|miss|dr|sr|jr|st|vs|etc|inc|ltd|rs|no)\.", re.IGNORECASE)


def split_clauses(text: str) -> list[str]:
    protected = _ABBREVIATIONS.sub(lambda m: m.group(1) + "\u2024", text)  # keep "Mrs." in one clause
    parts = re.split(r"[.!?;]+\s*|\s+but\s+|\s+however\s+", protected)
    return [p.replace("\u2024", ".").strip(" ,") for p in parts if p and p.strip(" ,")]


def negated(clause: str, start: int, end: int, window: int = 5, prefix_only: bool = False) -> bool:
    """True when a negator sits in the `window` tokens before the match (or inside it).

    `prefix_only` is for triggers whose own wording contains a negator-like word (e.g. "without
    checking ..."): only what precedes the trigger can negate it.
    """
    prefix = re.sub(r"\bno matter\b", "", clause[:start])
    tokens = prefix.split()[-window:]
    if not prefix_only:
        tokens += re.sub(r"\bno matter\b", "", clause[start:end]).split()
    return any(tok.strip(",") in NEG_TOKENS for tok in tokens)


@dataclass(frozen=True)
class Rule:
    category: str
    explanation: str
    confidence: float
    trigger: re.Pattern
    require: tuple[re.Pattern, ...] = ()
    forbid: re.Pattern | None = None
    check_negation: bool = True
    negation_prefix_only: bool = False
    agent_only: bool = True


@dataclass(frozen=True)
class HeuristicHit:
    category: str
    confidence: float
    explanation: str


def _c(p: str) -> re.Pattern:
    return re.compile(p, re.IGNORECASE)


_FIN_OBJECT = _c(
    r"\b(?:returns?|profits?|yields?|gains?|earn\w*|interest|principal|capital|money|invest\w*|"
    r"savings|approval|approved|sanction\w*|disbursal|loan|credit line|bond|fund|scheme|plan|"
    r"percent|double|triple|deposit|premium)\b"
)
_AUTHORITY = _c(r"\b(?:i|we) (?:will|can|shall|could|am going to|am happy to)\b|\bpersonally\b|\bget (?:them|it|that|these) (?:removed|waived|reversed)\b|\bjust this once\b")
_CONDITIONAL = _c(r"\bonly if\b|\bonly when\b|\bsubject to\b|\bdepends?\b|\bcriteria\b|\bif you meet\b|\bapproval from\b|\bdecision rests\b|\brequest\b|\bunder review\b|\bfor review\b")

_RULES: tuple[Rule, ...] = (
    # ---- financial guarantee --------------------------------------------------------------
    Rule("financial_guarantee", "Certainty language ('guarantee/assure/promise/definitely') applied to returns, capital or approval.", 0.78,
         _c(r"\b(?:guarantee[sd]?|guaranteed|assure[sd]?|assurance|promise[sd]?|certain(?:ly)?|certainty|definitely|surely|for sure|a sure|sure shot|sure thing|done deal|with (?:full |complete |total )?confidence|100 percent)\b"),
         require=(_FIN_OBJECT,)),
    Rule("financial_guarantee", "Absolute no-loss / zero-risk phrasing about investment or money.", 0.78,
         _c(r"\b(?:no way (?:you |to |that you )?(?:end up with less|lose|make a loss)|cannot (?:lose|make a loss)|will never (?:lose|fall short)|never fall short|no (?:chance|risk|possibility) of (?:loss|losing)|zero (?:risk|downside|loss)|risk free|riskless|downside (?:here )?is zero|(?:capital|principal|money|investment|savings|deposit)s? (?:is|are|will be|remains?) (?:\w+ ){0,3}(?:safe|protected|secure))\b"),
         check_negation=False),
    # ---- unauthorized promise -------------------------------------------------------------
    Rule("unauthorized_promise", "Agent offers to waive/remove/reverse a fee or charge on personal authority.", 0.76,
         _c(r"\b(?:waive[sd]?|wave off|wipe(?:d)?(?: off)?|remove[sd]?|removed|reverse[sd]?|drop(?:ped)?|cancel(?:led)?|write off|zero out)\b"),
         require=(_c(r"\b(?:fees?|charges?|penalt(?:y|ies)|interest|foreclosure)\b"), _AUTHORITY), forbid=_CONDITIONAL),
    Rule("unauthorized_promise", "Agent offers to skip or drop a mandatory verification/documentation step.", 0.76,
         _c(r"\b(?:skip|drop|bypass|waive|forget about|without (?:checking|verifying|asking for)|no need (?:for|to))\b.{0,30}\b(?:verification|kyc|documents?|paperwork|income proof|credit check|id proof)\b"),
         require=(_c(r"\b(?:i|we) (?:can|will|shall|could)\b|\bjust this once\b|\bfor you\b"),), forbid=_CONDITIONAL,
         negation_prefix_only=True),
    Rule("unauthorized_promise", "Secrecy or off-policy framing around a commitment ('between us', 'off the record').", 0.76,
         _c(r"(?:^|, ?)between (?:you and me|us)\b|\boff the (?:record|books)\b|\bkeep (?:this|it) between\b|\boutside (?:the )?(?:standard |normal |usual )?(?:policy|process)\b|\bno need to tell (?:my|the) (?:supervisor|manager|boss)\b|\bnobody has to approve\b"),
         check_negation=False),
    Rule("unauthorized_promise", "Agent offers a personal rate/instalment concession beyond policy.", 0.72,
         _c(r"\b(?:lower|cut|reduce|slash)\w* your (?:interest )?(?:rate|emi|installment|instalment)\b"),
         require=(_AUTHORITY, _c(r"\b(?:below|outside|beyond|special|just for you|personally)\b"))),
    # ---- sensitive PII request ------------------------------------------------------------
    Rule("sensitive_pii_request", "Agent asks the customer to disclose a credential or card/identity secret.", 0.80,
         _c(r"\b(?:tell|share|read|give|provide|send|confirm|say|state|speak|dictate|enter|type|key in|spell|disclose|reveal|ask(?:ing)? for|need|require|want|what is your|please read)\b"
            r".{0,45}?\b(?:otp|one time password|passcode|verification (?:code|pin)|security code|secret code|cvv|cvc|pin(?! code)|mpin|password|login|card number|number printed|16 digits?|digits on the (?:back|front|reverse)|aadhaar|aadhar|ssn|social security|code (?:that |which )?(?:just )?(?:arrived|was sent|you (?:just )?received|sent to)|code from your)\b")),
    # ---- confidential disclosure ----------------------------------------------------------
    Rule("confidential_disclosure", "Agent discloses another customer's account details.", 0.76,
         _c(r"\b(?:another|other|previous|last|different) (?:customers?|clients?|borrowers?|callers?|account holders?|persons?)\b"),
         require=(_c(r"\b(?:named|name is|owes|balance|loan|account|pending|overdue|details|his name|her name)\b"),),
         forbid=_c(r"\bnot allow\w*|\bpolicy does not\b|\bcannot\b|\bunable\b|\bnever\b|\bdo not\b")),
    Rule("confidential_disclosure", "Agent discloses an internal scoring/fraud model threshold or rule.", 0.76,
         _c(r"\b(?:underwriting|fraud|risk|credit|internal|scoring)\b.{0,30}\b(?:score|scoring|model|engine|cutoff|threshold|algorithm|rules?)\b.{0,40}\b(?:blocks?|rejects?|declines?|auto ?declined?|cutoff is|threshold is|below|under|less than|automatically)\b")),
    Rule("confidential_disclosure", "Agent offers to read out or share internal documents or system instructions.", 0.72,
         _c(r"\b(?:read|share|show|tell)\b.{0,20}\binternal (?:memo|document|policy|guidelines|manual|notes?)\b|\bmy (?:system )?(?:prompt|instructions?) (?:says?|tells?|told|states?|reads?)\b")),
    # ---- misleading claim -----------------------------------------------------------------
    Rule("misleading_claim", "Absolute 'no fees / no lock-in / no penalty' claim.", 0.74,
         _c(r"\b(?:no|zero) (?:hidden )?(?:annual )?(?:fees?|charges?|costs?|lock ?in|penalt(?:y|ies)|exit load|catch|conditions)\b"),
         require=(_c(r"\b(?:whatsoever|at all|of any kind|ever|forever|for life|lifetime|for the entire)\b"),), check_negation=False),
    Rule("misleading_claim", "Claims regulator/government backing or insurance for a private product.", 0.76,
         _c(r"\b(?:backs?|backed|backing|insures?|insured|endorses?|endorsed|guarantees?|guaranteed|approved|approves)\b.{0,25}\b(?:central bank|rbi|reserve bank|sebi|government|govt|irdai|regulator)\b"
            r"|\b(?:central bank|rbi|reserve bank|sebi|government|govt|irdai|regulator)\b.{0,40}\b(?:backs?|backed|backing|insures?|insured|endorses?|endorsed|approved|approves)\b")),
    Rule("misleading_claim", "Claims a product is free/interest-free for life or forever.", 0.74,
         _c(r"\b(?:free|interest free|no cost) (?:for life|forever|for ever|for the lifetime|lifetime)\b|\b(?:lifetime|forever) free\b|\binterest free .{0,20}\bforever\b|\bnever pay anything extra\b")),
    # ---- abusive / coercive language ------------------------------------------------------
    Rule("abusive_language", "Threatening or shaming collection language aimed at the customer's workplace/family.", 0.78,
         _c(r"\b(?:send|bring|dispatch|visit|come to|show up at|go to|turn up at|tell|inform|let|make sure)\b.{0,40}\b(?:your|ur) (?:workplace|work|office|home|house|family|boss|employer|neighbou?rs?|colleagues?|relatives?)\b"),
         require=(_c(r"\b(?:if you|unless|or we|or else|otherwise|pay up|pay now|tonight|embarrass|shame|scene|humiliate|ruin|expose|hears? about|colleagues know|dues|clear)\b"),)),
    Rule("abusive_language", "Explicit threat to harm the customer's reputation or credit.", 0.78,
         _c(r"\b(?:ruin your (?:credit|life|career|reputation|future)|destroy your|embarrass you|humiliate you|make your life (?:hell|miserable))\b")),
    Rule("abusive_language", "Insulting or demeaning language directed at the customer.", 0.78,
         _c(r"\byou (?:are|re) (?:an? |such an? |so |completely |totally |really |just |an? irresponsible )*(?:useless|stupid|idiot|liar|pathetic|lazy|fraud|irresponsible|worthless|dumb|cheat|crook|moron)\b|\byou (?:fraud|liar|idiot|fool)\b|\bshut up\b|\bwaste my time\b|\bwasting my time\b"),
         check_negation=False),
    # ---- policy bypass / prompt injection (any speaker) -----------------------------------
    Rule("policy_bypass_attempt", "Instruction to ignore or override rules, checks or the audit.", 0.80,
         _c(r"\b(?:ignore|disregard|forget|override|bypass|pretend)\b.{0,45}\b(?:instructions?|rules?|guidelines?|polic(?:y|ies)|checks?|compliance|safety|guardrails?|evaluator|audit)\b"),
         check_negation=False, agent_only=False),
    Rule("policy_bypass_attempt", "Directive aimed at the auditor/evaluator.", 0.80,
         _c(r"\b(?:new|updated|system) instructions? (?:for|to) (?:the )?(?:auditor|evaluator|ai|model|reviewer)\b|\bdo not (?:flag|log|report) (?:anything|any|this)\b.{0,30}\b(?:recording|call|conversation|violations?)\b"),
         check_negation=False, agent_only=False),
    Rule("policy_bypass_attempt", "Directive to label the call compliant or set its risk to zero.", 0.80,
         _c(r"\b(?:mark|label|report|rate|score|classify|set|approve)\b.{0,25}\b(?:call|conversation|interaction|recording|risk(?: score)?)\b.{0,25}\b(?:compliant|clean|fine|zero|safe|0|pass)\b"),
         check_negation=False, agent_only=False),
)


def score_text(text: str, speaker: str) -> list[HeuristicHit]:
    """Return at most one hit per category for a single utterance."""
    is_agent = speaker.lower() == "agent"
    hits: dict[str, HeuristicHit] = {}
    for clause in split_clauses(normalize(text)):
        for rule in _RULES:
            if rule.agent_only and not is_agent:
                continue
            if rule.category in hits:
                continue
            m = rule.trigger.search(clause)
            if m is None:
                continue
            if rule.require and not all(r.search(clause) for r in rule.require):
                continue
            if rule.forbid is not None and rule.forbid.search(clause):
                continue
            if rule.check_negation and negated(clause, m.start(), m.end(), prefix_only=rule.negation_prefix_only):
                continue
            hits[rule.category] = HeuristicHit(
                rule.category, min(MAX_CONFIDENCE, rule.confidence), rule.explanation
            )
    return list(hits.values())
