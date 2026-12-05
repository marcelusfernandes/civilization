import assert from 'node:assert/strict'
import { readFile, readdir } from 'node:fs/promises'
import { fileURLToPath } from 'node:url'
import test from 'node:test'
import { createServer } from 'vite'
import { createSSRApp } from 'vue'
import { renderToString } from 'vue/server-renderer'
import { createMemoryHistory, createRouter } from 'vue-router'
import { prepareStageCatalog, resolvePrepareStage } from '../src/components/prepareStage.js'

const catalog = JSON.parse(await readFile(new URL('../../locales/en.json', import.meta.url), 'utf8'))
const translate = key => key.split('.').reduce((entry, segment) => entry?.[segment], catalog)

test('old preparation status labels and current stage IDs resolve to English', () => {
  const stages = [
    ['generating_profiles', '生成Agent人设', 'Generating Agent Profiles'],
    ['generating_config', '生成模拟配置', 'Generating Simulation Config'],
    ['copying_scripts', '准备模拟脚本', 'Preparing Scripts']
  ]

  for (const [id, legacyLabel, englishLabel] of stages) {
    assert.equal(resolvePrepareStage(id, translate), id)
    assert.equal(resolvePrepareStage(legacyLabel, translate), id)
    assert.equal(resolvePrepareStage(englishLabel, translate), id)
    assert.equal(translate(prepareStageCatalog[id]), englishLabel)
  }

  assert.equal(resolvePrepareStage('unknown stage', translate), undefined)
})

test('all static translation keys used by Vue screens resolve in English', async () => {
  const source = new URL('../src/', import.meta.url)
  const files = await readdir(source, { recursive: true })
  for (const file of files.filter(name => name.endsWith('.vue'))) {
    const contents = await readFile(new URL(file.replaceAll('\\', '/'), source), 'utf8')
    for (const [, key] of contents.matchAll(/(?:^|[^\w])\$?t\(['"]([\w.]+)['"]/gm)) {
      assert.equal(typeof translate(key), 'string', file + ' references ' + key)
    }
  }
})

test('workflow screens render in English with a saved Chinese preference', async () => {
  const root = fileURLToPath(new URL('../', import.meta.url))
  const server = await createServer({ root, server: { middlewareMode: true, hmr: false } })
  const storage = new Map([['locale', 'zh-CN']])
  const originalStorage = Object.getOwnPropertyDescriptor(globalThis, 'localStorage')
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    value: {
      getItem: key => storage.get(key),
      setItem: (key, value) => storage.set(key, value)
    }
  })

  try {
    const { default: i18n } = await server.ssrLoadModule('/src/i18n/index.js')
    assert.equal(storage.get('locale'), 'en')
    assert.equal(i18n.global.locale.value, 'en')
    assert.equal(i18n.global.t('common.unknownError'), 'Unknown error')

    const { default: api } = await server.ssrLoadModule('/src/api/index.js')
    api.defaults.adapter = async config => ({
      config,
      status: 200,
      data: { success: true, data: {} }
    })

    const screens = [
      ['views/Home.vue', translate('history.title')],
      ['views/MainView.vue', 'Graph Build'],
      ['views/Process.vue', 'Waiting for ontology generation'],
      ['views/LegacyRecoveryView.vue', 'Legacy project recovery', { projectId: 'project-fixture' }],
      ['views/SimulationView.vue', 'Env Setup'],
      ['views/SimulationRunView.vue', 'Run Simulation'],
      ['views/ReportView.vue', 'Report Generation'],
      ['views/InteractionView.vue', 'Deep Interaction'],
      ['components/GraphPanel.vue', '図書館', {
        graphData: { nodes: [{ labels: ['Entity', '図書館'] }], edges: [] }
      }]
    ]

    for (const [file, expected, props] of screens) {
      const { default: component } = await server.ssrLoadModule('/src/' + file)
      const router = createRouter({
        history: createMemoryHistory(),
        routes: [{ path: '/', name: 'Home', component }]
      })
      await router.push('/?graphMemory=off')
      const app = createSSRApp(component, props)
      app.use(i18n)
      app.use(router)
      const html = await renderToString(app)
      assert.ok(html.includes(expected), file + ' should render ' + expected)
    }
  } finally {
    if (originalStorage) Object.defineProperty(globalThis, 'localStorage', originalStorage)
    else delete globalThis.localStorage
    await server.close()
  }
})
