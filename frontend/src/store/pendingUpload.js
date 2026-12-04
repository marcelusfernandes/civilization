// Hold the selected source and requirement until the project view submits them.
let pendingUpload = null

export function setPendingUpload({ sourceType, files, sourceText, simulationRequirement }) {
  const formData = new FormData()
  formData.set('source_type', sourceType)
  formData.set('simulation_requirement', simulationRequirement)
  if (sourceType === 'text') {
    formData.set('source_text', sourceText)
  } else if (sourceType === 'upload') {
    files.forEach(file => formData.append('files', file))
  }
  pendingUpload = formData
}

export function getPendingUpload() {
  return pendingUpload
}

export function clearPendingUpload() {
  pendingUpload = null
}
