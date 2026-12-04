import assert from 'node:assert/strict'
import test from 'node:test'
import { canGenerateSimulationReport, graphActivity, shouldStartSimulation } from '../src/components/simulationRun.js'

test('the graph hint requires an active writer and a confirmed positive backlog', () => {
  for (const runner_status of ['idle', 'starting', 'paused', 'stopped', 'completed', 'failed']) {
    assert.equal(graphActivity({ runner_status, graph_sync: { pending: 2, writing: true } }), null)
  }
  for (const runner_status of ['running', 'stopping']) {
    assert.equal(graphActivity({ runner_status, graph_memory_incomplete: true }), null)
    for (const pending of [0, -1, 0.5, null, undefined, '2']) {
      assert.equal(graphActivity({ runner_status, graph_sync: { pending, writing: true } }), null)
    }
    for (const writing of [false, undefined]) {
      assert.equal(graphActivity({ runner_status, graph_sync: { pending: 2, writing } }), null)
    }
    assert.deepEqual(graphActivity({ runner_status, graph_sync: { pending: 2, writing: true } }), {
      live: runner_status === 'running', pending: 2
    })
  }
})

test('reopening a run only starts a new simulation when no run exists', () => {
  assert.equal(shouldStartSimulation({ runner_status: 'idle' }), true)
  for (const runner_status of ['starting', 'running', 'paused', 'stopping', 'completed', 'stopped', 'failed']) {
    assert.equal(shouldStartSimulation({ runner_status }), false, runner_status)
  }
  assert.equal(shouldStartSimulation({ runner_status: 'completed' }, true), true)
  assert.equal(shouldStartSimulation({ runner_status: 'stopping' }, true), false)
})

test('an incomplete Graphiti sync blocks a fresh run even after an explicit start request', () => {
  assert.equal(shouldStartSimulation({
    runner_status: 'failed',
    graph_memory_incomplete: true
  }, true), false)
  assert.equal(shouldStartSimulation({
    runner_status: 'failed',
    graph_sync: { can_resume: true }
  }, true), false)
})

test('reporting becomes available after Graphiti sync succeeds with interviews closed', () => {
  const run = { runner_status: 'failed', graph_memory_incomplete: true, env_alive: false }
  assert.equal(canGenerateSimulationReport(run), false)
  assert.equal(canGenerateSimulationReport({ ...run, runner_status: 'stopping' }), false)
  assert.equal(canGenerateSimulationReport({ ...run, runner_status: 'completed' }), false)
  assert.equal(canGenerateSimulationReport({ ...run, runner_status: 'completed', graph_memory_incomplete: false }), true)
  assert.equal(canGenerateSimulationReport({ runner_status: 'stopped' }), true)
})
