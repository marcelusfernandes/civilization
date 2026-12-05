const path = require('node:path')
const root = path.resolve(__dirname, '..')
const { chromium } = require('playwright-core')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const { setTimeout: sleep } = require('node:timers/promises')
const strings = require(path.join(root, 'locales/en.json'))
function fixtureUrl(variable) {
  const value = new URL(process.env[variable])
  assert.equal(value.protocol, 'http:')
  assert.equal(value.hostname, '127.0.0.1')
  return value.origin
}

const api = fixtureUrl('CIV_UI_API_URL')
const service = fixtureUrl('CIV_UI_GRAPH_URL')
const app = fixtureUrl('CIV_UI_URL')
const state = path.resolve(process.env.CIV_UI_STATE)
const question = process.env.CIV_UI_REPORT_QUESTION
assert.ok(question, 'Supply the fixture report question')
const screenshots = process.env.CIV_UI_SCREENSHOTS || path.join(state, 'screenshots')
fs.mkdirSync(screenshots, { recursive: true })

async function jsonResponse(response) {
  assert.ok(response.ok, response.url + ' returned HTTP ' + response.status)
  return response.json()
}

async function until(check) {
  const deadline = Date.now() + 45000
  while (Date.now() < deadline) {
    const result = await check()
    if (result) return result
    await sleep(200)
  }
  throw new Error('Timed out waiting for fixture state')
}

async function verifyScenarioRecovery(page) {
  const objective = page.getByRole('textbox', { name: strings.home.simulationPrompt })
  const scenarioMode = page.getByRole('radio', { name: strings.home.sourcePrompt })
  const start = page.getByRole('button', { name: strings.home.startEngine })
  await scenarioMode.check()
  assert.equal(await page.locator('input[type=file]').count(), 0)
  assert.equal(await page.getByRole('textbox').count(), 1)
  await objective.fill(' ')
  await start.click()
  await page.getByRole('alert').filter({ hasText: strings.api.requireSimulationRequirement }).waitFor()

  await objective.fill(question)
  const failOnce = path.join(state, 'fail-next-scenario')
  fs.writeFileSync(failOnce, '')
  await start.click()
  const error = page.getByRole('alert').filter({ hasText: strings.api.scenarioGenerationFailed })
  await error.waitFor()
  await page.getByText(question, { exact: true }).waitFor()
  await page.getByRole('link', { name: strings.step1.editSimulationRequirement }).click()
  assert.equal(await objective.inputValue(), question)
  assert.equal(await scenarioMode.isChecked(), true)

  fs.writeFileSync(failOnce, '')
  await start.click()
  await error.waitFor()
  await page.getByRole('button', { name: strings.step1.retryScenario }).click()
  const assumptions = page.locator('details').filter({ hasText: strings.step1.generatedScenario })
  await assumptions.waitFor()
  assert.equal(await assumptions.getAttribute('open'), '')
  const source = await assumptions.locator('.project-source-text').first().textContent()
  assert.ok(source.includes('Ada Example'))
  await assumptions.getByText(question, { exact: true }).waitFor()
  const setup = page.getByRole('button', { name: strings.step1.enterEnvSetup })
  await until(() => setup.isEnabled())
  await page.waitForURL('**/process/proj_*')
  await page.reload()
  await assumptions.waitFor()
  assert.equal(await assumptions.locator('.project-source-text').first().textContent(), source)
  await assumptions.getByText(question, { exact: true }).waitFor()
}

async function fixtureContext(browser, savedLocale) {
  const context = await browser.newContext({
    viewport: { width: 1440, height: 1000 },
    serviceWorkers: 'block',
    ...(savedLocale === undefined ? {} : {
      storageState: {
        cookies: [],
        origins: [{ origin: app, localStorage: [{ name: 'locale', value: savedLocale }] }]
      }
    })
  })
  await context.route('**/*', route => {
    const { origin } = new URL(route.request().url())
    if (origin === app || origin === api) return route.continue()
    return route.abort()
  })
  return context
}

async function verifyEnglishNavigation(browser) {
  const legacyProjects = api + '/api/graph/project/legacy'
  for (const savedLocale of [undefined, 'en', 'zh', 'zh-CN', 'invalid']) {
    const context = await fixtureContext(browser, savedLocale)
    try {
      const page = await context.newPage()
      const pageErrors = []
      page.on('pageerror', error => pageErrors.push(error.message))
      await page.route(legacyProjects, route => route.fulfill({
        status: 503,
        headers: { 'access-control-allow-origin': app },
        json: { success: false, error: 'Synthetic legacy-list failure' }
      }))
      const navigate = [() => page.goto(app), () => page.reload()]
      for (const openHome of navigate) {
        const [request] = await Promise.all([
          page.waitForRequest(request => request.url() === legacyProjects && request.method() === 'GET'),
          openHome()
        ])
        assert.equal(await request.headerValue('accept-language'), 'en')
        assert.equal(await page.locator('html').getAttribute('lang'), 'en')
        assert.equal(await page.evaluate(() => localStorage.getItem('locale')), 'en')
        assert.equal(await page.locator('.language-switcher').count(), 0)
        const start = page.getByRole('button', { name: strings.home.startEngine })
        await page.getByRole('alert').filter({ hasText: strings.legacyRecovery.listFailed }).waitFor()
        await page.getByRole('radio', { name: strings.home.sourcePrompt }).check()
        await start.click()
        await page.getByRole('alert').filter({ hasText: strings.api.requireSimulationRequirement }).waitFor()
      }
      assert.deepEqual(pageErrors, [])
      console.log('Locale ' + (savedLocale ?? 'fresh') + ': English navigation and errors before and after reload')
    } finally {
      await context.close()
    }
  }
}

async function run() {
  const browser = await chromium.launch({
    executablePath: process.env.CIV_UI_CHROME,
    args: ['--disable-background-networking']
  })
  try {
    assert.match(await (await fetch(app)).text(), /<html lang="en">/)
    await verifyEnglishNavigation(browser)
    for (const enabled of [false, true]) {
      const name = enabled ? 'memory-on' : 'memory-off'
      const context = await fixtureContext(browser)
      const page = await context.newPage()
      page.setDefaultTimeout(45000)
      const pageErrors = []
      page.on('pageerror', error => pageErrors.push(error.message))
      await page.goto(app)
      await verifyScenarioRecovery(page)
      console.log(name + ': scenario failure, objective retention, retry and reopening passed')
      await page.goto(app)
      const region = enabled ? 'south' : 'north'
      await page.locator('input[type=file]').setInputFiles(path.join(root, 'tests', 'fixtures', 'graph-collaboration-' + region + '.txt'))
      await page.locator('textarea').fill(question)
      fs.writeFileSync(state + '/fail-next-append', '')
      await page.getByRole('button', { name: strings.home.startEngine }).click()
      await page.getByRole('alert').filter({ hasText: strings.graphServiceErrors.graph_timeout }).waitFor()
      console.log(name + ': localized failure displayed')
      fs.writeFileSync(state + '/pause-second-append', '')
      const retryResponse = page.waitForResponse(resp => resp.url().endsWith('/api/graph/build') && resp.request().method() === 'POST')
      await page.getByRole('button', { name: strings.step1.retryBuild }).click()
      const retry = (await (await retryResponse).json()).data
      assert.equal(retry.resumed, true)
      await until(() => fs.existsSync(state + '/second-append-reached'))
      const resumedResponse = page.waitForResponse(resp => resp.url().endsWith('/api/graph/build') && resp.request().method() === 'POST')
      await page.reload()
      const resumed = (await (await resumedResponse).json()).data
      assert.equal(resumed.reused, true)
      assert.equal(resumed.task_id, retry.task_id)
      console.log(name + ': resumed active task')
      fs.unlinkSync(state + '/pause-second-append')
      fs.unlinkSync(state + '/second-append-reached')

      const projectId = resumed.project_id
      const project = (await jsonResponse(await fetch(api + '/api/graph/project/' + projectId))).data
      const episodes = async () => jsonResponse(await fetch(service + '/fixture/episodes/' + project.graph_id))
      const setup = page.getByRole('button', { name: strings.step1.enterEnvSetup })
      await setup.waitFor()
      for (const label of ['Ada Exam…', 'Syntheti…']) {
        await page.locator('svg .nodes text').filter({ hasText: label }).waitFor()
      }
      await page.locator('svg .links text').filter({ hasText: 'COLLABORATES_WITH' }).first().waitFor({ state: 'attached' })
      await setup.click()
      const memory = page.getByRole('checkbox', { name: strings.step2.graphMemoryUpdate })
      await memory.waitFor()
      console.log(name + ': rounds and memory settings displayed')
      assert.equal(await memory.isChecked(), true)
      if (!enabled) await memory.uncheck()
      await page.getByText(strings.step2.customToggle, { exact: true }).click()
      const slider = page.locator('input[type=range]')
      await slider.waitFor()
      await slider.fill('15')
      const profile = page.locator('.profile-card').first()
      await profile.click()
      await page.locator('.profile-modal').getByText('Synthetic profile bio', { exact: true }).waitFor()
      await page.locator('.profile-modal .close-btn').click()
      console.log(name + ': synthetic profile opened')
      const before = (await episodes()).filter(row => row.activity).length
      const id = new URL(page.url()).pathname.split('/')[2]
      const pause = state + '/pause-activity-' + id + '-twitter'
      if (enabled) fs.writeFileSync(pause, '')
      const startResponse = page.waitForResponse(resp => resp.url().endsWith('/api/simulation/start') && resp.request().method() === 'POST')
      await page.getByRole('button', { name: strings.step2.startDualWorldSim }).click()
      const start = await startResponse
      const request = start.request().postDataJSON()
      assert.equal(request.enable_graph_memory_update, enabled)
      assert.equal(request.max_rounds, 15)
      const started = (await start.json()).data
      assert.equal(started.graph_memory_update_enabled, enabled)
      await page.getByText(enabled ? strings.log.graphMemoryUpdateEnabled : strings.log.graphMemoryUpdateDisabled, { exact: true }).waitFor()
      const report = page.getByRole('button', { name: strings.step3.startGenerateReportBtn })
      await report.waitFor()
      if (enabled) {
        await until(() => fs.existsSync(state + '/activity-reached-' + id + '-twitter'))
        const stopping = await until(async () => {
          const run = (await (await fetch(api + '/api/simulation/' + id + '/run-status')).json()).data
          return run.runner_status === 'stopping' ? run : null
        })
        assert.equal(stopping.runner_status, 'stopping')
        assert.equal(await report.isDisabled(), true)
        const previousUrl = page.url()
        await report.evaluate(button => button.click())
        assert.equal(page.url(), previousUrl)
        fs.unlinkSync(pause)
        console.log(name + ': report button disabled during final activity drain')
      }
      await until(async () => await report.isEnabled())
      const terminal = (await (await fetch(api + '/api/simulation/' + id + '/run-status')).json()).data
      assert.equal(terminal.runner_status, 'completed')
      const after = (await episodes()).filter(row => row.activity).length
      console.log(name + ': activity episode delta ' + (after - before))
      assert.equal(after - before, enabled ? 2 : 0)
      await report.click()
      await page.waitForURL('**/report/*', { timeout: 45000 })
      await page.getByText('Synthetic report', { exact: true }).first().waitFor()
      await page.getByText('Findings', { exact: true }).first().waitFor()
      await page.locator('.next-step-btn').waitFor()
      const reportId = new URL(page.url()).pathname.split('/').pop()
      const outputs = fs.readFileSync(path.join(state, 'reports', reportId, 'agent_log.jsonl'), 'utf8')
        .trim().split('\n').map(line => JSON.parse(line))
        .filter(log => log.action === 'tool_result')
      await page.getByText(/Ada Example.*Synthetic Observatory/).first().waitFor()
      const panelSpecs = [
        ['quick_search', '.quick-search-display', 'quickSearchTitle'],
        ['panorama_search', '.panorama-display', 'panoramaTitle'],
        ['insight_forge', '.insight-display', 'deepInsightTitle']
      ]
      const interpolate = (template, count) => template.replace('{count}', String(count))
      function evidence(raw, title) {
        const start = raw.indexOf('### ' + title + '\n')
        if (start < 0) return []
        const block = raw.slice(start).split('\n### ')[0]
        return [...block.matchAll(/^(.+?) \[graph evidence (\{[^\n]*\})\]$/gm)]
          .map(([, text, json]) => ({ text, ...JSON.parse(json) }))
      }
      let expectedAnswer
      for (const [tool, selector, title] of panelSpecs) {
        const raw = outputs.find(log => log.details.tool_name === tool).details.result
        const panel = page.locator(selector).first()
        const index = await panel.evaluate(element =>
          [...document.querySelectorAll('.timeline-item')].indexOf(element.closest('.timeline-item')))
        const result = page.locator('.timeline-item').nth(index)
        await panel.getByText(strings.step4[title], { exact: true }).waitFor()
        const current = evidence(raw, 'Current graph facts')
        assert.ok(current.length > 0, tool + ' has current evidence in raw log')
        if (tool === 'quick_search') {
          expectedAnswer = current[0].text
          assert.equal(Number(await panel.locator('.stat-value').first().textContent()), current.length)
          assert.equal(await panel.getByText(strings.step4.emptySearchResults).count(), 0)
        }
        if (tool === 'insight_forge') {
          assert.equal(Number(await panel.locator('.stat-value').first().textContent()), current.length)
          await panel.getByText(strings.step4.currentEvidence, { exact: false }).first().waitFor()
        }
        assert.deepEqual(await panel.locator('.fact-text').allTextContents(), current.map(row => row.text))
        assert.ok((await panel.locator('.panel-count').first().textContent()).includes(String(current.length)))
        if (tool === 'panorama_search') {
          for (const [title, tab, field] of [
            ['Invalidated graph facts', 'tabInvalidatedFacts', 'invalid_at'],
            ['Expired graph facts', 'tabExpiredFacts', 'expired_at']
          ]) {
            const expected = evidence(raw, title)
            await panel.getByRole('button', { name: interpolate(strings.step4[tab], expected.length), exact: true }).click()
            assert.deepEqual(await panel.locator('.fact-text').allTextContents(), expected.map(row => row.text))
            if (!expected.length) await panel.getByText(strings.step4.emptySearchResults, { exact: true }).waitFor()
            for (const row of expected) if (row[field]) {
              await panel.locator('.evidence-details').filter({ hasText: row[field] }).first().waitFor()
            }
            console.log(name + ': ' + title + ' ' + expected.length)
          }
          await panel.getByRole('button', { name: interpolate(strings.step4.tabActiveFacts, current.length), exact: true }).click()
        }
        await panel.scrollIntoViewIfNeeded()
        await page.screenshot({ path: path.join(screenshots, name + '-' + tool + '.png') })
        await result.getByRole('button', { name: strings.step4.rawOutput, exact: true }).click()
        assert.equal(await result.locator('.result-raw pre').textContent(), raw)
        await result.getByRole('button', { name: strings.step4.structuredView, exact: true }).click()
        console.log(name + ': ' + tool + ' ' + current.length + ' current facts, translated labels, and verbatim Raw Output')
      }
      await page.getByRole('button', { name: strings.step4.goToInteraction }).click()
      await page.waitForURL('**/interaction/' + reportId)
      await page.getByRole('button', { name: strings.step5.chatWithReportAgent }).click()
      const chat = page.getByPlaceholder(strings.step5.chatInputPlaceholder)
      await chat.fill(question)
      const answerResponse = page.waitForResponse(response =>
        response.url().endsWith('/api/report/chat') && response.request().method() === 'POST'
      )
      await chat.press('Enter')
      const response = await answerResponse
      assert.ok(response.ok())
      assert.equal(response.request().postDataJSON().message, question)
      const answer = (await response.json()).data
      assert.equal(answer.response, expectedAnswer)
      assert.deepEqual(answer.sources, [question])
      await page.locator('.chat-message.user .message-text').getByText(question, { exact: true }).waitFor()
      await page.locator('.chat-message.assistant .message-text').getByText(expectedAnswer, { exact: true }).waitFor()
      assert.deepEqual(pageErrors, [])
      await page.screenshot({ path: path.join(screenshots, name + '-completed-follow-up.png') })

      const closed = await jsonResponse(await fetch(api + '/api/simulation/close-env', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ simulation_id: request.simulation_id, timeout: 10 })
      }))
      assert.equal(closed.data.result.fixture_closed, true)
      await context.close()
      console.log(name + ': build retry, reload, memory ' + (enabled ? 'on' : 'off') + ', report and follow-up passed')
    }
  } finally {
    await browser.close()
  }
}
run().catch(error => { console.error(error); process.exitCode = 1 })
