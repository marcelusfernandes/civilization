import assert from 'node:assert/strict'
import test from 'node:test'
import { isPlaceholderText, parseInsightForge, parseInterview, parsePanorama, parseQuickSearch, splitAnswerByQuestions } from '../src/components/reportEvidence.js'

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
    'Search query: partnership',
    'Relevant results: 3',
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
    'Search query: partnership',
    'Relevant results: 1',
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
  const quick = 'Relevant results: 1\n\n### Current graph facts\nNo matching facts in this validity window.'
  assert.deepEqual(parseQuickSearch(quick).facts, [])
  const panorama = '### Expired graph facts\nNo matching facts returned.'
  assert.deepEqual(parsePanorama(panorama).facts.expired, [])
  assert.deepEqual(parseInsightForge(undefined).facts, [])
})

test('Panorama separates business invalidation and record expiration', () => {
  const source = [
    'Query: partnership',
    '### Statistics',
    '- Total nodes: 2',
    '- Total edges: 3',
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
    '### Key entities',
    '- **Ada** (Person)'
  ].join('\n')
  assert.equal(parseInsightForge(insight).facts[0].text, multiline)
  assert.equal(parseInsightForge(insight).entities[0].name, 'Ada')
})

test('Insight Forge retains Graphiti facts, sub-questions, entities and relations', () => {
  const source = [
    'Analysis question: collaboration',
    'Simulation scenario: research merger',
    '### Subquestions',
    '1. Who is involved?',
    '### Current graph facts',
    citation(current, 'current'),
    '### Key entities',
    '- **Ada** (Person)',
    '  Summary: "Researcher"',
    '  Related facts: 1',
    '### Relationship chains',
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

test('English numbered tool output preserves original evidence', () => {
  const fact = '研究团队建立了合作关系。'
  assert.deepEqual(parseQuickSearch('Search query: teams\n### Related facts\n1. ' + fact).facts, [{ text: fact }])
  assert.deepEqual(parsePanorama('### Active facts\n1. "' + fact + '"').facts.active, [{ text: fact }])
  assert.deepEqual(parseInsightForge('### Key facts\n1. "' + fact + '"').facts, [{ text: fact }])
})

test('interview replay supports English and archived labels without altering responses', () => {
  const quote = '受访者说：“我们计划继续合作。”'
  const text = [
    '## Interview Report',
    '**Interview topic:** Collaboration',
    '**Agents interviewed:** 1 / 2',
    '### Interviewee selection',
    '1. **林 (index=0)**: Coordinated the event.',
    '---',
    '### Interview transcripts',
    '#### Interview #1: 林',
    '**林** (Researcher)',
    '_Profile: 研究员_',
    '**Q:** 1. What happened?',
    '2. What comes next?',
    '**A:** Twitter response:',
    'Question 1: ' + quote,
    '',
    'Question 2: We will meet tomorrow.',
    '',
    'Reddit response:',
    '(No response on this platform)',
    '',
    '**Key quotes:**',
    '> "' + quote + '"',
    '---',
    '### Interview summary',
    'The teams plan to keep working together.'
  ].join('\n')
  const archived = text
    .replace('Interview topic', '采访主题').replace('Agents interviewed', '采访人数')
    .replace('Interviewee selection', '采访对象选择理由').replace('Interview transcripts', '采访实录')
    .replace('Interview #', '采访 #').replace('Profile:', '简介:')
    .replace('Twitter response:', '【Twitter平台回答】').replace('Reddit response:', '【Reddit平台回答】')
    .replace('(No response on this platform)', '（该平台未获得回复）')
    .replace('Question 1:', '问题1：').replace('Question 2:', '问题2：')
    .replace('Key quotes', '关键引言').replace('Interview summary', '采访摘要与核心观点')

  for (const source of [text, archived]) {
    const result = parseInterview(source)
    assert.equal(result.topic, 'Collaboration')
    assert.equal(result.agentCount, '1 / 2')
    assert.equal(result.summary, 'The teams plan to keep working together.')
    const [interview] = result.interviews
    assert.equal(interview.name, '林')
    assert.equal(interview.bio, '研究员')
    assert.equal(interview.selectionReason, 'Coordinated the event.')
    assert.deepEqual(interview.questions, ['What happened?', 'What comes next?'])
    assert.deepEqual(splitAnswerByQuestions(interview.twitterAnswer, 2), [quote, 'We will meet tomorrow.'])
    assert.ok(isPlaceholderText(interview.redditAnswer))
    assert.deepEqual(interview.quotes, [quote])
  }
})

test('interview replay keeps marker-like text inside an answer and respects the Reddit placeholder', () => {
  for (const [twitter, reddit, quoteHeading, placeholder] of [
    ['Twitter response:', 'Reddit response:', '**Key quotes:**', '(No response on this platform)'],
    ['【Twitter平台回答】', '【Reddit平台回答】', '**关键引言:**', '（该平台未获得回复）']
  ]) {
    const transcript = [
      'The article was titled **Key quotes for tomorrow**. El observatorio seguirá aquí.',
      'The draft used ' + quoteHeading + ' as a label.',
      quoteHeading + ' was also a draft title.',
      reddit + ' appeared in the article.',
      'The appendix mentions #### Interview #2: Ada and ### Interview summary for tomorrow.'
    ].join('\n')
    const quote = 'El observatorio seguirá aquí.'
    const result = parseInterview([
      '#### Interview #1: Ada',
      '**Ada** (Astronomer)',
      '**Q:** What did the article say?',
      '**A:** ' + twitter,
      transcript,
      '',
      reddit,
      placeholder,
      '',
      quoteHeading,
      '> "' + quote + '"',
      '---',
      '### Interview summary',
      'Ada discussed the article.'
    ].join('\n'))

    assert.equal(result.interviews.length, 1)
    const [interview] = result.interviews
    assert.equal(interview.twitterAnswer, transcript)
    assert.equal(interview.redditAnswer, placeholder)
    assert.deepEqual(interview.quotes, [quote])
  }
})
