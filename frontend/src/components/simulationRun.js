const reportableStatuses = ['completed', 'stopped']

// A failed run can have a backlog, but only an active writer is processing it.
export function graphActivity(run) {
  const pending = run.graph_sync?.pending
  if (run.graph_sync?.writing !== true || !Number.isSafeInteger(pending) || pending <= 0) return null
  if (run.runner_status === 'running') return { live: true, pending }
  if (run.runner_status === 'stopping') return { live: false, pending }
  return null
}

export function canGenerateSimulationReport(run) {
  return !run.graph_memory_incomplete && reportableStatuses.includes(run.runner_status)
}

export function shouldStartSimulation(run, startRequested = false) {
  if (run.graph_memory_incomplete || run.graph_sync?.can_resume) return false

  const status = run.runner_status
  const restartable = reportableStatuses.includes(status) || status === 'failed'
  return status === 'idle' || (startRequested && restartable)
}
