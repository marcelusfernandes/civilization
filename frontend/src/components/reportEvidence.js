// Tool results are stored verbatim for report replay and Raw Output.
const quickHeadings = /^(?:Current graph facts|Business validity at .+|相关事实:|相关边:|相关节点:)$/
const panoramaHeadings = /^(?:(?:Current|Invalidated|Expired) graph facts|统计信息|【涉及实体】|【(?:当前有效事实|历史\/过期事实)】(?:\(.*\))?)$/
const insightHeadings = /^(?:Current graph facts|预测数据统计|分析的子问题|【核心实体】|【关系链】|【关键事实】(?:\(.*\))?)$/

function sectionsIn(text, knownHeadings) {
  const headings = [...text.matchAll(/^### ([^\n]+)\n/gm)]
    .filter(([, title]) => knownHeadings.test(title))
  return headings.map(([header, title], index) => ({
    title,
    body: text.slice(headings[index].index + header.length, headings[index + 1]?.index)
  }))
}

function section(sections, title) {
  return sections.find(entry => title.test(entry.title))?.body ?? ''
}

function field(text, pattern) {
  return text.match(pattern)?.[1]?.trim() ?? ''
}

function numbered(text) {
  return [...text.matchAll(/^\d+\.\s*(.+)$/gm)].map(match => match[1].trim())
}

function legacyFacts(text, { quoted = false, historical = false } = {}) {
  return numbered(text).map(value => {
    const fact = quoted ? value.replace(/^"|"$/g, '') : value
    const time = historical && fact.match(/^\[(.+?)\]\s*(.*)$/)
    return time ? { text: time[2], legacyTime: time[1] } : { text: fact }
  }).filter(fact => fact.text)
}

function graphFacts(text, status) {
  // Each serialized citation ends a fact, which can span several lines.
  return [...text.matchAll(/([\s\S]*?) \[graph evidence (\{[^\n]*\})\](?=\n|$)/g)].flatMap(match => {
    const fact = match[1].trim()
    if (!fact) return []
    try {
      const citation = JSON.parse(match[2])
      return [{
        text: fact,
        status: citation.evidence_status || status,
        validAt: citation.valid_at,
        invalidAt: citation.invalid_at,
        expiredAt: citation.expired_at
      }]
    } catch {
      return [{ text: fact, status }]
    }
  })
}

function entities(text) {
  return text.split(/\n(?=- \*\*)/).flatMap(block => {
    const name = block.match(/^-\s*\*\*(.+?)\*\*\s*\((.+?)\)/)
    if (!name) return []
    return [{
      name: name[1].trim(),
      type: name[2].trim(),
      summary: field(block, /^\s*摘要:\s*(.+)$/m).replace(/^"|"$/g, ''),
      relatedFactsCount: Number(field(block, /^\s*相关事实:\s*(\d+)/m))
    }]
  })
}

function relations(text) {
  return [...text.matchAll(/^-\s*(.+?)\s*--\[(.+?)\]-->\s*(.+)$/gm)].map(
    ([, source, relation, target]) => ({ source: source.trim(), relation: relation.trim(), target: target.trim() })
  )
}

export function parseQuickSearch(source) {
  const text = String(source ?? '').replaceAll('\r\n', '\n')
  const sections = sectionsIn(text, quickHeadings)
  const evidence = sections.find(entry => /^(?:Current graph facts$|Business validity at )/.test(entry.title))
  const asOf = evidence ? field(evidence.title, /^Business validity at (.+)$/) : ''
  const facts = evidence
    ? graphFacts(evidence.body, asOf ? undefined : 'current')
    : legacyFacts(section(sections, /^相关事实:$/))
  const edges = relations(section(sections, /^相关边:$/))
  const nodes = section(sections, /^相关节点:$/).split('\n').flatMap(line => {
    const name = line.match(/^-\s+(.+)$/)?.[1].trim()
    const [typed] = entities(line)
    if (typed) return [{ name: typed.name, type: typed.type }]
    return name ? [{ name, type: '' }] : []
  })
  return { query: field(text, /^搜索查询:[ \t]*(.+)$/m), asOf, facts, edges, nodes }
}

export function parsePanorama(source) {
  const text = String(source ?? '').replaceAll('\r\n', '\n')
  const sections = sectionsIn(text, panoramaHeadings)
  const graph = sections.some(entry => /^(?:Current|Invalidated|Expired) graph facts$/.test(entry.title))
  const facts = graph
    ? {
        active: graphFacts(section(sections, /^Current graph facts$/), 'current'),
        invalidated: graphFacts(section(sections, /^Invalidated graph facts$/), 'invalidated'),
        expired: graphFacts(section(sections, /^Expired graph facts$/), 'expired')
      }
    : {
        active: legacyFacts(section(sections, /^【当前有效事实】/), { quoted: true }),
        historical: legacyFacts(section(sections, /^【历史\/过期事实】/), { quoted: true, historical: true })
      }
  return {
    query: field(text, /^查询:[ \t]*(.+)$/m),
    stats: {
      nodes: Number(field(text, /总节点数:\s*(\d+)/)),
      edges: Number(field(text, /总边数:\s*(\d+)/))
    },
    facts,
    entities: entities(section(sections, /^【涉及实体】$/))
  }
}

export function parseInsightForge(source) {
  const text = String(source ?? '').replaceAll('\r\n', '\n')
  const sections = sectionsIn(text, insightHeadings)
  const current = sections.find(entry => entry.title === 'Current graph facts')
  return {
    query: field(text, /^分析问题:[ \t]*(.+)$/m),
    simulationRequirement: field(text, /^预测场景:[ \t]*(.+)$/m),
    subQueries: numbered(section(sections, /^分析的子问题$/)),
    facts: current
      ? graphFacts(current.body, 'current')
      : legacyFacts(section(sections, /^【关键事实】/), { quoted: true }),
    entities: entities(section(sections, /^【核心实体】$/)),
    relations: relations(section(sections, /^【关系链】$/))
  }
}
