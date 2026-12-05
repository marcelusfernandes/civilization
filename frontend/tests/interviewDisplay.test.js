import assert from 'node:assert/strict'
import test from 'node:test'
import { createRenderer, nextTick } from 'vue'
import { createI18n } from 'vue-i18n'
import InterviewDisplay from '../src/components/InterviewDisplay.js'
import { parseInterview } from '../src/components/reportEvidence.js'

function renderInterview(transcript) {
  const createNode = (type, text = '') => ({ type, text, children: [], props: {} })
  const detach = (node) => {
    if (!node.parent) return
    node.parent.children.splice(node.parent.children.indexOf(node), 1)
    node.parent = undefined
  }
  const renderer = createRenderer({
    createElement: type => createNode(type),
    createText: text => createNode('text', text),
    createComment: () => createNode('comment'),
    insert(node, parent, anchor) {
      detach(node)
      const index = anchor ? parent.children.indexOf(anchor) : parent.children.length
      parent.children.splice(index, 0, node)
      node.parent = parent
    },
    remove: detach,
    patchProp: (node, key, _old, value) => { node.props[key] = value },
    setText: (node, text) => { node.text = text },
    setElementText: (node, text) => { node.text = text },
    parentNode: node => node.parent,
    nextSibling: node => node.parent?.children[node.parent.children.indexOf(node) + 1]
  })
  const root = createNode('root')
  const app = renderer.createApp(InterviewDisplay, { result: parseInterview(transcript) })
  app.use(createI18n({
    legacy: false,
    locale: 'en',
    messages: { en: { step4: { world1: 'World 1', world2: 'World 2' } } }
  }))
  app.mount(root)
  return { root, unmount: () => app.unmount() }
}

function nodesWithClass(node, className) {
  const descendants = node.children.flatMap(child => nodesWithClass(child, className))
  return node.props.class?.split(/\s+/).includes(className) ? [node, ...descendants] : descendants
}

function renderedText(node) {
  return node.type === 'br' ? '\n' : node.text + node.children.map(renderedText).join('')
}

function hasHtmlSinkOrMarkupElement(node) {
  return 'innerHTML' in node.props || ['img', 'mark'].includes(node.type)
    || node.children.some(hasHtmlSinkOrMarkupElement)
}

function interviewTranscript(twitter, reddit, archived) {
  return [
    archived ? '#### 采访 #1: Ada' : '#### Interview #1: Ada',
    '**Ada** (Researcher)',
    '**Q:** 1. What happened?',
    '2. What comes next?',
    '**A:** ' + (archived ? '【Twitter平台回答】' : 'Twitter response:'),
    twitter,
    '',
    archived ? '【Reddit平台回答】' : 'Reddit response:',
    reddit
  ].join('\n')
}

for (const archived of [false, true]) {
  test('renders available answers and preserves per-question platform choice in ' + (archived ? 'archived' : 'English') + ' interviews', async () => {
    const placeholder = archived ? '（该平台未获得回复）' : '(No response on this platform)'
    const twFirst = 'Twitter account of the event.'
    const rdFirst = 'Reddit account of the event.'
    const twSecond = 'Twitter plans another meeting.'
    const rdSecond = 'Reddit plans another meeting.'
    const question = (number, answer) => (archived ? '问题' + number + '：' : 'Question ' + number + ': ') + answer

    for (const [twitter, reddit, expected] of [
      [placeholder, rdFirst, [rdFirst, placeholder]],
      [placeholder, question(2, rdSecond), [placeholder, rdSecond]],
      [question(1, twFirst), placeholder, [twFirst, placeholder]],
      [placeholder, placeholder, [placeholder, placeholder]],
      ['', '', []],
      [question(1, twFirst), question(2, rdSecond), [twFirst, rdSecond]]
    ]) {
      const { root, unmount } = renderInterview(interviewTranscript(twitter, reddit, archived))
      assert.deepEqual(nodesWithClass(root, 'answer-text').map(renderedText), expected)
      assert.equal(nodesWithClass(root, 'platform-switch').length, 0)
      unmount()
    }

    const { root, unmount } = renderInterview(interviewTranscript(
      [question(1, twFirst), question(2, twSecond)].join('\n'),
      [question(1, rdFirst), question(2, rdSecond)].join('\n'),
      archived
    ))
    const answers = () => nodesWithClass(root, 'answer-text').map(renderedText)
    const buttons = () => nodesWithClass(root, 'platform-btn')
    assert.deepEqual(answers(), [twFirst, twSecond])
    assert.equal(buttons().length, 4)
    assert.match(buttons()[0].props.class, /\bactive\b/)
    buttons()[1].props.onClick({ stopPropagation() {} })
    await nextTick()
    assert.deepEqual(answers(), [rdFirst, twSecond])
    assert.match(buttons()[1].props.class, /\bactive\b/)
    buttons()[0].props.onClick({ stopPropagation() {} })
    await nextTick()
    assert.deepEqual(answers(), [twFirst, twSecond])
    unmount()
  })
}

for (const archived of [false, true]) {
  test('renders literal HTML in ' + (archived ? 'archived' : 'English') + ' Reddit-only interview content', () => {
    const placeholder = archived ? '（该平台未获得回复）' : '(No response on this platform)'
    const image = '<img alt="original evidence">'
    const emphasis = '<mark>observatory & records</mark>'
    const biography = archived ? '_简介: ' : '_Profile: '
    const answer = image + ' and **' + emphasis + '**\nNext line.'
    const transcript = interviewTranscript(placeholder, answer, archived)
      .replace('**Ada** (Researcher)', '**Ada** (Researcher)\n' + biography + image + '_')
      + '\n\n' + (archived ? '**关键引言:**' : '**Key quotes:**')
      + '\n> "' + image + '"\n\n'
      + (archived ? '### 采访摘要与核心观点' : '### Interview summary')
      + '\n*Summary* ' + emphasis

    const { root, unmount } = renderInterview(transcript)
    const [response] = nodesWithClass(root, 'answer-text')
    assert.equal(renderedText(response), image + ' and ' + emphasis + '\nNext line.')
    assert.ok(response.children.some(node => node.type === 'strong' && renderedText(node) === emphasis))
    assert.ok(response.children.some(node => node.type === 'br'))
    assert.equal(renderedText(nodesWithClass(root, 'profile-bio')[0]), image)
    assert.equal(renderedText(nodesWithClass(root, 'quote-item')[0]), image)
    assert.equal(renderedText(nodesWithClass(root, 'summary-content')[0]), 'Summary ' + emphasis)
    assert.equal(hasHtmlSinkOrMarkupElement(root), false)
    unmount()
  })
}
