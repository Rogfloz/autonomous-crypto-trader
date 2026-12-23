import json
import unittest
from types import SimpleNamespace as N
from signals import parse_response,SignalResponseError

class SignalResponseTests(unittest.TestCase):
    def response(self,data,finish="stop",refusal=None):
        return N(choices=[N(finish_reason=finish,message=N(content=data,refusal=refusal))])
    def test_valid_and_invalid_fields(self):
        data=dict(action="BUY",confidence_score=65,stop_loss=99,take_profit=104,reasoning="Observed rising trend, with downside uncertainty.")
        self.assertEqual(parse_response(self.response(json.dumps(data)))["action"],"BUY")
        for change in (dict(stop_loss=0),dict(confidence_score=101),dict(action="MAYBE"),dict(reasoning="x"),dict(extra="PRIVATE")):
            with self.assertRaises(SignalResponseError) as caught:
                parse_response(self.response(json.dumps(dict(data,**change))))
            self.assertNotIn("PRIVATE",str(caught.exception.diagnostics))
            self.assertEqual(caught.exception.diagnostics["response_issue"],"schema_validation")
    def test_truncation_refusal_and_empty_fail_closed(self):
        for response in (self.response('{"action":',"length"),self.response(None),self.response(None,refusal="refused"),N(choices=[])):
            with self.assertRaises(SignalResponseError):parse_response(response)
