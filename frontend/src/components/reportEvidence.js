// Tool results are stored verbatim for report replay and Raw Output.
// Chinese labels are accepted only when reading archived tool output.
const quickHeadings = /^(?:Current graph facts|Business validity at .+|Related facts|相关事实:|相关边:|相关节点:)$/
const panoramaHeadings = /^(?:(?:Current|Invalidated|Expired) graph facts|Statistics|Active facts|Historical or expired facts|Entities|统计信息|【涉及实体】|【(?:当前有效事实|历史\/过期事实)】(?:\(.*\))?)$/
const insightHeadings = /^(?:Current graph facts|Evidence statistics|Subquestions|Key entities|Relationship chains|Key facts|预测数据统计|分析的子问题|【核心实体】|【关系链】|【关键事实】(?:\(.*\))?)$/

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
      summary: field(block, /^\s*(?:Summary|摘要):\s*(.+)$/m).replace(/^"|"$/g, ''),
      relatedFactsCount: Number(field(block, /^\s*(?:Related facts|相关事实):\s*(\d+)/m))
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
    : legacyFacts(section(sections, /^(?:Related facts|相关事实:)$/))
  const edges = relations(section(sections, /^相关边:$/))
  const nodes = section(sections, /^相关节点:$/).split('\n').flatMap(line => {
    const name = line.match(/^-\s+(.+)$/)?.[1].trim()
    const [typed] = entities(line)
    if (typed) return [{ name: typed.name, type: typed.type }]
    return name ? [{ name, type: '' }] : []
  })
  return { query: field(text, /^(?:Search query|搜索查询):[ \t]*(.+)$/m), asOf, facts, edges, nodes }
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
        active: legacyFacts(section(sections, /^(?:Active facts$|【当前有效事实】)/), { quoted: true }),
        historical: legacyFacts(section(sections, /^(?:Historical or expired facts$|【历史\/过期事实】)/), { quoted: true, historical: true })
      }
  return {
    query: field(text, /^(?:Query|查询):[ \t]*(.+)$/m),
    stats: {
      nodes: Number(field(text, /^(?:- )?(?:Total nodes|总节点数):\s*(\d+)/m)),
      edges: Number(field(text, /^(?:- )?(?:Total edges|总边数):\s*(\d+)/m))
    },
    facts,
    entities: entities(section(sections, /^(?:Entities|【涉及实体】)$/))
  }
}

export function parseInsightForge(source) {
  const text = String(source ?? '').replaceAll('\r\n', '\n')
  const sections = sectionsIn(text, insightHeadings)
  const current = sections.find(entry => entry.title === 'Current graph facts')
  return {
    query: field(text, /^(?:Analysis question|分析问题):[ \t]*(.+)$/m),
    simulationRequirement: field(text, /^(?:Simulation scenario|预测场景):[ \t]*(.+)$/m),
    subQueries: numbered(section(sections, /^(?:Subquestions|分析的子问题)$/)),
    facts: current
      ? graphFacts(current.body, 'current')
      : legacyFacts(section(sections, /^(?:Key facts$|【关键事实】)/), { quoted: true }),
    entities: entities(section(sections, /^(?:Key entities|【核心实体】)$/)),
    relations: relations(section(sections, /^(?:Relationship chains|【关系链】)$/))
  }
}

// Keep the archived interview labels and numbering as read-only aliases.
export function parseInterview(source) {
  const text = String(source ?? '').replaceAll('\r\n', '\n')
  const result = {
    topic: '',
    agentCount: '',
    successCount: 0,
    totalCount: 0,
    selectionReason: '',
    interviews: [],
    summary: ''
  }

  try {

    const topicMatch = text.match(/\*\*(?:Interview topic|采访主题):\*\*\s*(.+?)(?:\n|$)/)
    if (topicMatch) result.topic = topicMatch[1].trim()

    const countMatch = text.match(/\*\*(?:Agents interviewed|采访人数):\*\*\s*(\d+)\s*\/\s*(\d+)/)
    if (countMatch) {
      result.successCount = parseInt(countMatch[1])
      result.totalCount = parseInt(countMatch[2])
      result.agentCount = `${countMatch[1]} / ${countMatch[2]}`
    }

    const reasonMatch = text.match(/### (?:Interviewee selection|采访对象选择理由)\n([\s\S]*?)(?=\n---\n|\n### (?:Interview transcripts|采访实录))/)
    if (reasonMatch) {
      result.selectionReason = reasonMatch[1].trim()
    }

    const individualReasons = new Map()
    let currentName
    for (const line of result.selectionReason.split('\n')) {
      const item = line.match(/^(?:\d+\.|-)\s*\*\*([^*（(]+)(?:[（(]index\s*=?\s*\d+[)）])?\*\*[：:]\s*(.*)/)
        ?? line.match(/^-\s*(?:Selected\s+|选择)([^（(]+)(?:[（(]index\s*=?\s*\d+[)）])?[：:]\s*(.*)/)
      if (item) {
        currentName = item[1].trim()
        individualReasons.set(currentName, item[2].trim())
      } else if (currentName && line.trim() && !/^(?:未选|综上|最终选择)/.test(line)) {
        individualReasons.set(currentName, (individualReasons.get(currentName) + ' ' + line.trim()).trim())
      }
    }

    const summaryHeading = text.match(/^### (?:Interview summary|采访摘要与核心观点)[ \t]*$/m)
    const transcripts = text.slice(0, summaryHeading?.index)
    const interviewBlocks = transcripts.split(/^#### (?:Interview|采访) #\d+:/m).slice(1)

    interviewBlocks.forEach((block, index) => {
      const interview = {
        num: index + 1,
        title: '',
        name: '',
        role: '',
        bio: '',
        selectionReason: '',
        questions: [],
        twitterAnswer: '',
        redditAnswer: '',
        quotes: []
      }

      const titleMatch = block.match(/^(.+?)\n/)
      if (titleMatch) interview.title = titleMatch[1].trim()

      const nameRoleMatch = block.match(/\*\*(.+?)\*\*\s*\((.+?)\)/)
      if (nameRoleMatch) {
        interview.name = nameRoleMatch[1].trim()
        interview.role = nameRoleMatch[2].trim()

        interview.selectionReason = individualReasons.get(interview.name) || ''
      }

      const bioMatch = block.match(/_(?:Profile|简介):\s*([\s\S]*?)_\n/)
      if (bioMatch) {
        interview.bio = bioMatch[1].trim()
      }

      const qMatch = block.match(/^\*\*Q:\*\*[ \t]*([\s\S]*?)(?=\n\*\*A:\*\*)/m)
      if (qMatch) {
        const questionText = qMatch[1].trim()
        const questions = questionText.replace(/^\d+\.\s+/, '').split(/\n\d+\.\s+/)
        interview.questions = questions.map(question => question.trim()).filter(Boolean)
      }

      const quoteHeading = block.match(/^\*\*(?:Key quotes|关键引言):\*\*[ \t]*$/m)
      const answerBlock = block.slice(0, quoteHeading?.index)
      const answerMatch = answerBlock.match(/^\*\*A:\*\*[ \t]*([\s\S]*)/m)
      if (answerMatch) {
        const answerText = answerMatch[1].replace(/\n---\s*$/, '').trim()

        const twitterMatch = answerText.match(/^(?:Twitter response:|【Twitter平台回答】)[ \t]*$/m)
        const redditMatch = answerText.match(/^(?:Reddit response:|【Reddit平台回答】)[ \t]*$/m)

        if (twitterMatch) {
          interview.twitterAnswer = answerText.slice(twitterMatch.index + twitterMatch[0].length, redditMatch?.index).trim()
        }
        if (redditMatch) {
          interview.redditAnswer = answerText.slice(redditMatch.index + redditMatch[0].length).trim()
        }

        if (!twitterMatch && redditMatch) {

          if (!isPlaceholderText(interview.redditAnswer)) {
            interview.twitterAnswer = interview.redditAnswer
          }
        } else if (twitterMatch && !redditMatch) {
          if (!isPlaceholderText(interview.twitterAnswer)) {
            interview.redditAnswer = interview.twitterAnswer
          }
        } else if (!twitterMatch && !redditMatch) {

          interview.twitterAnswer = answerText
        }
      }

      if (quoteHeading) {
        const quotesText = block.slice(quoteHeading.index + quoteHeading[0].length)

        interview.quotes = [...quotesText.matchAll(/^> (.*)$/gm)]
          .map(([, quote]) => quote.replace(/^"(.*)"$|^“(.*)”$|^「(.*)」$/, '$1$2$3').trim())
          .filter(Boolean)
      }

      if (interview.name || interview.title) {
        result.interviews.push(interview)
      }
    })

    if (summaryHeading) {
      result.summary = text.slice(summaryHeading.index + summaryHeading[0].length).trim()
    }
  } catch (e) {
    console.warn('Parse interview failed:', e)
  }

  return result
}

export function isPlaceholderText(text) {
  return !text || [
    '(No response on this platform)',
    '（该平台未获得回复）',
    '(该平台未获得回复)',
    '[无回复]'
  ].includes(text.trim())
}

export function splitAnswerByQuestions(answerText, questionCount) {
  if (!answerText || questionCount <= 0) return [answerText]
  if (isPlaceholderText(answerText)) return ['']

  const named = [...answerText.matchAll(/^(?:Question\s+|问题)(\d+)[:：][ \t]*/gmi)]
  const matches = named.length ? named : [...answerText.matchAll(/^(\d+)\.[ \t]+/gm)]
  if (!matches.length) return [answerText]

  const parts = Array(questionCount).fill('')
  for (const [index, match] of matches.entries()) {
    const questionIndex = Number(match[1]) - 1
    if (questionIndex < 0 || questionIndex >= questionCount) continue
    parts[questionIndex] = answerText.slice(match.index + match[0].length, matches[index + 1]?.index).trim()
  }
  return parts.some(Boolean) ? parts : [answerText]
}
