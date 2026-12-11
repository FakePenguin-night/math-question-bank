"""Exercise external screenshots using the isolated app and its real upload API."""

import os

import pytest
from PIL import Image

from test_preview_browser import browser, complete_import_fixture_categories  # noqa: F401


pytestmark = pytest.mark.skipif(os.environ.get("MATHBANK_TEST_BROWSER") != "1", reason="opt-in isolated browser")


def show_review(browser):
    browser.evaluate(r"""(() => {
        MathBankDocumentImportSession.clear();
        selectWorkspace('import', '导入中心');
        window.pdfPageImages = [];
        replaceParsedQuestions(['', '现有解析'].map((answer, index) => ({
            content: '外部答案测试题 ' + index, answer_markdown: answer,
            image_paths: [], question_type: 'detailed_answer', difficulty: 'normal',
        })));
        renderParsedQuestionsList(parsedQuestionsData);
        document.getElementById('importPlaceholder').classList.add('hidden');
        document.getElementById('parsedQuestionsWrapper').classList.remove('hidden');
        window.deliverAnswerFile = (eventType, index, file) => {
            const transfer = new DataTransfer();
            transfer.items.add(file);
            const event = eventType === 'paste'
                ? new ClipboardEvent('paste', {clipboardData: transfer, bubbles: true, cancelable: true})
                : new DragEvent('drop', {dataTransfer: transfer, bubbles: true, cancelable: true});
            document.querySelector('#parsed-answer-' + index).dispatchEvent(event);
        };
        window.answerTestPng = async () => {
            const canvas = document.createElement('canvas');
            canvas.width = 30;
            canvas.height = 20;
            return new File([await new Promise(resolve => canvas.toBlob(resolve))], 'solution.png', {type: 'image/png'});
        };
        return true;
    })()""")


def test_external_answer_screenshot_upload_paste_drop_and_import(browser, tmp_path):
    show_review(browser)
    path = tmp_path / "answer.png"
    Image.new("RGB", (40, 30), "white").save(path)
    browser.command("upload", "#parsed-card-0 .card-answer-screenshot-file", str(path))
    browser.command("wait", "--fn", "document.querySelector('#parsed-card-0 .card-answer-preview img')?.naturalWidth === 40")
    browser.evaluate("answerTestPng().then(file => deliverAnswerFile('paste', 1, file))")
    browser.command("wait", "--fn", "document.querySelector('#parsed-card-1 .card-answer-preview img')?.naturalWidth === 30")
    browser.evaluate("answerTestPng().then(file => deliverAnswerFile('drop', 1, file))")
    browser.command("wait", "--fn", "document.querySelectorAll('#parsed-card-1 .card-answer-preview img').length === 2")
    assert browser.evaluate("document.querySelector('#parsed-answer-1').value").startswith("现有解析\n\n![")
    assert browser.evaluate("document.querySelectorAll('.card-content-preview img').length") == 0

    answer = browser.evaluate("document.querySelector('#parsed-answer-0').value")
    assert answer.startswith("![答案截图](/static/uploads/")
    complete_import_fixture_categories(browser, 0)
    assert browser.evaluate(r"""(async () => {
        const originalFetch = window.fetch;
        let savedId;
        window.fetch = async (input, options) => {
            const response = await originalFetch(input, options);
            if (input === '/api/questions' && options?.method === 'POST' && response.ok) {
                savedId = (await response.clone().json()).question.id;
            }
            return response;
        };
        try {
            await saveParsedQuestion(0);
            if (!savedId) throw new Error('The question was not imported');
            const saved = await (await originalFetch('/api/questions/' + savedId)).json();
            return saved.answer_markdown;
        } finally {
            window.fetch = originalFetch;
        }
    })()""") == answer


def test_invalid_and_late_uploads_preserve_current_answer(browser):
    show_review(browser)
    complete_import_fixture_categories(browser, 1)
    assert browser.evaluate("validateParsedQuestionBeforeImport(1, {notify: false, focus: false})")
    browser.evaluate(r"""deliverAnswerFile('drop', 1, new File(['invalid'], 'invalid.png', {type:'image/png'}))""")
    browser.command("wait", "--fn", "!document.querySelector('#parsed-card-1 .card-answer-screenshot-upload').disabled")
    assert browser.evaluate("document.querySelector('#parsed-answer-1').value") == "现有解析"
    assert browser.evaluate(r"""(async () => {
        const originalFetch = window.fetch;
        let release;
        const waitForEdit = new Promise(resolve => { release = resolve; });
        window.fetch = (input, options) => input === '/api/upload'
            ? waitForEdit.then(() => originalFetch(input, options)) : originalFetch(input, options);
        try {
            deliverAnswerFile('paste', 1, await answerTestPng());
            const blocked = !validateParsedQuestionBeforeImport(1, {notify: false, focus: false});
            const answer = document.querySelector('#parsed-answer-1');
            answer.value = '上传期间编辑的答案';
            answer.dispatchEvent(new Event('input', {bubbles:true}));
            release();
            return blocked;
        } finally {
            window.fetch = originalFetch;
        }
    })()""")
    browser.command("wait", "--fn", "!document.querySelector('#parsed-card-1 .card-answer-screenshot-upload').disabled")
    assert browser.evaluate("document.querySelector('#parsed-answer-1').value") == "上传期间编辑的答案"
    assert browser.evaluate("document.querySelectorAll('#parsed-card-1 .card-answer-preview img').length") == 0
