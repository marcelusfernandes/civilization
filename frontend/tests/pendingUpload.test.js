import assert from 'node:assert/strict'
import { File } from 'node:buffer'
import test from 'node:test'
import { clearPendingUpload, getPendingUpload, setPendingUpload } from '../src/store/pendingUpload.js'

test('switching source modes keeps the requirement and submits only the selected source', () => {
  const files = [new File(['first'], 'notice.pdf'), new File(['second'], 'minutes.md')]
  const sourceText = 'News from the public library.\n明日开通。'
  const simulationRequirement = 'How might residents respond?'
  const draft = { files, sourceText, simulationRequirement }

  setPendingUpload({ ...draft, sourceType: 'upload' })
  let pending = getPendingUpload()
  assert.equal(pending.get('source_type'), 'upload')
  assert.equal(pending.get('simulation_requirement'), simulationRequirement)
  assert.deepEqual(pending.getAll('files').map(file => file.name), ['notice.pdf', 'minutes.md'])
  assert.equal(pending.has('source_text'), false)

  setPendingUpload({ ...draft, sourceType: 'text' })
  pending = getPendingUpload()
  assert.equal(pending.get('source_type'), 'text')
  assert.equal(pending.get('simulation_requirement'), simulationRequirement)
  assert.equal(pending.get('source_text'), sourceText)
  assert.equal(pending.has('files'), false)

  setPendingUpload({ ...draft, sourceType: 'prompt' })
  assert.deepEqual([...getPendingUpload().entries()], [
    ['source_type', 'prompt'],
    ['simulation_requirement', simulationRequirement]
  ])

  clearPendingUpload()
  assert.equal(getPendingUpload(), null)
})
