"""Optional browser acceptance suite. Run python -m tests.browser_smoke with Playwright and Chrome."""
import tempfile
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import uvicorn
from playwright.sync_api import expect, sync_playwright

from app.main import create_app

OUTPUT = Path('data/gate3')


@contextmanager
def local_server():
    with tempfile.TemporaryDirectory() as temp:
        config = uvicorn.Config(create_app(data_dir=Path(temp)), host='127.0.0.1', port=0,
                                access_log=False, log_level='warning')
        server = uvicorn.Server(config)
        worker = threading.Thread(target=server.run, daemon=True)
        worker.start()
        try:
            for _ in range(200):
                if server.started:
                    break
                time.sleep(.05)
            assert server.started, 'Local test server could not start'
            yield 'http://127.0.0.1:' + str(server.servers[0].sockets[0].getsockname()[1])
        finally:
            server.should_exit = True
            worker.join(6)


def run_case(browser, base, case):
    issues = []

    def new_page():
        page = browser.new_context(viewport={'width': 1366, 'height': 768}).new_page()
        page.set_default_timeout(5000)
        page.on('pageerror', lambda e: issues.append(str(e)))
        page.on('console', lambda m: issues.append(m.text) if m.type == 'error' else None)
        page.on('response', lambda r: issues.append((r.status, r.url.split('/')[-1])) if r.status >= 400 else None)
        page.goto(base)
        return page

    p = new_page()
    loc = p.locator

    def shot(name):
        p.screenshot(path=OUTPUT / (name + '.png'))

    def click(selector):
        loc(selector).first.click()

    def has(selector, text):
        expect(loc(selector)).to_contain_text(text)

    def done():
        expect(loc('#scenario')).to_be_enabled()

    def choose(name):
        loc('#scenario').select_option(name)
        done()

    def steps(n):
        for _ in range(n):
            click('#step')
            done()

    def tab(name):
        click('[data-tab=' + name + ']')

    def close():
        p.keyboard.press('Escape')
        expect(loc('dialog[open]')).to_have_count(0)

    def routine():
        has('#progress','00 / 12')
        shot('standby')
        click('#examples')
        click('#suggestions button')
        has('#reply','Process a frame')
        click('#answer .close')
        loc('#scenario').focus()
        p.keyboard.press('Tab')
        expect(loc('.zone').first).to_be_focused()
        loc('#play').focus()
        p.keyboard.press('Enter')
        has('#frame','Frame 01')
        click('#play')
        has('#status','Paused')
        p.wait_for_timeout(1850)
        has('#frame','Frame 01')
        steps(2)
        has('#objects','P-201')
        has('#telemetry','Garage')
        shot('routine')
        click('.zone.occupied')
        has('#detail','Frame 03')
        close()
        click('#recent .row:nth-child(3)')
        has('#frame','Frame 02')
        has('#status','Review')
        has('#progress','03 / 12')
        click('#latest')
        has('#frame','Frame 03')
        tab('archive')
        has('#archive-status','3 of 3')
        tab('surveillance')
        loc('#speed').select_option('4')
        click('#play')
        has('#frame','Frame 04')
        tab('intelligence')
        expect(loc('#summary')).to_contain_text('12 processed',timeout=9000)
        has('#event-list','returned for visit 2')
        loc('#event-search').fill('V-102')
        expect(loc('#event-list .row')).to_have_count(2)
        loc('#event-search').fill('')
        click('.summary summary')
        click('#summary-refs .ref')
        has('#detail','V-101')
        close()
        loc('#question').fill('How many visits for V-101?')
        p.keyboard.press('Enter')
        has('#reply','2 distinct visits')
        expect(loc('#reply .ref')).to_have_count(3)
        shot('visits')
        click('#reply .ref:nth-child(3)')
        has('#detail','Frame 08')
        has('#detail','Perimeter')
        close()
        tab('archive')
        loc('[name=object]').fill('TrUcK')
        loc('[name=start]').fill('2026-12-28T12:01:10')
        loc('[name=end]').fill('2026-12-28T12:01:30')
        click('#filters .primary')
        has('#archive-status','3 of 3')
        has('#results','Frame 10')
        shot('archive')
        click('#interval')
        has('#reply','visit 2')
        expect(loc('#reply .ref')).to_have_count(3)
        click('#answer .close')
        click('#results .row')
        has('#detail','V-101')
        click('#detail .primary')
        has('#frame','Frame 08')
        has('#progress','12 / 12')
        click('#latest')
        tab('archive')
        click('#filters [type=reset]')
        has('#archive-status','12 of 12')
        loc('[name=q]').fill('white car')
        click('#filters .primary')
        has('#archive-status','1 of 1')
        has('#results','Frame 11')
        loc('[name=q]').fill('neverseen')
        click('#filters .primary')
        has('#archive-status','No frames match')
        p.reload()
        done()
        has('#progress','12 / 12')
        other=new_page()
        expect(other.locator('#progress')).to_contain_text('00 / 12')
        other.locator('#step').click()
        expect(other.locator('#progress')).to_contain_text('01 / 12')
        has('#progress','12 / 12')
        other.context.close()
        click('#reset')
        has('#progress','00 / 12')
        has('#recent','No activity')
        print('PASS routine play pause resume step speed keyboard tabs history zone search archive details Q&A reload session isolation reset')
        assert not issues

    def night():
        choose('night_gate')
        steps(5)
        has('#objects','15 s continuous')
        has('#insights','No alerts yet')
        steps(1)
        has('#insights','After-hours presence')
        has('#objects','30 s continuous')
        expect(loc('#rail .flag')).to_have_count(1)
        shot('night-gate')
        click('.incident')
        has('#detail','30 seconds')
        expect(loc('#detail .ref')).to_have_count(3)
        shot('incident')
        click('#detail .ref')
        has('#detail','23:59:45')
        click('#detail .primary')
        has('#frame','Frame 04')
        click('#latest')
        steps(1)
        has('#alert-count','1')
        steps(2)
        has('#insights','Evidence ended')
        has('#insights','unverified')
        click('.incident')
        has('#detail','Evidence ended')
        has('#detail','unverified')
        shot('ended')
        close()
        tab('intelligence')
        loc('#kind').select_option('closed')
        expect(loc('#event-list .row')).to_have_count(1)
        click('#event-list .row')
        has('#detail','00:00:45')
        close()
        loc('#kind').select_option('active')
        has('#event-list','No matching')
        loc('#question').fill('Why did the gate alert trigger?')
        click('#send')
        has('#reply','physical status unverified')
        tab('surveillance')
        choose('safety')
        steps(1)
        has('#insights','No alerts yet')
        steps(2)
        expect(loc('#insights .incident')).to_have_count(2)
        has('#insights','Low battery')
        has('#insights','Potential smoke')
        shot('safety')
        tab('intelligence')
        loc('#kind').select_option('active')
        expect(loc('#event-list .row')).to_have_count(2)
        click('#event-list .row:nth-child(2)')
        has('#detail','HIGH')
        close()
        tab('surveillance')
        steps(3)
        expect(loc('#insights .incident')).to_have_count(1)
        has('#insights','Low battery')
        steps(1)
        has('#insights','Battery recovered')
        tab('intelligence')
        loc('#kind').select_option('closed')
        expect(loc('#event-list .row')).to_have_count(2)
        shot('intelligence')
        print('PASS night gate threshold, midnight evidence, review, evidence ended, safety dual alerts and filters')
        assert not issues

    def custom():
        choose('custom')
        click('#add')
        loc('[name=timestamp]').fill('2026-12-29T00:00:00+05:30')
        loc('[name=caption]').fill('A green delivery truck [LIVE-42] enters at Parking.')
        loc('[name=drone_zone]').select_option('Perimeter')
        loc('[name=battery_pct]').fill('101')
        click('#submit-frame')
        expect(loc('#custom')).to_be_visible()
        loc('[name=battery_pct]').fill('19')
        loc('[name=caption]').focus()
        p.wait_for_timeout(450)
        shot('custom')
        click('#submit-frame')
        has('#objects','LIVE-42')
        has('#insights','Low battery')
        click('#add')
        loc('[name=timestamp]').fill('2026-12-28T00:00:00+05:30')
        loc('[name=caption]').fill('No objects visible. <script>bad</script>')
        click('#submit-frame')
        has('#form-error','strictly later')
        expect(loc('[name=caption]')).to_have_value('No objects visible. <script>bad</script>')
        loc('[name=timestamp]').fill('2026-12-29T00:00:10+05:30')
        loc('[name=battery_pct]').fill('30')
        click('#submit-frame')
        has('#caption','<script>')
        has('#progress','2 indexed')
        has('#insights','Battery recovered')
        tab('archive')
        has('#archive-status','2 of 2')
        loc('[name=start]').fill('2026-12-29T12:01:10')
        loc('[name=end]').fill('2026-12-29T11:01:30')
        click('#filters .primary')
        has('#archive-status','Start time')
        click('#filters [type=reset]')
        has('#archive-status','2 of 2')
        loc('#question').fill('Who owns the truck?')
        click('#send')
        has('#reply','Ask which objects')
        tab('surveillance')
        choose('routine')
        steps(1)
        click('#add')
        has('#mode','fresh custom run')
        loc('[name=caption]').fill('Smoke is visible at Garage.')
        click('#submit-frame')
        has('#insights','Potential smoke')
        has('#progress','1 indexed')
        expect(loc('#scenario')).to_have_value('custom')
        print('PASS custom, synthetic input, range validation, retained invalid entry, literal text rendering, unsupported question, quick add')
        assert not issues

    def playback_and_pagination():
        tab('intelligence')
        loc('#intelligence .secondary-play').click()
        has('#summary','1 processed frame')
        loc('#intelligence .secondary-play').click()
        tab('surveillance')
        has('#status','Paused')
        steps(3)
        click('#rail button:first-child')
        has('#frame','Frame 01')
        has('#progress','04 / 12')
        click('#latest')
        has('#frame','Frame 04')
        choose('safety')
        loc('#speed').select_option('4')
        click('#play')
        expect(loc('#play')).to_contain_text('Replay',timeout=8000)
        click('#play')
        has('#frame','Frame 01')
        click('#play')
        tab('archive')
        has('#archive-status','1 of 1')
        click('#archive .secondary-play')
        has('#archive-status','2 of 2')
        click('#archive .secondary-play')
        tab('surveillance')
        has('#status','Paused')
        steps(5)
        click('#add')
        loc('[name=caption]').fill('A red sedan [S-333] parks near Garage.')
        click('#submit-frame')
        has('#caption','S-333')
        has('#progress','8 indexed')
        tab('archive')
        has('#archive-status','8 of 8')
        tab('surveillance')
        choose('custom')
        for i in range(26):
            click('#add')
            loc('[name=caption]').fill('A blue truck [Z-87] stands at Parking.')
            click('#submit-frame')
            has('#progress',str(i+1)+' indexed')
        tab('archive')
        has('#archive-status','25 of 26')
        click('#more')
        has('#archive-status','26 of 26')
        expect(loc('#results .row')).to_have_count(26)
        print('PASS replay, timeline scrubbing, secondary controls, append after scenario, archive pagination')
        assert not issues

    def layout():
        choose('safety')
        steps(3)
        shot('safety')
        def verify(w,h):
            p.set_viewport_size({'width':w,'height':h})
            p.wait_for_timeout(80)
            print(w,h,p.locator('body').evaluate('(b)=> [b.scrollWidth, b.clientWidth]'))
            assert p.locator('body').evaluate('(b)=>b.scrollWidth<=b.clientWidth')
            clips=loc('#zones').evaluate('''zones => {
              const children=[...zones.querySelectorAll('.zone,.tag')].map(node=>node.getBoundingClientRect());
              const caption=document.getElementById('caption').getBoundingClientRect();
              return children.some(r=>r.left<0||r.right>window.innerWidth||r.bottom>caption.top)
            }''')
            assert not clips
        for w,h in [(1440,900),(1280,720),(1024,768),(981,700),(768,980),(390,844),(360,800)]:
            verify(w,h)
            if w in [1440,390]:shot('width-'+str(w))
        tab('archive')
        has('#archive-status','3 of 3')
        verify(390,844)
        tab('intelligence')
        verify(390,844)
        tab('surveillance')
        choose('night_gate')
        steps(6)
        verify(390,844)
        p.evaluate('window.scrollTo(0,0)')
        shot('mobile')
        print('PASS viewport and narrow tabs')
        assert not issues

    def recover():
        def unavailable(route):
            route.fulfill(status=503, content_type='application/json',body='{"detail":"Test service unavailable"}')
        p.route('**/step',unavailable,times=1)
        click('#step')
        has('#error','Test service unavailable')
        has('#progress','00 / 12')
        click('#retry')
        expect(loc('#error')).to_be_hidden()
        steps(1)
        has('#progress','01 / 12')
        print('PASS forced HTTP 503, retry and continued processing')
        assert [r for r in issues if isinstance(r,tuple)]==[(503,'step')]
        assert all(isinstance(i,tuple) or '503' in i for i in issues)

    try:
        done()
        cases = {
            'routine': routine, 'night': night, 'custom': custom, 'playback': playback_and_pagination,
            'layout': layout, 'recover': recover,
        }
        cases[case]()
    except Exception:
        shot('failure-' + case)
        print('Browser issues', issues)
        raise
    finally:
        p.context.close()


if __name__ == '__main__':
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with local_server() as origin, sync_playwright() as tools:
        chrome = tools.chromium.launch(channel='chrome', headless=True)
        print('Chrome', chrome.version)
        try:
            for flow in ('routine', 'night', 'custom', 'playback', 'layout', 'recover'):
                run_case(chrome, origin, flow)
        finally:
            chrome.close()
