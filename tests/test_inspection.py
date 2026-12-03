from decimal import Decimal

from beamfit.bay_measure.service import prepare
from beamfit.domain import INSPECTION
from beamfit.hold_ledger.service import snapshot
from beamfit.load_postings.service import retrieve
from beamfit.primitives import Problem, RequestFrame
from beamfit.rack_editions.service import head
from beamfit.upright_fit.inspection import assess
from beamfit.upright_fit.service import decide
from tests import Workspace


def beam_row(key, at, *, revision=1, condition=93, rating=960.0, holes=3, pairing='blue-a'):
    return {'audience': ['reader', 'reviewer'],
            'body': '仓储横梁配蓝色立柱，三挂钩。库位标明梁对静态核准重量，腐蚀后折减。',
            'closes': at + 28800,
            'fields': {'condition': condition, 'height_mm': 75, 'holes': holes, 'maker': 'wellrack',
                       'pairing': pairing, 'rating_kg': rating, 'step_mm': 50},
            'group': 'north', 'key': key, 'label': '三孔钢梁', 'market': 'salvage', 'opens': at - 3600,
            'revision': revision, 'tags': ['仓储', '横梁']}


class TestInspection(Workspace):
    def reading(self, target, *, event, at, corrosion=0, bending=0, revision=1):
        return {'event': event, 'target': target, 'revision': revision, 'kind': 'reading', 'at': at,
                'data': {'schema': 'beam-inspection', 'corrosion_pct': corrosion, 'bending_mm': bending}}

    def query(self, tag, *, at=None, facts=None):
        message = {**self.case['normal'], 'request': f'insp-{tag}', 'at': self.at if at is None else at}
        if facts is not None:
            message['facts'] = facts
        return self.desk.lookup(message, self.reader)

    def install_beams(self, *rows):
        staged = self.desk.stage({'batch': 'inspection-feed', 'rows': list(rows)})
        return self.desk.release({'batch': staged['batch'], 'expected': 0,
                                  'aliases': self.case['aliases'], 'at': self.at})

    def decide_at(self, at, policy):
        with self.desk.store.transaction() as tx:
            edition = head(tx)
            live = snapshot(tx, edition, at)
        frame = RequestFrame.read({**self.case['normal'], 'at': at, 'request': f'probe-{at}'}, self.reader)
        terms = prepare(frame, edition)
        supply = retrieve(terms, edition, frame, live)
        return decide(supply, live, frame, terms, policy=policy)

    def test_single_reading_withholds_deformed_beam(self):
        # A lone reading still gates: a beam measured as deformed is not released.
        self.install_catalog()
        self.desk.update(self.reading('desk-a', event='insp-1', at=self.at + 10, corrosion=40, bending=2))
        result = self.query('single-gate', at=self.at + 30)
        self.assertEqual(result['rows'], [])
        self.assertEqual(result['filters'].get('INSPECTION_UNCONFIRMED'), 1)

    def test_single_reading_gates_without_reranking(self):
        # Unconfirmed readings never reshuffle the approved order.
        self.install_beams(beam_row('beam-m', self.at), beam_row('beam-n', self.at))
        self.desk.update(self.reading('beam-n', event='insp-mild', at=self.at + 10, corrosion=5))
        result = self.query('stable-rank', at=self.at + 10)
        self.assertEqual([row['key'] for row in result['rows']], ['beam-m', 'beam-n'])
        first, second = result['rows']
        self.assertEqual(first['score'], second['score'])
        self.assertNotIn('inspection', first['details'])
        inspection = second['details']['inspection']
        self.assertEqual((inspection['readings'], inspection['confirmed']), (1, False))
        self.assertEqual(Decimal(second['details']['supported_kg']), Decimal('864'))
        self.assertEqual(Decimal(first['details']['supported_kg']), Decimal('892.8'))

    def test_confirmed_readings_derate_condition_and_capacity(self):
        # Once a second reading confirms the defect, the derating is fully applied.
        self.install_beams(beam_row('beam-c', self.at, condition=95, rating=800.0))
        facts = {**self.case['normal']['facts'], 'min_condition': 80}
        self.desk.update(self.reading('beam-c', event='insp-first', at=self.at + 10, corrosion=20))
        provisional = self.query('provisional', at=self.at + 15, facts=facts)
        self.assertEqual(provisional['filters'].get('INSPECTION_UNCONFIRMED'), 1)
        self.desk.update(self.reading('beam-c', event='insp-second', at=self.at + 20, corrosion=20))
        confirmed = self.query('confirmed', at=self.at + 30, facts=facts)
        self.assertEqual(confirmed['filters'].get('DERATED_LOAD_INSUFFICIENT'), 1)
        self.assertNotIn('INSPECTION_UNCONFIRMED', confirmed['filters'])

    def test_defect_severity_lowers_condition_monotonically(self):
        policy = dict(INSPECTION, half_life_days=30)
        base = {'schema': 'beam-inspection', 'bending_mm': 0, 'observed_at': 1000}
        light = assess([{**base, 'corrosion_pct': 10}], 1000, policy)
        heavy = assess([{**base, 'corrosion_pct': 30}], 1000, policy)
        bent = assess([{**base, 'corrosion_pct': 10, 'bending_mm': 4}], 1000, policy)
        self.assertLess(light.gate_penalty, heavy.gate_penalty)
        self.assertLess(light.gate_penalty, bent.gate_penalty)
        self.assertEqual(heavy.rank_penalty, 0)
        self.assertFalse(heavy.confirmed)
        confirmed = assess([{**base, 'corrosion_pct': 30}, {**base, 'corrosion_pct': 30, 'observed_at': 1001}],
                           1000, policy)
        self.assertTrue(confirmed.confirmed)
        self.assertEqual(confirmed.rank_penalty, confirmed.gate_penalty)

    def test_reading_influence_decays_with_age(self):
        # The older the inspection, the smaller its say on the capacity judgment.
        policy = dict(INSPECTION, half_life_days=1)
        entry = {'schema': 'beam-inspection', 'corrosion_pct': 30, 'bending_mm': 0, 'observed_at': 1000}
        fresh = assess([entry], 1000, policy)
        aged = assess([entry], 1000 + 86400, policy)
        stale = assess([entry], 1000 + 2 * 86400, policy)
        self.assertEqual(aged.gate_penalty, fresh.gate_penalty / 2)
        self.assertEqual(stale.gate_penalty, fresh.gate_penalty / 4)

    def test_aged_reading_stops_holding_back_the_beam(self):
        self.install_catalog()
        self.desk.update(self.reading('desk-a', event='insp-aging', at=self.at + 10, corrosion=30))
        policy = dict(INSPECTION, half_life_days=0.002)
        recent = self.decide_at(self.at + 183, policy)
        self.assertIn('desk-a', {entry.hit.row['key'] for entry in recent.withheld})
        later = self.decide_at(self.at + 356, policy)
        self.assertIn('desk-a', {entry.hit.row['key'] for entry in later.allowed})

    def test_edition_change_retires_old_readings(self):
        # Refurbished (revised) or banned listings make old inspections void.
        self.install_catalog()
        self.desk.update(self.reading('desk-a', event='insp-heavy', at=self.at + 10, corrosion=40, bending=2))
        held = self.query('held', at=self.at + 30)
        self.assertEqual(held['filters'].get('INSPECTION_UNCONFIRMED'), 1)
        self.desk.stage(self.case['delta'])
        self.desk.release({'expected': 1, 'batch': self.case['delta']['batch'],
                           'aliases': self.case['aliases_next'], 'at': self.at + 150})
        refurbished = self.query('refurbished', at=self.at + 150)
        self.assertEqual(refurbished['rows'][0]['key'], 'desk-a')
        self.assertNotIn('inspection', refurbished['rows'][0]['details'])
        self.desk.stage({'batch': 'sales-ban', 'rows': [{'key': 'desk-a', 'revision': 3, 'withdraw': True}]})
        self.desk.release({'expected': 2, 'batch': 'sales-ban', 'at': self.at + 160})
        banned = self.query('banned', at=self.at + 170)
        self.assertNotIn('desk-a', {row['key'] for row in banned['rows']})
        self.assertEqual(banned['metrics']['considered'], 1)

    def test_reading_validation(self):
        self.install_catalog()
        with self.assertRaisesRegex(Problem, 'corrosion_pct'):
            self.desk.update({'event': 'bad-1', 'target': 'desk-a', 'revision': 1, 'kind': 'reading',
                              'at': self.at + 10, 'data': {'schema': 'beam-inspection', 'bending_mm': 1}})
        with self.assertRaisesRegex(Problem, 'corrosion_pct'):
            self.desk.update(self.reading('desk-a', event='bad-2', at=self.at + 10, corrosion=140))
        with self.assertRaisesRegex(Problem, 'bending_mm'):
            self.desk.update(self.reading('desk-a', event='bad-3', at=self.at + 10, bending=900))

    def test_future_reading_leaves_earlier_release_untouched(self):
        self.install_catalog()
        self.desk.update(self.reading('desk-a', event='insp-future', at=self.at + 500, corrosion=40, bending=2))
        early = self.query('early', at=self.at + 30)
        self.assertEqual(early['rows'][0]['key'], 'desk-a')
        self.assertNotIn('inspection', early['rows'][0]['details'])
        late = self.query('late', at=self.at + 500)
        self.assertEqual(late['filters'].get('INSPECTION_UNCONFIRMED'), 1)
