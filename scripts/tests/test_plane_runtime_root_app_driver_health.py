"""Health timezone serialization only; job/container UTC remains strict."""

import copy
import unittest

from test_plane_runtime_root_app_fixtures import AppFixture
from common import MaintenanceError
import root_app_contract_helpers as H


class HealthInstantTests(unittest.TestCase):
    def health(self, start, end):
        return {'Status': 'healthy', 'FailingStreak': 0, 'Log': [
            {'Start': start, 'End': end, 'ExitCode': 0, 'Output': 'native probe'}]}

    def test_actual_negative_offset_positive_half_hour_and_exact_nanoseconds(self):
        start = '2026-10-12T18:40:35.567823322-04:00'
        end = '2026-10-12T18:40:35.650948317-04:00'
        value = self.health(start, end)
        prior = copy.deepcopy(value)
        H.health(value)
        self.assertEqual(value, prior)
        self.assertEqual(H.health_instant(start), H.utc('2026-10-12T22:40:35.567823322Z'))
        self.assertEqual(H.health_instant('2026-10-13T04:10:35.567823322+05:30'), H.health_instant(start))
        self.assertLess(H.health_instant(start), H.health_instant('2026-10-13T04:10:35.567823323+05:30'))

    def test_timezone_date_year_rollover_equal_and_wallclock_backwards_instants(self):
        pairs = [('2026-12-31T23:59:59.999999999-04:00', '2027-01-01T09:30:00+05:30'),
                 ('2026-10-13T00:00:00+05:30', '2026-10-12T14:30:00.000000001-04:00'),
                 ('2026-10-12T18:40:35.1-04:00', '2026-10-12T22:40:35.100000000Z'),
                 ('2026-10-12T22:40:35+00:00', '2026-10-12T22:40:35Z')]
        for start, end in pairs:
            with self.subTest(start=start, end=end):
                H.health(self.health(start, end))

    def test_naive_invalid_offsets_calendars_precision_and_unknown_timezone_refused(self):
        invalid = [None, True, 1, '', '2026-10-12T18:40:35', '2026-10-12T18:40:35.1',
                   '2026-10-12T18:40:35-0400', '2026-10-12T18:40:35-04',
                   '2026-10-12T18:40:35+24:00', '2026-10-12T18:40:35+05:60',
                   '2026-10-12T18:40:35-00:00', '2026-10-12T18:40:35+aa:bb',
                   '2026-02-30T18:40:35-04:00', '2026-10-12T24:00:00-04:00',
                   '2026-10-12T18:40:60-04:00', '2026-10-12T18:40:35.1234567890-04:00',
                   '2026-10-12T18:40:35.-04:00', '2026-10-12 18:40:35-04:00',
                   '0001-01-01T00:00:00Z', '1970-01-01T00:00:00Z']
        for stamp in invalid:
            with self.subTest(stamp=stamp), self.assertRaises(MaintenanceError):
                H.health_instant(stamp)

    def test_backward_normalized_instants_not_lexicographic_or_microsecond_truncated(self):
        pairs = [('2026-10-12T18:40:35.567823323-04:00', '2026-10-13T04:10:35.567823322+05:30'),
                 ('2026-10-12T18:40:35-04:00', '2026-10-12T23:00:00+05:30')]
        for start, end in pairs:
            with self.subTest(start=start, end=end), self.assertRaises(MaintenanceError):
                H.health(self.health(start, end))

    def test_local_health_phase_progress_retains_raw_and_does_not_weaken_job_utc(self):
        f = AppFixture()
        phase = f.through('infrastructure-ready')
        value = self.health('2026-10-12T18:40:35.567823322-04:00', '2026-10-12T18:40:35.650948317-04:00')
        f.actor(f.rows, 'plane-db')['State']['Health'] = value
        running = f.step(phase)
        self.assertEqual(running.review()['states']['plane-db']['Health'], value)
        for timestamp in [value['Log'][0]['Start'], '2026-10-13T04:10:35.567823322+05:30']:
            with self.subTest(timestamp=timestamp), self.assertRaises(MaintenanceError):
                H.utc(timestamp)


if __name__ == '__main__':
    unittest.main()
