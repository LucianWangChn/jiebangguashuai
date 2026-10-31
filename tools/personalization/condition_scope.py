"""Bounded scope checks for one existing condition; no identities or new world facts."""
import re


STATE = r"休息|睡觉|睡着|睡眠|午睡|出门|不在家|醒了|醒着|醒过来|没睡|未睡|不睡"


def mentions_state(text):
    return bool(re.search(STATE, text))


def clauses(text):
    return [c.strip() for c in re.split(r"[，。；,;\n]|但是|不过|但", text) if c.strip()]


def classify(clause):
    if not mentions_state(clause):
        return None
    if re.search(r"刚才|刚刚|先前|之前|原先|昨天|昨晚|过去", clause) and not re.search(r"现在|目前|此刻|如今", clause):
        return 'HISTORICAL'
    if re.search(r'如果|假如|要是|一旦|只要|以后|每次|休息时|睡觉时|的时候|可能|也许|大概|是不是|是否|吗|[？?“”「」\"]|说[过了]?|不是|并非|不代表|没说', clause):
        return 'UNKNOWN'
    if re.match(r"(?:现在|目前|其实|可是)?我(?:自己)?(?:已经|还|刚|也|正|在|没|不|醒|睡|休息)", clause):
        return 'SELF'
    if re.search(r"(?:没人|没有(?:其他|别的)?人|无人).{0,5}(?:休息|睡)|(?:大家|所有人|其他人|别人).{0,5}(?:都|全).{0,4}(?:醒|没睡|没有休息|没在休息)", clause):
        return 'ALL_AWAKE'
    if re.search(r"出门|不在家", clause):
        return 'DEPARTURE'
    if re.search(r"醒了|醒着|醒过来|没(?:有)?(?:在)?(?:休息|睡)|未睡|不在休息|不睡", clause):
        return 'INDIVIDUAL_AWAKE'
    if re.search(r"(?:室友|家人|有人|他|她|同事|另一位|其他人|别人|同屋|弟弟|妹妹|哥哥|姐姐|爸爸|妈妈).{0,10}(?:休息|睡觉|睡着|午睡|睡眠)", clause):
        return 'OTHER_RESTING'
    return 'UNKNOWN'


def local_facts(text):
    found = [(c, classify(c)) for c in clauses(text)]
    positive = [c for c, kind in found if kind == 'OTHER_RESTING']
    negative = [c for c, kind in found if kind == 'ALL_AWAKE']
    if positive and negative:
        return []
    # An individual waking does not cancel another person's ongoing rest.
    values = [(positive, True), (negative, False), ([c for c, k in found if k == 'DEPARTURE'], False)]
    for candidates, value in values:
        if candidates:
            return [{'key': 'other_resting', 'value': value, 'quote': candidates[0][:200]}]
    return []


def scope_problem(facts, text):
    """Reject unsupported expansion even when the provider quotes only a small substring."""
    kinds = {classify(c) for c in clauses(text)}
    if 'OTHER_RESTING' in kinds and 'ALL_AWAKE' in kinds:
        return '本句同时说有人休息和无人休息，当前情况有冲突。'
    for fact in facts:
        if fact['value'] is None:
            continue
        quoted = {classify(c) for c in clauses(fact['quote'])}
        containers = [c for c in clauses(text) if fact['quote'] in c]
        if containers and all(classify(c) == 'HISTORICAL' for c in containers):
            return '过去的状态不能直接当作现在的情况。'
        if fact['value'] is False:
            if 'OTHER_RESTING' in kinds:
                return '某个人醒了或出门，不能抵消另一个人仍在休息。'
            if not quoted.intersection({'ALL_AWAKE', 'DEPARTURE'}):
                return '只知道自己或某个人醒了，还不能判断其他人是否在休息。'
        elif 'OTHER_RESTING' not in quoted:
            return '这段话还不能明确证明当前有其他人在休息。'
    return None
