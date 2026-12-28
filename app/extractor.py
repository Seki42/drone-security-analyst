import re
from collections.abc import Iterator
from dataclasses import dataclass

TOKEN = re.compile(r'\[[A-Za-z0-9][A-Za-z0-9_-]{0,31}\]|[\w]+(?:[-\'][\w]+)*')
CLAUSE_BOUNDARY = re.compile(r'[.!;\n]+|\b(?:but|while|whereas)\b', re.IGNORECASE)
OBJECTS = {
    'person': 'person', 'people': 'person', 'pedestrian': 'person', 'pedestrians': 'person',
    'vehicle': 'vehicle', 'vehicles': 'vehicle', 'van': 'vehicle', 'vans': 'vehicle',
    'truck': 'truck', 'trucks': 'truck', 'lorry': 'truck', 'lorries': 'truck',
    'car': 'car', 'cars': 'car', 'sedan': 'car', 'sedans': 'car',
    'smoke': 'smoke',
}
ACTIONS = {
    'enter': 'enter', 'enters': 'enter', 'entering': 'enter', 'entered': 'enter',
    'arrives': 'enter', 'arriving': 'enter', 'arrived': 'enter',
    'exit': 'exit', 'exits': 'exit', 'exiting': 'exit', 'exited': 'exit',
    'leaves': 'exit', 'leaving': 'exit', 'left': 'exit', 'departs': 'exit',
    'park': 'parked', 'parks': 'parked', 'parked': 'parked', 'parking': 'parked',
    'walk': 'walking', 'walks': 'walking', 'walking': 'walking', 'walked': 'walking',
    'stand': 'standing', 'stands': 'standing', 'standing': 'standing', 'stood': 'standing',
    'moves': 'moving', 'moving': 'moving', 'drives': 'moving', 'driving': 'moving',
    'remains': 'present', 'stays': 'present', 'visible': 'present', 'seen': 'present',
    'clears': 'cleared', 'cleared': 'cleared', 'dissipates': 'cleared', 'dissipated': 'cleared',
}
MODIFIERS = {'a', 'an', 'the', 'another'}
AUXILIARIES = {'is', 'are', 'was', 'were', 'has', 'have', 'still', 'remains'}
UNCERTAIN = {'no', 'not', 'without', 'never', 'none', 'absent', 'neither', 'nor', 'unknown',
             'possible', 'possibly', 'maybe', 'perhaps', 'suspected', 'might', 'may', 'could',
             'unclear', 'unconfirmed', 'whether', 'appears', 'looks', 'seems', 'if', 'report', 'will', 'would',
             'reports', 'reported', 'says', 'said', 'claims', 'claimed', 'uncertain', 'apparently',
             'potential', 'potentially', 'unlikely', 'unverified', 'doubtful', 'uncertainty', 'likely',
             'resembling', 'resembles', 'like', 'reads', 'imagine', 'pretend', 'suppose', 'supposed'}
SMOKE_PREFIX = {
    'a', 'the', 'some', 'there', 'is', 'was', 'has', 'been', 'of', 'plume', 'cloud', 'wisp', 'wisps',
    'puff', 'column', 'thick', 'thin', 'faint', 'light', 'heavy', 'dense', 'dark', 'black', 'white',
    'grey', 'gray', 'small', 'large', 'visible', 'more',
}
ZONES = {
    ('main', 'gate'): 'Main Gate', ('parking',): 'Parking', ('garage',): 'Garage',
    ('loading', 'bay'): 'Loading Bay', ('perimeter',): 'Perimeter',
}
LOCATIVES = {'at', 'in', 'near', 'by', 'inside', 'from', 'through', 'into', 'around'}
SMOKE_CUES = LOCATIVES | {
    'visible', 'seen', 'rising', 'rises', 'observed', 'detected', 'present', 'billows', 'billowing',
    'drifting', 'drifts', 'coming', 'emerging', 'clears', 'cleared', 'dissipates', 'dissipated',
}


@dataclass(frozen=True)
class Observation:
    object_type: str
    descriptor: str
    track_id: str | None
    object_zone: str | None
    action: str
    association: str
    evidence: str


def evidence_clauses(caption: str) -> Iterator[str]:
    for sentence in CLAUSE_BOUNDARY.split(caption):
        if '?' in sentence:
            sentence = sentence.rsplit('?', 1)[1]
        tokens = list(TOKEN.finditer(sentence))
        start = start_index = 0
        for index, token in enumerate(tokens[:-1]):
            if token.group().casefold() != 'and':
                continue
            prefix = {item.group().casefold() for item in tokens[start_index:index]}
            next_word = tokens[index + 1].group().casefold()
            new_subject = next_word in MODIFIERS or next_word in OBJECTS or next_word == 'no'
            if new_subject and prefix.intersection(OBJECTS) and prefix.intersection(ACTIONS.keys() | LOCATIVES):
                yield sentence[start:token.start()].strip(' ,\t')
                start = token.end()
                start_index = index + 1
        yield sentence[start:].strip(' ,\t')


def caption_zone(words: list[str], action: str) -> str | None:
    candidates = [index + 1 for index, word in enumerate(words) if word in LOCATIVES]
    if action in {'enter', 'exit'}:
        candidates.insert(0, 0)
    for index in candidates:
        if words[index:index + 1] == ['the']:
            index += 1
        for label, zone in ZONES.items():
            if tuple(words[index:index + len(label)]) == label:
                return zone
    return None


def extract_observations(caption: str) -> list[Observation]:
    """Read supported subject, action and zone phrases from synthetic caption clauses."""
    observations = []
    for evidence in evidence_clauses(caption):
        tokens = list(TOKEN.finditer(evidence))
        words = [token.group().casefold() for token in tokens]
        if set(words).intersection(UNCERTAIN) or any(word.endswith("n't") for word in words):
            continue
        subject = next((index for index, word in enumerate(words) if word in OBJECTS), None)
        if subject is None:
            continue
        prefix = words[:subject]
        object_type = OBJECTS[words[subject]]
        if object_type == 'smoke':
            if not set(prefix).issubset(SMOKE_PREFIX):
                continue
        elif set(prefix).intersection(LOCATIVES | ACTIONS.keys()):
            continue
        first = 1 if prefix and prefix[0] in MODIFIERS else 0
        descriptor = evidence[tokens[first].start():tokens[subject].end()]
        tail = words[subject + 1:]
        track_id = None
        if tail and tail[0].startswith('['):
            track_id = tokens[subject + 1].group()[1:-1]
            tail = tail[1:]

        action = 'present'
        while tail and tail[0] in AUXILIARIES:
            tail = tail[1:]
        if object_type == 'smoke' and tail and tail[0] not in SMOKE_CUES:
            continue
        if tail and tail[0] in ACTIONS:
            action = ACTIONS[tail[0]]
            tail = tail[1:]
        if action == 'cleared' and object_type != 'smoke':
            continue

        observations.append(Observation(
            object_type=object_type,
            descriptor=descriptor,
            track_id=track_id,
            object_zone=caption_zone(tail, action),
            action=action,
            association='explicit' if track_id else 'unknown',
            evidence=evidence,
        ))
    return observations
