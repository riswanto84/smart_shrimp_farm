from unittest.mock import patch

from django.test import SimpleTestCase

from operations.models import DailyParameter
from chat_ai import ai_tools


class AIToolScopeTests(SimpleTestCase):
    def test_missing_cycle_returns_empty_queryset_for_cycle_data(self):
        queryset = ai_tools._scope(DailyParameter, None)
        self.assertTrue(queryset.query.is_empty())

    def test_model_cannot_override_cycle_selected_in_application(self):
        captured = {}

        def fake_tool(**kwargs):
            captured.update(kwargs)
            return {'status': 'ok'}

        with patch.dict(ai_tools.TOOLS, {'fake_read_tool': fake_tool}):
            result = ai_tools.execute_tool(
                'fake_read_tool',
                {'cycle_id': 99999, 'pond_id': 4},
                current_cycle_id=12,
                current_pond_id=None,
            )

        self.assertEqual(result, {'status': 'ok'})
        self.assertEqual(captured['cycle_id'], 12)
        self.assertEqual(captured['pond_id'], 4)

    def test_model_cannot_select_cycle_when_application_has_no_cycle(self):
        captured = {}

        def fake_tool(**kwargs):
            captured.update(kwargs)
            return {'status': 'ok'}

        with patch.dict(ai_tools.TOOLS, {'fake_read_tool': fake_tool}):
            ai_tools.execute_tool(
                'fake_read_tool', {'cycle_id': 99999}, current_cycle_id=None
            )

        self.assertIsNone(captured['cycle_id'])
