"""Explain the actual objective comparator without changing its decisions."""
from wotlkbuddy.questing.quest_priority import describe_priority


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
                'quest level (lowest first)', 'objective location known', 'travel distance (nearer first)',
                'journal progress (more is better)', 'objective distance', 'XML order']
        if len(key) - len(labels) == len(base)+2:
            base[0] = 'this camp first; work that fits in a pause; paused quest; long deferrals last'
            base[3:3] = ['temporary deferral', 'deferral expiry']
        return labels + base

    def emit(self, profile, state, current, selected, log):
        if selected is None:
            log('Quest decision: no safe executable objective selected')
            return
        identity = (selected.quest_id, selected.profile_step, type(selected))
        winner = self.evaluated[identity][1] if identity in self.evaluated else self(selected)
        labels = self.labels(winner)
        log('Quest decision: '+('local batching override; ' if self.local_batch else '')+
            'compare in order: '+ ' > '.join(labels))
        log('SELECTED: '+describe_priority(profile,state,current,selected))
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
