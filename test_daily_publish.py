import json,os,subprocess,tempfile,unittest
from pathlib import Path
import textwrap

class Persistence(unittest.TestCase):
    def test_publish(self):
        workflow=Path('.github/workflows/daily.yml').read_text()
        upload,=[s for s in workflow.split('      - name: ') if 'upload-artifact' in s]
        self.assertIn('if: always()',upload)
        publish,=[s for s in workflow.split('      - name: ') if 'git push' in s]
        self.assertIn("if: success() && github.event_name == 'schedule' && steps.collector.outcome == 'success'", publish)
        script=textwrap.dedent(publish.split('run: |')[1].split('git config')[0])
        with tempfile.TemporaryDirectory() as tmp:
            d=Path(tmp)/'output'
            d.mkdir()
            for passed,attempt,sha,ok in [(False,1,'a',False),(True,2,'a',False),(True,1,'b',False),(True,1,'a',True)]:
                (d/'latest_status.json').write_text(json.dumps(dict(manifest_present=True,**{'pass':passed})))
                (d/'run_evidence_42_1.json').write_text(json.dumps(dict(run_id='42',run_attempt=attempt,code_sha=sha)))
                proc=subprocess.run(['bash','-c',script],cwd=tmp,env=dict(os.environ,GITHUB_RUN_ID='42',GITHUB_RUN_ATTEMPT='1',GITHUB_SHA='a'),capture_output=True)
                self.assertEqual(proc.returncode==0,ok,proc.stderr)

if __name__=='__main__':
    unittest.main()
