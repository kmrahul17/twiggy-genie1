import unittest
from app.personalization import meal_period,history_preferences,rank_context,context_reason

class Personalization(unittest.TestCase):
    def test_ist_period_boundaries(self):
        self.assertEqual([meal_period(h) for h in (0,4,5,10,11,14,15,17,18,22,23)],["late-night","late-night","breakfast","breakfast","lunch","lunch","snack","snack","dinner","dinner","late-night"])
    def test_rank_preserves_candidate_set_and_uses_real_history(self):
        a={"id":"A","name":"Idli Sambar","rating":4.3,"eta_minutes":20,"price":120}
        b={"id":"B","name":"Butter Chicken","rating":4.9,"eta_minutes":20,"price":200}
        c={"id":"C","name":"Masala Dosa","rating":4.1,"eta_minutes":20,"price":160}
        history=[{"status":"DELIVERED","items":[c]},{"status":"CANCELLED","items":[a]}]
        self.assertEqual([d["id"] for d in rank_context([a,b,c],"breakfast",history)],["C","A","B"])
        self.assertIn("previous orders",context_reason([c],"breakfast",history))
        self.assertEqual(history_preferences(history)[0],{"C":1})
    def test_negated_reorder_not_drafted(self):
        from app.agent import fallback_plan
        self.assertEqual(fallback_plan("don't reorder my usual",{})["action"],"negated_action")
