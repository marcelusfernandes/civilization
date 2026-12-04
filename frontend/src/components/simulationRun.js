const reportableStatuses = ['completed', 'stopped']

export function canGenerateSimulationReport(run) {
  return !run.graph_memory_incomplete && reportableStatuses.includes(run.runner_status)
}

export function shouldStartSimulation(run, startRequested = false) {
  if (run.graph_memory_incomplete || run.graph_sync?.can_resume) return false

  const status = run.runner_status
  const restartable = reportableStatuses.includes(status) || status === 'failed'
  return status === 'idle' || (startRequested && restartable)
}
