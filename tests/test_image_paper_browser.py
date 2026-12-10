import base64
import json

from PIL import Image
import pytest

from test_preview_browser import browser, pytestmark  # noqa: F401


@pytest.mark.parametrize("screenshots", [False, True])
def test_image_paper_pick_drop_paste_and_submit(browser, tmp_path, screenshots):
    jpg = tmp_path / "第一页.JPG"
    png = tmp_path / "截图.png"
    with Image.new("RGB", (80, 100), "white") as image:
        image.save(jpg)
        image.save(png)
    encoded = json.dumps([base64.b64encode(path.read_bytes()).decode() for path in (jpg, png)])

    browser.evaluate("window.selectWorkspace('import','导入中心'); true")
    assert browser.evaluate("document.getElementById('importAnswerScreenshotsOption').hidden")
    browser.command("upload", "#texFileInput", str(jpg))
    browser.evaluate(r"""(async () => {
        const [jpg, png] = FIXTURES.map(value => Uint8Array.from(atob(value), c => c.charCodeAt(0)));
        const drop = document.getElementById('texDropzone');
        const list = document.getElementById('imagePaperPages');
        const fetchOriginal = window.fetch;
        window.__imagePaperUploads = [];
        window.fetch = (input, options) => {
            if (String(input).startsWith('/api/upload/')) {
                window.__imagePaperUploads.push({
                    url: input,
                    pages: options.body.getAll('files').map(file => file.name),
                    title: options.body.get('paper_title'),
                    solve: options.body.get('generate_answers'),
                    screenshots: options.body.get('pdf_answer_screenshots'),
                });
                return new Promise(() => {});
            }
            return fetchOriginal(input, options);
        };
        const drag = new DataTransfer();
        drag.items.add(new File([jpg], '第二页.jpeg', {type: 'image/jpeg'}));
        drop.dispatchEvent(new DragEvent('drop', {bubbles: true, cancelable: true, dataTransfer: drag}));
        const clipboard = new DataTransfer();
        clipboard.items.add(new File([png], 'image', {type: 'image/png'}));
        drop.focus();
        for (let index = 0; index < 2; index++) {
            drop.dispatchEvent(new ClipboardEvent('paste', {bubbles: true, cancelable: true, clipboardData: clipboard}));
        }
        if (list.children.length !== 4) throw Error('Expected four staged pages');
        list.children[3].querySelector('[data-page-action=remove]').click();
        list.children[1].querySelector('[data-page-action=up]').click();
        await Promise.all([...list.querySelectorAll('img')].map(img => img.decode()));
        if (window.__imagePaperUploads.length) throw Error('Images uploaded before submission');
        document.getElementById('importPaperTitle').value = '图片验收卷';
        document.getElementById('importGenerateAnswers').checked = true;
        const screenshotOption = document.getElementById('importAnswerScreenshotsOption');
        if (screenshotOption.hidden) throw Error('Screenshot option hidden for image papers');
        if (SCREENSHOTS) document.getElementById('importAnswerScreenshots').click();
        if (document.getElementById('importGenerateAnswers').disabled !== SCREENSHOTS) {
            throw Error('Unexpected AI solution availability');
        }
        document.getElementById('runParseBtn').click();
        return true;
    })()""".replace("FIXTURES", encoded).replace("SCREENSHOTS", json.dumps(screenshots)))
    assert browser.evaluate("window.__imagePaperUploads") == [{
        "url": "/api/upload/image-paper-task",
        "pages": ["第二页.jpeg", "第一页.JPG", "粘贴图片.png"],
        "title": "图片验收卷",
        "solve": "false" if screenshots else "true",
        "screenshots": "true" if screenshots else "false",
    }]
