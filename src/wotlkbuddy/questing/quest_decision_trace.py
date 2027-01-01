"""Explain the actual objective comparator without changing its decisions."""
from wotlkbuddy.questing.quest_priority import describe_priority


WHY = (('this camp first', 'he is right beside it'), ('above his level', 'the others are above his level'),
       ('quest level', 'lowest level first'), ('journal progress', 'it is further along'), ('objective distance', 'the nearest'),
       ('set aside', 'the others were set aside before it'), ('geographic death', 'he died near the others'),
       ('lower-level quest', 'lower level than the quest he could hand in'),
       ('eligible local', 'close by, before the long way to a hand-in'))


class QuestDecisionTrace:
    def __init__(self, rank, *, local_batch=False, hazard=False, lower_first=False):
        self.rank = rank
        self.lower_first = lower_first
        self.local_batch = local_batch
        self.hazard = hazard
        self.evaluated = {}

    def __call__(self, candidate):
        key = self.rank(candidate)
        identity = (candidate.quest_id, candidate.profile_step, type(candidate))
        self.evaluated[identity] = (candidate, key)
        return key

    def labels(self, key):
        labels = ['lower-level quest a hand-in waits for'] if self.lower_first else []
        if self.hazard:
            labels.append('geographic death backoff')
        if self.local_batch:
            labels.append('eligible local objective before remote reward')
        base = ['this camp first (within 250 yards, not above his level); objective location known',
                'above his level last', 'least walking (one level lower is worth 400 yards)', 'quest level (lowest first)',
                'journal progress (more is better)', 'objective distance', 'XML order']
        if len(key) - len(labels) == len(base)+1:
            base[0] = 'this camp first; quests set aside last'
            base[1:1] = ['set aside longest ago']
        return labels + base

    def why(self, selected, winner, labels):
        """For the operator: what set it before the next best quest of his."""
        others = sorted(((c, k) for c, k in self.evaluated.values() if c.quest_id != selected.quest_id), key=lambda x: x[1])
        if not others:
            return 'the only one he can work on now'
        other, key = others[0]
        label = next((labels[i] for i, (a, b) in enumerate(zip(winner, key)) if a != b), '')
        if label.startswith('least walking'):
            lower, nearer = winner[-4] < key[-4], winner[-2] < key[-2]
            return ('lowest level and nearest' if lower and nearer else 'a lower level is worth the longer walk' if lower
                    else 'much nearer than a lower one' if winner[-4] > key[-4] else 'the nearest')
        return next((words for start, words in WHY if label.startswith(start)), 'it comes first in the plan')

    def emit(self, profile, state, current, selected, log):
        if selected is None:
            log('Quest decision: no safe executable objective selected')
            return
        identity = (selected.quest_id, selected.profile_step, type(selected))
        winner = self.evaluated[identity][1] if identity in self.evaluated else self(selected)
        labels = self.labels(winner)
        log('Quest decision: '+('local batching override; ' if self.local_batch else '')+
            'compare in order: '+ ' > '.join(labels))
        log('SELECTED: '+describe_priority(profile,state,current,selected)+'; why: '+self.why(selected,winner,labels))
        for candidate, key in sorted(self.evaluated.values(), key=lambda pair: pair[1]):
            if candidate is selected:
                continue
            difference = next((i for i,(a,b) in enumerate(zip(winner,key)) if a!=b),None)
            reason = ('equal rank; selector precedence' if difference is None else
                      f'{labels[difference]} (selected {winner[difference]}, alternative {key[difference]})')
            log('NOT SELECTED: '+describe_priority(profile,state,current,candidate)+
                f'; deciding factor: {reason}')
        if len(self.evaluated)==1:
            log('Quest decision: only one eligible objective reached the comparator')
