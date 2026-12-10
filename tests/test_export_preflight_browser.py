"""Real local export blocking with an immediate diagnostic, without model calls."""
import json
import re

from PIL import Image
from test_preview_browser import browser, pytestmark  # noqa: F401


def test_missing_image_blocks_bundle_without_showing_history(browser):
    path = browser.root / 'static' / 'uploads' / 'preflight-browser.png'
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new('RGB', (120, 80), 'white').save(path)
    question = browser.evaluate(r"""(async () => {
        const form = new FormData();
        form.set('content', '预检浏览器合成题。\n\n![合成图](/static/uploads/preflight-browser.png)');
        form.set('question_type', 'detailed_answer');
        form.set('difficulty', 'normal');
        const response = await fetch('/api/questions', {method:'POST', body:form});
        const data=await response.json();
        if(!response.ok)throw new Error(JSON.stringify(data));
        return data.question;
    })()""")
    path.unlink()  # Only this disposable fixture asset is removed.
    browser.evaluate("""(() => {
        const q=%s;
        PaperStore.cart=[{id:q.id,score:5,solution_space:0}];
        PaperStore.questionsMap[q.id]=q;
        Object.assign(PaperStore.meta,{paper_type:'exam',show_secret:false,show_notice:false});
        localStorage.setItem('mathbank_paper_export_preflights', JSON.stringify([{id:'a'.repeat(32),status:'passed'}]));
        window.preflightExportMessages = [];
        window.showToast = (message, type) => window.preflightExportMessages.push({message, type});
        renderPaperCanvas();
        return true;
    })()""" % json.dumps(question))
    browser.settle()
    browser.evaluate('exportPaperBundle().then(()=>true)')
    result = browser.evaluate("""(() => {
        const history=JSON.parse(localStorage.getItem('mathbank_paper_export_preflights')||'[]');
        return {history,panel:!!document.getElementById('paperExportPreflightStatus'),
          error:window.preflightExportMessages.find(item=>item.type==='error')?.message,
          cart:PaperStore.cart.map(q=>q.id)};
    })()""")
    assert result['history'] == [{'id': 'a' * 32, 'status': 'passed'}]
    assert not result['panel']
    report_id = re.search(r'[a-f0-9]{32}', result['error']).group()
    assert result['cart'] == [question['id']]
    browser.evaluate('renderPaperCanvas();true')
    browser.settle()
    assert browser.evaluate("!document.getElementById('paperExportPreflightStatus')")
    report = browser.evaluate(f"fetch('/api/paper/export/preflight/{report_id}').then(r=>r.json()).then(data=>data.preflight)")
    assert report['id'] == report_id
    assert report['errors'][0]['question_id'] == question['id']
    assert report['errors'][0]['field'] == 'content'
    assert report['status'] == 'blocked' and report['counts']['errors'] >= 1
    assert report['errors'][0]['reference'].endswith('preflight-browser.png')
    assert not any('.pdf' in str(p) for p in browser.root.glob('*.pdf'))
