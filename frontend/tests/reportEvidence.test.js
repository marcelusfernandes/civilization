import assert from 'node:assert/strict'
import test from 'node:test'
import { parseInsightForge, parsePanorama, parseQuickSearch } from '../src/components/reportEvidence.js'

const current = 'Ada collaborates with the observatory.'
const invalidated = 'Ada formerly led the project.'
const expired = 'The grant stopped funding the project.'
const validAt = '2020-01-01T00:00:00Z'
const invalidAt = '2021-04-01T00:00:00Z'
const expiredAt = '2023-07-01T00:00:00Z'

function citation(fact, status, dates = {}) {
  return fact + ' [graph evidence ' + JSON.stringify({
    uuid: 'evidence-1',
    evidence_status: status,
    episodes: ['episode-1'],
    valid_at: null,
    invalid_at: null,
    expired_at: null,
    ...dates
  }) + ']'
}

test('Quick Search shows citation rows even when the reported total is different', () => {
  const multiline = current + '\n### Research notes\nThe collaboration began in 2020.'
  const source = [
    '搜索查询: partnership',
    '找到 3 条相关信息',
    '',
    '### Current graph facts',
    citation(multiline, 'current', { valid_at: validAt }),
    citation('Ada studies [binary stars].', 'current')
  ].join('\r\n')
  const result = parseQuickSearch(source)

  assert.equal(result.query, 'partnership')
  assert.deepEqual(result.facts.map(fact => fact.text), [multiline, 'Ada studies [binary stars].'])
  assert.equal(result.facts[0].validAt, validAt)
  assert.ok(source.includes('[graph evidence '))
})

test('Quick Search preserves the as-of scope separately from present-day metadata', () => {
  const source = [
    '搜索查询: partnership',
    '找到 1 条相关信息',
    '',
    '### Business validity at ' + validAt,
    citation(invalidated, 'invalidated', { invalid_at: invalidAt })
  ].join('\n')
  const result = parseQuickSearch(source)

  assert.equal(result.asOf, validAt)
  assert.equal(result.facts[0].text, invalidated)
  assert.equal(result.facts[0].invalidAt, invalidAt)
})

test('empty graph matching windows contain no fact rows', () => {
  const quick = '找到 1 条相关信息\n\n### Current graph facts\nNo matching facts in this validity window.'
  assert.deepEqual(parseQuickSearch(quick).facts, [])
  const panorama = '### Expired graph facts\nNo matching facts returned.'
  assert.deepEqual(parsePanorama(panorama).facts.expired, [])
  assert.deepEqual(parseInsightForge(undefined).facts, [])
})

test('Panorama separates business invalidation and record expiration', () => {
  const source = [
    '查询: partnership',
    '### 统计信息',
    '- 总节点数: 2',
    '- 总边数: 3',
    '### Current graph facts',
    citation(current, 'current', { valid_at: validAt }),
    '### Invalidated graph facts',
    citation(invalidated, 'invalidated', { invalid_at: invalidAt }),
    '### Expired graph facts',
    citation(expired, 'expired', { expired_at: expiredAt })
  ].join('\n')
  const result = parsePanorama(source)

  assert.deepEqual(result.stats, { nodes: 2, edges: 3 })
  assert.deepEqual(Object.values(result.facts).map(list => list[0].text), [current, invalidated, expired])
  assert.equal(result.facts.invalidated[0].invalidAt, invalidAt)
  assert.equal(result.facts.expired[0].expiredAt, expiredAt)
})

test('Markdown subheadings inside cited facts survive Panorama and Insight Forge replay', () => {
  const multiline = current + '\n### Research notes\nThe collaboration began in 2020.'
  const source = [
    '### Current graph facts',
    citation(multiline, 'current'),
    '### Invalidated graph facts',
    citation(invalidated, 'invalidated')
  ].join('\n')
  assert.equal(parsePanorama(source).facts.active[0].text, multiline)
  assert.equal(parsePanorama(source).facts.invalidated[0].text, invalidated)

  const insight = [
    '### Current graph facts',
    citation(multiline, 'current'),
    '### 【核心实体】',
    '- **Ada** (Person)'
  ].join('\n')
  assert.equal(parseInsightForge(insight).facts[0].text, multiline)
  assert.equal(parseInsightForge(insight).entities[0].name, 'Ada')
})

test('Insight Forge retains Graphiti facts, sub-questions, entities and relations', () => {
  const source = [
    '分析问题: collaboration',
    '预测场景: research merger',
    '### 分析的子问题',
    '1. Who is involved?',
    '### Current graph facts',
    citation(current, 'current'),
    '### 【核心实体】',
    '- **Ada** (Person)',
    '  摘要: "Researcher"',
    '  相关事实: 1条',
    '### 【关系链】',
    '- Ada --[COLLABORATES_WITH]--> Observatory'
  ].join('\n')
  const result = parseInsightForge(source)

  assert.equal(result.query, 'collaboration')
  assert.equal(result.simulationRequirement, 'research merger')
  assert.deepEqual(result.subQueries, ['Who is involved?'])
  assert.deepEqual(result.facts.map(fact => fact.text), [current])
  assert.deepEqual(result.entities, [{ name: 'Ada', type: 'Person', summary: 'Researcher', relatedFactsCount: 1 }])
  assert.deepEqual(result.relations, [{ source: 'Ada', relation: 'COLLABORATES_WITH', target: 'Observatory' }])
})

test('older saved replays preserve numbered facts, associated records and date ranges', () => {
  const quick = parseQuickSearch([
    '搜索查询: prior run',
    '找到 1 条相关信息',
    '### 相关事实:',
    '1. Saved fact.',
    '### 相关边:',
    '- Ada --[LEADS]--> Observatory',
    '### 相关节点:',
    '- **Ada** (Person)',
    '- Observatory'
  ].join('\n'))
  assert.deepEqual(quick.facts, [{ text: 'Saved fact.' }])
  assert.deepEqual(quick.edges, [{ source: 'Ada', relation: 'LEADS', target: 'Observatory' }])
  assert.deepEqual(quick.nodes, [{ name: 'Ada', type: 'Person' }, { name: 'Observatory', type: '' }])

  const panorama = parsePanorama([
    '### 【历史/过期事实】(演变过程记录)',
    '1. "[2020 - 2021] Earlier fact."',
    '### 【涉及实体】',
    '- **Ada** (Person)'
  ].join('\n'))
  assert.deepEqual(panorama.facts.historical, [{ text: 'Earlier fact.', legacyTime: '2020 - 2021' }])
  assert.equal(panorama.entities[0].name, 'Ada')

  const insight = parseInsightForge('### 【关键事实】(请在报告中引用这些原文)\n1. "Older insight."')
  assert.deepEqual(insight.facts, [{ text: 'Older insight.' }])
})
