import tempfile,unittest,sys
from pathlib import Path
from unittest.mock import patch,Mock
import job
from job import MSK, datetime, timedelta, due, exact, read, save, PLAN, HOME

class Checks(unittest.TestCase):
    def test_in_tab_before_permalink(self):
        b=Mock()
        day={}
        final=HOME+'sessions/00000000-0000-4000-8000-000000000001'
        def snapshot(url,n):
            return dict(url=url,counts=[1]*n,empty=True,busy=False,answers=n)
        b.command.side_effect=[snapshot(HOME,1),snapshot(final,2),snapshot(final,3)]
        with patch.object(job,'save') as write:
            job.current_chat(b,day,None,HOME,['first'])
            write.assert_not_called()
            job.current_chat(b,day,None,HOME,['first','second'])
            self.assertEqual(day['url'],final)
            job.current_chat(b,day,None,HOME,['first','second','third'])
            write.assert_called_once()
        self.assertEqual([x.args[0] for x in b.command.call_args_list],['history']*3)

    def test_chat_switch_refused(self):
        b=Mock()
        b.command.return_value=dict(url=HOME+'sessions/abc',empty=True,counts=[1],answers=1)
        with self.assertRaisesRegex(RuntimeError,'Session changed'):
            job.current_chat(b,{'url':HOME+'sessions/def'},None,HOME,['first'])
        b.command.return_value['url']='https://example.com/'
        with self.assertRaisesRegex(RuntimeError,'Unexpected destination'):
            job.current_chat(b,{},None,HOME,['first'])

    def test_duplicate_on_home_refused(self):
        b=Mock()
        b.command.return_value=dict(url=HOME,empty=True,counts=[2],answers=1)
        with self.assertRaisesRegex(RuntimeError,'unconfirmed'):
            job.current_chat(b,{},None,HOME,['first'],wait=0)
        b.command.assert_called_once_with('history',texts=['first'])

    def test_calendar(self):
        plan={f"2030-01-{i:02}":dict(at="12:00",text="demo") for i in range(1,9)}
        self.assertEqual(len(plan),8)
        for day,row in plan.items():
            t=datetime.fromisoformat(day+'T'+row['at']+':00+03:00')
            self.assertIsNone(due(plan,t-timedelta(seconds=1)))
            self.assertEqual(due(plan,t)[:2],(day,row['text']))
            late=t.replace(hour=23,minute=59,second=59)
            self.assertEqual(due(plan,late)[0],day)
            self.assertEqual(due(plan,late)[2],int((late.timestamp()+1)*1000))
            self.assertIsNone(due(plan,late+timedelta(seconds=1)))
        self.assertIsNone(due(plan,datetime(2030,1,9,18,tzinfo=MSK)))
    def test_history(self):
        h=dict(url='here',empty=True,counts=[1,1,1],answers=3,busy=False)
        self.assertTrue(exact(h,'here',3))
        for key,bad in [('url','other'),('counts',[1,0,1]),('counts',[1,2,1]),('answers',2),('busy',True),('empty',False)]:
            self.assertFalse(exact({**h,key:bad},'here',3))
    def test_reentry(self):
        with tempfile.TemporaryDirectory() as s:
            tmp=Path(s)
            (tmp/'enabled').touch()
            self.enterContext(patch.object(job,'PLAN',tmp/'plan.json'))
            save(job.PLAN,{'2030-01-01':dict(at='12:00',text='demo')})
            t=datetime(2030,1,1,13,9,tzinfo=MSK)
            with patch.object(job,'STATE',tmp),patch.object(job,'RUNS',tmp/'runs'),patch.object(job,'now',return_value=t),patch.object(job,'execute',return_value='complete') as execute:
                self.assertEqual(job.run('scheduled'),0)
                self.assertEqual(execute.call_count,1)
                save(tmp/'runs/2030-01-01.json',{'status':'complete'})
                self.assertEqual(job.run('scheduled'),0)
                self.assertEqual(execute.call_count,1)
    def test_crash_before_url(self):
        b=Mock()
        b.command.return_value={'links':[]}
        d={'messages':[{'text':'test','status':'intent'}]}
        with self.assertRaisesRegex(RuntimeError,'unclear'):job.recover(b,d,None,HOME)
        self.assertEqual([x.args[0] for x in b.command.call_args_list],['open','links'])
    def test_crash_after_click(self):
        d={'messages':[{'text':'test','status':'intent'}]}
        b=Mock()
        b.command.return_value={'links':['known']}
        with patch.object(job,'checked',return_value={'answer':'ok'}),patch.object(job,'save'):
            self.assertEqual(job.recover(b,d,None,HOME)['answer'],'ok')
        self.assertEqual(d['url'],'known')
        self.assertEqual(d['messages'][0]['status'],'answered')
        self.assertNotIn('chat',[x.args[0] for x in b.command.call_args_list])
    def test_ambiguous(self):
        b=Mock()
        b.command.return_value={'links':['one','two']}
        with patch.object(job,'checked',return_value={'answer':'ok'}),self.assertRaisesRegex(RuntimeError,'unclear'):
            job.recover(b,dict(messages=[dict(text='q')]),None,HOME)
if __name__=='__main__':unittest.main()
