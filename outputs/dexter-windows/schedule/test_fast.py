"""No browser or server needed."""
import unittest, base64, io
from unittest.mock import Mock,patch
from PIL import Image
import job
from fast import FastPointer,TargetMiss

class PredictorTests(unittest.TestCase):
    def setUp(self):
        buf=io.BytesIO()
        Image.new('RGB',(84,84),'white').save(buf,'JPEG')
        self.args=([20,20,48,48],[2,2,84,84],base64.b64encode(buf.getvalue()).decode(),None)
        self.p=FastPointer(Mock(return_value=123),{})
        self.p.fast=Mock()
    def test_map(self):
        self.p.fast.command.return_value={'point':{'x':512,'y':384}}
        point=self.p.predict(*self.args)
        self.assertEqual((point['x'],point['y']),(44,44))
        self.p.ensure_server.assert_not_called()
    def test_backup(self):
        with patch('fast.EdgePointer') as old:
            self.p.fast.command.return_value={'point':{'x':1,'y':1}}
            self.p.predict(*self.args)
            old.return_value.predict.assert_called_once_with(*self.args)
            self.p.ensure_server.assert_called_once()
    def test_cancellation(self):
        self.p.fast.command.side_effect=TimeoutError()
        self.p.stopped.set()
        with self.assertRaises(RuntimeError):self.p.predict(*self.args)
        self.p.ensure_server.assert_not_called()

if __name__=='__main__':unittest.main()
