from http.client import RemoteDisconnected

from tests.support import RadioCase, contribution


def spoken(sid, beat, samples, origin=None):
    item = {'source_id': sid, 'kind': 'spoken', 'start': beat, 'end': beat + len(samples),
            'samples': samples}
    if origin is not None:
        item['master_id'], item['master_start'] = origin
    return item


def project(record):
    return [(part['source_id'], part.get('master_id'), part.get('master_beat'), part['sample'])
            for part in record['contributions']]


class TestRecallRange(RadioCase):
    def arrange(self, action=None):
        first = {'program_id': 'P', 'sources': [
            spoken('X', 1, [5], ('M', 0)),
            spoken('Y', 1, [0], ('OTHER', 1)),
        ]}
        self.post('release', **first)
        self.post('release', program_id='Q', sources=[spoken('Y', 7, [0, 4], ('M', 1))])
        self.post('load', output='main', program_id='P')
        self.post('load', output='hall', program_id='Q')
        return self.move('main', 1)

    def recall(self, action, *, http=200, **changes):
        body = {'request_id': 'R', 'master_id': 'M', 'start': 1, 'end': 2, 'action': action}
        body.update(changes)
        return self.post('recall-range', http=http, **body)

    def test_master_projection_and_legacy(self):
        played = self.arrange()
        self.assertEqual(project(played), [('X', 'M', 0, 5), ('Y', 'OTHER', 1, 0)])
        self.post('release', program_id='Q', sources=[spoken('Y', 7, [0, 4], ('M', 1))])
        legacy = self.post('playback', output='main', program_id='P', beat=1)
        self.assertEqual(project(legacy), [('X', 'M', 0, 5), ('Y', 'OTHER', 1, 0)])

    def test_master_fields_validation(self):
        self.error('release', 400, 'invalid_source_kind', program_id='bad', sources=[
            {'source_id': 'B', 'kind': 'bed', 'start': 1, 'end': 2, 'samples': [1],
             'master_id': 'M', 'master_start': 0}])
        self.error('release', 400, 'invalid_fields', program_id='bad', sources=[
            {'source_id': 'X', 'kind': 'spoken', 'start': 1, 'end': 2, 'samples': [1],
             'master_id': 'M'}])
        self.error('release', 400, 'invalid_fields', program_id='bad', sources=[
            {'source_id': 'X', 'kind': 'spoken', 'start': 1, 'end': 2, 'samples': [1],
             'master_start': 0}])
        self.error('release', 400, 'invalid_integer', program_id='bad', sources=[
            spoken('X', 1, [1], ('M', -1))])
        self.error('release', 400, 'invalid_integer', program_id='bad', sources=[
            spoken('X', 1, [1], ('M', True))])

    def test_pending_holds_preview_and_advance(self):
        self.arrange()
        self.assertEqual(self.recall('open')['status'], 'pending')
        before = self.record('hall', 'Q')
        self.assertEqual(self.post('preview', program_id='Q', beat=7)['status'], 'pending')
        waiting = self.move('hall', 7, 'Q')
        self.assertEqual((waiting['status'], waiting['next_beat']), ('pending', 7))
        self.assertEqual(self.record('hall', 'Q'), before)
        self.post('playback', http=404, output='hall', program_id='Q', beat=7)
        self.assertEqual(project(self.post('preview', program_id='Q', beat=7, exclude='Y')), [])

    def test_success_excludes_matching_contributions(self):
        self.arrange()
        self.assertEqual(self.recall('open')['status'], 'pending')
        receipt = self.recall('resolve')
        self.assertEqual((receipt['status'], receipt['evidence']), ('success', []))
        self.assertEqual(project(self.post('preview', program_id='Q', beat=7)), [])
        played = self.move('hall', 7, 'Q')
        self.assertEqual((played['mix'], project(played)), (0, []))
        adjacent = self.move('hall', 8, 'Q')
        self.assertEqual(project(adjacent), [('Y', 'M', 2, 4)])
        self.post('release', program_id='F', sources=[spoken('W', 3, [0], ('M', 1))])
        self.assertEqual(project(self.post('preview', program_id='F', beat=3)), [])
        self.post('load', output='hall', program_id='F')
        self.assertEqual(project(self.move('hall', 3, 'F')), [])

    def test_zero_in_range_rejects_with_evidence(self):
        self.arrange()
        self.assertEqual(project(self.move('hall', 7, 'Q')), [('Y', 'M', 1, 0)])
        self.recall('open')
        receipt = self.recall('resolve')
        self.assertEqual(receipt['status'], 'rejected')
        expected = {'program_id': 'Q', 'output': 'hall', 'beat': 7,
                    'source_id': 'Y', 'master_beat': 1}
        self.assertEqual(receipt['evidence'], [expected])

    def test_range_outside_airtime_does_not_block(self):
        self.arrange()
        # Range [2, 3) touches no contribution; P already aired M:0 outside it.
        self.recall('open', start=2, end=3)
        played = self.move('hall', 7, 'Q')
        self.assertEqual(project(played), [('Y', 'M', 1, 0)])
        self.assertEqual(self.recall('resolve', start=2, end=3)['status'], 'success')
        self.assertEqual(project(self.post('preview', program_id='P', beat=1)),
                         [('X', 'M', 0, 5), ('Y', 'OTHER', 1, 0)])

    def test_recall_scope_errors(self):
        self.arrange()
        self.recall('open', http=404, master_id='NOPE')
        self.recall('resolve', http=404, master_id='NOPE')
        self.post('recall-status', http=404, request_id='missing')
        self.recall('open', http=400, start=True)
        self.recall('open', http=400, end=1)
        self.recall('open', http=400, start=-1)
        self.recall('open', http=400, master_id='')
        self.post('recall-range', http=400, request_id='R', master_id='M', start=1, end=2,
                  action='open', target='X')
        self.post('recall-range', http=400, request_id='R', master_id='M', start=1, end=2,
                  action='bogus')

    def test_same_request_continuation_and_conflicts(self):
        self.arrange()
        opened = self.recall('open')
        self.assertEqual(self.recall('open'), opened)
        self.assertEqual(opened['status'], 'pending')
        self.assertEqual(self.recall('resolve')['status'], 'success')
        self.recall('resolve', http=409, end=3)
        self.recall('open', http=409, request_id='R2')
        self.post('recall-status', http=404, request_id='R2')
        self.assertEqual(self.recall('resolve'), {**opened, 'status': 'success', 'evidence': []})

    def test_new_draft_policy_and_late_freeze(self):
        self.arrange()
        self.recall('open')
        draft = {'program_id': 'L', 'sources': [
            spoken('Z', 11, [0], ('M', 1)),
            {'source_id': 'B', 'kind': 'bed', 'start': 11, 'end': 12, 'samples': [6]},
        ]}
        changed = {'program_id': 'L', 'sources': [
            spoken('Z', 11, [0], ('M', 1)),
            {'source_id': 'B', 'kind': 'bed', 'start': 11, 'end': 12, 'samples': [9]},
        ]}
        status, reply = self.call('release', **draft)
        self.assertEqual((status, reply), (202, {'program_id': 'L', 'status': 'pending'}))
        self.post('load', http=404, output='main', program_id='L')
        self.assertEqual(self.call('release', **draft)[0], 202)
        self.recall('resolve')
        self.post('release', **changed)
        self.post('load', output='main', program_id='L')
        self.assertEqual(self.move('main', 11, 'L')['mix'], 9)

    def test_frozen_draft_reuses_same_content(self):
        self.arrange()
        body = {'program_id': 'Q', 'sources': [spoken('Y', 7, [0, 4], ('M', 1))]}
        self.assertEqual(self.post('release', **body), {'program_id': 'Q', 'status': 'frozen'})
        self.post('release', http=409, **{'program_id': 'Q',
                                          'sources': [spoken('Y', 7, [0, 4], ('M', 2))]})

    def test_persists_across_reopen(self):
        self.arrange()
        self.recall('open')
        self.reopen()
        self.assertEqual(self.post('recall-status', request_id='R')['status'], 'pending')
        self.assertEqual(self.recall('resolve')['status'], 'success')
        self.reopen()
        self.assertEqual(self.post('recall-status', request_id='R')['status'], 'success')
        self.assertEqual(project(self.post('preview', program_id='Q', beat=7)), [])

    def test_one_order_per_master_after_terminal(self):
        self.arrange()
        self.recall('open')
        self.recall('resolve')
        self.recall('open', http=409, request_id='R2')
        self.recall('resolve', http=409, request_id='R2')

    def test_master_only_in_pending_draft_is_not_accepted(self):
        self.error('recall-range', 404, 'master_not_found', request_id='R', master_id='NEW',
                   start=0, end=1, action='open')

    def test_successful_withdrawal_unblocks_pending_recall(self):
        self.arrange()
        self.recall('open')
        excluded = self.post('preview', program_id='Q', beat=7, exclude='Y')
        self.assertEqual(project(excluded), [])
        self.assertEqual(self.withdraw(target='Y', request_id='local', program_id='Q')['status'], 'success')
        self.assertEqual(project(self.post('preview', program_id='Q', beat=7)), [])
        self.assertEqual(project(self.move('hall', 7, 'Q')), [])
        self.assertEqual(self.recall('resolve')['status'], 'success')

    def test_evidence_lists_both_outputs(self):
        self.arrange()
        self.move('hall', 7, 'Q')
        self.recall('open')
        receipt = self.recall('resolve')
        self.assertEqual(receipt['status'], 'rejected')
        self.assertEqual(receipt['evidence'],
                         [{'program_id': 'Q', 'output': 'hall', 'beat': 7,
                           'source_id': 'Y', 'master_beat': 1}])

    def test_pending_does_not_block_unrelated_beat(self):
        self.arrange()
        self.recall('open')
        self.assertEqual(project(self.post('preview', program_id='Q', beat=8)),
                         [('Y', 'M', 2, 4)])
        held = self.move('hall', 7, 'Q')
        self.assertEqual(held['status'], 'pending')
        self.recall('resolve')
        self.assertEqual(project(self.move('hall', 7, 'Q')), [])
        self.assertEqual(project(self.move('hall', 8, 'Q')), [('Y', 'M', 2, 4)])

    def test_handover_reports_master_beats(self):
        self.arrange()
        signed = self.post('issue', program_id='P', request_id='H')
        main = signed['outputs'][0]
        self.assertEqual(project(main['entries'][0]), [('X', 'M', 0, 5), ('Y', 'OTHER', 1, 0)])
        self.reopen()
        self.assertEqual(self.post('read', handover_id=signed['handover_id']), signed)
